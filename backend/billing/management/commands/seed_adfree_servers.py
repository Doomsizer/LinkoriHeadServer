from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, ProgrammingError

from billing.adfree import ensure_adfree_server_table, seed_default_adfree_servers


class Command(BaseCommand):
    help = "Заполняет профиль «Без рекламы» нодами, имя которых начинается на AD или заканчивается на YT."

    def handle(self, *args, **options):
        try:
            ensure_adfree_server_table()
            created, existing = seed_default_adfree_servers()
        except (OperationalError, ProgrammingError) as exc:
            raise CommandError(f"Не удалось подготовить серверы без рекламы: {exc}") from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Серверы без рекламы: создано {created}, уже было {existing}."
            )
        )
