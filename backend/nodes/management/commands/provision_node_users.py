from django.core.management.base import BaseCommand

from billing.tasks import (
    provision_active_subscriptions_to_node,
    provision_all_subscriptions_to_node,
)
from nodes.models import VpnNode


class Command(BaseCommand):
    help = (
        "Синхронизирует клиентов 3x-ui на нодах: выставляет limitIp из подписки "
        "(число устройств) и обновляет срок, трафик и статус клиента."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--node-id",
            type=int,
            default=None,
            help="Синхронизировать только одну ноду по ее id.",
        )
        parser.add_argument(
            "--all-users",
            action="store_true",
            help=(
                "Синхронизировать всех пользователей с подписками, включая истекшие "
                "(разовый бэкфилл limitIp)."
            ),
        )
        parser.add_argument(
            "--async",
            dest="use_async",
            action="store_true",
            help="Не выполнять синхронизацию сразу, а поставить задачи в Celery.",
        )

    def handle(self, *args, **options):
        nodes = VpnNode.objects.filter(is_enabled=True).order_by("priority", "id")
        if options["node_id"]:
            nodes = nodes.filter(id=options["node_id"])

        nodes = list(nodes)
        if not nodes:
            self.stdout.write(self.style.WARNING("Включенных нод не найдено."))
            return

        task = (
            provision_all_subscriptions_to_node
            if options["all_users"]
            else provision_active_subscriptions_to_node
        )

        for node in nodes:
            if options["use_async"]:
                task.delay(node.id)
                state = "поставлена в очередь"
            else:
                task(node.id)
                state = "выполнена"
            self.stdout.write(f"Нода «{node.name}» (id={node.id}): синхронизация {state}.")
