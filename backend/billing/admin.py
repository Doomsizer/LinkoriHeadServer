from django.contrib import admin
from django.db import transaction
from django.db.models import Count

from .forms import SubscriptionLocationAdminForm
from .models import (
    AdFreeServer,
    HolidayCampaign,
    Payment,
    Plan,
    PromoCode,
    PromoCodeRedemption,
    ReferralReward,
    Subscription,
    SubscriptionDevice,
    SubscriptionLocation,
)
from .tasks import provision_subscription_to_panels


def _queue_provision(sub_id):
    """Ставит досинку подписки в очередь после коммита, иначе воркер увидит старые данные."""
    sub_id_str = str(sub_id)
    transaction.on_commit(lambda: provision_subscription_to_panels.delay(sub_id_str))


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "code",
        "name",
        "duration_days",
        "price_kopeks",
        "traffic_limit_gb",
        "max_devices",
        "is_trial",
        "is_active",
        "sort_order",
    )
    list_filter = ("is_active", "is_trial", "duration_days")
    search_fields = ("code", "name", "description")
    ordering = ("sort_order", "price_kopeks")


@admin.register(SubscriptionLocation)
class SubscriptionLocationAdmin(admin.ModelAdmin):
    form = SubscriptionLocationAdminForm
    list_display = (
        "country_code",
        "name",
        "priority",
        "is_enabled",
        "allow_public",
        "max_public",
        "lat",
        "lon",
    )
    list_editable = ("priority", "is_enabled", "allow_public", "max_public")
    list_filter = ("is_enabled", "allow_public")
    search_fields = ("country_code", "name")
    ordering = ("priority", "country_code")
    actions = ("seed_defaults",)
    fieldsets = (
        (
            "Локация",
            {
                "fields": ("country_code", "name", "priority", "is_enabled"),
                "description": (
                    "В подписку и на карту попадает не больше 15 включенных локаций. "
                    "Порядок задается полем «Приоритет»."
                ),
            },
        ),
        (
            "Серверы",
            {
                "fields": ("allow_public", "max_public"),
                "description": (
                    "Если выключить «Разрешать чужие серверы», в локации останутся "
                    "только наши Premium-серверы."
                ),
            },
        ),
        (
            "Карта",
            {
                "fields": ("lat", "lon"),
                "description": "Координаты точки на карте. Можно оставить пустыми.",
            },
        ),
    )

    @admin.action(description="Заполнить стандартными локациями")
    def seed_defaults(self, request, queryset):
        from .subscription_locations import seed_default_locations

        created, existing = seed_default_locations(force=True)
        self.message_user(
            request,
            f"Создано локаций: {created}, уже было: {existing}.",
        )

    def delete_queryset(self, request, queryset):
        super().delete_queryset(request, queryset)
        from .subscription_locations import clear_location_cache

        clear_location_cache()


@admin.register(AdFreeServer)
class AdFreeServerAdmin(admin.ModelAdmin):
    list_display = ("node", "is_included", "updated_at")
    list_editable = ("is_included",)
    list_filter = ("is_included", "node__country_code")
    search_fields = ("node__name", "node__country_code", "node__ip_address")
    autocomplete_fields = ("node",)
    readonly_fields = ("created_at", "updated_at")
    actions = ("seed_adfree_servers",)
    fieldsets = (
        (
            "Сервер",
            {
                "fields": ("node", "is_included"),
                "description": (
                    "Профиль «Без рекламы» в подписке. По умолчанию сюда попадают "
                    "ноды, имя которых начинается на AD или заканчивается на YT."
                ),
            },
        ),
        ("Служебное", {"fields": ("created_at", "updated_at")}),
    )

    @admin.action(description="Добавить все AD/YT-ноды")
    def seed_adfree_servers(self, request, queryset):
        from .adfree import seed_default_adfree_servers

        created, existing = seed_default_adfree_servers()
        self.message_user(
            request,
            f"Добавлено серверов без рекламы: {created}, уже было: {existing}.",
        )

    def delete_queryset(self, request, queryset):
        super().delete_queryset(request, queryset)
        from .adfree import clear_adfree_cache

        clear_adfree_cache()


class SubscriptionDeviceInline(admin.TabularInline):
    model = SubscriptionDevice
    extra = 0
    fields = (
        "hwid",
        "device_os",
        "ver_os",
        "device_model",
        "last_ip",
        "is_blocked",
        "last_seen_at",
    )
    readonly_fields = ("first_seen_at", "last_seen_at")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "plan",
        "status",
        "sub_token",
        "max_devices",
        "devices_count",
        "expires_at",
        "created_at",
    )
    list_filter = ("status", "plan", "expires_at", "created_at")
    search_fields = (
        "=sub_token",
        "=xray_uuid",
        "=user__telegram_id",
        "user__telegram_username",
        "user__email",
        "devices__hwid",
    )
    raw_id_fields = ("user",)
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = (SubscriptionDeviceInline,)
    actions = ("mark_active", "mark_suspended", "mark_revoked")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        _queue_provision(obj.id)

    @admin.display(description="Устройств")
    def devices_count(self, obj):
        return obj.devices.count()

    @admin.action(description="Активировать выбранные подписки")
    def mark_active(self, request, queryset):
        ids = list(queryset.values_list("id", flat=True))
        queryset.update(status=Subscription.Status.ACTIVE)
        for sub_id in ids:
            _queue_provision(sub_id)

    @admin.action(description="Приостановить выбранные подписки")
    def mark_suspended(self, request, queryset):
        ids = list(queryset.values_list("id", flat=True))
        queryset.update(status=Subscription.Status.SUSPENDED)
        for sub_id in ids:
            _queue_provision(sub_id)

    @admin.action(description="Отозвать выбранные подписки")
    def mark_revoked(self, request, queryset):
        ids = list(queryset.values_list("id", flat=True))
        queryset.update(status=Subscription.Status.REVOKED)
        for sub_id in ids:
            _queue_provision(sub_id)


