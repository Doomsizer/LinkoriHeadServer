from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, ProgrammingError

from billing.subscription_locations import (
    ensure_subscription_location_table,
    seed_default_locations,
)


class Command(BaseCommand):
    help = "Создает стартовые локации подписки, не перезаписывая существующие."

    def handle(self, *args, **options):
        try:
            ensure_subscription_location_table()
            created, existing = seed_default_locations()
        except (OperationalError, ProgrammingError) as exc:
            raise CommandError(f"Не удалось подготовить локации подписки: {exc}") from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Локации подписки: создано {created}, уже было {existing}."
            )
        )
