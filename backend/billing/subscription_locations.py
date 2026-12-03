from django.core.cache import cache

from probes.country_utils import get_country_display, iso_to_flag_emoji

MAX_SUBSCRIPTION_LOCATIONS = 15
DEFAULT_MAX_PUBLIC = 8
CACHE_KEY = "linkori:subscription_locations:v1"

# Стартовый набор: ровно 15 локаций. Дальше редактируется в админке.
DEFAULT_LOCATIONS: list[dict] = [
    {"country_code": "NL", "name": "Нидерланды", "priority": 10, "lat": 52.3676, "lon": 4.9041},
    {"country_code": "DE", "name": "Германия", "priority": 20, "lat": 50.1109, "lon": 8.6821},
    {"country_code": "FI", "name": "Финляндия", "priority": 30, "lat": 60.1699, "lon": 24.9384},
    {"country_code": "SE", "name": "Швеция", "priority": 40, "lat": 59.3293, "lon": 18.0686},
    {"country_code": "LV", "name": "Латвия", "priority": 50, "lat": 56.9496, "lon": 24.1052},
    {"country_code": "BE", "name": "Бельгия", "priority": 60, "lat": 50.8503, "lon": 4.3517},
    {"country_code": "CA", "name": "Канада", "priority": 70, "lat": 43.6532, "lon": -79.3832},
    {"country_code": "CH", "name": "Швейцария", "priority": 80, "lat": 47.3769, "lon": 8.5417},
    {"country_code": "EE", "name": "Эстония", "priority": 90, "lat": 59.437, "lon": 24.7536},
    {"country_code": "FR", "name": "Франция", "priority": 100, "lat": 48.8566, "lon": 2.3522},
    {"country_code": "IT", "name": "Италия", "priority": 110, "lat": 45.4642, "lon": 9.19},
    {"country_code": "US", "name": "США", "priority": 120, "lat": 40.7128, "lon": -74.006},
    {"country_code": "JP", "name": "Япония", "priority": 130, "lat": 35.6762, "lon": 139.6503},
    {"country_code": "SG", "name": "Сингапур", "priority": 140, "lat": 1.3521, "lon": 103.8198},
    {"country_code": "HK", "name": "Гонконг", "priority": 150, "lat": 22.3193, "lon": 114.1694},
]


def _default_rows() -> list[dict]:
    return [
        {
            **item,
            "is_enabled": True,
            "allow_public": True,
            "max_public": DEFAULT_MAX_PUBLIC,
        }
        for item in DEFAULT_LOCATIONS
    ]


def clear_location_cache() -> None:
    try:
        cache.delete(CACHE_KEY)
    except Exception:
        pass


def get_active_locations(limit: int = MAX_SUBSCRIPTION_LOCATIONS) -> list[dict]:
    """
    Включенные локации в порядке приоритета.

    Если таблица еще пустая, используется стартовый набор из 15 стран,
    чтобы подписка и карта работали до первого заполнения в админке.
    """
    try:
        cached = cache.get(CACHE_KEY)
    except Exception:
        cached = None

    if cached is None:
        data: list[dict] = []
        try:
            from .models import SubscriptionLocation

            rows = list(
                SubscriptionLocation.objects.all().order_by("priority", "country_code")
            )
            if not rows:
                data = _default_rows()
            else:
                data = [
                    {
                        "country_code": row.country_code.upper().strip(),
                        "name": row.name,
                        "priority": row.priority,
                        "is_enabled": row.is_enabled,
                        "allow_public": row.allow_public,
                        "max_public": row.max_public,
                        "lat": row.lat,
                        "lon": row.lon,
                    }
                    for row in rows
                    if row.is_enabled
                ]
        except Exception:
            data = _default_rows()

        try:
            cache.set(CACHE_KEY, data, timeout=300)
        except Exception:
            pass
        cached = data

    return list(cached)[: max(0, limit)]


def get_location_map(limit: int = MAX_SUBSCRIPTION_LOCATIONS) -> dict[str, dict]:
    return {item["country_code"]: item for item in get_active_locations(limit)}


def get_allowed_country_codes(limit: int = MAX_SUBSCRIPTION_LOCATIONS) -> set[str]:
    return set(get_location_map(limit))


def get_subscription_country_rank(
    country_code: str,
    limit: int = MAX_SUBSCRIPTION_LOCATIONS,
) -> tuple[int, int, str]:
    code = (country_code or "").upper().strip()
    for index, item in enumerate(get_active_locations(limit)):
        if item["country_code"] == code:
            return (0, index, code)
    return (1, 1000, code)


def get_location_display(country_code: str, limit: int = MAX_SUBSCRIPTION_LOCATIONS) -> str:
    code = (country_code or "").upper().strip()
    item = get_location_map(limit).get(code)
    if item is None:
        return get_country_display(code)
    return f"{iso_to_flag_emoji(code)} {item['name']}"


def get_location_max_public(country_code: str, limit: int = MAX_SUBSCRIPTION_LOCATIONS) -> int:
    item = get_location_map(limit).get((country_code or "").upper().strip())
    if item is None or not item.get("allow_public"):
        return 0
    try:
        return max(0, int(item.get("max_public") or 0))
    except (TypeError, ValueError):
        return 0


def ensure_subscription_location_table() -> bool:
    """
    Создает таблицу локаций, если ее еще нет.

    В проекте нет миграций для прикладных приложений, поэтому на существующей
    базе обычный `migrate` новую таблицу не создаст. Делаем это через schema_editor
    перед заполнением локаций.
    """
    from django.db import connection

    from .models import SubscriptionLocation

    table = SubscriptionLocation._meta.db_table
    if table in connection.introspection.table_names():
        return False
    with connection.schema_editor() as schema_editor:
        schema_editor.create_model(SubscriptionLocation)
    return True


def seed_default_locations(force: bool = False) -> tuple[int, int]:
    """
    Создает стартовые локации, не перезаписывая уже существующие.

    force=False используется при старте контейнера: если в таблице уже есть
    хотя бы одна локация, ничего не трогаем, чтобы не вернуть удаленную вручную.
    """
    from .models import SubscriptionLocation

    if not force:
        existing_count = SubscriptionLocation.objects.count()
        if existing_count:
            return 0, existing_count

    created = 0
    existing = 0
    for item in DEFAULT_LOCATIONS:
        _, was_created = SubscriptionLocation.objects.get_or_create(
            country_code=item["country_code"],
            defaults={
                "name": item["name"],
                "priority": item["priority"],
                "is_enabled": True,
                "allow_public": True,
                "max_public": DEFAULT_MAX_PUBLIC,
                "lat": item["lat"],
                "lon": item["lon"],
            },
        )
        if was_created:
            created += 1
        else:
            existing += 1
    clear_location_cache()
    return created, existing
