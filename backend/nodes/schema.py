from django.db import connection


def ensure_vpn_node_domain_column() -> bool:
    """
    Добавляет колонку domain в таблицу нод на существующей базе.

    В проекте нет миграций для nodes, поэтому `migrate --run-syncdb` создает
    только недостающие таблицы, но не новые колонки в уже существующих.
    """
    from .models import VpnNode

    table = VpnNode._meta.db_table
    with connection.cursor() as cursor:
        if table not in connection.introspection.table_names(cursor):
            return False
        columns = {
            column.name
            for column in connection.introspection.get_table_description(cursor, table)
        }
    if "domain" in columns:
        return False

    field = VpnNode._meta.get_field("domain")
    with connection.schema_editor() as schema_editor:
        schema_editor.add_field(VpnNode, field)
    return True
