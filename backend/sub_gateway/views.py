import base64
import logging
import re
import secrets
from collections import Counter
from types import SimpleNamespace
from urllib.parse import urlparse

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views import View

from billing.adfree import public_uri_is_adfree
from billing.models import Subscription, SubscriptionDevice
from billing.subscription_locations import (
    MAX_SUBSCRIPTION_LOCATIONS,
    get_allowed_country_codes,
    get_location_map,
    get_location_max_public,
    get_subscription_country_rank,
)
from nodes.models import NodeInbound
from probes.country_utils import (
    detect_country_code,
    extract_origin_bucket,
)
from probes.models import WorkingPublicConfig

from .uri_builder import (
    MAX_AUTO_OUTBOUNDS,
    MAX_CLASH_PROXIES,
    build_clash_yaml_payload,
    build_expired_clash_payload,
    build_expired_subscription_payload,
    build_expired_xray_payload,
    build_inbound_uri,
    build_subscription_payload,
    build_xray_country_grouped_payload,
    build_xray_flat_payload,
)

logger = logging.getLogger(__name__)

HWID_REGEX = re.compile(r"^[a-zA-Z0-9=_-]{8,128}$")

MAX_ITEMS_GENERAL_SUB = 40
TAIL_EXTRA_COUNTRIES_COUNT = 5

# Hidify удален: подписка у него не работает (не шлет X-Hwid и не понимает наш формат).
# PrizrakBox — единственный из mihomo-семейства клиент, который официально шлет
# X-Hwid/X-Device-OS/X-Ver-OS/X-Device-Model и читает X-Hwid-* ответы сервера.
# Обычные Clash/ClashX/Mihomo не передают HWID, поэтому в список поддержки не добавляются.
DEEPLINK_SCHEMES = {
    "happ": ("Happ", "happ://add/{sub_url}"),
    "v2raytun": ("v2RayTun", "v2raytun://import/{sub_url}"),
    "incy": ("INCY", "incy://import/{sub_url}"),
    "prizrakbox": ("PrizrakBox", "prizrak-box://install-config?url={sub_url}"),
}


def get_client_ip(request) -> str | None:
    x_real_ip = request.headers.get("X-Real-IP", "").strip()
    if x_real_ip:
        return x_real_ip
    x_forwarded_for = request.headers.get("X-Forwarded-For", "").strip()
    if x_forwarded_for:
        return x_forwarded_for.split(",", 1)[0].strip()
    return request.META.get("REMOTE_ADDR")


def is_browser_request(request) -> bool:
    if request.headers.get("x-hwid"):
        return False
    sec_fetch_dest = request.headers.get("Sec-Fetch-Dest", "").lower()
    accept = request.headers.get("Accept", "").lower()
    if sec_fetch_dest == "document":
        return True
    if "text/html" in accept and "application/xhtml+xml" in accept:
        return True
    if accept.startswith("text/html"):
        return True
    return False


def is_xray_json_client(request, user_agent: str) -> bool:
    fmt = request.GET.get("format", "").lower().strip()
    if fmt == "uri":
        return False
    if fmt in ("xray", "json"):
        return True
    ua = user_agent.lower()
    return "happ" in ua or "incy" in ua


def is_clash_yaml_client(request, user_agent: str) -> bool:
    """PrizrakBox и другие mihomo-совместимые клиенты получают YAML вместо base64 URI."""
    fmt = request.GET.get("format", "").lower().strip()
    if fmt in ("clash", "yaml", "yml", "mihomo"):
        return True
    if fmt in ("uri", "xray", "json"):
        return False
    ua = user_agent.lower()
    return any(marker in ua for marker in ("prizrak", "mihomo", "clash", "stash"))


