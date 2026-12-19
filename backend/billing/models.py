import secrets
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


def generate_sub_token() -> str:
    return secrets.token_urlsafe(24)


def generate_ss2022_password() -> str:
    # Заглушка для исторической миграции billing/migrations/0001_initial.py
    return ""


def generate_payment_id(prefix: str = "inv") -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


class Plan(models.Model):
    code = models.SlugField(max_length=64, unique=True, verbose_name="Код тарифа")
    name = models.CharField(max_length=128, verbose_name="Название")
    description = models.TextField(blank=True, default="", verbose_name="Описание")
    duration_days = models.PositiveIntegerField(verbose_name="Срок (дней)")
    price_kopeks = models.PositiveBigIntegerField(verbose_name="Цена (копейки)")
    traffic_limit_gb = models.PositiveIntegerField(
        default=0,
        verbose_name="Лимит трафика (ГБ, 0 = безлимит)",
    )
    max_devices = models.PositiveSmallIntegerField(
        default=10,
        verbose_name="Максимум устройств",
    )
    is_trial = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="Пробный период (1 раз, только СБП, без реф-бонуса)",
    )
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="Активен")
    sort_order = models.PositiveIntegerField(default=100, verbose_name="Порядок сортировки")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создан")

    class Meta:
        verbose_name = "Тариф"
        verbose_name_plural = "Тарифы"
        ordering = ["sort_order", "price_kopeks"]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class SubscriptionLocation(models.Model):
    """
    Доступная локация подписки и карты.

    Порядок priority задает приоритет в подписке. В подписку попадает
    не больше MAX_SUBSCRIPTION_LOCATIONS включенных локаций.
    """

    country_code = models.CharField(
        max_length=8,
        unique=True,
        verbose_name="Код страны",
        help_text="ISO-код: NL, DE, US, JP, SG, HK и т.п.",
    )
    name = models.CharField(max_length=64, verbose_name="Название на сайте")
    priority = models.PositiveSmallIntegerField(
        default=100,
        db_index=True,
        verbose_name="Приоритет (меньше = выше)",
    )
    is_enabled = models.BooleanField(
        default=True,
        db_index=True,
        verbose_name="Доступна в подписке",
    )
    allow_public = models.BooleanField(
        default=True,
        verbose_name="Разрешать чужие серверы",
        help_text="Если выключено, в локации остаются только наши Premium-серверы.",
    )
    max_public = models.PositiveSmallIntegerField(
        default=8,
        verbose_name="Максимум чужих серверов",
        help_text="Сколько публичных конфигов показывать и добавлять в подписку.",
    )
    lat = models.FloatField(null=True, blank=True, verbose_name="Широта для карты")
    lon = models.FloatField(null=True, blank=True, verbose_name="Долгота для карты")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создана")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Обновлена")

    class Meta:
        verbose_name = "Локация подписки"
        verbose_name_plural = "Локации подписки"
        ordering = ["priority", "country_code"]

    def save(self, *args, **kwargs):
        self.country_code = (self.country_code or "").upper().strip()
        super().save(*args, **kwargs)
        from .subscription_locations import clear_location_cache

        clear_location_cache()

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        from .subscription_locations import clear_location_cache

        clear_location_cache()
        return result

    def __str__(self) -> str:
        state = "" if self.is_enabled else " (выключена)"
        return f"{self.country_code} — {self.name}{state}"


class AdFreeServer(models.Model):
    """
    Сервер для отдельного профиля «Без рекламы».

    По умолчанию сюда попадают наши ноды, имя которых заканчивается на YT.
    Дальше состав редактируется в админке.
    """

    node = models.OneToOneField(
        "nodes.VpnNode",
        on_delete=models.CASCADE,
        related_name="adfree_setting",
        verbose_name="VPN-нода",
    )
    is_included = models.BooleanField(
        default=True,
        db_index=True,
        verbose_name="Добавлять в профиль без рекламы",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создана")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Обновлена")

    class Meta:
        verbose_name = "Сервер без рекламы"
        verbose_name_plural = "Серверы без рекламы"
        ordering = ["node__priority", "node__name"]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        from .adfree import clear_adfree_cache

        clear_adfree_cache()

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        from .adfree import clear_adfree_cache

        clear_adfree_cache()
        return result

    def __str__(self) -> str:
        state = "" if self.is_included else " (выключен)"
        return f"{self.node.name}{state}"


