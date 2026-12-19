import logging

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)


def send_admin_telegram_text(text: str, *, disable_web_page_preview: bool = True) -> bool:
    """Отправляет текстовое уведомление всем администраторам из ADMIN_TELEGRAM_ID."""
    bot_token = (getattr(settings, "TELEGRAM_BOT_TOKEN", "") or "").strip()
    raw_admin_ids = (getattr(settings, "ADMIN_TELEGRAM_ID", "") or "").strip()
    if not bot_token or not raw_admin_ids:
        logger.debug("Уведомления в Telegram не настроены (нет TELEGRAM_BOT_TOKEN или ADMIN_TELEGRAM_ID)")
        return False

    admin_ids = [x.strip() for x in raw_admin_ids.split(",") if x.strip()]
    if not admin_ids:
        return False

    api_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    sent_any = False
    with httpx.Client(timeout=10.0) as client:
        for chat_id in admin_ids:
            try:
                resp = client.post(
                    api_url,
                    json={
                        "chat_id": chat_id,
                        "text": text,
                        "disable_web_page_preview": disable_web_page_preview,
                    },
                )
                resp.raise_for_status()
                sent_any = True
            except Exception as exc:
                logger.warning("Не удалось отправить уведомление в Telegram %s: %s", chat_id, exc)
    return sent_any