def build_subscription_headers(subscription: Subscription) -> dict[str, str]:
    title = settings.SUB_PROFILE_TITLE
    title_b64 = base64.b64encode(title.encode("utf-8")).decode("ascii")
    expire_ts = int(subscription.expires_at.timestamp())
    userinfo = (
        f"upload=0; download={subscription.traffic_used_bytes}; "
        f"total={subscription.traffic_limit_bytes}; expire={expire_ts}"
    )

    headers = {
        "profile-title": f"base64:{title_b64}",
        "profile-update-interval": str(settings.SUB_UPDATE_INTERVAL_HOURS),
        "subscription-userinfo": userinfo,
        "content-disposition": 'attachment; filename="linkori"',
        "support-url": settings.SUB_SUPPORT_URL,
        "profile-web-page-url": settings.SUB_WEB_URL,
        "x-hwid-active": "true",
    }

    user = subscription.user
    if user.telegram_username and user.telegram_username != str(user.telegram_id):
        user_label = f"@{user.telegram_username}"
    elif user.telegram_id:
        user_label = f"tg:{user.telegram_id}"
    elif user.email:
        user_label = user.email
    else:
        user_label = str(user.id)

    base_announce = getattr(settings, "SUB_ANNOUNCE_TEXT", "").strip()
    announce_text = f"{base_announce}\nID: {user_label}" if base_announce else f"ID: {user_label}"
    announce_text = announce_text[:195]
    announce_b64 = base64.b64encode(announce_text.encode("utf-8")).decode("ascii")
    headers["announce"] = f"base64:{announce_b64}"

    announce_url = getattr(settings, "SUB_ANNOUNCE_URL", "").strip()
    if announce_url:
        headers["announce-url"] = announce_url

    return headers


def is_admin_test_token(sub_token: str) -> bool:
    """
    Токен админской/тестовой подписки. Задается в .env как SUB_ADMIN_TOKEN.
    Пока переменная пустая, режим полностью выключен.
    """
    expected = str(getattr(settings, "SUB_ADMIN_TOKEN", "") or "").strip()
    if not expected:
        return False
    return secrets.compare_digest((sub_token or "").strip(), expected)


def resolve_probe_xray_uuid(inbound: NodeInbound) -> str:
    """UUID сервисного клиента ноды (linkori_probe_admin) — тот же, которым ходят probes."""
    extra = inbound.extra_params or {}
    node_uuid = str(inbound.node.probe_xray_uuid or "").strip()
    fallback = str(getattr(settings, "PROBE_XRAY_UUID", "") or "").strip()
    return str(extra.get("probe_xray_uuid") or node_uuid or fallback or "").strip()


def build_admin_test_headers() -> dict[str, str]:
    title = f"{settings.SUB_PROFILE_TITLE} TEST"
    title_b64 = base64.b64encode(title.encode("utf-8")).decode("ascii")
    return {
        "profile-title": f"base64:{title_b64}",
        "profile-update-interval": "1",
        "subscription-userinfo": "upload=0; download=0; total=0; expire=0",
        "content-disposition": 'attachment; filename="linkori-test"',
        "support-url": settings.SUB_SUPPORT_URL,
        "profile-web-page-url": settings.SUB_WEB_URL,
    }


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


def _select_live_inbounds(apply_location_filter: bool = True) -> list[NodeInbound]:
    allowed = get_allowed_country_codes(MAX_SUBSCRIPTION_LOCATIONS)
    inbounds = [
        inbound
        for inbound in NodeInbound.objects.select_related("node").filter(
            is_enabled=True,
            node__is_enabled=True,
        )
        if not apply_location_filter
        or (inbound.node.country_code or "").upper().strip() in allowed
    ]

    def inbound_sort_key(inb: NodeInbound):
        tier, c_prio, c_code = get_subscription_country_rank(inb.node.country_code)
        lat = inb.last_latency_ms
        return (
            tier,
            c_prio,
            c_code,
            inb.node.priority,
            lat if lat is not None else 10**9,
            inb.id,
        )

    inbounds.sort(key=inbound_sort_key)
    return inbounds


