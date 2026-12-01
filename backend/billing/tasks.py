import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from nodes.xui_sync import (
    XuiSyncError,
    sync_active_subscriptions_to_node,
    sync_user_subscription_on_all_panels,
)

from .models import Payment, Subscription

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def provision_subscription_to_panels(subscription_id: str):
    sub = Subscription.objects.select_related("user").filter(id=subscription_id).first()
    if sub is None:
        return

    expires_ms = int(sub.expires_at.timestamp() * 1000)
    result = sync_user_subscription_on_all_panels(
        user=sub.user,
        expires_at_ms=expires_ms,
        enable=sub.is_valid_now(),
        total_gb_bytes=sub.traffic_limit_bytes,
        # limitIp на панели = лимит устройств из подписки/тарифа, без хардкода.
        limit_ip=sub.max_devices,
    )
    if result["errors"]:
        logger.warning("Ошибки провижининга подписки %s: %s", subscription_id, result["errors"])


def collect_subscription_entries(only_active: bool = True, now=None) -> list[dict]:
    """
    Собирает по одному клиенту на пользователя: один panel-клиент (tg_<id>)
    используется всеми его подписками.

    only_active=True — только действующие подписки (обычная досинка ноды).
    only_active=False — все пользователи, у которых когда-либо была подписка
    (разовый бэкфилл: лимит IP и отключение истекших клиентов).
    """
    now = now or timezone.now()
    subs = Subscription.objects.select_related("user").order_by("user_id", "-expires_at")
    if only_active:
        subs = subs.filter(status=Subscription.Status.ACTIVE, expires_at__gt=now)
    else:
        subs = subs.exclude(status=Subscription.Status.REVOKED)

    by_user: dict[int, dict] = {}
    for sub in subs:
        is_valid = sub.is_valid_now(now)
        if only_active and not is_valid:
            continue

        uid = sub.user_id
        cur_ms = int(sub.expires_at.timestamp() * 1000)
        entry = by_user.get(uid)
        if entry is None:
            entry = {
                "user": sub.user,
                "expires_at_ms": cur_ms,
                "total_gb_bytes": int(sub.traffic_limit_bytes),
                "limit_ip": int(sub.max_devices or 0),
                "enable": is_valid,
            }
            by_user[uid] = entry
            continue

        entry["enable"] = entry["enable"] or is_valid
        # Клиент на панели один на все подписки пользователя: не сужаем лимит.
        entry["limit_ip"] = max(entry["limit_ip"], int(sub.max_devices or 0))
        # Срок и трафик берем у самой длинной действующей подписки.
        if is_valid and cur_ms >= entry["expires_at_ms"]:
            entry["expires_at_ms"] = cur_ms
            entry["total_gb_bytes"] = int(sub.traffic_limit_bytes)
        elif not entry["enable"] and cur_ms > entry["expires_at_ms"]:
            entry["expires_at_ms"] = cur_ms
            entry["total_gb_bytes"] = int(sub.traffic_limit_bytes)

    return list(by_user.values())


def _provision_node(node_id: int, entries: list[dict]) -> None:
    from nodes.models import VpnNode

    node = VpnNode.objects.filter(id=node_id, is_enabled=True).first()
    if node is None or not node.panel_api_token.strip() or not entries:
        return

    try:
        res = sync_active_subscriptions_to_node(node=node, entries=entries)
        logger.info(
            "Провижининг подписок на ноду %s: добавлено=%s, обновлено=%s, "
            "допривязано=%s, ошибок=%s",
            node.name,
            res["added"],
            res["updated"],
            res["attached"],
            res["errors"],
        )
    except XuiSyncError as exc:
        logger.warning("Ошибка провижининга подписок на ноду %s: %s", node.name, exc)


@shared_task(ignore_result=True)
def provision_active_subscriptions_to_node(node_id: int):
    """Досинка всех действующих подписчиков на ноду (запускается при добавлении ноды)."""
    _provision_node(node_id, collect_subscription_entries(only_active=True))


@shared_task(ignore_result=True)
def provision_all_subscriptions_to_node(node_id: int):
    """Полная досинка: все пользователи с подписками, включая истекшие (бэкфилл limitIp)."""
    _provision_node(node_id, collect_subscription_entries(only_active=False))


@shared_task(ignore_result=True)
def expire_overdue_subscriptions():
    now = timezone.now()
    overdue = list(
        Subscription.objects.select_related("user")
        .filter(status=Subscription.Status.ACTIVE, expires_at__lte=now)
    )
    if not overdue:
        return

    user_ids = {sub.user_id for sub in overdue}
    Subscription.objects.filter(id__in=[sub.id for sub in overdue]).update(
        status=Subscription.Status.EXPIRED
    )

    for user_id in user_ids:
        still_active = Subscription.objects.filter(
            user_id=user_id,
            status=Subscription.Status.ACTIVE,
            expires_at__gt=now,
        ).exists()
        if still_active:
            continue

        sample_sub = next(sub for sub in overdue if sub.user_id == user_id)
        expires_ms = int(sample_sub.expires_at.timestamp() * 1000)
        sync_user_subscription_on_all_panels(
            user=sample_sub.user,
            expires_at_ms=expires_ms,
            enable=False,
            total_gb_bytes=sample_sub.traffic_limit_bytes,
            # Клиент выключается, но лимит не раздуваем до "безлимита".
            limit_ip=sample_sub.max_devices,
        )


@shared_task(ignore_result=True)
def expire_stale_pending_payments():
    from .services import sync_payment_status_with_provider

    cutoff = timezone.now() - timedelta(minutes=settings.PAYMENT_PENDING_TTL_MINUTES)
    stale_payments = Payment.objects.filter(
        status=Payment.Status.PENDING,
        created_at__lte=cutoff,
    ).order_by("created_at")[:100]

    for payment in stale_payments:
        try:
            sync_payment_status_with_provider(payment)
        except Exception as exc:
            logger.warning("Не удалось закрыть истекший платеж %s: %s", payment.payment_id, exc)