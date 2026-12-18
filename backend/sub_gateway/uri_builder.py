import base64
import json
import re
from collections.abc import Iterable
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

from billing.adfree import get_adfree_node_ids, uri_display_name
from billing.models import Subscription
from billing.subscription_locations import (
    MAX_SUBSCRIPTION_LOCATIONS,
    get_allowed_country_codes,
    get_location_display,
    get_subscription_country_rank,
)
from nodes.models import NodeInbound

MAX_AUTO_OUTBOUNDS = 18

# Потолок outbound'ов в одном Xray JSON конфиге. Happ на iOS держит ядро в
# 50 МБ, поэтому большие списки в один конфиг не складываем.
MAX_OUTBOUNDS_PER_CONFIG = 18

# Потолок числа профилей в JSON подписке. Happ запускает отдельное ядро на каждый
# профиль, поэтому 40+ конфигов дают минутную проверку и жрут память на iOS.
# 17 = общий автовыбор + автовыбор без рекламы + 15 стран.
MAX_XRAY_CONFIGS = 17
ADFREE_PROFILE_NAME = "⭐ Без рекламы"

# Проба идет через сам прокси (хендшейк + TLS до пробного хоста), поэтому на
# мобильных сетях и до дальних нод ей нужен запас по времени. Цикл = interval * sampling.
BURST_PING_INTERVAL = "15s"
BURST_PING_SAMPLING = 3
BURST_PING_TIMEOUT = "5s"
LEAST_LOAD_MAX_RTT = "2500ms"
# Доля допустимых провалов в выборке: 1 провал из 3 проб проходит, 2 из 3 отсекаются.
LEAST_LOAD_TOLERANCE = 0.5

# Локальные ресурсы резолвятся системным резолвером и идут мимо выбранного outbound.
# Список намеренно компактный: его легко расширять без правки логики сборки конфига.
LOCAL_DNS_DOMAINS: tuple[str, ...] = (
    "domain:2gis.ru",
    "domain:avito.ru",
    "domain:avito.st",
    "domain:ok.ru",
    "domain:okcdn.ru",
    "domain:mycdn.me",
    "domain:ozon.ru",
    "domain:ozon.by",
    "domain:ozon.kz",
    "domain:ozonusercontent.com",
    "domain:wb.ru",
    "domain:wildberries.ru",
    "domain:wbstatic.net",
    "domain:gosuslugi.ru",
    "domain:gosuslugi.org",
    "domain:rzd.ru",
    "domain:mvd.ru",
    "domain:cbr.ru",
    "domain:nalog.ru",
    "domain:kremlin.ru",
    "domain:government.ru",
    "domain:mos.ru",
    "domain:spb.ru",
    "domain:mail.ru",
    "domain:cloud.mail.ru",
    "domain:userapi.com",
    "domain:vk.ru",
    "domain:vk.com",
    "domain:vk-cdn.net",
    "domain:cdn-vk.ru",
    "domain:kinopoisk.ru",
    "domain:rutube.ru",
    "domain:tinkoff.ru",
    "domain:tbank.ru",
    "domain:sber.ru",
    "domain:sberbank.ru",
    "domain:vtb.ru",
    "domain:alfabank.ru",
    "domain:gazprombank.ru",
    "domain:raiffeisen.ru",
    "domain:mts.ru",
    "domain:beeline.ru",
    "domain:megafon.ru",
    "domain:tele2.ru",
    "domain:t2.ru",
    "domain:rostelecom.ru",
    "domain:magnit.ru",
    "domain:x5.ru",
    "domain:perekrestok.ru",
    "domain:5ka.ru",
    "domain:samokat.ru",
    "domain:ozoncard.ru",
    "domain:yoomoney.ru",
    "domain:qiwi.ru",
    "domain:emias.info",
    "domain:max.ru",
    "domain:oneme.ru",
    "keyword:yandex",
    "keyword:ozon",
    "keyword:wildberries",
    "keyword:megamarket",
    "keyword:avito",
    "keyword:gosuslugi",
    "keyword:kinopoisk",
    "keyword:rutube",
)

# Диапазоны локальных сервисов. Используются, когда имя домена недоступно:
# прямое подключение по IP, QUIC, зашифрованное имя или резолвинг вне списка доменов.
LOCAL_ROUTE_IPS: tuple[str, ...] = (
    "5.45.192.0/18",
    "5.61.16.0/21",
    "5.101.40.0/22",
    "5.255.192.0/18",
    "37.9.64.0/18",
    "37.140.128.0/18",
    "62.217.160.0/20",
    "77.75.152.0/21",
    "77.88.0.0/18",
    "81.30.112.0/21",
    "87.240.128.0/18",
    "87.250.224.0/19",
    "89.208.208.0/22",
    "89.208.216.0/21",
    "90.156.148.0/22",
    "91.223.63.0/24",
    "92.255.112.0/20",
    "93.158.128.0/18",
    "94.100.176.0/20",
    "95.108.128.0/17",
    "95.163.32.0/19",
    "95.213.0.0/17",
    "141.8.128.0/18",
    "155.212.192.0/20",
    "176.101.88.0/21",
    "178.154.128.0/18",
    "185.32.184.0/22",
    "185.86.144.0/22",
    "188.93.56.0/21",
    "193.169.248.0/23",
    "194.190.12.0/24",
    "195.211.20.0/22",
    "212.233.72.0/21",
    "213.180.192.0/19",
    "217.12.96.0/21",
    "217.14.48.0/20",
    "217.20.144.0/20",
    "217.69.128.0/20",
    "2a02:6b8::/29",
)

# Приватные, служебные и multicast-сети никогда не идут в автовыбор.
LOCAL_SERVICE_IPS: tuple[str, ...] = (
    "0.0.0.0/8",
    "10.0.0.0/8",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.0.0.0/24",
    "192.0.2.0/24",
    "192.88.99.0/24",
    "192.168.0.0/16",
    "198.18.0.0/15",
    "198.51.100.0/24",
    "203.0.113.0/24",
    "224.0.0.0/3",
    "::/127",
    "fc00::/7",
    "fe80::/10",
    "ff00::/8",
)

LOCAL_DIRECT_PORTS = "1,25,1900,22222,22224,33470,8886,6881,51413"

# Clash/Mihomo (в т.ч. PrizrakBox) не запускают отдельное ядро на каждый конфиг,
# поэтому один YAML может держать больше прокси, чем Xray-профиль на iOS.
MAX_CLASH_PROXIES = 30

# Аналог burstObservatory в mihomo: url-test/fallback periodicity проверяют
# каждый прокси реальным handshake, а не только ICMP.
CLASH_HEALTH_URL = "https://cp.cloudflare.com/generate_204"
CLASH_HEALTH_INTERVAL = 300
CLASH_HEALTH_TOLERANCE = 100
CLASH_AUTO_GROUP = "⭐ Автовыбор"
CLASH_ADFREE_GROUP = "⭐ Без рекламы"
CLASH_PREMIUM_GROUP = "⭐ Linkori"
CLASH_PUBLIC_GROUP = "Публичные"


