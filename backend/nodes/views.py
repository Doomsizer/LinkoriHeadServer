from django.db.models import Avg, Count
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import NodeInbound, VpnNode


class PublicServerStatsView(APIView):
    """Публичная сводка по серверам без раскрытия IP, портов и конфигураций."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        total_servers = VpnNode.objects.filter(is_enabled=True).count()

        rows = (
            NodeInbound.objects.filter(is_enabled=True, node__is_enabled=True)
            .values("node__country_code")
            .annotate(
                servers=Count("node", distinct=True),
                configs=Count("id"),
                latency=Avg("last_latency_ms"),
                lte_latency=Avg("lte_latency_ms"),
                wifi_latency=Avg("wifi_latency_ms"),
            )
            .order_by("node__country_code")
        )

        locations = []
        for row in rows:
            code = (row["node__country_code"] or "").upper().strip()
            if not code:
                continue
            measured = next(
                (
                    value
                    for value in (
                        row["latency"],
                        row["lte_latency"],
                        row["wifi_latency"],
                    )
                    if value is not None
                ),
                None,
            )
            locations.append(
                {
                    "country_code": code,
                    "servers": row["servers"],
                    "configs": row["configs"],
                    "latency_ms": round(measured) if measured is not None else None,
                }
            )

        return Response(
            {
                "total_servers": total_servers,
                "total_locations": len(locations),
                "has_latency": any(item["latency_ms"] is not None for item in locations),
                "locations": locations,
            }
        )