class Subscription(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Активна"
        EXPIRED = "expired", "Истекла"
        SUSPENDED = "suspended", "Приостановлена"
        REVOKED = "revoked", "Отозвана"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        verbose_name="ID подписки",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="subscriptions",
        verbose_name="Пользователь",
    )
    plan = models.ForeignKey(
        Plan,
        on_delete=models.PROTECT,
        related_name="subscriptions",
        verbose_name="Тариф",
    )
    sub_token = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        default=generate_sub_token,
        verbose_name="Токен подписки",
    )
    xray_uuid = models.UUIDField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name="Xray UUID",
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
        verbose_name="Статус",
    )
    max_devices = models.PositiveSmallIntegerField(
        default=10,
        verbose_name="Лимит устройств",
    )
    traffic_used_bytes = models.PositiveBigIntegerField(
        default=0,
        verbose_name="Использовано трафика (байт)",
    )
    traffic_limit_bytes = models.PositiveBigIntegerField(
        default=0,
        verbose_name="Лимит трафика (байт, 0 = безлимит)",
    )
    expires_at = models.DateTimeField(
        db_index=True,
        verbose_name="Действует до",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создана")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Обновлена")

    class Meta:
        verbose_name = "Подписка"
        verbose_name_plural = "Подписки"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.xray_uuid:
            if self.user_id and getattr(self.user, "xray_uuid", None):
                self.xray_uuid = self.user.xray_uuid
            else:
                self.xray_uuid = uuid.uuid4()
        super().save(*args, **kwargs)

    def is_valid_now(self, now=None) -> bool:
        now = now or timezone.now()
        if self.status != self.Status.ACTIVE:
            return False
        if self.expires_at <= now:
            return False
        if self.traffic_limit_bytes > 0 and self.traffic_used_bytes >= self.traffic_limit_bytes:
            return False
        return True

    def __str__(self) -> str:
        return f"{self.user} | {self.plan.code} | {self.status}"


class SubscriptionDevice(models.Model):
    subscription = models.ForeignKey(
        Subscription,
        on_delete=models.CASCADE,
        related_name="devices",
        verbose_name="Подписка",
    )
    hwid = models.CharField(
        max_length=128,
        db_index=True,
        verbose_name="HWID",
    )
    device_os = models.CharField(
        max_length=64,
        blank=True,
        default="",
        verbose_name="ОС устройства",
    )
    ver_os = models.CharField(
        max_length=64,
        blank=True,
        default="",
        verbose_name="Версия ОС",
    )
    device_model = models.CharField(
        max_length=128,
        blank=True,
        default="",
        verbose_name="Модель устройства",
    )
    user_agent = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="User-Agent",
    )
    last_ip = models.GenericIPAddressField(
        null=True,
        blank=True,
        verbose_name="Последний IP",
    )
    is_blocked = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="Заблокировано",
    )
    first_seen_at = models.DateTimeField(auto_now_add=True, verbose_name="Первый запрос")
    last_seen_at = models.DateTimeField(auto_now=True, verbose_name="Последний запрос")

    class Meta:
        verbose_name = "Устройство подписки"
        verbose_name_plural = "Устройства подписок"
        ordering = ["-last_seen_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["subscription", "hwid"],
                name="uniq_subscription_hwid",
            )
        ]

    def __str__(self) -> str:
        label = self.device_model or self.device_os or "Device"
        return f"{label} [{self.hwid}]"


class Payment(models.Model):
    class Method(models.TextChoices):
        BALANCE = "balance", "Баланс (устаревшее)"
        EXTERNAL = "external", "Внешний платеж"

    class Status(models.TextChoices):
        PENDING = "pending", "Ожидает оплаты"
        PAID = "paid", "Оплачен"
        EXPIRED = "expired", "Истек"
        FAILED = "failed", "Ошибка / Отменен"

    payment_id = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        verbose_name="ID платежа",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="payments",
        verbose_name="Пользователь",
    )
    plan = models.ForeignKey(
        Plan,
        on_delete=models.PROTECT,
        related_name="payments",
        verbose_name="Тариф",
    )
    method = models.CharField(
        max_length=16,
        choices=Method.choices,
        default=Method.EXTERNAL,
        verbose_name="Способ оплаты",
    )
    payment_channel = models.CharField(
        max_length=16,
        blank=True,
        default="sbp",
        verbose_name="Метод шлюза (sbp/crypto)",
    )
    provider = models.CharField(
        max_length=32,
        default="platega",
        verbose_name="Провайдер",
    )
    external_id = models.CharField(
        max_length=128,
        blank=True,
        default="",
        db_index=True,
        verbose_name="ID транзакции в Platega",
    )
    amount_kopeks = models.PositiveBigIntegerField(verbose_name="Сумма (копейки)")
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name="Статус",
    )
    payment_url = models.URLField(
        max_length=512,
        blank=True,
        default="",
        verbose_name="Ссылка на оплату",
    )
    subscription = models.ForeignKey(
        Subscription,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="payments",
        verbose_name="Выданная подписка",
    )
    metadata = models.JSONField(default=dict, blank=True, verbose_name="Метаданные")
    paid_at = models.DateTimeField(null=True, blank=True, verbose_name="Оплачен")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создан")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Обновлен")

    class Meta:
        verbose_name = "Платеж"
        verbose_name_plural = "Платежи"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.payment_id} | {self.user} | {self.status}"