def _build_client_dns() -> dict:
    """Системный DNS для локальных имен, внешний DNS для остальных."""
    return {
        "disableCache": False,
        "queryStrategy": "UseIPv4",
        "servers": [
            {
                "address": "localhost",
                "domains": list(LOCAL_DNS_DOMAINS),
                "skipFallback": True,
            },
            "https://1.1.1.1/dns-query",
            "https://8.8.8.8/dns-query",
            "localhost",
        ],
    }


def _build_local_routing_rules() -> list[dict]:
    """Правила идут перед balancer, иначе balancer перехватит весь трафик."""
    return [
        {"type": "field", "protocol": ["bittorrent"], "outboundTag": "direct"},
        {"type": "field", "port": LOCAL_DIRECT_PORTS, "outboundTag": "direct"},
        {"type": "field", "domain": list(LOCAL_DNS_DOMAINS), "outboundTag": "direct"},
        {"type": "field", "ip": list(LOCAL_ROUTE_IPS), "outboundTag": "direct"},
        {"type": "field", "ip": list(LOCAL_SERVICE_IPS), "outboundTag": "direct"},
    ]


def _format_host(host: str) -> str:
    if ":" in host and not host.startswith("["):
        return f"[{host}]"
    return host


def _build_label(inbound: NodeInbound, remark_override: str | None = None) -> str:
    if remark_override:
        return remark_override.strip()
    flag = inbound.node.flag_emoji.strip()
    name = inbound.display_name.strip()
    if flag and not name.startswith(flag):
        return f"{flag} {name}"
    return name


def _build_remark(inbound: NodeInbound, remark_override: str | None = None) -> str:
    return quote(_build_label(inbound, remark_override=remark_override), safe="")


def _replace_uri_remark(uri: str, new_remark: str) -> str:
    base = uri.split("#", 1)[0]
    return f"{base}#{quote(new_remark, safe='')}"


def _clean_query(params: dict[str, str | int | None]) -> str:
    filtered = {k: str(v) for k, v in params.items() if v is not None and v != ""}
    return urlencode(filtered)


def _normalize_pin_sha256(pin: str) -> str:
    cleaned = pin.strip()
    if not cleaned:
        return ""
    no_colons = cleaned.replace(":", "")
    if len(no_colons) == 64 and all(c in "0123456789abcdefABCDEF" for c in no_colons):
        return no_colons.lower()
    return cleaned


def build_vless_reality_uri(
    subscription: Subscription,
    inbound: NodeInbound,
    remark_override: str | None = None,
) -> str:
    extra = inbound.extra_params or {}
    host = _format_host(inbound.connect_host)
    net_type = str(extra.get("type", "tcp") or "tcp").lower()
    flow = "" if net_type == "grpc" else str(extra.get("flow", "xtls-rprx-vision") or "")

    query_params: dict[str, str | int | None] = {
        "type": net_type,
        "security": "reality",
        "pbk": extra.get("pbk", ""),
        "fp": extra.get("fp", "chrome"),
        "sni": extra.get("sni", ""),
        "sid": extra.get("sid", ""),
        "spx": extra.get("spx", "/"),
        "flow": flow,
    }
    if net_type == "grpc":
        query_params["serviceName"] = extra.get("service_name", "")
        if extra.get("multi_mode"):
            query_params["mode"] = "multi"
        if extra.get("authority"):
            query_params["authority"] = extra.get("authority")

    query = _clean_query(query_params)
    remark = _build_remark(inbound, remark_override=remark_override)
    return f"vless://{subscription.xray_uuid}@{host}:{inbound.connect_port}?{query}#{remark}"


def build_vless_ws_uri(
    subscription: Subscription,
    inbound: NodeInbound,
    remark_override: str | None = None,
) -> str:
    extra = inbound.extra_params or {}
    host = _format_host(inbound.connect_host)
    ws_host = extra.get("host") or extra.get("sni") or inbound.connect_host
    query = _clean_query(
        {
            "type": "ws",
            "security": extra.get("security", "tls"),
            "path": extra.get("path", "/"),
            "host": ws_host,
            "sni": extra.get("sni", ws_host),
            "fp": extra.get("fp", "chrome"),
            "alpn": extra.get("alpn", "http/1.1"),
        }
    )
    remark = _build_remark(inbound, remark_override=remark_override)
    return f"vless://{subscription.xray_uuid}@{host}:{inbound.connect_port}?{query}#{remark}"


def build_hysteria2_uri(
    subscription: Subscription,
    inbound: NodeInbound,
    remark_override: str | None = None,
) -> str:
    extra = inbound.extra_params or {}
    host = _format_host(inbound.connect_host)
    auth = quote(str(subscription.xray_uuid), safe="")

    insecure = extra.get("insecure")
    if isinstance(insecure, bool):
        insecure = "1" if insecure else "0"

    query = _clean_query(
        {
            "sni": extra.get("sni", ""),
            "alpn": extra.get("alpn", ""),
            "insecure": insecure,
            "obfs": extra.get("obfs", ""),
            "obfs-password": extra.get("obfs_password", ""),
            "pinSHA256": extra.get("pin_sha256", ""),
            "mport": extra.get("mport", ""),
        }
    )
    remark = _build_remark(inbound, remark_override=remark_override)
    qs = f"?{query}" if query else ""
    return f"hysteria2://{auth}@{host}:{inbound.connect_port}/{qs}#{remark}"


def build_inbound_uri(
    subscription: Subscription,
    inbound: NodeInbound,
    device_os: str = "",
    user_agent: str = "",
    remark_override: str | None = None,
) -> str:
    protocol = inbound.protocol
    if protocol == NodeInbound.Protocol.VLESS_REALITY:
        return build_vless_reality_uri(subscription, inbound, remark_override=remark_override)
    if protocol == NodeInbound.Protocol.VLESS_WS:
        return build_vless_ws_uri(subscription, inbound, remark_override=remark_override)
    if protocol == NodeInbound.Protocol.HYSTERIA2:
        return build_hysteria2_uri(subscription, inbound, remark_override=remark_override)
    raise ValueError(f"Неподдерживаемый протокол инбаунда: {protocol}")


def _get_inbound_latency(inbound: NodeInbound) -> int | None:
    return inbound.last_latency_ms


def _get_inbound_health_rank(inbound: NodeInbound) -> int:
    status = inbound.health_status
    if status == NodeInbound.HealthStatus.ONLINE:
        return 0
    if status == NodeInbound.HealthStatus.DEGRADED:
        return 1
    if status == NodeInbound.HealthStatus.UNKNOWN:
        return 2
    return 3


def select_best_inbound(
    inbounds: list[NodeInbound],
) -> tuple[NodeInbound | None, int | None]:
    if not inbounds:
        return None, None

    def sort_key(inb: NodeInbound):
        h_rank = _get_inbound_health_rank(inb)
        lat = _get_inbound_latency(inb)
        return (h_rank, lat is None, lat if lat is not None else 10**9, inb.node.priority, inb.id)

    best = min(inbounds, key=sort_key)
    return best, _get_inbound_latency(best)


