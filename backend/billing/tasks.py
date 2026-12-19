import logging
import time
from datetime import timedelta

import httpx
from celery import shared_task
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from config.telegram import send_admin_telegram_text

from nodes.xui_sync import (
    XuiSyncError,
    delete_user_subscription_from_all_panels,
    sync_active_subscriptions_to_node,
    sync_user_subscription_on_all_panels,
)

from .models import Payment, Subscription

logger = logging.getLogger(__name__)

NUDGE_CACHE_PREFIX = "billing:nudge:"
PANEL_CLEANUP_CACHE_PREFIX = "billing:panel_cleanup:"
PROMO_VISIT_CACHE_PREFIX = "billing:promo_visit:"
NUDGE_CACHE_TTL = 60 * 60 * 24 * 60
NUDGE_START_HOUR = 8
NUDGE_END_HOUR = 20
NUDGE_SEND_PAUSE = 0.05
PROMO_VISIT_NOTIFY_COOLDOWN_SECONDS = 600


def _format_promo_visit_alert(
    code: str,
    promo_status: str,
    path: str = "",
    username: str = "",
    telegram_id: int | None = None,
    email: str = "",
) -> str:
    lines = [
        "🎟 Заход на сайт по промокоду",
        "",
        f"Код: {code}",
        f"Статус кода: {promo_status}",
    ]
    if path:
        lines.append(f"Страница: {path}")

    user_parts: list[str] = []
    clean_username = (username or "").strip().lstrip("@")
    if clean_username:
        user_parts.append(f"@{clean_username}")
    if telegram_id:
        user_parts.append(f"ID {telegram_id}")
    clean_email = (email or "").strip()
    if clean_email:
        user_parts.append(clean_email)
    lines.append("Пользователь: " + (", ".join(user_parts) if user_parts else "гость"))
    return "\n".join(lines)


@shared_task(ignore_result=True)
def send_promo_visit_alert(
    code: str,
    promo_status: str,
    path: str = "",
    username: str = "",
    telegram_id: int | None = None,
    email: str = "",
) -> bool:
    """Сообщает администратору о заходе на сайт по ссылке с промокодом."""
    text = _format_promo_visit_alert(
        code=code,
        promo_status=promo_status,
        path=path,
        username=username,
        telegram_id=telegram_id,
        email=email,
    )
    return send_admin_telegram_text(text)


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


def _nudge_kind(subscription: Subscription, now) -> str | None:
    days_left = (subscription.expires_at.date() - now.date()).days

    if subscription.plan.is_trial:
        if days_left == 2:
            return "trial_2d"
        if days_left == 0:
            return "trial_last"
        if days_left == -1:
            return "trial_after1"
        if -7 <= days_left <= -3:
            return "trial_winback"
        return None

    if days_left == 3:
        return "regular_3d"
    if days_left == 0:
        return "regular_last"
    if days_left == -1:
        return "regular_after1"
    return None


def _nudge_text(subscription: Subscription, kind: str) -> str:
    expires = subscription.expires_at.strftime("%d.%m.%Y")

    if kind == "trial_2d":
        return (
            "⏳ <b>Осталось 2 дня бесплатного доступа</b>\n\n"
            f"Доступ до <b>{expires}</b>. Чтобы не потерять его, "
            "продлите на месяц — <b>150 ₽</b>, или на год — <b>1 200 ₽</b>."
        )
    if kind == "trial_last":
        return (
            "⚠️ <b>Сегодня последний день бесплатного доступа</b>\n\n"
            "Завтра доступ закончится. "
            "Продлите на месяц — <b>150 ₽</b>, на год — <b>1 200 ₽</b>."
        )
    if kind == "trial_after1":
        return (
            "🔒 <b>Доступ закончился</b>\n\n"
            "Ссылка и настройки сохранились. "
            "Продлите на месяц — <b>150 ₽</b>, на год — <b>1 200 ₽</b>."
        )
    if kind == "trial_winback":
        return (
            "💬 <b>Почему не продлили?</b>\n\n"
            "Одним словом: дорого, не подошла скорость, "
            "не разобрались с настройкой или просто не пользуетесь?\n\n"
            "Если хотите вернуться — продлите доступ."
        )
    if kind == "regular_3d":
        return (
            "⏳ <b>Подписка заканчивается через 3 дня</b>\n\n"
            f"Доступ до <b>{expires}</b>. "
            "Продлите, чтобы сохранить доступ и настройки."
        )
    if kind == "regular_last":
        return (
            "⚠️ <b>Сегодня последний день подписки</b>\n\n"
            "Завтра доступ закончится. Продлите, чтобы сохранить доступ."
        )
    if kind == "regular_after1":
        return (
            "🔒 <b>Доступ закончился</b>\n\n"
            "Ссылка и настройки сохранились. Продлить можно в любой момент."
        )
    return ""


def _promo_activation_text(subscription: Subscription) -> str:
    expires = subscription.expires_at.strftime("%d.%m.%Y")
    return (
        "🎁 <b>Промокод активирован</b>\n\n"
        f"Доступ до <b>{expires}</b>.\n\n"
        "Что входит: 15 локаций, 50+ серверов, "
        "до 10 устройств, безлимитный трафик.\n\n"
        "Дальше — <b>150 ₽/мес</b> или <b>1 200 ₽/год</b>, "
        "это <b>100 ₽/мес</b>.\n"
        "Продлить можно в любой момент."
    )


