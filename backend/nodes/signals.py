import logging

from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from .models import VpnNode

logger = logging.getLogger(__name__)

# Поля, изменение которых требует пересинхронизации пользователей на панели.
_PROVISION_RELEVANT_FIELDS = (
    "is_enabled",
    "panel_url",
    "panel_api_token",
    "panel_verify_ssl",
)


@receiver(pre_save, sender=VpnNode)
def remember_previous_node_state(sender, instance: VpnNode, **kwargs):
    if not instance.pk:
        instance._previous_panel_state = None
        return
    instance._previous_panel_state = (
        sender.objects.filter(pk=instance.pk)
        .values(*_PROVISION_RELEVANT_FIELDS)
        .first()
    )


def _should_provision(instance: VpnNode, previous_state: dict | None) -> bool:
    if not instance.is_enabled:
        return False
    if not instance.panel_api_token.strip():
        return False
    if previous_state is None:
        # Новая нода: сразу докидываем всех действующих подписчиков.
        return True
    if not previous_state.get("is_enabled"):
        return True
    if not (previous_state.get("panel_api_token") or "").strip():
        return True
    for field in ("panel_url", "panel_api_token", "panel_verify_ssl"):
        if previous_state.get(field) != getattr(instance, field):
            return True
    return False


@receiver(post_save, sender=VpnNode)
def add_yt_node_to_adfree_profile(sender, instance: VpnNode, created: bool, **kwargs):
    if not created:
        return

    from billing.adfree import name_is_adfree

    if not name_is_adfree(instance.name):
        return

    try:
        from billing.models import AdFreeServer

        AdFreeServer.objects.get_or_create(
            node=instance,
            defaults={"is_included": True},
        )
    except Exception:
        # Таблица состава профиля может появиться только после деплоя.
        logger.exception("Не удалось добавить ноду %s в профиль без рекламы", instance.pk)


@receiver(post_save, sender=VpnNode)
def queue_users_sync_on_node_save(sender, instance: VpnNode, created: bool, **kwargs):
    """Автоматическая досинка пользователей без отдельного действия в админке."""
    previous_state = None if created else getattr(instance, "_previous_panel_state", None)
    if not _should_provision(instance, previous_state):
        return

    node_id = instance.pk

    def enqueue():
        from billing.tasks import provision_active_subscriptions_to_node

        try:
            provision_active_subscriptions_to_node.delay(node_id)
        except Exception:  # noqa: BLE001 - брокер недоступен не должен ломать сохранение
            logger.exception(
                "Не удалось поставить в очередь досинку пользователей для ноды %s",
                node_id,
            )

    # Админка сохраняет форму внутри транзакции: воркер должен увидеть ноду после коммита.
    transaction.on_commit(enqueue)