def _pick_diverse(
    items: list[dict],
    limit: int,
    prefer_distinct_tiers: bool = False,
) -> tuple[list[dict], list[dict]]:
    if limit <= 0 or not items:
        return [], list(items)

    remaining = list(items)
    chosen_list: list[dict] = []
    origin_counts: Counter[str] = Counter()
    proto_counts: Counter[str] = Counter()
    country_counts: Counter[str] = Counter()
    tier_counts: Counter[int] = Counter()

    while remaining and len(chosen_list) < limit:
        best_idx = 0
        best_score = None
        for idx, item in enumerate(remaining):
            is_unknown_country = 1 if item["country_code"] == "ZZ" else 0
            if prefer_distinct_tiers:
                score = (
                    is_unknown_country,
                    country_counts[item["country_code"]],
                    tier_counts[item["tier"]],
                    origin_counts[item["origin"]],
                    proto_counts[item["proto"]],
                    item["latency"],
                    item["id"],
                )
            else:
                score = (
                    is_unknown_country,
                    country_counts[item["country_code"]],
                    origin_counts[item["origin"]],
                    proto_counts[item["proto"]],
                    item["country_prio"],
                    item["latency"],
                    item["id"],
                )
            if best_score is None or score < best_score:
                best_score = score
                best_idx = idx

        chosen = remaining.pop(best_idx)
        chosen_list.append(chosen)
        origin_counts[chosen["origin"]] += 1
        proto_counts[chosen["proto"]] += 1
        country_counts[chosen["country_code"]] += 1
        tier_counts[chosen["tier"]] += 1

    return chosen_list, remaining


def _get_public_candidates() -> list[dict]:
    own_endpoint_keys: set[tuple[str, str, int]] = set()
    for inb in NodeInbound.objects.select_related("node").filter(
        is_enabled=True,
        node__is_enabled=True,
    ):
        fam = _inbound_protocol_family(inb)
        own_endpoint_keys.add((fam, inb.connect_host.lower(), int(inb.connect_port)))
        own_endpoint_keys.add((fam, str(inb.node.ip_address).lower(), int(inb.connect_port)))
        node_domain = (inb.node.domain or "").strip().lower()
        if node_domain:
            own_endpoint_keys.add((fam, node_domain, int(inb.connect_port)))

    allowed = get_location_map(MAX_SUBSCRIPTION_LOCATIONS)
    qs = WorkingPublicConfig.objects.filter(is_active=True).order_by("id")

    candidates_by_hash: dict[str, dict] = {}
    for cfg in qs:
        if public_uri_is_adfree(cfg.uri, cfg.origin_source):
            continue

        parsed = urlparse(cfg.uri)
        if parsed.hostname and parsed.port:
            ep = (_uri_protocol_family(cfg.uri), parsed.hostname.lower(), int(parsed.port))
            if ep in own_endpoint_keys:
                continue

        cc = (cfg.country_code or "").upper().strip() or detect_country_code(cfg.uri)
        location = allowed.get(cc)
        if location is None or not location.get("allow_public"):
            continue
        tier, c_prio, c_code = get_subscription_country_rank(cc, MAX_SUBSCRIPTION_LOCATIONS)
        proto_fam = _uri_protocol_family(cfg.uri)
        origin_key = extract_origin_bucket(cfg.origin_source, cfg.uri)
        lat = cfg.latency_ms if cfg.latency_ms is not None else 10**9

        prev = candidates_by_hash.get(cfg.uri_hash)
        if prev is None or (origin_key != "unknown" and prev["origin"] == "unknown") or lat < prev["latency"]:
            candidates_by_hash[cfg.uri_hash] = {
                "id": cfg.id,
                "uri": cfg.uri,
                "tier": tier,
                "country_prio": c_prio,
                "country_code": c_code,
                "proto": proto_fam,
                "origin": origin_key,
                "latency": lat,
            }

    return list(candidates_by_hash.values())


def _select_adfree_public_uris(limit: int = MAX_AUTO_OUTBOUNDS) -> list[str]:
    if limit <= 0:
        return []

    result: list[str] = []
    seen: set[str] = set()
    for cfg in (
        WorkingPublicConfig.objects.filter(is_active=True)
        .order_by("latency_ms", "id")
    ):
        if not public_uri_is_adfree(cfg.uri, cfg.origin_source):
            continue
        if cfg.uri in seen:
            continue
        seen.add(cfg.uri)
        result.append(cfg.uri)
        if len(result) >= limit:
            break
    return result