def _inbound_preference_key(inbound: NodeInbound) -> tuple:
    latency = _get_inbound_latency(inbound)
    return (
        _get_inbound_health_rank(inbound),
        latency is None,
        latency if latency is not None else 10**9,
        inbound.node.priority,
        inbound.id,
    )


def _load_adfree_inbounds() -> list[NodeInbound]:
    """
    Все включенные премиум-серверы профиля «Без рекламы».

    Профиль не зависит от списка локаций подписки: админ может отметить
    сервер в любой стране, и он попадет именно в этот профиль.
    """
    adfree_ids = get_adfree_node_ids()
    if not adfree_ids:
        return []
    return list(
        NodeInbound.objects.select_related("node").filter(
            is_enabled=True,
            node__is_enabled=True,
            node_id__in=adfree_ids,
        )
    )


def build_subscription_payload(
    subscription: Subscription,
    inbounds: Iterable[NodeInbound],
    device_os: str = "",
    user_agent: str = "",
    extra_uris: Iterable[str] = (),
    adfree_public_uris: Iterable[str] = (),
) -> str:
    inbound_list = list(inbounds)
    public_uris = [u.strip() for u in extra_uris if u and u.strip()]
    adfree_uris = [u.strip() for u in adfree_public_uris if u and u.strip()]
    uris: list[str] = []

    best_inbound, _ = select_best_inbound(inbound_list)
    if (
        best_inbound is not None
        and best_inbound.health_status != NodeInbound.HealthStatus.OFFLINE
    ):
        uris.append(
            build_inbound_uri(
                subscription=subscription,
                inbound=best_inbound,
                device_os=device_os,
                user_agent=user_agent,
                remark_override="⭐ Автовыбор",
            )
        )
    elif public_uris:
        # Если все наши серверы лежат, автовыбор уходит на рабочий публичный.
        uris.append(_replace_uri_remark(public_uris[0], "⭐ Автовыбор"))
    elif best_inbound is not None:
        uris.append(
            build_inbound_uri(
                subscription=subscription,
                inbound=best_inbound,
                device_os=device_os,
                user_agent=user_agent,
                remark_override="⭐ Автовыбор",
            )
        )

    adfree_inbounds = _load_adfree_inbounds()
    adfree_best, _ = select_best_inbound(adfree_inbounds)
    if (
        adfree_best is not None
        and adfree_best.health_status != NodeInbound.HealthStatus.OFFLINE
    ):
        uris.append(
            build_inbound_uri(
                subscription=subscription,
                inbound=adfree_best,
                device_os=device_os,
                user_agent=user_agent,
                remark_override=ADFREE_PROFILE_NAME,
            )
        )

    for inbound in inbound_list:
        uris.append(
            build_inbound_uri(
                subscription=subscription,
                inbound=inbound,
                device_os=device_os,
                user_agent=user_agent,
            )
        )

    uris.extend(adfree_uris)
    uris.extend(public_uris)

    raw_text = "\n".join(uris)
    return base64.b64encode(raw_text.encode("utf-8")).decode("ascii")


def _inbound_to_xray_outbound(
    subscription: Subscription,
    inbound: NodeInbound,
    tag: str,
) -> dict | None:
    extra = inbound.extra_params or {}
    host = inbound.connect_host
    port = int(inbound.connect_port)

    if inbound.protocol == NodeInbound.Protocol.VLESS_REALITY:
        net_type = str(extra.get("type", "tcp") or "tcp").lower()
        flow = "" if net_type == "grpc" else str(extra.get("flow", "xtls-rprx-vision") or "").strip()
        user_obj = {"id": str(subscription.xray_uuid), "encryption": "none"}
        if flow:
            user_obj["flow"] = flow

        stream: dict = {
            "network": net_type,
            "security": "reality",
            "realitySettings": {
                "publicKey": str(extra.get("pbk", "")),
                "fingerprint": str(extra.get("fp", "chrome") or "chrome"),
                "serverName": str(extra.get("sni", "")),
                "shortId": str(extra.get("sid", "")),
                "spiderX": str(extra.get("spx", "/") or "/"),
            },
        }
        if net_type == "grpc":
            grpc_settings: dict = {"serviceName": str(extra.get("service_name", "") or "")}
            if extra.get("multi_mode"):
                grpc_settings["multiMode"] = True
            if extra.get("authority"):
                grpc_settings["authority"] = str(extra.get("authority"))
            stream["grpcSettings"] = grpc_settings

        return {
            "tag": tag,
            "protocol": "vless",
            "settings": {"vnext": [{"address": host, "port": port, "users": [user_obj]}]},
            "streamSettings": stream,
        }

    if inbound.protocol == NodeInbound.Protocol.VLESS_WS:
        ws_host = str(extra.get("host") or extra.get("sni") or host)
        sni = str(extra.get("sni") or ws_host)
        security = str(extra.get("security", "tls") or "tls")
        alpn_str = str(extra.get("alpn", "http/1.1") or "http/1.1")
        alpn_list = [x.strip() for x in alpn_str.split(",") if x.strip()]

        stream = {
            "network": "ws",
            "security": security,
            "wsSettings": {
                "path": str(extra.get("path", "/") or "/"),
                "host": ws_host,
            },
        }
        if security == "tls":
            stream["tlsSettings"] = {
                "serverName": sni,
                "fingerprint": str(extra.get("fp", "chrome") or "chrome"),
                "alpn": alpn_list or ["http/1.1"],
            }
        return {
            "tag": tag,
            "protocol": "vless",
            "settings": {
                "vnext": [
                    {
                        "address": host,
                        "port": port,
                        "users": [{"id": str(subscription.xray_uuid), "encryption": "none"}],
                    }
                ]
            },
            "streamSettings": stream,
        }

    if inbound.protocol == NodeInbound.Protocol.HYSTERIA2:
        alpn_str = str(extra.get("alpn", "h3") or "h3")
        alpn_list = [x.strip() for x in alpn_str.split(",") if x.strip()] or ["h3"]
        tls_settings: dict = {
            "alpn": alpn_list,
        }
        sni = str(extra.get("sni", "") or "").strip()
        if sni:
            tls_settings["serverName"] = sni
        pin_hex = _normalize_pin_sha256(str(extra.get("pin_sha256", "") or ""))
        if pin_hex:
            tls_settings["pinnedPeerCertSha256"] = pin_hex

        stream = {
            "network": "hysteria",
            "security": "tls",
            "tlsSettings": tls_settings,
            "hysteriaSettings": {
                "version": 2,
                "auth": str(subscription.xray_uuid),
            },
        }
        obfs = str(extra.get("obfs", "") or "").strip()
        obfs_pwd = str(extra.get("obfs_password", "") or "").strip()
        if obfs == "salamander" and obfs_pwd:
            stream["finalmask"] = {
                "udp": [{"type": "salamander", "settings": {"password": obfs_pwd}}]
            }

        return {
            "tag": tag,
            "protocol": "hysteria",
            "settings": {"version": 2, "address": host, "port": port},
            "streamSettings": stream,
        }

    return None


