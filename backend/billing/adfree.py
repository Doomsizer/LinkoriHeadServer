from django.core.cache import cache

ADFREE_NAME_SUFFIX = "YT"
CACHE_KEY = "linkori:adfree_node_ids:v1"


def name_is_adfree(name: str) -> bool:
    return (name or "").strip().upper().endswith(ADFREE_NAME_SUFFIX)


def clear_adfree_cache() -> None:
    try:
        cache.delete(CACHE_KEY)
    except Exception:
        pass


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
            # Пустая таблица — стартовое поведение: все ноды с именем на YT.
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


def seed_default_adfree_servers(force: bool = False) -> tuple[int, int]:
    """
    Заполняет профиль без рекламы нодами, имя которых заканчивается на YT.

    force=False при старте: если записи уже есть, ничего не трогаем, чтобы
    не вернуть удаленный вручную сервер.
    """
    from .models import AdFreeServer
    from nodes.models import VpnNode

    if not force:
        existing_count = AdFreeServer.objects.count()
        if existing_count:
            return 0, existing_count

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