def _select_grouped_public_items_for_xray() -> list[dict]:
    """
    Для Happ/INCY берем доступные страны из админки и до max_public
    разнообразных серверов (по протоколам и источникам) внутри каждой страны.
    """
    pool = _get_public_candidates()
    if not pool:
        return []

    by_country: dict[str, list[dict]] = {}
    for item in pool:
        by_country.setdefault(item["country_code"], []).append(item)

    result: list[dict] = []
    for cc in sorted(
        by_country.keys(),
        key=lambda code: get_subscription_country_rank(code, MAX_SUBSCRIPTION_LOCATIONS),
    ):
        limit = get_location_max_public(cc, MAX_SUBSCRIPTION_LOCATIONS)
        if limit <= 0:
            continue
        chosen, _ = _pick_diverse(
            by_country[cc],
            limit=limit,
            prefer_distinct_tiers=False,
        )
        chosen.sort(key=lambda x: (x["proto"], x["latency"], x["id"]))
        result.extend(chosen)
    return result


def _select_working_public_uris(quota: int) -> list[str]:
    if quota <= 0:
        return []

    pool = _get_public_candidates()
    if not pool:
        return []

    core_pool = [item for item in pool if item["tier"] == 0]
    extra_pool = [item for item in pool if item["tier"] > 0]

    desired_extra = min(
        TAIL_EXTRA_COUNTRIES_COUNT if quota >= 15 else max(1, quota // 3),
        len(extra_pool),
    )
    extra_selected, extra_leftover = _pick_diverse(
        extra_pool,
        limit=desired_extra,
        prefer_distinct_tiers=True,
    )

    core_quota = max(0, quota - len(extra_selected))
    core_selected, _ = _pick_diverse(
        core_pool,
        limit=core_quota,
        prefer_distinct_tiers=False,
    )

    remaining_slots = quota - len(core_selected) - len(extra_selected)
    if remaining_slots > 0 and extra_leftover:
        extra_topup, _ = _pick_diverse(
            extra_leftover,
            limit=remaining_slots,
            prefer_distinct_tiers=True,
        )
        extra_selected.extend(extra_topup)

    core_selected.sort(
        key=lambda x: (x["country_prio"], x["country_code"], x["proto"], x["latency"], x["id"])
    )
    extra_selected.sort(
        key=lambda x: (
            x["tier"],
            x["country_prio"],
            x["country_code"],
            x["proto"],
            x["latency"],
            x["id"],
        )
    )

    return [item["uri"] for item in core_selected] + [item["uri"] for item in extra_selected]


class SubscriptionOpenAppView(View):
    http_method_names = ["get", "head"]

    def get(self, request, sub_token: str, app_name: str):
        app_entry = DEEPLINK_SCHEMES.get(app_name.lower())
        if app_entry is None:
            return HttpResponse(status=404)

        if not Subscription.objects.filter(sub_token=sub_token).exists() and not is_admin_test_token(
            sub_token
        ):
            return HttpResponse(status=404)

        app_label, template_uri = app_entry
        sub_url = f"https://{settings.SUB_GATEWAY_HOST}/{sub_token}"

        deeplink = template_uri.format(sub_url=sub_url)
        response = render(
            request,
            "sub_gateway/open_app.html",
            {
                "app_label": app_label,
                "deeplink": deeplink,
                "sub_url": sub_url,
            },
            status=200,
        )
        response["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return response


class SubscriptionGatewayView(View):
    http_method_names = ["get", "head"]

    def _expired_response(self, request, subscription: Subscription, user_agent: str) -> HttpResponse:
        if is_xray_json_client(request, user_agent):
            payload = build_expired_xray_payload()
            content_type = "application/json; charset=utf-8"
        elif is_clash_yaml_client(request, user_agent):
            payload = build_expired_clash_payload()
            content_type = "application/yaml; charset=utf-8"
        else:
            payload = build_expired_subscription_payload()
            content_type = "text/plain; charset=utf-8"

        response = HttpResponse(payload, content_type=content_type, status=200)
        for header_name, header_value in build_subscription_headers(subscription).items():
            response[header_name] = header_value
        response["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return response

    def get(self, request, sub_token: str):
        is_admin_test = is_admin_test_token(sub_token)

        subscription = None
        if not is_admin_test:
            subscription = (
                Subscription.objects.select_related("user", "plan")
                .filter(sub_token=sub_token)
                .first()
            )

        # 1. Отсекаем браузеры красивой страницей без конфигов серверов
        if is_browser_request(request):
            now = timezone.now()
            is_expired = subscription is not None and not subscription.is_valid_now(now)
            base_sub_url = f"https://{settings.SUB_GATEWAY_HOST}/{sub_token}"
            context = {
                "sub_exists": subscription is not None or is_admin_test,
                "is_expired": is_expired,
                "renew_url": f"{settings.SUB_WEB_URL.rstrip('/')}/cabinet",
                "web_url": settings.SUB_WEB_URL,
                "support_url": settings.SUB_SUPPORT_URL,
                "plan_name": (
                    "Админская тестовая"
                    if is_admin_test
                    else (subscription.plan.name if subscription else "")
                ),
                "expires_date": (
                    "бессрочно"
                    if is_admin_test
                    else (
                        subscription.expires_at.strftime("%d.%m.%Y") if subscription else ""
                    )
                ),
                "sub_url": base_sub_url,
                "open_happ_url": f"{base_sub_url}/open/happ",
                "open_v2raytun_url": f"{base_sub_url}/open/v2raytun",
                "open_incy_url": f"{base_sub_url}/open/incy",
                "open_prizrakbox_url": f"{base_sub_url}/open/prizrakbox",
            }
            response = render(
                request,
                "sub_gateway/browser_stub.html",
                context,
                status=200,
            )
            response["Cache-Control"] = "no-store, no-cache, must-revalidate"
            return response

        # 2. Админская/тестовая подписка: все серверы плоским списком, без balancer
        if is_admin_test:
            return self._admin_test_response(request)

        # 3. Токен не найден
        if subscription is None:
            return HttpResponse(status=404)

        # 3. Истекшая подписка: отдаем валидную заглушку, чтобы клиент импортировал токен
        user_agent = request.headers.get("User-Agent", "").strip()[:255]
        if not subscription.is_valid_now(timezone.now()):
            return self._expired_response(request, subscription, user_agent)

        # 4. Проверяем наличие и корректность x-hwid
        raw_hwid = request.headers.get("x-hwid", "").strip()
        if not raw_hwid or not HWID_REGEX.match(raw_hwid):
            response = HttpResponse(status=403)
            response["x-hwid-active"] = "true"
            response["x-hwid-not-supported"] = "true"
            response["Cache-Control"] = "no-store"
            return response

        device_os = request.headers.get("x-device-os", "").strip()[:64]
        ver_os = request.headers.get("x-ver-os", "").strip()[:64]
        device_model = request.headers.get("x-device-model", "").strip()[:128]
        client_ip = get_client_ip(request)

        # 5. Атомарная проверка лимита устройств и регистрация HWID
        with transaction.atomic():
            locked_sub = Subscription.objects.select_for_update().get(pk=subscription.pk)
            device = SubscriptionDevice.objects.filter(
                subscription=locked_sub,
                hwid=raw_hwid,
            ).first()

            if device is not None:
                if device.is_blocked:
                    response = HttpResponse(status=403)
                    response["x-hwid-active"] = "true"
                    response["Cache-Control"] = "no-store"
                    return response

                if device_os:
                    device.device_os = device_os
                if ver_os:
                    device.ver_os = ver_os
                if device_model:
                    device.device_model = device_model
                if user_agent:
                    device.user_agent = user_agent
                if client_ip:
                    device.last_ip = client_ip
                device.save(
                    update_fields=[
                        "device_os",
                        "ver_os",
                        "device_model",
                        "user_agent",
                        "last_ip",
                        "last_seen_at",
                    ]
                )
            else:
                current_devices = SubscriptionDevice.objects.filter(
                    subscription=locked_sub
                ).count()
                if current_devices >= locked_sub.max_devices:
                    response = HttpResponse(status=403)
                    response["x-hwid-active"] = "true"
                    response["x-hwid-max-devices-reached"] = "true"
                    response["x-hwid-limit"] = "true"
                    response["Cache-Control"] = "no-store"
                    return response

                SubscriptionDevice.objects.create(
                    subscription=locked_sub,
                    hwid=raw_hwid,
                    device_os=device_os,
                    ver_os=ver_os,
                    device_model=device_model,
                    user_agent=user_agent,
                    last_ip=client_ip,
                )

        # 6. Happ/INCY — сгруппированный Xray JSON с leastLoad + costs,
        #    PrizrakBox и mihomo-совместимые — YAML с url-test/fallback и RU-direct,
        #    остальные — компактный base64 со ссылками.
        inbounds = _select_live_inbounds()
        adfree_public_uris = _select_adfree_public_uris()
        if is_xray_json_client(request, user_agent):
            grouped_public = _select_grouped_public_items_for_xray()
            payload = build_xray_country_grouped_payload(
                subscription=subscription,
                inbounds=inbounds,
                public_items=grouped_public,
                adfree_public_uris=adfree_public_uris,
            )
            content_type = "application/json; charset=utf-8"
        elif is_clash_yaml_client(request, user_agent):
            public_quota = max(0, MAX_CLASH_PROXIES - len(inbounds))
            public_uris = _select_working_public_uris(quota=public_quota)
            payload = build_clash_yaml_payload(
                subscription=subscription,
                inbounds=inbounds,
                extra_uris=public_uris,
                adfree_public_uris=adfree_public_uris,
            )
            content_type = "application/yaml; charset=utf-8"
        else:
            max_real_servers = MAX_ITEMS_GENERAL_SUB - 1
            trimmed_inbounds = inbounds[:max_real_servers]
            public_quota = max(0, max_real_servers - len(trimmed_inbounds))
            public_uris = _select_working_public_uris(quota=public_quota)
            payload = build_subscription_payload(
                subscription=subscription,
                inbounds=trimmed_inbounds,
                device_os=device_os,
                user_agent=user_agent,
                extra_uris=public_uris,
                adfree_public_uris=adfree_public_uris,
            )
            content_type = "text/plain; charset=utf-8"

        response = HttpResponse(payload, content_type=content_type, status=200)
        for header_name, header_value in build_subscription_headers(subscription).items():
            response[header_name] = header_value
        if content_type.startswith("application/yaml"):
            # Клиенты Clash/Mihomo часто ориентируются на расширение при импорте файла.
            response["content-disposition"] = 'attachment; filename="linkori.yaml"'
        response["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return response

    def _admin_test_response(self, request) -> HttpResponse:
        """
        Админская/тестовая подписка: все включенные серверы, каждый отдельным Xray JSON
        конфигом, без burstObservatory и без balancer. Нужна для тестов и дополнительного
        отслеживания: клиент проверяет и подключает сервер напрямую, поэтому видно,
        живой ли сам сервер, отдельно от работы автовыбора.

        UUID берется у сервисного клиента ноды (linkori_probe_admin), чтобы не расходовать
        трафик пользователей. Ни HWID, ни срок действия, ни лимит устройств не проверяются.
        """
        user_agent = request.headers.get("User-Agent", "").strip()[:255]
        # Админская тестовая подписка показывает все наши инбаунды, включая
        # локации, выключенные из пользовательской подписки.
        inbounds = _select_live_inbounds(apply_location_filter=False)

        items: list[tuple[NodeInbound, str]] = []
        for inbound in inbounds:
            probe_uuid = resolve_probe_xray_uuid(inbound)
            if not probe_uuid:
                logger.warning(
                    "Админская подписка: у инбаунда %s (%s:%s) нет probe_xray_uuid",
                    inbound.id,
                    inbound.connect_host,
                    inbound.connect_port,
                )
                continue
            items.append((inbound, probe_uuid))

        if is_xray_json_client(request, user_agent):
            payload = build_xray_flat_payload(items)
            content_type = "application/json; charset=utf-8"
        else:
            uris = [
                build_inbound_uri(
                    subscription=SimpleNamespace(xray_uuid=xray_uuid),
                    inbound=inbound,
                )
                for inbound, xray_uuid in items
            ]
            payload = base64.b64encode("\n".join(uris).encode("utf-8")).decode("ascii")
            content_type = "text/plain; charset=utf-8"

        response = HttpResponse(payload, content_type=content_type, status=200)
        for header_name, header_value in build_admin_test_headers().items():
            response[header_name] = header_value
        response["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return response