def _uri_to_xray_outbound(uri: str, tag: str) -> dict | None:
    parsed = urlparse(uri.strip())
    scheme = parsed.scheme.lower()
    host = parsed.hostname
    port = parsed.port
    if not host or not port:
        return None

    params = parse_qs(parsed.query, keep_blank_values=True)

    def q(name: str, default: str = "") -> str:
        vals = params.get(name)
        return unquote(vals[0]) if vals else default

    if scheme == "vless":
        uuid_str = unquote(parsed.username or "")
        if not uuid_str:
            return None
        net_type = q("type", "tcp").lower() or "tcp"
        security = q("security", "none").lower() or "none"
        flow = "" if net_type == "grpc" else q("flow", "").strip()
        encryption = q("encryption", "none") or "none"

        user_obj = {"id": uuid_str, "encryption": encryption}
        if flow:
            user_obj["flow"] = flow

        stream: dict = {"network": net_type, "security": security}
        if security == "reality":
            stream["realitySettings"] = {
                "publicKey": q("pbk"),
                "fingerprint": q("fp", "chrome") or "chrome",
                "serverName": q("sni"),
                "shortId": q("sid"),
                "spiderX": q("spx", "/") or "/",
            }
        elif security == "tls":
            alpn_raw = q("alpn")
            tls_settings: dict = {}
            if q("sni"):
                tls_settings["serverName"] = q("sni")
            if q("fp"):
                tls_settings["fingerprint"] = q("fp")
            if alpn_raw:
                tls_settings["alpn"] = [x.strip() for x in alpn_raw.split(",") if x.strip()]
            stream["tlsSettings"] = tls_settings

        if net_type == "ws":
            ws_settings: dict = {"path": q("path", "/") or "/"}
            ws_host = q("host") or q("sni")
            if ws_host:
                ws_settings["host"] = ws_host
            stream["wsSettings"] = ws_settings
        elif net_type == "grpc":
            grpc_settings: dict = {}
            if q("serviceName"):
                grpc_settings["serviceName"] = q("serviceName")
            if q("mode"):
                grpc_settings["multiMode"] = q("mode") == "multi"
            if q("authority"):
                grpc_settings["authority"] = q("authority")
            stream["grpcSettings"] = grpc_settings

        return {
            "tag": tag,
            "protocol": "vless",
            "settings": {"vnext": [{"address": host, "port": int(port), "users": [user_obj]}]},
            "streamSettings": stream,
        }

    if scheme in ("hy2", "hysteria2"):
        user_part = unquote(parsed.username or "")
        pass_part = unquote(parsed.password or "")
        auth = f"{user_part}:{pass_part}" if pass_part else user_part
        if not auth:
            return None

        alpn_raw = q("alpn", "h3")
        alpn_list = [x.strip() for x in alpn_raw.split(",") if x.strip()] or ["h3"]
        tls_settings = {
            "alpn": alpn_list,
        }
        if q("sni"):
            tls_settings["serverName"] = q("sni")
        pin_hex = _normalize_pin_sha256(q("pinSHA256") or q("pinsha256"))
        if pin_hex:
            tls_settings["pinnedPeerCertSha256"] = pin_hex

        stream = {
            "network": "hysteria",
            "security": "tls",
            "tlsSettings": tls_settings,
            "hysteriaSettings": {"version": 2, "auth": auth},
        }
        if q("obfs") == "salamander" and q("obfs-password"):
            stream["finalmask"] = {
                "udp": [{"type": "salamander", "settings": {"password": q("obfs-password")}}]
            }

        return {
            "tag": tag,
            "protocol": "hysteria",
            "settings": {"version": 2, "address": host, "port": int(port)},
            "streamSettings": stream,
        }

    return None


def _trim_outbounds(outbounds: list[dict]) -> list[dict]:
    """
    Держим конфиг в бюджете клиента (iOS-расширение Happ падает по памяти на больших
    списках). Свои серверы (prem-) не выбрасываем никогда, режем только публичные.
    """
    if len(outbounds) <= MAX_OUTBOUNDS_PER_CONFIG:
        return outbounds
    prem = [o for o in outbounds if o.get("tag", "").startswith("prem-")]
    public = [o for o in outbounds if not o.get("tag", "").startswith("prem-")]
    room = max(0, MAX_OUTBOUNDS_PER_CONFIG - len(prem))
    return prem + public[:room]


def _pick_balancer_selector(outbounds: list[dict]) -> tuple[list[str], str]:
    """
    Наши серверы всегда первичны: balancer смотрит только на prem-.
    Публичные остаются в конфиге как fallbackTag на случай, если все наши недоступны.
    """
    premium = [o for o in outbounds if o["tag"].startswith("prem-")]
    public = [o for o in outbounds if o["tag"].startswith("pub-")]
    if premium:
        fallback_tag = public[0]["tag"] if public else premium[0]["tag"]
        return ["prem-"], fallback_tag
    if public:
        return ["pub-"], public[0]["tag"]
    return [], outbounds[0]["tag"]


def _make_xray_group_config(
    remarks: str,
    outbounds: list[dict],
    *,
    local_direct: bool = True,
) -> dict:
    outbounds = _trim_outbounds(list(outbounds))
    config: dict = {
        "remarks": remarks,
        "log": {"loglevel": "warning"},
        "inbounds": [
            {
                "tag": "socks",
                "port": 10808,
                "listen": "127.0.0.1",
                "protocol": "socks",
                "settings": {"auth": "noauth", "udp": True},
                "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"]},
            }
        ],
        "outbounds": outbounds
        + [
            {"tag": "blocked", "protocol": "blackhole"},
            {"tag": "direct", "protocol": "freedom"},
        ],
    }

    if local_direct:
        config["dns"] = _build_client_dns()

    rules = _build_local_routing_rules() if local_direct else []
    # QUIC от Google (включая YouTube) плохо работает через Hysteria2:
    # режем UDP 443 к geoip:google, чтобы клиент ушел на TCP.
    rules.append(
        {
            "type": "field",
            "network": "udp",
            "port": "443",
            "ip": ["geoip:google"],
            "outboundTag": "blocked",
        }
    )

    if len(outbounds) >= 2:
        prefixes = [p for p in ("prem-", "pub-") if any(o["tag"].startswith(p) for o in outbounds)]
        selector, fallback_tag = _pick_balancer_selector(outbounds)
        config["burstObservatory"] = {
            "subjectSelector": prefixes,
            "pingConfig": {
                "destination": "https://cp.cloudflare.com/generate_204",
                "connectivity": "http://cp.cloudflare.com/generate_204",
                "interval": BURST_PING_INTERVAL,
                "sampling": BURST_PING_SAMPLING,
                "timeout": BURST_PING_TIMEOUT,
            },
        }
        rules.append(
            {
                "type": "field",
                "network": "tcp,udp",
                "balancerTag": "auto-balancer",
            }
        )
        config["routing"] = {
            "domainMatcher": "hybrid",
            "domainStrategy": "IPIfNonMatch",
            "balancers": [
                {
                    "tag": "auto-balancer",
                    "selector": selector,
                    "fallbackTag": fallback_tag,
                    "strategy": {
                        "type": "leastLoad",
                        "settings": {
                            "costs": [
                                {"regexp": False, "match": "prem-", "value": 0.05},
                                {"regexp": False, "match": "pub-", "value": 3.0},
                            ],
                            "expected": 1,
                            "maxRTT": LEAST_LOAD_MAX_RTT,
                            "tolerance": LEAST_LOAD_TOLERANCE,
                            "baselines": ["150ms", "350ms", "700ms"],
                        },
                    },
                }
            ],
            "rules": rules,
        }
    else:
        rules.append(
            {
                "type": "field",
                "network": "tcp,udp",
                "outboundTag": outbounds[0]["tag"],
            }
        )
        config["routing"] = {
            "domainMatcher": "hybrid",
            "domainStrategy": "IPIfNonMatch",
            "rules": rules,
        }

    return config


