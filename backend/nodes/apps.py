from django.apps import AppConfig


class NodesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "nodes"
    verbose_name = "VPN-ноды и инбаунды"

    def ready(self):
        from . import signals  # noqa: F401 - регистрирует авто-досинку пользователей
