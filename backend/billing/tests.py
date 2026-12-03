from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from billing.models import Payment, Plan, Subscription
from billing.services import apply_referral_reward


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