def build_xray_country_grouped_payload(
    subscription: Subscription,
    inbounds: Iterable[NodeInbound],
    public_items: Iterable[dict],
    adfree_public_uris: Iterable[str] = (),
) -> str:
    """
    Собирает массив Xray JSON для Happ / INCY:
    1) «⭐ Автовыбор»: balancer смотрит только на наш премиум (prem-), публичные
       лежат в конфиге как fallbackTag. Если наших живых нет — трафик уходит на публичные.
    2) Страны по порядку приоритета (NL -> DE -> SE -> FI -> LV -> остальные -> Прочие),
       внутри каждой страны то же правило: сначала лучший наш сервер, публичные — резерв.
    """
    adfree_uris = [u.strip() for u in adfree_public_uris if u and u.strip()]
    allowed = get_allowed_country_codes(MAX_SUBSCRIPTION_LOCATIONS)
    inbound_list = [
        inbound
        for inbound in inbounds
        if (inbound.node.country_code or "").upper().strip() in allowed
    ]
    pub_list = [
        item
        for item in public_items
        if (item.get("country_code") or "").upper().strip() in allowed
    ]

    # Сначала строим пулы по странам
    country_groups: dict[str, list[dict]] = {}

    # Порядок: живые и быстрые серверы первыми. Первый outbound становится fallbackTag,
    # поэтому пока balancer не набрал статистику, трафик идет через заведомо живой сервер.
    ordered_inbounds = sorted(
        inbound_list,
        key=lambda inb: _inbound_preference_key(inb),
    )
    prem_outbounds_all: list[dict] = []
    for idx, inb in enumerate(ordered_inbounds):
        cc = (inb.node.country_code or "").upper().strip() or "ZZ"
        out = _inbound_to_xray_outbound(subscription, inb, tag=f"prem-{idx}")
        if out is None:
            continue
        prem_outbounds_all.append(out)
        country_groups.setdefault(cc, []).append(
            _inbound_to_xray_outbound(subscription, inb, tag=f"prem-{len(country_groups.get(cc, []))}")
        )

    pub_outbounds_by_country: dict[str, list[dict]] = {}
    for item in pub_list:
        cc = (item.get("country_code") or "").upper().strip() or "ZZ"
        cur_list = country_groups.setdefault(cc, [])
        pub_idx = sum(1 for o in cur_list if o["tag"].startswith("pub-"))
        out = _uri_to_xray_outbound(item["uri"], tag=f"pub-{pub_idx}")
        if out is None:
            continue
        cur_list.append(out)
        pub_outbounds_by_country.setdefault(cc, []).append(out)

    configs: list[dict] = []

    # 1. Глобальный «⭐ Автовыбор»: наши премиум-ноды (до 10) — primary,
    #    публичные из топ-стран добираются как fallback до MAX_AUTO_OUTBOUNDS.
    auto_outbounds: list[dict] = []
    for i, out in enumerate(prem_outbounds_all[:10]):
        cloned = dict(out)
        cloned["tag"] = f"prem-{i}"
        auto_outbounds.append(cloned)

    sorted_country_codes = sorted(
        country_groups.keys(),
        key=lambda code: get_subscription_country_rank(code, MAX_SUBSCRIPTION_LOCATIONS),
    )

    pub_counter = 0
    round_idx = 0
    while len(auto_outbounds) < MAX_AUTO_OUTBOUNDS and round_idx < 3:
        added_any = False
        for cc in sorted_country_codes:
            if len(auto_outbounds) >= MAX_AUTO_OUTBOUNDS:
                break
            cc_pubs = pub_outbounds_by_country.get(cc) or []
            if round_idx < len(cc_pubs):
                cloned = dict(cc_pubs[round_idx])
                cloned["tag"] = f"pub-{pub_counter}"
                auto_outbounds.append(cloned)
                pub_counter += 1
                added_any = True
        if not added_any:
            break
        round_idx += 1

    if auto_outbounds:
        configs.append(_make_xray_group_config(remarks="⭐ Автовыбор", outbounds=auto_outbounds))

    # 2. «⭐ Без рекламы»: отдельный автовыбор только по отмеченным серверам.
    #    Эти серверы не обязаны входить в список локаций подписки.
    adfree_inbounds = sorted(
        _load_adfree_inbounds(),
        key=lambda inb: _inbound_preference_key(inb),
    )
    adfree_outbounds: list[dict] = []
    for idx, inbound in enumerate(adfree_inbounds[:MAX_AUTO_OUTBOUNDS]):
        outbound = _inbound_to_xray_outbound(
            subscription, inbound, tag=f"prem-{idx}"
        )
        if outbound is not None:
            adfree_outbounds.append(outbound)

    for idx, uri in enumerate(adfree_uris):
        if len(adfree_outbounds) >= MAX_AUTO_OUTBOUNDS:
            break
        outbound = _uri_to_xray_outbound(uri, tag=f"pub-ad-{idx}")
        if outbound is not None:
            adfree_outbounds.append(outbound)

    if adfree_outbounds:
        configs.append(
            _make_xray_group_config(
                remarks=ADFREE_PROFILE_NAME,
                outbounds=adfree_outbounds,
            )
        )

    # 3. Конфиги по странам: сначала страны, где есть наши серверы (их терять нельзя),
    #    затем публичные по приоритету, пока не упремся в бюджет профилей клиента.
    our_countries = {
        cc
        for cc, items in country_groups.items()
        if any(item.get("tag", "").startswith("prem-") for item in items)
    }
    config_order = sorted(
        (cc for cc in sorted_country_codes if country_groups[cc]),
        key=lambda cc: (
            0 if cc in our_countries else 1,
            get_subscription_country_rank(cc, MAX_SUBSCRIPTION_LOCATIONS),
        ),
    )

    budget = MAX_XRAY_CONFIGS - len(configs)
    for cc in config_order:
        if budget <= 0:
            break
        configs.append(
            _make_xray_group_config(
                remarks=get_location_display(cc, MAX_SUBSCRIPTION_LOCATIONS),
                outbounds=country_groups[cc],
            )
        )
        budget -= 1

    return json.dumps(configs, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Clash / Mihomo YAML (PrizrakBox, Clash Meta, ClashX Meta, Stash и т.п.)
# ---------------------------------------------------------------------------
#
# Вместо burstObservatory здесь используются proxy-groups url-test/fallback:
# mihomo реально делает HTTPS-запрос к CLASH_HEALTH_URL через каждый прокси и
# держит статистику задержек, после чего url-test выбирает лучший. RU-трафик
# уходит на DIRECT по geosite/category-ru + системному DNS, чтобы госуслуги,
# банки и локальные сервисы не ломались при включенном VPN.


def _yaml_quote(value: str) -> str:
    """Все строки в двойных кавычках: имена содержат emoji, пробелы и ':'."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _yaml_key(key: str) -> str:
    # Ключи вроде geosite:category-ru требуют кавычек, иначе YAML их не прочтет.
    if re.fullmatch(r"[A-Za-z0-9_./-]+", key):
        return key
    return _yaml_quote(key)


def _yaml_scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return _yaml_quote(str(value))


def _dump_yaml(obj, indent: int = 0) -> list[str]:
    """Минимальный безопасный эмиттер: без внешней зависимости от PyYAML."""
    pad = " " * indent
    lines: list[str] = []

    if isinstance(obj, dict):
        for key, value in obj.items():
            k = _yaml_key(str(key))
            if isinstance(value, (dict, list)) and value:
                lines.append(f"{pad}{k}:")
                lines.extend(_dump_yaml(value, indent + 2))
            elif isinstance(value, dict):
                lines.append(f"{pad}{k}: {{}}")
            elif isinstance(value, list):
                lines.append(f"{pad}{k}: []")
            else:
                lines.append(f"{pad}{k}: {_yaml_scalar(value)}")
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, dict) and item:
                child = _dump_yaml(item, indent + 2)
                first = child[0][indent + 2 :]
                lines.append(f"{pad}- {first}")
                lines.extend(child[1:])
            elif isinstance(item, dict):
                lines.append(f"{pad}- {{}}")
            else:
                lines.append(f"{pad}- {_yaml_scalar(item)}")

    return lines


def _clash_proxy_common(name: str, proxy_type: str, host: str, port: int) -> dict:
    return {"name": name, "type": proxy_type, "server": host, "port": int(port)}


def _inbound_to_clash_proxy(
    subscription: Subscription,
    inbound: NodeInbound,
    name: str,
) -> dict | None:
    extra = inbound.extra_params or {}
    host = str(inbound.connect_host)
    port = int(inbound.connect_port)
    uuid_str = str(subscription.xray_uuid)

    if inbound.protocol == NodeInbound.Protocol.VLESS_REALITY:
        net_type = str(extra.get("type", "tcp") or "tcp").lower()
        proxy = _clash_proxy_common(name, "vless", host, port)
        proxy.update(
            {
                "uuid": uuid_str,
                "network": net_type,
                "tls": True,
            }
        )
        sni = str(extra.get("sni", "") or "").strip()
        if sni:
            proxy["servername"] = sni

        reality: dict = {}
        pbk = str(extra.get("pbk", "") or "").strip()
        sid = str(extra.get("sid", "") or "").strip()
        if pbk:
            reality["public-key"] = pbk
        if sid:
            reality["short-id"] = sid
        if reality:
            proxy["reality-opts"] = reality

        fp = str(extra.get("fp", "chrome") or "chrome").strip()
        if fp:
            proxy["client-fingerprint"] = fp

        if net_type == "grpc":
            grpc: dict = {}
            service_name = str(extra.get("service_name", "") or "").strip()
            if service_name:
                grpc["grpc-service-name"] = service_name
            if grpc:
                proxy["grpc-opts"] = grpc
        else:
            flow = str(extra.get("flow", "") or "").strip()
            if flow:
                proxy["flow"] = flow
        return proxy

    if inbound.protocol == NodeInbound.Protocol.VLESS_WS:
        ws_host = str(extra.get("host") or extra.get("sni") or host).strip()
        security = str(extra.get("security", "tls") or "tls").lower()
        proxy = _clash_proxy_common(name, "vless", host, port)
        proxy.update(
            {
                "uuid": uuid_str,
                "network": "ws",
                "tls": security == "tls",
                "ws-opts": {
                    "path": str(extra.get("path", "/") or "/"),
                    "headers": {"host": ws_host},
                },
            }
        )
        if security == "tls":
            sni = str(extra.get("sni") or ws_host).strip()
            if sni:
                proxy["servername"] = sni
            fp = str(extra.get("fp", "chrome") or "chrome").strip()
            if fp:
                proxy["client-fingerprint"] = fp
            alpn_str = str(extra.get("alpn", "") or "")
            alpn = [x.strip() for x in alpn_str.split(",") if x.strip()]
            if alpn:
                proxy["alpn"] = alpn
        return proxy

    if inbound.protocol == NodeInbound.Protocol.HYSTERIA2:
        proxy = _clash_proxy_common(name, "hysteria2", host, port)
        proxy["password"] = uuid_str

        sni = str(extra.get("sni", "") or "").strip()
        if sni:
            proxy["sni"] = sni

        alpn_str = str(extra.get("alpn", "h3") or "h3")
        alpn = [x.strip() for x in alpn_str.split(",") if x.strip()] or ["h3"]
        proxy["alpn"] = alpn

        if extra.get("insecure"):
            proxy["skip-cert-verify"] = True

        pin_hex = _normalize_pin_sha256(str(extra.get("pin_sha256", "") or "")).replace(":", "")
        if pin_hex:
            # mihomo ожидает hex-отпечаток SHA-256 без двоеточий.
            proxy["fingerprint"] = pin_hex

        obfs = str(extra.get("obfs", "") or "").strip()
        obfs_pwd = str(extra.get("obfs_password", "") or "").strip()
        if obfs and obfs_pwd:
            proxy["obfs"] = obfs
            proxy["obfs-password"] = obfs_pwd

        mport = str(extra.get("mport", "") or "").strip()
        if mport:
            proxy["ports"] = mport
        return proxy

    return None


def _uri_to_clash_proxy(uri: str, name: str) -> dict | None:
    parsed = urlparse(uri.strip())
    scheme = parsed.scheme.lower()
    host = parsed.hostname
    port = parsed.port
    if not host or not port:
        return None

    params = parse_qs(parsed.query, keep_blank_values=True)

    def q(param: str, default: str = "") -> str:
        vals = params.get(param)
        return unquote(vals[0]) if vals else default

    if scheme == "vless":
        uuid_str = unquote(parsed.username or "")
        if not uuid_str:
            return None
        net_type = q("type", "tcp").lower() or "tcp"
        security = q("security", "none").lower() or "none"
        proxy = _clash_proxy_common(name, "vless", host, port)
        proxy.update({"uuid": uuid_str, "network": net_type, "tls": security in ("tls", "reality")})

        if security == "reality":
            reality: dict = {}
            if q("pbk"):
                reality["public-key"] = q("pbk")
            if q("sid"):
                reality["short-id"] = q("sid")
            if reality:
                proxy["reality-opts"] = reality
            if q("fp"):
                proxy["client-fingerprint"] = q("fp", "chrome") or "chrome"
        elif security == "tls":
            if q("sni"):
                proxy["servername"] = q("sni")
            if q("insecure") in ("1", "true") or q("allowInsecure") in ("1", "true"):
                proxy["skip-cert-verify"] = True
            if q("fp"):
                proxy["client-fingerprint"] = q("fp")
            alpn = [x.strip() for x in q("alpn").split(",") if x.strip()]
            if alpn:
                proxy["alpn"] = alpn

        if net_type == "ws":
            ws_opts: dict = {"path": q("path", "/") or "/"}
            ws_host = q("host") or q("sni")
            if ws_host:
                ws_opts["headers"] = {"host": ws_host}
            proxy["ws-opts"] = ws_opts
        elif net_type == "grpc":
            grpc: dict = {}
            if q("serviceName"):
                grpc["grpc-service-name"] = q("serviceName")
            if grpc:
                proxy["grpc-opts"] = grpc

        flow = q("flow").strip()
        if flow and security == "reality" and net_type != "grpc":
            proxy["flow"] = flow
        return proxy

    if scheme in ("hy2", "hysteria2"):
        user_part = unquote(parsed.username or "")
        pass_part = unquote(parsed.password or "")
        auth = f"{user_part}:{pass_part}" if pass_part else user_part
        if not auth:
            return None

        proxy = _clash_proxy_common(name, "hysteria2", host, port)
        proxy["password"] = auth
        alpn = [x.strip() for x in q("alpn", "h3").split(",") if x.strip()] or ["h3"]
        proxy["alpn"] = alpn
        if q("sni"):
            proxy["sni"] = q("sni")
        if q("insecure") in ("1", "true", "yes"):
            proxy["skip-cert-verify"] = True
        pin_hex = _normalize_pin_sha256(q("pinSHA256") or q("pinsha256")).replace(":", "")
        if pin_hex:
            proxy["fingerprint"] = pin_hex
        if q("obfs") == "salamander" and q("obfs-password"):
            proxy["obfs"] = "salamander"
            proxy["obfs-password"] = q("obfs-password")
        if q("mport"):
            proxy["ports"] = q("mport")
        return proxy

    return None


def _build_clash_rules(local_direct: bool = True) -> list[str]:
    rules: list[str] = []
    if local_direct:
        # geosite:category-ru покрывает российские домены целиком — госуслуги,
        # банки, маркетплейсы и т.п. идут мимо туннеля.
        rules.append("GEOSITE,category-ru,DIRECT")
        rules.append("GEOIP,private,DIRECT,no-resolve")
        rules.extend(
            f"IP-CIDR,{cidr},DIRECT,no-resolve"
            for cidr in (*LOCAL_ROUTE_IPS, *LOCAL_SERVICE_IPS)
        )
        rules.extend(
            f"DST-PORT,{port},DIRECT" for port in LOCAL_DIRECT_PORTS.split(",") if port
        )
    rules.append("AND,((NETWORK,UDP),(DST-PORT,443),(GEOIP,google)),REJECT")
    rules.append(f"MATCH,{CLASH_AUTO_GROUP}")
    return rules


def build_clash_yaml_payload(
    subscription: Subscription,
    inbounds: Iterable[NodeInbound],
    extra_uris: Iterable[str] = (),
    local_direct: bool = True,
    adfree_public_uris: Iterable[str] = (),
) -> str:
    """
    Один Clash/Mihomo YAML с proxy-groups url-test + fallback вместо burstObservatory.
    Наши серверы собраны в отдельную группу «⭐ Linkori» и всегда выбираются первыми;
    публичные — в «Публичные» и используются только как резерв.
    """
    allowed = get_allowed_country_codes(MAX_SUBSCRIPTION_LOCATIONS)
    inbound_list = [
        inbound
        for inbound in inbounds
        if (inbound.node.country_code or "").upper().strip() in allowed
    ]
    ordered = sorted(
        inbound_list,
        key=lambda inb: _inbound_preference_key(inb),
    )

    adfree_inbounds = sorted(
        _load_adfree_inbounds(),
        key=lambda inb: _inbound_preference_key(inb),
    )
    adfree_public = [u.strip() for u in adfree_public_uris if u and u.strip()]
    adfree_ids = {inbound.node_id for inbound in adfree_inbounds}
    proxies: list[dict] = []
    used_names: set[str] = set()
    added_inbound_ids: set[int] = set()
    premium_names: list[str] = []
    public_names: list[str] = []
    adfree_names: list[str] = []

    def add_proxy(proxy: dict | None) -> str | None:
        if proxy is None:
            return None
        name = proxy["name"]
        if name in used_names:
            suffix = 2
            while f"{name} #{suffix}" in used_names:
                suffix += 1
            proxy["name"] = f"{name} #{suffix}"
        used_names.add(proxy["name"])
        proxies.append(proxy)
        return proxy["name"]

    for inbound in ordered:
        if len(proxies) >= MAX_CLASH_PROXIES:
            break
        name = add_proxy(_inbound_to_clash_proxy(subscription, inbound, _build_label(inbound)))
        if name:
            premium_names.append(name)
            added_inbound_ids.add(inbound.id)
            if inbound.node_id in adfree_ids:
                adfree_names.append(name)

    # Серверы без рекламы из стран вне списка локаций: добавляем только в
    # отдельную группу, чтобы они не расширяли обычный набор стран.
    for inbound in adfree_inbounds:
        if inbound.id in added_inbound_ids:
            continue
        if len(proxies) >= MAX_CLASH_PROXIES:
            break
        name = add_proxy(_inbound_to_clash_proxy(subscription, inbound, _build_label(inbound)))
        if name:
            adfree_names.append(name)

    for index, uri in enumerate(adfree_public, start=1):
        if len(proxies) >= MAX_CLASH_PROXIES:
            break
        name = uri_display_name(uri) or f"AD Public {index}"
        name = add_proxy(_uri_to_clash_proxy(uri, name))
        if name:
            adfree_names.append(name)

    for uri in extra_uris:
        if len(proxies) >= MAX_CLASH_PROXIES:
            break
        name = add_proxy(_uri_to_clash_proxy(uri, f"Pub {len(proxies) + 1}"))
        if name:
            public_names.append(name)

    proxy_names = [p["name"] for p in proxies]
    groups: list[dict] = []
    if premium_names:
        groups.append(
            {
                "name": CLASH_PREMIUM_GROUP,
                "type": "url-test",
                "proxies": premium_names,
                "url": CLASH_HEALTH_URL,
                "interval": CLASH_HEALTH_INTERVAL,
                "tolerance": CLASH_HEALTH_TOLERANCE,
            }
        )
    if public_names:
        groups.append(
            {
                "name": CLASH_PUBLIC_GROUP,
                "type": "url-test",
                "proxies": public_names,
                "url": CLASH_HEALTH_URL,
                "interval": CLASH_HEALTH_INTERVAL,
                "tolerance": CLASH_HEALTH_TOLERANCE,
            }
        )

    if premium_names and public_names:
        groups.append(
            {
                "name": CLASH_AUTO_GROUP,
                "type": "fallback",
                "proxies": [CLASH_PREMIUM_GROUP, CLASH_PUBLIC_GROUP],
                "url": CLASH_HEALTH_URL,
                "interval": CLASH_HEALTH_INTERVAL,
            }
        )
        groups.append(
            {
                "name": "Резерв",
                "type": "fallback",
                "proxies": [CLASH_PUBLIC_GROUP, CLASH_PREMIUM_GROUP],
                "url": CLASH_HEALTH_URL,
                "interval": CLASH_HEALTH_INTERVAL,
            }
        )
    elif premium_names:
        groups.append(
            {
                "name": CLASH_AUTO_GROUP,
                "type": "fallback",
                "proxies": [CLASH_PREMIUM_GROUP],
                "url": CLASH_HEALTH_URL,
                "interval": CLASH_HEALTH_INTERVAL,
            }
        )
        groups.append(
            {
                "name": "Резерв",
                "type": "fallback",
                "proxies": [CLASH_PREMIUM_GROUP],
                "url": CLASH_HEALTH_URL,
                "interval": CLASH_HEALTH_INTERVAL,
            }
        )
    elif public_names:
        groups.append(
            {
                "name": CLASH_AUTO_GROUP,
                "type": "url-test",
                "proxies": public_names,
                "url": CLASH_HEALTH_URL,
                "interval": CLASH_HEALTH_INTERVAL,
                "tolerance": CLASH_HEALTH_TOLERANCE,
            }
        )
        groups.append(
            {
                "name": "Резерв",
                "type": "fallback",
                "proxies": public_names,
                "url": CLASH_HEALTH_URL,
                "interval": CLASH_HEALTH_INTERVAL,
            }
        )

    if adfree_names:
        groups.append(
            {
                "name": CLASH_ADFREE_GROUP,
                "type": "url-test",
                "proxies": adfree_names,
                "url": CLASH_HEALTH_URL,
                "interval": CLASH_HEALTH_INTERVAL,
                "tolerance": CLASH_HEALTH_TOLERANCE,
            }
        )

    group_order = {
        CLASH_PREMIUM_GROUP: 0,
        CLASH_PUBLIC_GROUP: 1,
        CLASH_AUTO_GROUP: 2,
        CLASH_ADFREE_GROUP: 3,
        "Резерв": 4,
    }
    groups.sort(key=lambda group: group_order.get(group["name"], 99))

    config: dict = {"mode": "rule"}
    if local_direct:
        config["dns"] = {
            "enable": True,
            "ipv6": False,
            "enhanced-mode": "redir-host",
            "default-nameserver": ["system", "77.88.8.8", "1.1.1.1"],
            "proxy-server-nameserver": [
                "https://1.1.1.1/dns-query",
                "https://8.8.8.8/dns-query",
            ],
            "nameserver": [
                "https://1.1.1.1/dns-query",
                "https://8.8.8.8/dns-query",
            ],
            "nameserver-policy": {
                "geosite:category-ru": "system",
                "geosite:private": "system",
            },
        }
    rules = _build_clash_rules(local_direct=local_direct)
    if not proxy_names:
        # Не ссылаемся на несуществующую группу, если живых нод нет вообще.
        rules = [r for r in rules if not r.startswith("MATCH,")] + ["MATCH,DIRECT"]

    config["proxies"] = proxies
    config["proxy-groups"] = groups
    config["rules"] = rules

    header = "# Linkori — Clash/Mihomo subscription"
    return "\n".join([header, *_dump_yaml(config)]) + "\n"


PROTOCOL_SHORT_LABELS = {
    NodeInbound.Protocol.VLESS_REALITY: "Reality",
    NodeInbound.Protocol.VLESS_WS: "WS",
    NodeInbound.Protocol.HYSTERIA2: "Hy2",
}


def _flat_remark(inbound: NodeInbound) -> str:
    proto = PROTOCOL_SHORT_LABELS.get(inbound.protocol, inbound.protocol)
    return f"{_build_label(inbound)} · {proto} · {inbound.connect_host}:{inbound.connect_port}"


def build_xray_flat_payload(items: Iterable[tuple[NodeInbound, str]]) -> str:
    """
    Плоский список Xray JSON для админской/тестовой подписки: один конфиг на один инбаунд,
    без balancer и без observatory. Клиент проверяет и подключает сервер напрямую,
    поэтому такой список показывает реальное состояние серверов, а не работу balancer.

    items: пары (инбаунд, Xray UUID). В админской подписке используется probe-клиент ноды.
    """
    configs: list[dict] = []
    for inbound, xray_uuid in items:
        target = SimpleNamespace(xray_uuid=xray_uuid)
        outbound = _inbound_to_xray_outbound(target, inbound, tag="proxy")
        if outbound is None:
            continue
        configs.append(
            _make_xray_group_config(
                remarks=_flat_remark(inbound),
                outbounds=[outbound],
                local_direct=False,
            )
        )
    return json.dumps(configs, ensure_ascii=False)


EXPIRED_PROFILE_NAME = "Продлите подписку"
EXPIRED_SERVER_NAME = "Продлите подписку, чтобы вернуть токен"
EXPIRED_DUMMY_UUID = "11111111-1111-1111-1111-111111111111"


def _expired_xray_outbound() -> dict:
    return {
        "tag": EXPIRED_SERVER_NAME,
        "protocol": "vless",
        "settings": {
            "vnext": [
                {
                    "address": "127.0.0.1",
                    "port": 1,
                    "users": [
                        {
                            "id": EXPIRED_DUMMY_UUID,
                            "encryption": "none",
                        }
                    ],
                }
            ]
        },
        "streamSettings": {"network": "tcp"},
    }


def build_expired_xray_payload() -> str:
    config = _make_xray_group_config(
        remarks=EXPIRED_PROFILE_NAME,
        outbounds=[_expired_xray_outbound()],
    )
    return json.dumps([config], ensure_ascii=False)


def build_expired_clash_payload() -> str:
    proxy = {
        "name": EXPIRED_SERVER_NAME,
        "type": "vless",
        "server": "127.0.0.1",
        "port": 1,
        "uuid": EXPIRED_DUMMY_UUID,
        "network": "tcp",
        "udp": False,
        "tls": False,
    }
    group = {
        "name": EXPIRED_PROFILE_NAME,
        "type": "select",
        "proxies": [EXPIRED_SERVER_NAME],
    }
    config = {
        "mode": "rule",
        "proxies": [proxy],
        "proxy-groups": [group],
        "rules": [f"MATCH,{EXPIRED_PROFILE_NAME}"],
    }
    return "\n".join(["# Linkori — доступ закончился", *_dump_yaml(config)]) + "\n"


def build_expired_subscription_payload() -> str:
    uri = (
        f"vless://{EXPIRED_DUMMY_UUID}@127.0.0.1:1"
        "?encryption=none&type=tcp&security=none"
        f"#{quote(EXPIRED_SERVER_NAME)}"
    )
    return base64.b64encode(uri.encode("utf-8")).decode("ascii")