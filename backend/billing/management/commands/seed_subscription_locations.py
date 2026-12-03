from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, ProgrammingError

from billing.subscription_locations import seed_default_locations


class Command(BaseCommand):
    help = "Создает стартовые локации подписки, не перезаписывая существующие."

    def handle(self, *args, **options):
        try:
            created, existing = seed_default_locations()
        except (OperationalError, ProgrammingError) as exc:
            raise CommandError(
                "Таблица локаций еще не создана. Запустите "
                "`python manage.py migrate --run-syncdb`."
            ) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f"Локации подписки: создано {created}, уже было {existing}."
            )
        )