@admin.register(SubscriptionDevice)
class SubscriptionDeviceAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "hwid",
        "subscription",
        "device_os",
        "ver_os",
        "device_model",
        "last_ip",
        "is_blocked",
        "last_seen_at",
    )
    list_filter = ("is_blocked", "device_os", "last_seen_at")
    search_fields = (
        "hwid",
        "=subscription__sub_token",
        "=subscription__user__telegram_id",
        "subscription__user__telegram_username",
        "subscription__user__email",
        "last_ip",
        "device_model",
    )
    raw_id_fields = ("subscription",)
    readonly_fields = ("first_seen_at", "last_seen_at")
    actions = ("block_devices", "unblock_devices")

    @admin.action(description="Заблокировать выбранные устройства")
    def block_devices(self, request, queryset):
        queryset.update(is_blocked=True)

    @admin.action(description="Разблокировать выбранные устройства")
    def unblock_devices(self, request, queryset):
        queryset.update(is_blocked=False)


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "payment_id",
        "user",
        "plan",
        "payment_channel",
        "provider",
        "external_id",
        "amount_kopeks",
        "status",
        "paid_at",
        "created_at",
    )
    list_filter = ("status", "payment_channel", "provider", "created_at")
    search_fields = (
        "=payment_id",
        "=external_id",
        "=user__telegram_id",
        "user__telegram_username",
        "user__email",
    )
    raw_id_fields = ("user", "subscription")
    readonly_fields = ("created_at", "updated_at")


@admin.register(ReferralReward)
class ReferralRewardAdmin(admin.ModelAdmin):
    list_display = ("id", "referrer", "referred_user", "bonus_hours", "created_at")
    list_filter = ("created_at",)
    search_fields = (
        "=referrer__telegram_id",
        "=referred_user__telegram_id",
        "referrer__email",
        "referred_user__email",
    )
    raw_id_fields = ("referrer", "referred_user", "payment")
    readonly_fields = ("created_at",)


@admin.register(PromoCode)
class PromoCodeAdmin(admin.ModelAdmin):
    list_display = ("code", "days", "plan", "is_active", "used_count", "created_at")
    list_filter = ("is_active", "created_at")
    search_fields = ("code",)
    readonly_fields = ("created_at", "updated_at", "used_count")
    ordering = ("-created_at",)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_used_count=Count("redemptions"))

    @admin.display(description="Использований", ordering="_used_count")
    def used_count(self, obj):
        count = getattr(obj, "_used_count", None)
        if count is None:
            return obj.redemptions.count() if obj.pk else 0
        return count


@admin.register(PromoCodeRedemption)
class PromoCodeRedemptionAdmin(admin.ModelAdmin):
    list_display = ("id", "promo", "user", "days", "created_at")
    list_filter = ("created_at",)
    search_fields = (
        "=promo__code",
        "=user__telegram_id",
        "user__telegram_username",
        "user__email",
    )
    raw_id_fields = ("promo", "user", "subscription")
    readonly_fields = ("promo", "user", "days", "subscription", "created_at")
    list_select_related = ("promo", "user")

    def has_add_permission(self, request):
        return False


@admin.register(HolidayCampaign)
class HolidayCampaignAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "is_active",
        "theme_enabled",
        "discount_percent",
        "starts_at",
        "ends_at",
        "updated_at",
    )
    list_editable = ("is_active", "theme_enabled", "discount_percent")
    list_filter = ("is_active", "theme_enabled", "include_trial")
    search_fields = ("name", "banner_title", "banner_text", "discount_label")
    readonly_fields = ("created_at", "updated_at")
    ordering = ("-created_at",)
    fieldsets = (
        (
            "Кампания",
            {
                "fields": ("name", "is_active", "starts_at", "ends_at"),
                "description": (
                    "Пока кампания выключена или текущее время вне периода, "
                    "скидка и праздничное оформление на сайте не показываются."
                ),
            },
        ),
        (
            "Новогоднее оформление сайта",
            {
                "fields": ("theme_enabled", "banner_title", "banner_text"),
                "description": (
                    "Гирлянда, снежинки и баннер на главной. "
                    "В тексте баннера можно использовать {percent} — "
                    "подставится размер скидки."
                ),
            },
        ),
        (
            "Скидка на тарифы",
            {
                "fields": ("discount_percent", "discount_label", "include_trial"),
                "description": (
                    "Скидка действует на сайте и в боте. "
                    "Пробный период по умолчанию не скидывается."
                ),
            },
        ),
        ("Служебное", {"fields": ("created_at", "updated_at")}),
    )