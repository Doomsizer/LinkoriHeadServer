import json
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from billing.models import (
    Payment,
    Plan,
    PromoCode,
    PromoCodeRedemption,
    Subscription,
)
from billing.services import BillingError, apply_referral_reward, redeem_promo_code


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
