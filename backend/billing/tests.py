import json
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from billing.adfree import name_is_adfree, seed_default_adfree_servers
from billing.models import (
    AdFreeServer,
    Payment,
    Plan,
    PromoCode,
    PromoCodeRedemption,
    Subscription,
)
from billing.services import BillingError, apply_referral_reward, redeem_promo_code
from billing.tasks import (
    _nudge_kind,
    _nudge_text,
    remove_expired_subscription_clients,
    send_promo_activation_nudge,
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