class ReferralReward(models.Model):
    referrer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="referral_rewards",
        verbose_name="Пригласивший",
    )
    referred_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="generated_referral_rewards",
        verbose_name="Реферал",
    )
    payment = models.ForeignKey(
        Payment,
        on_delete=models.CASCADE,
        related_name="referral_rewards",
        verbose_name="Платеж",
    )
    bonus_hours = models.PositiveIntegerField(default=0, verbose_name="Бонус (часов к подписке)")
    amount_kopeks = models.PositiveBigIntegerField(
        default=0,
        verbose_name="Сумма (копейки, устаревшее)",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создано")

    class Meta:
        verbose_name = "Реферальный бонус"
        verbose_name_plural = "Реферальные бонусы"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["referrer", "payment"],
                name="uniq_referral_reward_per_payment",
            )
        ]

    def __str__(self) -> str:
        return f"{self.referrer} +{self.bonus_hours} ч. от {self.referred_user}"


class PromoCode(models.Model):
    code = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        verbose_name="Промокод",
    )
    days = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
        verbose_name="Дней к подписке",
    )
    plan = models.ForeignKey(
        Plan,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="promo_codes",
        verbose_name="Тариф для новой подписки",
        help_text=(
            "Если у пользователя нет подписки, она будет создана на этом тарифе. "
            "Если тариф не выбран, берется самый дешевый активный."
        ),
    )
    is_active = models.BooleanField(
        default=True,
        db_index=True,
        verbose_name="Активен",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создан")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Обновлен")

    class Meta:
        verbose_name = "Промокод"
        verbose_name_plural = "Промокоды"
        ordering = ["-created_at"]

    def clean(self):
        super().clean()
        self.code = (self.code or "").strip().upper()

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.code} (+{self.days} дн.)"


class PromoCodeRedemption(models.Model):
    promo = models.ForeignKey(
        PromoCode,
        on_delete=models.CASCADE,
        related_name="redemptions",
        verbose_name="Промокод",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="promo_redemptions",
        verbose_name="Пользователь",
    )
    days = models.PositiveIntegerField(default=0, verbose_name="Начислено дней")
    subscription = models.ForeignKey(
        Subscription,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="promo_redemptions",
        verbose_name="Подписка",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата активации")

    class Meta:
        verbose_name = "Активация промокода"
        verbose_name_plural = "Активации промокодов"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["promo", "user"],
                name="uniq_promo_redemption_per_user",
            )
        ]

    def __str__(self) -> str:
        return f"{self.promo.code} -> {self.user} (+{self.days} дн.)"


class HolidayCampaign(models.Model):
    """
    Праздничная кампания: новогоднее оформление сайта и скидка на тарифы.

    Работает, пока is_active=True и текущее время попадает в период
    starts_at..ends_at (пустые границы означают отсутствие ограничения).
    """

    name = models.CharField(
        max_length=128,
        default="Новый год",
        verbose_name="Название",
    )
    is_active = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name="Включена",
    )
    starts_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Начало",
        help_text="Пустое значение — начало без ограничения.",
    )
    ends_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Окончание",
        help_text="Пустое значение — окончание без ограничения.",
    )
    theme_enabled = models.BooleanField(
        default=True,
        verbose_name="Новогоднее оформление сайта",
        help_text="Показывать на сайте гирлянду, снежинки и праздничный баннер.",
    )
    banner_title = models.CharField(
        max_length=160,
        blank=True,
        default="С Новым годом!",
        verbose_name="Заголовок баннера",
    )
    banner_text = models.TextField(
        blank=True,
        default=(
            "Праздничное настроение и приятные цены вместе с Linkori VPN."
        ),
        verbose_name="Текст баннера",
        help_text=(
            "Можно использовать {percent} — подставится размер скидки "
            "при включенной скидке."
        ),
    )
    discount_percent = models.PositiveSmallIntegerField(
        default=20,
        validators=[MaxValueValidator(90)],
        verbose_name="Скидка на тарифы, %",
        help_text="0 — без скидки. Скидка применяется на сайте и в боте.",
    )
    discount_label = models.CharField(
        max_length=80,
        blank=True,
        default="Новогодняя скидка",
        verbose_name="Подпись скидки",
    )
    include_trial = models.BooleanField(
        default=False,
        verbose_name="Скидка на пробный период",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создана")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Обновлена")

    class Meta:
        verbose_name = "Праздничная кампания"
        verbose_name_plural = "Праздничные кампании"
        ordering = ["-created_at"]

    def clean(self):
        super().clean()
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError(
                {"ends_at": "Окончание должно быть позже начала."}
            )

    def __str__(self) -> str:
        if self.discount_percent:
            return f"{self.name} (-{self.discount_percent}%)"
        return self.name