from collections import defaultdict
from urllib.parse import urlparse

from django.db.models import Avg, Count
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from probes.country_utils import COUNTRY_NAMES_RU, detect_country_code
from probes.models import WorkingPublicConfig

from .models import NodeInbound


def _uri_protocol_family(uri: str) -> str:
    scheme = uri.split("://", 1)[0].lower().strip()
    if scheme in ("hy2", "hysteria2"):
        return "hysteria2"
    return scheme


def _inbound_protocol_family(inbound: NodeInbound) -> str:
    if inbound.protocol == NodeInbound.Protocol.HYSTERIA2:
        return "hysteria2"
    if inbound.protocol in (
        NodeInbound.Protocol.VLESS_REALITY,
        NodeInbound.Protocol.VLESS_WS,
    ):
        return "vless"
    return inbound.protocol


class PublicServerStatsView(APIView):
    """
    Публичная сводка по серверам без раскрытия IP, портов и конфигураций.

    Считает два источника:
    - наши включенные инбаунды (VpnNode/NodeInbound);
    - рабочие внешние конфиги, которые подтвердили тестовые стенды
      (WorkingPublicConfig.is_active=True).
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        buckets: dict[str, dict] = defaultdict(
            lambda: {"servers": 0, "configs": 0, "latencies": []}
        )

        own_rows = (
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

        for row in own_rows:
            code = (row["node__country_code"] or "").upper().strip()
            if not code:
                continue
            bucket = buckets[code]
            bucket["servers"] += row["servers"]
            bucket["configs"] += row["configs"]
            for value in (row["latency"], row["lte_latency"], row["wifi_latency"]):
                if value is not None:
                    bucket["latencies"].append(float(value))

        own_endpoint_keys: set[tuple[str, str, int]] = set()
        for inbound in NodeInbound.objects.select_related("node").filter(
            is_enabled=True,
            node__is_enabled=True,
        ):
            family = _inbound_protocol_family(inbound)
            own_endpoint_keys.add(
                (family, inbound.connect_host.lower(), int(inbound.connect_port))
            )
            own_endpoint_keys.add(
                (family, str(inbound.node.ip_address).lower(), int(inbound.connect_port))
            )

        seen_config_keys: set[str] = set()
        seen_server_keys: set[tuple[str, str, int] | str] = set()

        public_configs = (
            WorkingPublicConfig.objects.filter(is_active=True)
            .only("uri", "uri_hash", "country_code", "latency_ms")
            .iterator(chunk_size=1000)
        )

        for config in public_configs:
            config_key = config.uri_hash or config.uri
            if config_key in seen_config_keys:
                continue
            seen_config_keys.add(config_key)

            parsed = urlparse(config.uri.strip())
            endpoint_key: tuple[str, str, int] | None = None
            if parsed.hostname and parsed.port:
                endpoint_key = (
                    _uri_protocol_family(config.uri),
                    parsed.hostname.lower(),
                    int(parsed.port),
                )
                # Свои серверы уже посчитаны выше, не дублируем их как внешние.
                if endpoint_key in own_endpoint_keys:
                    continue

            code = (config.country_code or "").upper().strip()
            if not code:
                code = detect_country_code(config.uri)
            if not code or code == "ZZ":
                continue

            bucket = buckets[code]
            bucket["configs"] += 1

            server_key = endpoint_key or config_key
            if server_key not in seen_server_keys:
                seen_server_keys.add(server_key)
                bucket["servers"] += 1

            if config.latency_ms is not None:
                bucket["latencies"].append(float(config.latency_ms))

        locations = []
        for code, bucket in buckets.items():
            if bucket["servers"] <= 0 and bucket["configs"] <= 0:
                continue
            latencies = bucket["latencies"]
            locations.append(
                {
                    "country_code": code,
                    "country_name": COUNTRY_NAMES_RU.get(code, code),
                    "servers": bucket["servers"],
                    "configs": bucket["configs"],
                    "latency_ms": round(sum(latencies) / len(latencies))
                    if latencies
                    else None,
                }
            )

        locations.sort(key=lambda item: (item["country_code"],))

        return Response(
            {
                "total_servers": sum(item["servers"] for item in locations),
                "total_locations": len(locations),
                "has_latency": any(item["latency_ms"] is not None for item in locations),
                "locations": locations,
            }
        )
