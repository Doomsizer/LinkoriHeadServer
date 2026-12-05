from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, ProgrammingError

from nodes.schema import ensure_vpn_node_domain_column


class Command(BaseCommand):
    help = "Добавляет поле domain в таблицу VPN-нод, если его еще нет."

    def handle(self, *args, **options):
        try:
            added = ensure_vpn_node_domain_column()
        except (OperationalError, ProgrammingError) as exc:
            raise CommandError(f"Не удалось обновить схему нод: {exc}") from exc

        if added:
            self.stdout.write(self.style.SUCCESS("Поле domain добавлено в таблицу нод."))
        else:
            self.stdout.write(
                "Поле domain уже существует или таблица нод еще не создана."
            )
