import json
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from billing.adfree import name_is_adfree, seed_default_adfree_servers
from billing.holidays import get_plan_pricing
from billing.models import (
    AdFreeServer,
    HolidayCampaign,
    Payment,
    Plan,
    PromoCode,
    PromoCodeRedemption,
    Subscription,
)
from billing.services import (
    BillingError,
    apply_referral_reward,
    create_platega_or_stub_payment,
    format_iso_utc,
    redeem_promo_code,
    serialize_plan,
)
from billing.tasks import (
    _format_promo_visit_alert,
    _nudge_kind,
    _nudge_text,
    remove_expired_subscription_clients,
    send_promo_activation_nudge,
    send_promo_visit_alert,
    send_subscription_nudges,
)
from nodes.models import VpnNode


class ReferralRewardTests(TestCase):
    def setUp(self):
        self.referrer = User.objects.create_user(
            username="referrer",
            telegram_id=8001,
        )
        self.referred = User.objects.create_user(
            username="referred",
            telegram_id=8002,
            referred_by=self.referrer,
        )
        self.plan = Plan.objects.create(
            code="month_30",
            name="30 дней",
            duration_days=30,
            price_kopeks=30000,
            max_devices=3,
        )
        self.payment = Payment.objects.create(
            payment_id="pay_referral_test",
            user=self.referred,
            plan=self.plan,
            amount_kopeks=30000,
            status=Payment.Status.PAID,
        )

    @override_settings(REFERRAL_BONUS_PERCENT=25)
    def test_reward_is_25_percent_of_purchased_days(self):
        before = timezone.now()

        reward = apply_referral_reward(self.payment)

        self.assertIsNotNone(reward)
        self.assertEqual(reward.bonus_hours, 30 * 24 * 25 // 100)

        subscription = Subscription.objects.get(user=self.referrer)
        granted = subscription.expires_at - before
        self.assertGreaterEqual(granted, timedelta(hours=180))
        self.assertLess(granted, timedelta(hours=180, minutes=1))


class PromoCodeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="promo_user", telegram_id=9301)
        self.plan = Plan.objects.create(
            code="promo_month",
            name="1 месяц",
            duration_days=30,
            price_kopeks=30000,
            max_devices=3,
        )
        self.promo = PromoCode.objects.create(
            code="welcome",
            days=7,
            plan=self.plan,
        )

    def test_redeem_creates_subscription_and_tracks_redemption(self):
        before = timezone.now()

        subscription, promo, days = redeem_promo_code(self.user, " welcome ")

        self.assertEqual(promo.code, "WELCOME")
        self.assertEqual(days, 7)
        self.assertEqual(subscription.plan, self.plan)
        self.assertEqual(subscription.status, Subscription.Status.ACTIVE)
        self.assertGreaterEqual(subscription.expires_at - before, timedelta(days=7))
        self.assertEqual(
            PromoCodeRedemption.objects.filter(promo=promo, user=self.user).count(),
            1,
        )

    def test_same_code_cannot_be_redeemed_twice(self):
        redeem_promo_code(self.user, "WELCOME")

        with self.assertRaises(BillingError):
            redeem_promo_code(self.user, "WELCOME")

        self.assertEqual(
            PromoCodeRedemption.objects.filter(promo=self.promo, user=self.user).count(),
            1,
        )

    @override_settings(BOT_API_TOKEN="test-bot-token")
    def test_redeem_endpoint_returns_subscription(self):
        response = self.client.post(
            "/api/bot/promo/redeem/",
            data=json.dumps(
                {"telegram_id": self.user.telegram_id, "code": "welcome"}
            ),
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer test-bot-token",
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["code"], "WELCOME")
        self.assertEqual(data["days"], 7)
        self.assertEqual(data["subscription"]["status"], "active")

    def test_web_redeem_endpoint_returns_subscription(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/api/billing/web/promo/redeem/",
            data=json.dumps({"code": " welcome "}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["code"], "WELCOME")
        self.assertEqual(data["days"], 7)
        self.assertEqual(data["subscription"]["status"], "active")
        self.assertTrue(data["expires_at"])
        self.assertTrue(
            PromoCodeRedemption.objects.filter(
                promo=self.promo, user=self.user
            ).exists()
        )

    def test_web_redeem_endpoint_rejects_unknown_code(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/api/billing/web/promo/redeem/",
            data=json.dumps({"code": "unknown"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Промокод не найден.")

    def test_web_redeem_endpoint_requires_login(self):
        response = self.client.post(
            "/api/billing/web/promo/redeem/",
            data=json.dumps({"code": "welcome"}),
            content_type="application/json",
        )

        self.assertIn(response.status_code, (401, 403))
        self.assertFalse(
            PromoCodeRedemption.objects.filter(
                promo=self.promo, user=self.user
            ).exists()
        )


class NudgeKindTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="nudge_user", telegram_id=9401)
        self.now = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0)
        self.trial_plan = Plan.objects.create(
            code="trial_3",
            name="Пробный 3 дня",
            duration_days=3,
            price_kopeks=1000,
            max_devices=1,
            is_trial=True,
        )
        self.paid_plan = Plan.objects.create(
            code="month_30",
            name="1 месяц",
            duration_days=30,
            price_kopeks=15000,
            max_devices=5,
        )

    def _subscription(self, plan, days):
        return Subscription.objects.create(
            user=self.user,
            plan=plan,
            expires_at=self.now + timedelta(days=days),
        )

    def test_trial_nudges(self):
        self.assertEqual(
            _nudge_kind(self._subscription(self.trial_plan, 2), self.now),
            "trial_2d",
        )
        self.assertEqual(
            _nudge_kind(self._subscription(self.trial_plan, 0), self.now),
            "trial_last",
        )
        self.assertEqual(
            _nudge_kind(self._subscription(self.trial_plan, -1), self.now),
            "trial_after1",
        )
        self.assertEqual(
            _nudge_kind(self._subscription(self.trial_plan, -3), self.now),
            "trial_winback",
        )

    def test_regular_nudges(self):
        self.assertEqual(
            _nudge_kind(self._subscription(self.paid_plan, 3), self.now),
            "regular_3d",
        )
        self.assertEqual(
            _nudge_kind(self._subscription(self.paid_plan, 0), self.now),
            "regular_last",
        )
        self.assertEqual(
            _nudge_kind(self._subscription(self.paid_plan, -1), self.now),
            "regular_after1",
        )
        self.assertIsNone(
            _nudge_kind(self._subscription(self.paid_plan, 10), self.now)
        )

    def test_regular_text_has_no_promo_or_prices(self):
        subscription = self._subscription(self.paid_plan, 3)
        text = _nudge_text(subscription, "regular_3d")

        self.assertNotIn("промо", text.lower())
        self.assertNotIn("150", text)
        self.assertNotIn("1 200", text)

    def test_trial_text_has_prices(self):
        subscription = self._subscription(self.trial_plan, 2)
        text = _nudge_text(subscription, "trial_2d")

        self.assertIn("150 ₽", text)
        self.assertIn("1 200 ₽", text)

    @override_settings(TELEGRAM_BOT_TOKEN="test-token")
    def test_nudge_task_sends_once(self):
        self._subscription(self.trial_plan, 2)
        cache.clear()

        with patch("billing.tasks.timezone.now", return_value=self.now), patch(
            "billing.tasks.httpx.post"
        ) as post:
            post.return_value.raise_for_status.return_value = None

            self.assertEqual(send_subscription_nudges(), 1)
            self.assertEqual(send_subscription_nudges(), 0)

        self.assertEqual(post.call_count, 1)

    @override_settings(TELEGRAM_BOT_TOKEN="test-token")
    def test_promo_activation_nudge_sends(self):
        subscription = self._subscription(self.trial_plan, 2)
        cache.clear()

        with patch("billing.tasks.httpx.post") as post:
            post.return_value.raise_for_status.return_value = None

            self.assertTrue(send_promo_activation_nudge(str(subscription.id)))

        self.assertEqual(post.call_count, 1)


class BotUserListTests(TestCase):
    def setUp(self):
        self.first = User.objects.create_user(username="bot_user_1", telegram_id=9101)
        self.second = User.objects.create_user(username="bot_user_2", telegram_id=9102)
        User.objects.create_user(username="web_only", telegram_id=None)

    @override_settings(BOT_API_TOKEN="test-bot-token")
    def test_returns_paginated_telegram_ids(self):
        response = self.client.get(
            "/api/bot/users/?limit=1",
            HTTP_AUTHORIZATION="Bearer test-bot-token",
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["total"], 2)
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["telegram_id"], self.first.telegram_id)
        self.assertEqual(data["next_after_id"], self.first.id)

        response = self.client.get(
            f"/api/bot/users/?limit=1&after_id={data['next_after_id']}",
            HTTP_AUTHORIZATION="Bearer test-bot-token",
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["telegram_id"], self.second.telegram_id)
        self.assertIsNone(data["next_after_id"])


class AdFreeNameTests(TestCase):
    def test_name_matches_ad_prefix_and_yt_suffix(self):
        self.assertTrue(name_is_adfree("AD NL"))
        self.assertTrue(name_is_adfree("ad-1"))
        self.assertTrue(name_is_adfree("AD1 NL"))
        self.assertTrue(name_is_adfree("🇦🇩 AD NL"))
        self.assertTrue(name_is_adfree("NL YT"))
        self.assertFalse(name_is_adfree("ADMIN"))
        self.assertFalse(name_is_adfree("NL"))

    def test_seed_adds_ad_node_when_other_adfree_exists(self):
        yt_node = VpnNode.objects.create(
            name="NL YT",
            country_code="NL",
            ip_address="198.51.100.101",
            panel_url="https://198.51.100.101:2053",
            panel_api_token="token",
            is_enabled=False,
        )
        ad_node = VpnNode.objects.create(
            name="AD DE",
            country_code="DE",
            ip_address="198.51.100.102",
            panel_url="https://198.51.100.102:2053",
            panel_api_token="token",
            is_enabled=False,
        )
        AdFreeServer.objects.filter(node=ad_node).delete()

        self.assertTrue(AdFreeServer.objects.filter(node=yt_node).exists())

        created, existing = seed_default_adfree_servers()

        self.assertGreaterEqual(created, 1)
        self.assertGreaterEqual(existing, 1)
        self.assertTrue(AdFreeServer.objects.filter(node=ad_node).exists())


class ExpiredClientCleanupTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="expired_cleanup", telegram_id=9901)
        self.plan = Plan.objects.create(
            code="expired_cleanup_plan",
            name="1 месяц",
            duration_days=30,
            price_kopeks=15000,
            max_devices=3,
        )
        Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            max_devices=3,
            status=Subscription.Status.EXPIRED,
            expires_at=timezone.now() - timedelta(days=6),
        )

    @patch("billing.tasks.delete_user_subscription_from_all_panels")
    def test_removes_old_expired_client_once(self, delete_mock):
        delete_mock.return_value = {"errors": [], "deleted": 1}
        cache.clear()

        self.assertEqual(remove_expired_subscription_clients(), 1)
        self.assertEqual(remove_expired_subscription_clients(), 0)
        self.assertEqual(delete_mock.call_count, 1)


class PromoVisitAlertTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="visit_user",
            telegram_id=9501,
            telegram_username="visit_user_tg",
            email="visit@example.com",
        )
        self.plan = Plan.objects.create(
            code="visit_plan",
            name="1 месяц",
            duration_days=30,
            price_kopeks=15000,
            max_devices=3,
        )
        self.promo = PromoCode.objects.create(
            code="NEWYEAR",
            days=7,
            plan=self.plan,
        )

    @override_settings(PROMO_VISIT_NOTIFY_COOLDOWN_SECONDS=600)
    @patch("billing.views.send_promo_visit_alert.delay")
    def test_visit_from_guest_notifies_admin(self, delay_mock):
        response = self.client.post(
            "/api/billing/web/promo/visit/",
            data=json.dumps({"code": " newyear ", "path": "/"}),
            content_type="application/json",
            REMOTE_ADDR="198.51.100.10",
        )

        self.assertEqual(response.status_code, 200)
        delay_mock.assert_called_once_with(
            code="NEWYEAR",
            promo_status="активен (+7 дн.)",
            path="/",
            username="",
            telegram_id=None,
            email="",
        )

    @override_settings(PROMO_VISIT_NOTIFY_COOLDOWN_SECONDS=600)
    @patch("billing.views.send_promo_visit_alert.delay")
    def test_visit_from_authenticated_user_includes_profile(self, delay_mock):
        self.client.force_login(self.user)

        response = self.client.post(
            "/api/billing/web/promo/visit/",
            data=json.dumps({"code": "newyear", "path": "/cabinet"}),
            content_type="application/json",
            REMOTE_ADDR="198.51.100.11",
        )

        self.assertEqual(response.status_code, 200)
        delay_mock.assert_called_once_with(
            code="NEWYEAR",
            promo_status="активен (+7 дн.)",
            path="/cabinet",
            username="visit_user_tg",
            telegram_id=9501,
            email="visit@example.com",
        )

    @override_settings(PROMO_VISIT_NOTIFY_COOLDOWN_SECONDS=600)
    @patch("billing.views.send_promo_visit_alert.delay")
    def test_repeat_visit_from_same_ip_is_throttled(self, delay_mock):
        for _ in range(2):
            self.client.post(
                "/api/billing/web/promo/visit/",
                data=json.dumps({"code": "newyear"}),
                content_type="application/json",
                REMOTE_ADDR="198.51.100.12",
            )

        self.assertEqual(delay_mock.call_count, 1)

        self.client.post(
            "/api/billing/web/promo/visit/",
            data=json.dumps({"code": "newyear"}),
            content_type="application/json",
            REMOTE_ADDR="198.51.100.13",
        )
        self.assertEqual(delay_mock.call_count, 2)

    @override_settings(PROMO_VISIT_NOTIFY_COOLDOWN_SECONDS=600)
    @patch("billing.views.send_promo_visit_alert.delay")
    def test_unknown_promo_still_notifies_and_blank_is_rejected(self, delay_mock):
        unknown = self.client.post(
            "/api/billing/web/promo/visit/",
            data=json.dumps({"code": "unknown"}),
            content_type="application/json",
            REMOTE_ADDR="198.51.100.14",
        )
        blank = self.client.post(
            "/api/billing/web/promo/visit/",
            data=json.dumps({"code": "   "}),
            content_type="application/json",
            REMOTE_ADDR="198.51.100.15",
        )

        self.assertEqual(unknown.status_code, 200)
        self.assertEqual(blank.status_code, 400)
        delay_mock.assert_called_once_with(
            code="UNKNOWN",
            promo_status="не найден",
            path="",
            username="",
            telegram_id=None,
            email="",
        )

    def test_visit_alert_text_contains_visitor_details(self):
        text = _format_promo_visit_alert(
            code="NEWYEAR",
            promo_status="активен (+7 дн.)",
            path="/cabinet",
            username="@visit_user_tg",
            telegram_id=9501,
            email="visit@example.com",
        )

        self.assertIn("Заход на сайт по промокоду", text)
        self.assertIn("NEWYEAR", text)
        self.assertIn("активен (+7 дн.)", text)
        self.assertIn("/cabinet", text)
        self.assertIn("@visit_user_tg", text)
        self.assertIn("ID 9501", text)
        self.assertIn("visit@example.com", text)

    @override_settings(TELEGRAM_BOT_TOKEN="test-token", ADMIN_TELEGRAM_ID="42")
    @patch("billing.tasks.send_admin_telegram_text")
    def test_promo_visit_task_sends_text(self, send_mock):
        send_mock.return_value = True

        self.assertTrue(
            send_promo_visit_alert(
                code="NEWYEAR",
                promo_status="не найден",
                path="/",
                username="",
                telegram_id=None,
                email="",
            )
        )

        send_mock.assert_called_once()
        text = send_mock.call_args.args[0]
        self.assertIn("Пользователь: гость", text)


