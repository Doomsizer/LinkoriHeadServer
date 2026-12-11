import base64
import json
import re
from urllib.parse import unquote, urlparse

from django.core.cache import cache

ADFREE_NAME_PREFIX = "AD"
ADFREE_NAME_SUFFIX = "YT"
ADFREE_PREFIX_RE = re.compile(
    rf"^{re.escape(ADFREE_NAME_PREFIX)}(?:\b|[-_ ./]|\d)",
    re.IGNORECASE,
)
CACHE_KEY = "linkori:adfree_node_ids:v1"


def name_is_adfree(name: str) -> bool:
    normalized = (name or "").strip()
    if not normalized:
        return False
    if normalized.upper().endswith(ADFREE_NAME_SUFFIX):
        return True
    cleaned = re.sub(r"^[^A-Za-z0-9]+", "", normalized)
    return bool(ADFREE_PREFIX_RE.match(cleaned))


def uri_display_name(uri: str) -> str:
    """Возвращает имя конфига из fragment или vmess-заголовка."""
    try:
        parsed = urlparse(uri or "")
        fragment = unquote(parsed.fragment or "").strip()
        if fragment:
            return fragment

        if (uri or "").startswith("vmess://"):
            payload = uri[len("vmess://") :].split("#", 1)[0]
            payload += "=" * (-len(payload) % 4)
            data = json.loads(base64.b64decode(payload).decode("utf-8"))
            return str(data.get("ps") or "").strip()
    except Exception:
        return ""
    return ""


def public_uri_is_adfree(uri: str, source_name: str = "") -> bool:
    return name_is_adfree(uri_display_name(uri)) or name_is_adfree(source_name)


def clear_adfree_cache() -> None:
    try:
        cache.delete(CACHE_KEY)
    except Exception:
        pass


def ensure_node_in_adfree(node) -> bool:
    """Добавляет ноду в профиль без рекламы, если имя подходит."""
    if not name_is_adfree(node.name):
        return False
    try:
        from .models import AdFreeServer

        _, was_created = AdFreeServer.objects.get_or_create(
            node=node,
            defaults={"is_included": True},
        )
        return was_created
    except Exception:
        return False


def ensure_adfree_server_table() -> bool:
    """Создает таблицу состава профиля «Без рекламы», если ее еще нет."""
    from django.db import connection

    from .models import AdFreeServer

    table = AdFreeServer._meta.db_table
    if table in connection.introspection.table_names():
        return False
    with connection.schema_editor() as schema_editor:
        schema_editor.create_model(AdFreeServer)
    return True


def get_adfree_node_ids() -> set[int]:
    try:
        cached = cache.get(CACHE_KEY)
    except Exception:
        cached = None
    if cached is not None:
        return set(cached)

    from .models import AdFreeServer
    from nodes.models import VpnNode

    try:
        rows = list(AdFreeServer.objects.values_list("node_id", "is_included"))
        if rows:
            node_ids = {node_id for node_id, is_included in rows if is_included}
        else:
            # Пустая таблица — стартовое поведение: ноды с именем на AD или YT.
            node_ids = {
                node.id
                for node in VpnNode.objects.all().only("id", "name")
                if name_is_adfree(node.name)
            }
    except Exception:
        node_ids = {
            node.id
            for node in VpnNode.objects.all().only("id", "name")
            if name_is_adfree(node.name)
        }

    try:
        cache.set(CACHE_KEY, node_ids, timeout=120)
    except Exception:
        pass
    return node_ids


def seed_default_adfree_servers() -> tuple[int, int]:
    """
    Добавляет в профиль без рекламы ноды с именем на AD или YT.

    Существующие записи не перезаписываются: администратор может отключить
    ноду вручную, и повторный запуск это не сбросит.
    """
    from .models import AdFreeServer
    from nodes.models import VpnNode

    created = 0
    existing = 0
    for node in VpnNode.objects.all().only("id", "name"):
        if not name_is_adfree(node.name):
            continue
        _, was_created = AdFreeServer.objects.get_or_create(
            node_id=node.id,
            defaults={"is_included": True},
        )
        if was_created:
            created += 1
        else:
            existing += 1

    clear_adfree_cache()
    return created, existing