def _send_nudge(chat_id: int, text: str, token: str) -> bool:
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "reply_markup": {
            "inline_keyboard": [
                [
                    {
                        "text": "💎 Продлить",
                        "callback_data": "menu:plans",
                    }
                ]
            ]
        },
    }
    url = f"https://api.telegram.org/bot{token}/sendMessage"

    try:
        response = httpx.post(url, json=payload, timeout=10)
        response.raise_for_status()
        return True
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code
        if status_code in (400, 403):
            logger.info(
                "Нудж для %s не отправлен, Telegram ответил %s: %s",
                chat_id,
                status_code,
                exc.response.text[:200],
            )
            return True
        logger.warning(
            "Нудж для %s не отправлен, Telegram ответил %s",
            chat_id,
            status_code,
        )
        return False
    except httpx.HTTPError as exc:
        logger.warning("Нудж для %s не отправлен: %s", chat_id, exc)
        return False


@shared_task(ignore_result=True)
def send_promo_activation_nudge(subscription_id: str):
    token = (getattr(settings, "TELEGRAM_BOT_TOKEN", "") or "").strip()
    if not token:
        logger.warning("TELEGRAM_BOT_TOKEN не задан, нудж активации не отправлен")
        return False

    subscription = (
        Subscription.objects.select_related("user")
        .filter(id=subscription_id)
        .first()
    )
    if subscription is None or not subscription.user.telegram_id:
        return False

    cache_key = (
        f"{NUDGE_CACHE_PREFIX}promo_activation:{subscription.id}:"
        f"{subscription.expires_at:%Y%m%d%H%M}"
    )
    if not cache.add(cache_key, 1, timeout=NUDGE_CACHE_TTL):
        return False

    text = _promo_activation_text(subscription)
    if _send_nudge(subscription.user.telegram_id, text, token):
        return True

    cache.delete(cache_key)
    return False


@shared_task(ignore_result=True)
def remove_expired_subscription_clients():
    now = timezone.now()
    cutoff = now - timedelta(days=5)
    subscriptions = (
        Subscription.objects.select_related("user")
        .filter(
            status=Subscription.Status.EXPIRED,
            expires_at__lte=cutoff,
        )
        .order_by("user_id", "-expires_at")
    )

    seen_users: set[int] = set()
    removed = 0

    for subscription in subscriptions:
        if subscription.user_id in seen_users:
            continue
        seen_users.add(subscription.user_id)

        if Subscription.objects.filter(
            user_id=subscription.user_id,
            status=Subscription.Status.ACTIVE,
            expires_at__gt=now,
        ).exists():
            continue

        cache_key = (
            f"{PANEL_CLEANUP_CACHE_PREFIX}{subscription.user_id}:"
            f"{subscription.expires_at:%Y%m%d%H%M}"
        )
        if not cache.add(cache_key, 1, timeout=NUDGE_CACHE_TTL):
            continue

        result = delete_user_subscription_from_all_panels(subscription.user)
        if result["errors"]:
            cache.delete(cache_key)
            logger.warning(
                "Очистка панелей для %s завершилась с ошибками: %s",
                subscription.user_id,
                result["errors"],
            )
            continue

        subscription.devices.all().delete()
        removed += result["deleted"]

    return removed


@shared_task(ignore_result=True)
def send_subscription_nudges():
    token = (getattr(settings, "TELEGRAM_BOT_TOKEN", "") or "").strip()
    if not token:
        logger.warning("TELEGRAM_BOT_TOKEN не задан, нуджи не отправляются")
        return 0

    now = timezone.now()
    if not (NUDGE_START_HOUR <= now.hour <= NUDGE_END_HOUR):
        return 0

    subscriptions = (
        Subscription.objects.select_related("user", "plan")
        .filter(
            expires_at__gte=now - timedelta(days=8),
            expires_at__lte=now + timedelta(days=4),
            status__in=[Subscription.Status.ACTIVE, Subscription.Status.EXPIRED],
            user__telegram_id__gt=0,
        )
        .order_by("user_id", "-expires_at")
    )

    seen_users: set[int] = set()
    sent = 0

    for subscription in subscriptions:
        if subscription.user_id in seen_users:
            continue
        seen_users.add(subscription.user_id)

        kind = _nudge_kind(subscription, now)
        if kind is None:
            continue

        cache_key = (
            f"{NUDGE_CACHE_PREFIX}{subscription.id}:{kind}:"
            f"{subscription.expires_at:%Y%m%d%H%M}"
        )
        if not cache.add(cache_key, 1, timeout=NUDGE_CACHE_TTL):
            continue

        text = _nudge_text(subscription, kind)
        if not text:
            cache.delete(cache_key)
            continue

        if _send_nudge(subscription.user.telegram_id, text, token):
            sent += 1
        else:
            cache.delete(cache_key)

        time.sleep(NUDGE_SEND_PAUSE)

    return sent
