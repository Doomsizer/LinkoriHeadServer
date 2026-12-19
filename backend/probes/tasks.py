import logging

from celery import shared_task

from config.telegram import send_admin_telegram_text

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def check_nodes_health():
    """Заглушка периодической задачи проверки доступности инбаундов."""
    logger.debug("Запуск задачи check_nodes_health")


@shared_task(ignore_result=True)
def send_probe_status_alert(
    network_label: str,
    failed_items: list[str],
    recovered_items: list[str],
):
    parts: list[str] = []
    if failed_items:
        lines = "\n".join(f"• {item}" for item in failed_items)
        parts.append(
            f"⚠️ Инбаунд не прошел проверку (сеть: {network_label}):\n{lines}"
        )
    if recovered_items:
        lines = "\n".join(f"• {item}" for item in recovered_items)
        parts.append(
            f"✅ Инбаунды восстановлены (сеть: {network_label}):\n{lines}"
        )

    if not parts:
        return

    send_admin_telegram_text("\n\n".join(parts))