class HolidayCampaignTests(TestCase):
    def setUp(self):
        self.now = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0)
        self.plan = Plan.objects.create(
            code="holiday_month",
            name="1 месяц",
            duration_days=30,
            price_kopeks=15000,
            max_devices=3,
        )
        self.trial_plan = Plan.objects.create(
            code="holiday_trial",
            name="Пробный 3 дня",
            duration_days=3,
            price_kopeks=1000,
            max_devices=1,
            is_trial=True,
        )
        self.user = User.objects.create_user(
            username="holiday_user",
            telegram_id=9601,
            email="holiday@example.com",
            is_legal_accepted=True,
        )

    def _campaign(self, **overrides):
        defaults = {
            "name": "Новый год",
            "is_active": True,
            "theme_enabled": True,
            "discount_percent": 20,
            "discount_label": "Новогодняя скидка",
            "include_trial": False,
            "starts_at": self.now - timedelta(days=1),
            "ends_at": self.now + timedelta(days=10),
        }
        defaults.update(overrides)
        return HolidayCampaign.objects.create(**defaults)

    def test_plan_serializes_holiday_discount(self):
        campaign = self._campaign()

        data = serialize_plan(self.plan)

        self.assertEqual(data["price_kopeks"], 12000)
        self.assertEqual(data["original_price_kopeks"], 15000)
        self.assertEqual(data["discount_percent"], 20)
        self.assertEqual(data["discount_label"], "Новогодняя скидка")
        self.assertEqual(data["discount_ends_at"], format_iso_utc(campaign.ends_at))

    def test_inactive_or_out_of_window_campaign_is_ignored(self):
        self._campaign(is_active=False)
        self.assertEqual(get_plan_pricing(self.plan, now=self.now).discount_percent, 0)

        HolidayCampaign.objects.all().delete()
        self._campaign(
            starts_at=self.now + timedelta(hours=1),
            ends_at=self.now + timedelta(days=1),
        )
        pricing = get_plan_pricing(self.plan, now=self.now)
        self.assertEqual(pricing.discount_percent, 0)
        self.assertEqual(pricing.final_kopeks, 15000)

        HolidayCampaign.objects.all().delete()
        self._campaign(
            starts_at=self.now - timedelta(days=1),
            ends_at=self.now - timedelta(hours=1),
        )
        pricing = get_plan_pricing(self.plan, now=self.now)
        self.assertEqual(pricing.discount_percent, 0)
        self.assertEqual(pricing.final_kopeks, 15000)

    def test_trial_discount_only_when_enabled(self):
        self._campaign(include_trial=False)
        self.assertEqual(get_plan_pricing(self.trial_plan, now=self.now).final_kopeks, 1000)

        HolidayCampaign.objects.all().delete()
        self._campaign(include_trial=True)
        pricing = get_plan_pricing(self.trial_plan, now=self.now)
        self.assertEqual(pricing.discount_percent, 20)
        self.assertEqual(pricing.final_kopeks, 800)

    def test_public_holiday_and_plans_endpoints_return_campaign(self):
        self._campaign(
            banner_title="С Новым годом!",
            banner_text="Скидка {percent}% на тарифы.",
        )

        holiday = self.client.get("/api/billing/holiday/")
        self.assertEqual(holiday.status_code, 200)
        holiday_data = holiday.json()
        self.assertTrue(holiday_data["active"])
        self.assertTrue(holiday_data["theme_enabled"])
        self.assertEqual(holiday_data["banner_title"], "С Новым годом!")
        self.assertEqual(holiday_data["discount_percent"], 20)

        plans = self.client.get("/api/billing/plans/")
        self.assertEqual(plans.status_code, 200)
        plan_data = next(item for item in plans.json() if item["id"] == self.plan.id)
        self.assertEqual(plan_data["price_kopeks"], 12000)
        self.assertEqual(plan_data["original_price_kopeks"], 15000)
        self.assertEqual(plan_data["discount_percent"], 20)

    def test_public_holiday_endpoint_is_inactive_without_campaign(self):
        holiday = self.client.get("/api/billing/holiday/")

        self.assertEqual(holiday.status_code, 200)
        self.assertFalse(holiday.json()["active"])

    def test_checkout_uses_discounted_amount(self):
        self._campaign()

        with override_settings(PAYMENT_PROVIDER="stub", ALLOW_STUB_PAYMENTS=True):
            payment = create_platega_or_stub_payment(
                user=self.user,
                plan_id=self.plan.id,
                payment_channel="sbp",
                email="",
            )

        self.assertEqual(payment.amount_kopeks, 12000)
        self.assertEqual(payment.metadata["discount_percent"], 20)
        self.assertEqual(payment.metadata["original_amount_kopeks"], 15000)

    def test_transaction_limit_checks_discounted_amount(self):
        self._campaign()
        costly_plan = Plan.objects.create(
            code="holiday_costly",
            name="Год",
            duration_days=365,
            price_kopeks=1_200_000,
            max_devices=10,
        )

        with override_settings(PAYMENT_PROVIDER="stub", ALLOW_STUB_PAYMENTS=True):
            payment = create_platega_or_stub_payment(
                user=self.user,
                plan_id=costly_plan.id,
                payment_channel="sbp",
                email="",
            )
        self.assertEqual(payment.amount_kopeks, 960_000)

        too_costly = Plan.objects.create(
            code="holiday_too_costly",
            name="Год+",
            duration_days=365,
            price_kopeks=1_400_000,
            max_devices=10,
        )
        with override_settings(PAYMENT_PROVIDER="stub", ALLOW_STUB_PAYMENTS=True):
            with self.assertRaises(BillingError):
                create_platega_or_stub_payment(
                    user=self.user,
                    plan_id=too_costly.id,
                    payment_channel="sbp",
                    email="",
                )
