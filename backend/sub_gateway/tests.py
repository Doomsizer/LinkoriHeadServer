import base64
import json
import uuid
from datetime import timedelta
from urllib.parse import unquote

from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import Resolver404, resolve
from django.utils import timezone

from accounts.models import User
from billing.adfree import clear_adfree_cache
from billing.models import AdFreeServer, Plan, Subscription
from nodes.models import NodeInbound, VpnNode
from probes.models import WorkingPublicConfig
from probes.serializers import ProbeReportSerializer
from sub_gateway.views import _select_adfree_public_uris

from .uri_builder import (
    BURST_PING_INTERVAL,
    BURST_PING_SAMPLING,
    BURST_PING_TIMEOUT,
    LEAST_LOAD_MAX_RTT,
    LEAST_LOAD_TOLERANCE,
    MAX_OUTBOUNDS_PER_CONFIG,
    MAX_XRAY_CONFIGS,
    ADFREE_PROFILE_NAME,
    _build_clash_rules,
    _make_xray_group_config,
    _uri_to_xray_outbound,
    build_clash_yaml_payload,
    build_subscription_payload,
    build_xray_country_grouped_payload,
)


@override_settings(ALLOWED_HOSTS=["sub.linkori.org", "linkori.org", "testserver"])
class SubGatewayTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(
            username="tg_1001",
            telegram_id=1001,
            telegram_username="testuser",
        )
        self.plan = Plan.objects.create(
            code="month_1",
            name="1 месяц",
            duration_days=30,
            price_kopeks=29900,
            traffic_limit_gb=0,
            max_devices=2,
        )
        self.sub = Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            max_devices=2,
            expires_at=timezone.now() + timedelta(days=30),
        )
        self.node = VpnNode.objects.create(
            name="Finland",
            country_code="FI",
            flag_emoji="🇫🇮",
            ip_address="198.51.100.10",
            panel_url="https://198.51.100.10:2053",
            panel_api_token="test-token",
            is_enabled=True,
            priority=10,
        )
        self.inbound_online = NodeInbound.objects.create(
            node=self.node,
            xui_inbound_id=1,
            protocol=NodeInbound.Protocol.HYSTERIA2,
            display_name="[Pr 👑] Finland (игровой 🎮)",
            connect_host="198.51.100.10",
            connect_port=8443,
            extra_params={"pin_sha256": "ab:cd:ef", "alpn": "h3"},
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.ONLINE,
        )
        self.inbound_offline = NodeInbound.objects.create(
            node=self.node,
            xui_inbound_id=2,
            protocol=NodeInbound.Protocol.VLESS_REALITY,
            display_name="[Pr 👑] Finland",
            connect_host="198.51.100.10",
            connect_port=443,
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.OFFLINE,
        )

    def test_browser_receives_html_stub_without_configs(self):
        res = self.client.get(
            f"/{self.sub.sub_token}",
            HTTP_HOST="sub.linkori.org",
            HTTP_ACCEPT="text/html,application/xhtml+xml",
            HTTP_SEC_FETCH_DEST="document",
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/html", res["Content-Type"])
        self.assertNotIn(str(self.sub.xray_uuid), res.content.decode())

    def test_legacy_lte_and_wifi_routes_are_removed(self):
        for suffix in ("/lte", "/wifi", "/lte/open/happ", "/wifi/open/happ"):
            with self.assertRaises(Resolver404, msg=suffix):
                resolve(
                    f"/{self.sub.sub_token}{suffix}",
                    urlconf="config.sub_urls",
                )

    def test_missing_hwid_returns_not_supported_header(self):
        res = self.client.get(
            f"/{self.sub.sub_token}",
            HTTP_HOST="sub.linkori.org",
            HTTP_ACCEPT="*/*",
        )
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res["x-hwid-active"], "true")
        self.assertEqual(res["x-hwid-not-supported"], "true")

    def test_device_limit_and_hysteria2_pin_sha256(self):
        res1 = self.client.get(
            f"/{self.sub.sub_token}",
            HTTP_HOST="sub.linkori.org",
            HTTP_X_HWID="android-device-001",
            HTTP_ACCEPT="*/*",
        )
        self.assertEqual(res1.status_code, 200)
        decoded = base64.b64decode(res1.content).decode("utf-8")
        self.assertIn("hysteria2://", decoded)
        self.assertIn("pinSHA256=ab%3Acd%3Aef", decoded)
        # Hysteria2 отдается на своем порту, а не на 443: строки VLESS Reality на 443
        # в списке есть отдельными серверами, и это нормально.
        for line in decoded.splitlines():
            if line.startswith("hysteria2://"):
                self.assertNotIn(":443?", line)

        res2 = self.client.get(
            f"/{self.sub.sub_token}",
            HTTP_HOST="sub.linkori.org",
            HTTP_X_HWID="ios-device-002",
            HTTP_ACCEPT="*/*",
        )
        self.assertEqual(res2.status_code, 200)

        res3 = self.client.get(
            f"/{self.sub.sub_token}",
            HTTP_HOST="sub.linkori.org",
            HTTP_X_HWID="windows-device-003",
            HTTP_ACCEPT="*/*",
        )
        self.assertEqual(res3.status_code, 403)
        self.assertEqual(res3["x-hwid-active"], "true")
        self.assertEqual(res3["x-hwid-max-devices-reached"], "true")
        self.assertEqual(res3["x-hwid-limit"], "true")


@override_settings(ALLOWED_HOSTS=["sub.linkori.org", "linkori.org", "testserver"])
class HappXrayPayloadTests(TestCase):
    """Happ/INCY получают Xray JSON: проверяем настройки balancer и бюджет outbound'ов."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username="tg_2002", telegram_id=2002)
        self.plan = Plan.objects.create(
            code="month_2",
            name="1 месяц",
            duration_days=30,
            price_kopeks=29900,
            traffic_limit_gb=0,
            max_devices=5,
        )
        self.sub = Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            max_devices=5,
            expires_at=timezone.now() + timedelta(days=30),
        )
        self.nl_node = VpnNode.objects.create(
            name="Netherlands",
            country_code="NL",
            flag_emoji="🇳🇱",
            ip_address="198.51.100.20",
            panel_url="https://198.51.100.20:2053",
            panel_api_token="token",
            priority=10,
            probe_xray_uuid=uuid.uuid4(),
        )
        self.de_node = VpnNode.objects.create(
            name="Germany",
            country_code="DE",
            flag_emoji="🇩🇪",
            ip_address="198.51.100.30",
            panel_url="https://198.51.100.30:2053",
            panel_api_token="token",
            priority=20,
            probe_xray_uuid=uuid.uuid4(),
        )

        self.nl_fast = NodeInbound.objects.create(
            node=self.nl_node,
            xui_inbound_id=1,
            protocol=NodeInbound.Protocol.HYSTERIA2,
            display_name="[Pr 👑] Netherlands",
            connect_host="198.51.100.20",
            connect_port=8443,
            extra_params={"sni": "nl.example.com", "alpn": "h3"},
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.ONLINE,
            last_latency_ms=40,
        )
        self.nl_slow = NodeInbound.objects.create(
            node=self.nl_node,
            xui_inbound_id=2,
            protocol=NodeInbound.Protocol.VLESS_REALITY,
            display_name="[Pr 👑] Netherlands",
            connect_host="198.51.100.20",
            connect_port=443,
            extra_params={"pbk": "pbk", "sni": "nl.example.com", "sid": "ab", "type": "tcp"},
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.ONLINE,
            last_latency_ms=90,
        )
        self.de_offline = NodeInbound.objects.create(
            node=self.de_node,
            xui_inbound_id=3,
            protocol=NodeInbound.Protocol.VLESS_REALITY,
            display_name="[Pr 👑] Germany",
            connect_host="198.51.100.30",
            connect_port=443,
            extra_params={"pbk": "pbk", "sni": "de.example.com", "sid": "cd", "type": "tcp"},
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.OFFLINE,
            last_latency_ms=None,
        )
        # Страна низкого приоритета: ее профиль обязан остаться даже при жестком бюджете.
        jp_node = VpnNode.objects.create(
            name="Japan",
            country_code="JP",
            flag_emoji="🇯🇵",
            ip_address="198.51.100.50",
            panel_url="https://198.51.100.50:2053",
            panel_api_token="token",
            priority=50,
            probe_xray_uuid=uuid.uuid4(),
        )
        self.jp_inbound = NodeInbound.objects.create(
            node=jp_node,
            xui_inbound_id=4,
            protocol=NodeInbound.Protocol.VLESS_REALITY,
            display_name="[Pr 👑] Japan",
            connect_host="198.51.100.50",
            connect_port=443,
            extra_params={"pbk": "pbk", "sni": "jp.example.com", "sid": "ef", "type": "tcp"},
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.UNKNOWN,
            last_latency_ms=None,
        )

        for idx in range(3):
            WorkingPublicConfig.objects.create(
                source="lte",
                origin_source="",
                country_code="NL",
                uri=(
                    "vless://11111111-1111-1111-1111-111111111111@203.0.113."
                    f"{idx + 5}:443?type=tcp&security=tls&sni=pub.example.com#NL public {idx}"
                ),
                latency_ms=60 + idx,
            )

    def _payload(self, url=None, ua="Happ/3.9.0", hwid="happ-device-001"):
        response = self.client.get(
            url or f"/{self.sub.sub_token}",
            HTTP_HOST="sub.linkori.org",
            HTTP_ACCEPT="*/*",
            HTTP_X_HWID=hwid,
            HTTP_USER_AGENT=ua,
        )
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content.decode("utf-8"))

    @staticmethod
    def _proxy_outbounds(config):
        return [
            o
            for o in config["outbounds"]
            if o.get("protocol") not in {"freedom", "blackhole"}
        ]

    def test_balancer_ping_is_tuned_and_not_cutting_live_servers(self):
        configs = self._payload()
        self.assertTrue(configs)

        auto = configs[0]
        self.assertEqual(auto["remarks"], "⭐ Автовыбор")
        ping = auto["burstObservatory"]["pingConfig"]
        self.assertEqual(ping["interval"], BURST_PING_INTERVAL)
        self.assertEqual(ping["sampling"], BURST_PING_SAMPLING)
        self.assertEqual(ping["timeout"], BURST_PING_TIMEOUT)

        settings = auto["routing"]["balancers"][0]["strategy"]["settings"]
        self.assertEqual(settings["expected"], 1)
        self.assertEqual(settings["maxRTT"], LEAST_LOAD_MAX_RTT)
        self.assertEqual(settings["tolerance"], LEAST_LOAD_TOLERANCE)

    def test_auto_balancer_prefers_premium_and_public_is_fallback(self):
        auto = self._payload()[0]
        balancer = auto["routing"]["balancers"][0]
        self.assertEqual(balancer["selector"], ["prem-"])

        by_tag = {o["tag"]: o for o in auto["outbounds"]}
        fallback_tag = balancer["fallbackTag"]
        self.assertTrue(fallback_tag.startswith("pub-"))
        self.assertIn(fallback_tag, by_tag)

        fallback = by_tag[fallback_tag]
        settings = fallback["settings"]
        if "vnext" in settings:
            server = settings["vnext"][0]
        else:
            server = {"address": settings["address"], "port": settings["port"]}
        # Публичный сервер — только резерв, не наш NL.
        self.assertNotEqual(server["address"], "198.51.100.20")
        self.assertTrue(server["address"].startswith("203.0.113."))

    def test_country_group_also_prefers_premium(self):
        configs = self._payload()
        nl = next(c for c in configs if c["remarks"] == "🇳🇱 Нидерланды")
        balancer = nl["routing"]["balancers"][0]
        self.assertEqual(balancer["selector"], ["prem-"])
        self.assertTrue(balancer["fallbackTag"].startswith("pub-"))

    def test_every_config_fits_outbound_budget_and_has_unique_tags(self):
        for config in self._payload():
            proxies = self._proxy_outbounds(config)
            self.assertLessEqual(len(proxies), MAX_OUTBOUNDS_PER_CONFIG)
            tags = [o["tag"] for o in proxies]
            self.assertEqual(len(tags), len(set(tags)), config["remarks"])

    def test_all_enabled_inbounds_stay_in_subscription(self):
        configs = self._payload()
        addresses = set()
        for config in configs:
            for outbound in self._proxy_outbounds(config):
                for server in outbound.get("settings", {}).get("vnext", []):
                    addresses.add(server["address"])
                if "address" in outbound.get("settings", {}):
                    addresses.add(outbound["settings"]["address"])
        for inbound in (self.nl_fast, self.nl_slow, self.de_offline, self.jp_inbound):
            self.assertIn(inbound.connect_host, addresses)

    def test_profile_budget_keeps_our_countries_first(self):
        extra_countries = [
            "PL", "EE", "LT", "FR", "GB", "CH", "AT", "CZ", "NO", "DK",
            "ES", "IT", "IE", "BE", "LU", "RO", "MD", "BG", "HU", "SK",
        ]
        for idx, cc in enumerate(extra_countries):
            WorkingPublicConfig.objects.create(
                source="lte",
                origin_source="",
                country_code=cc,
                uri=(
                    f"vless://22222222-2222-2222-2222-{idx:012d}@203.0.113."
                    f"{(idx % 200) + 1}:443?type=tcp&security=tls&sni=pub.example.com#{cc} public"
                ),
                latency_ms=80 + idx,
            )

        configs = self._payload()
        remarks = [c["remarks"] for c in configs]

        self.assertLessEqual(len(configs), MAX_XRAY_CONFIGS)
        self.assertEqual(remarks[0], "⭐ Автовыбор")
        # Свои страны попадают в бюджет первыми, даже если страна низкого приоритета.
        for expected in ("🇳🇱 Нидерланды", "🇩🇪 Германия", "🇯🇵 Япония"):
            self.assertIn(expected, remarks)

    def test_single_outbound_country_config_has_no_balancer(self):
        configs = self._payload()
        germany = next(c for c in configs if c["remarks"] == "🇩🇪 Германия")
        self.assertNotIn("burstObservatory", germany)
        self.assertNotIn("balancers", germany["routing"])

        rules = germany["routing"]["rules"]
        proxy_idx = next(i for i, rule in enumerate(rules) if rule.get("outboundTag") == "prem-0")
        direct_idx = [i for i, rule in enumerate(rules) if rule.get("outboundTag") == "direct"]
        self.assertTrue(direct_idx)
        self.assertLess(max(direct_idx), proxy_idx)

    def test_local_direct_rules_come_before_balancer(self):
        auto = self._payload()[0]
        dns = auto["dns"]
        self.assertEqual(dns["queryStrategy"], "UseIPv4")
        self.assertTrue(dns["servers"][0]["skipFallback"])
        self.assertEqual(dns["servers"][0]["address"], "localhost")

        rules = auto["routing"]["rules"]
        balancer_idx = next(i for i, rule in enumerate(rules) if "balancerTag" in rule)
        direct_idx = [i for i, rule in enumerate(rules) if rule.get("outboundTag") == "direct"]
        self.assertTrue(direct_idx)
        self.assertLess(max(direct_idx), balancer_idx)


@override_settings(ALLOWED_HOSTS=["sub.linkori.org", "linkori.org", "testserver"])
class AdFreeSubscriptionTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username="tg_7007", telegram_id=7007)
        self.plan = Plan.objects.create(
            code="month_adfree",
            name="Месяц",
            duration_days=30,
            price_kopeks=15000,
            traffic_limit_gb=0,
            max_devices=3,
        )
        self.sub = Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            max_devices=3,
            expires_at=timezone.now() + timedelta(days=30),
        )
        self.node = VpnNode.objects.create(
            name="NL YT",
            country_code="NL",
            flag_emoji="🇳🇱",
            ip_address="198.51.100.90",
            panel_url="https://198.51.100.90:2053",
            panel_api_token="token",
            priority=10,
        )
        NodeInbound.objects.create(
            node=self.node,
            xui_inbound_id=1,
            protocol=NodeInbound.Protocol.VLESS_REALITY,
            display_name="[Pr 👑] Netherlands",
            connect_host="198.51.100.90",
            connect_port=443,
            extra_params={"type": "tcp", "pbk": "pbk", "sid": "ab", "sni": "nl.example.com"},
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.ONLINE,
        )

    def _get(self, ua="Happ/3.9.0", query=""):
        return self.client.get(
            f"/{self.sub.sub_token}{query}",
            HTTP_HOST="sub.linkori.org",
            HTTP_ACCEPT="*/*",
            HTTP_X_HWID="adfree-device-001",
            HTTP_USER_AGENT=ua,
        )

    def test_adfree_profile_exists_in_happ_json(self):
        response = self._get()
        self.assertEqual(response.status_code, 200)
        configs = json.loads(response.content.decode("utf-8"))
        self.assertEqual(configs[0]["remarks"], "⭐ Автовыбор")
        self.assertEqual(configs[1]["remarks"], "⭐ Без рекламы")
        self.assertTrue(configs[1]["outbounds"])

    def test_adfree_group_exists_in_clash_yaml(self):
        response = self._get(ua="PrizrakBox/1.0", query="?format=clash")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8")
        self.assertIn('- name: "⭐ Без рекламы"', body)
        self.assertIn('type: "url-test"', body)

    def test_adfree_profile_exists_in_base64(self):
        response = self._get(ua="curl/8.5", query="?format=uri")
        self.assertEqual(response.status_code, 200)
        decoded = unquote(base64.b64decode(response.content).decode("utf-8"))
        self.assertIn("Без рекламы", decoded)

    def test_adfree_profile_ignores_subscription_location_filter(self):
        # PL не входит в 15 стандартных локаций, но админ может отметить
        # такой сервер для профиля «Без рекламы».
        node = VpnNode.objects.create(
            name="PL YT",
            country_code="PL",
            flag_emoji="🇵🇱",
            ip_address="198.51.100.91",
            panel_url="https://198.51.100.91:2053",
            panel_api_token="token",
            priority=20,
        )
        NodeInbound.objects.create(
            node=node,
            xui_inbound_id=1,
            protocol=NodeInbound.Protocol.VLESS_REALITY,
            display_name="[Pr 👑] Poland",
            connect_host="198.51.100.91",
            connect_port=443,
            extra_params={"type": "tcp", "pbk": "pbk", "sid": "ab", "sni": "pl.example.com"},
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.ONLINE,
        )
        AdFreeServer.objects.get_or_create(node=node, defaults={"is_included": True})
        clear_adfree_cache()

        response = self._get()
        self.assertEqual(response.status_code, 200)
        configs = json.loads(response.content.decode("utf-8"))
        adfree = next(item for item in configs if item["remarks"] == "⭐ Без рекламы")
        addresses = {
            outbound["settings"]["vnext"][0]["address"]
            for outbound in adfree["outbounds"]
            if outbound.get("settings")
        }
        self.assertIn("198.51.100.91", addresses)

        clash = self._get(ua="PrizrakBox/1.0", query="?format=clash")
        self.assertEqual(clash.status_code, 200)
        self.assertIn("198.51.100.91", clash.content.decode("utf-8"))


@override_settings(
    ALLOWED_HOSTS=["sub.linkori.org", "linkori.org", "testserver"],
    SUB_ADMIN_TOKEN="admin-test-token",
)
class AdminTestSubscriptionTests(TestCase):
    """Админская подписка: все серверы плоским Xray JSON, без balancer и observatory."""

    def setUp(self):
        self.client = Client()
        self.node = VpnNode.objects.create(
            name="Netherlands",
            country_code="NL",
            flag_emoji="🇳🇱",
            ip_address="198.51.100.40",
            panel_url="https://198.51.100.40:2053",
            panel_api_token="token",
            priority=10,
            probe_xray_uuid=uuid.uuid4(),
        )
        self.hy2 = NodeInbound.objects.create(
            node=self.node,
            xui_inbound_id=1,
            protocol=NodeInbound.Protocol.HYSTERIA2,
            display_name="[Pr 👑] Netherlands (игровой)",
            connect_host="198.51.100.40",
            connect_port=8443,
            extra_params={"sni": "nl.example.com", "alpn": "h3"},
            is_enabled=True,
        )
        self.reality = NodeInbound.objects.create(
            node=self.node,
            xui_inbound_id=2,
            protocol=NodeInbound.Protocol.VLESS_REALITY,
            display_name="[Pr 👑] Netherlands",
            connect_host="198.51.100.40",
            connect_port=443,
            extra_params={"pbk": "pbk", "sni": "nl.example.com", "sid": "ab", "type": "tcp"},
            is_enabled=True,
        )

    def _get(self, url="/admin-test-token", ua="Happ/3.9.0", extra_headers=None):
        return self.client.get(
            url,
            HTTP_HOST="sub.linkori.org",
            HTTP_ACCEPT="*/*",
            HTTP_USER_AGENT=ua,
            **(extra_headers or {"HTTP_X_HWID": "admin-device-001"}),
        )

    def test_flat_payload_without_balancer_uses_probe_uuid(self):
        response = self._get()
        self.assertEqual(response.status_code, 200)
        self.assertIn("application/json", response["Content-Type"])

        configs = json.loads(response.content.decode("utf-8"))
        self.assertEqual(len(configs), 2)
        for config in configs:
            self.assertNotIn("burstObservatory", config)
            self.assertNotIn("observatory", config)
            self.assertNotIn("balancers", config["routing"])
            self.assertNotIn("dns", config)
            rules = config["routing"]["rules"]
            self.assertEqual(rules[-1]["outboundTag"], "proxy")
            blocked_idx = next(
                i for i, rule in enumerate(rules) if rule.get("outboundTag") == "blocked"
            )
            self.assertLess(blocked_idx, len(rules) - 1)
            self.assertIn("198.51.100.40", config["remarks"])

        by_port = {c["outbounds"][0]["settings"].get("port") or
                   c["outbounds"][0]["settings"]["vnext"][0]["port"]: c for c in configs}
        self.assertEqual(
            by_port[8443]["outbounds"][0]["streamSettings"]["hysteriaSettings"]["auth"],
            str(self.node.probe_xray_uuid),
        )
        self.assertEqual(
            by_port[443]["outbounds"][0]["settings"]["vnext"][0]["users"][0]["id"],
            str(self.node.probe_xray_uuid),
        )

    def test_admin_subscription_ignores_hwid_and_subscription_state(self):
        self.assertEqual(Subscription.objects.count(), 0)
        self.assertEqual(self._get(extra_headers={}).status_code, 200)

    def test_admin_subscription_uri_format(self):
        response = self._get(url="/admin-test-token?format=uri", ua="curl/8.5")
        self.assertEqual(response.status_code, 200)
        decoded = base64.b64decode(response.content).decode("utf-8")
        self.assertIn(f"hysteria2://{self.node.probe_xray_uuid}@198.51.100.40:8443", decoded)
        self.assertIn(f"vless://{self.node.probe_xray_uuid}@198.51.100.40:443", decoded)

    def test_browser_gets_stub_without_configs(self):
        response = self.client.get(
            "/admin-test-token",
            HTTP_HOST="sub.linkori.org",
            HTTP_ACCEPT="text/html,application/xhtml+xml",
            HTTP_SEC_FETCH_DEST="document",
        )
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("text/html", response["Content-Type"])
        self.assertNotIn(str(self.node.probe_xray_uuid), body)

    def test_unknown_token_still_404(self):
        self.assertEqual(self._get(url="/not-the-admin-token").status_code, 404)


@override_settings(ALLOWED_HOSTS=["sub.linkori.org", "linkori.org", "testserver"])
class ClashAndDeeplinkTests(TestCase):
    """PrizrakBox/mihomo: YAML с url-test + RU-direct, деплинки и HWID-гейт."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username="tg_3003", telegram_id=3003)
        self.plan = Plan.objects.create(
            code="month_3",
            name="1 месяц",
            duration_days=30,
            price_kopeks=29900,
            traffic_limit_gb=0,
            max_devices=3,
        )
        self.sub = Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            max_devices=3,
            expires_at=timezone.now() + timedelta(days=30),
        )
        self.node = VpnNode.objects.create(
            name="Netherlands",
            country_code="NL",
            flag_emoji="🇳🇱",
            ip_address="198.51.100.60",
            panel_url="https://198.51.100.60:2053",
            panel_api_token="token",
            priority=10,
        )
        self.hy2 = NodeInbound.objects.create(
            node=self.node,
            xui_inbound_id=1,
            protocol=NodeInbound.Protocol.HYSTERIA2,
            display_name="[Pr 👑] Netherlands (игровой)",
            connect_host="198.51.100.60",
            connect_port=443,
            extra_params={
                "sni": "nl.example.com",
                "alpn": "h3",
                "pin_sha256": "ab:cd:ef",
                "obfs": "salamander",
                "obfs_password": "secret",
            },
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.ONLINE,
        )
        self.reality = NodeInbound.objects.create(
            node=self.node,
            xui_inbound_id=2,
            protocol=NodeInbound.Protocol.VLESS_REALITY,
            display_name="[Pr 👑] Netherlands Reality",
            connect_host="198.51.100.60",
            connect_port=8443,
            extra_params={
                "type": "tcp",
                "pbk": "public-key-value",
                "sid": "abcd",
                "sni": "nl.example.com",
                "fp": "chrome",
            },
            is_enabled=True,
            health_status=NodeInbound.HealthStatus.ONLINE,
        )
        WorkingPublicConfig.objects.create(
            source="lte",
            country_code="DE",
            uri=(
                "vless://55555555-5555-5555-5555-555555555555@203.0.113.90:443"
                "?type=tcp&security=tls&sni=de.example.com#DE public"
            ),
            latency_ms=95,
        )

    def _get(self, url=None, ua="PrizrakBox/1.0", hwid="prizrak-device-001"):
        headers = {
            "HTTP_HOST": "sub.linkori.org",
            "HTTP_ACCEPT": "*/*",
            "HTTP_USER_AGENT": ua,
        }
        if hwid is not None:
            headers["HTTP_X_HWID"] = hwid
        return self.client.get(url or f"/{self.sub.sub_token}", **headers)

    def test_clash_yaml_has_url_test_fallback_and_ru_direct(self):
        response = self._get()
        self.assertEqual(response.status_code, 200)
        self.assertIn("application/yaml", response["Content-Type"])
        self.assertIn("linkori.yaml", response["content-disposition"])

        body = response.content.decode("utf-8")
        self.assertIn("vless", body)
        self.assertIn("hysteria2", body)
        self.assertIn("reality-opts:", body)
        self.assertIn("public-key", body)
        # pinSHA256 подается в mihomo как hex без двоеточий.
        self.assertIn("abcdef", body)
        self.assertNotIn("ab:cd:ef", body)
        # mihomo-аналог burstObservatory: реальные HTTPS-пробы и автовыбор.
        self.assertIn("url-test", body)
        self.assertIn("fallback", body)
        self.assertIn("https://cp.cloudflare.com/generate_204", body)
        # Свои серверы идут отдельной группой, публичные — только резервом.
        self.assertIn('- name: "⭐ Linkori"', body)
        self.assertIn('- name: "Публичные"', body)
        auto_idx = body.index('- name: "⭐ Автовыбор"')
        auto_block = body[auto_idx : body.index('- name: "Резерв"', auto_idx)]
        self.assertIn('type: "fallback"', auto_block)
        self.assertIn('"⭐ Linkori"', auto_block)
        self.assertIn('"Публичные"', auto_block)
        # RU-direct по геобазе и системный DNS для локальных имен.
        self.assertIn("GEOSITE,category-ru,DIRECT", body)
        self.assertIn("GEOIP,private,DIRECT,no-resolve", body)
        self.assertIn("geosite:category-ru", body)
        self.assertIn("nameserver-policy:", body)
        # Приватные сети и локальные сервис-порты идут мимо туннеля.
        self.assertIn("IP-CIDR,10.0.0.0/8,DIRECT,no-resolve", body)
        self.assertIn("DST-PORT,51413,DIRECT", body)
        self.assertIn("MATCH,⭐ Автовыбор", body)
        # Никаких base64 URI и Xray-балансеров в YAML-формате.
        self.assertNotIn("burstObservatory", body)
        self.assertNotIn("hysteria2://", body)

    def test_clash_format_explicit_and_xray_format_wins(self):
        yaml_res = self._get(
            url=f"/{self.sub.sub_token}?format=clash", ua="curl/8.5"
        )
        self.assertEqual(yaml_res.status_code, 200)
        self.assertIn("url-test", yaml_res.content.decode())

        xray_res = self._get(url=f"/{self.sub.sub_token}?format=xray", ua="PrizrakBox/1.0")
        self.assertEqual(xray_res.status_code, 200)
        self.assertIn("application/json", xray_res["Content-Type"])

    def test_clash_still_requires_hwid(self):
        response = self._get(url=f"/{self.sub.sub_token}?format=clash", hwid=None)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response["x-hwid-not-supported"], "true")

    def test_hidify_deeplink_is_gone_and_prizrakbox_works(self):
        self.assertEqual(
            self.client.get(
                f"/{self.sub.sub_token}/open/hiddify", HTTP_HOST="sub.linkori.org"
            ).status_code,
            404,
        )
        response = self.client.get(
            f"/{self.sub.sub_token}/open/prizrakbox", HTTP_HOST="sub.linkori.org"
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response["Content-Type"])
        self.assertIn("prizrak-box://install-config", response.content.decode())

    def test_browser_stub_offers_prizrakbox_not_hidify(self):
        response = self.client.get(
            f"/{self.sub.sub_token}",
            HTTP_HOST="sub.linkori.org",
            HTTP_ACCEPT="text/html,application/xhtml+xml",
            HTTP_SEC_FETCH_DEST="document",
        )
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("PrizrakBox", body)
        self.assertIn("/open/prizrakbox", body)
        self.assertNotIn("Hiddify", body)
        self.assertNotIn("/open/hiddify", body)


class AdFreePublicConfigTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="adfree_public", telegram_id=9701)
        self.plan = Plan.objects.create(
            code="adfree_public_plan",
            name="1 месяц",
            duration_days=30,
            price_kopeks=15000,
            max_devices=5,
        )
        self.subscription = Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            max_devices=5,
            expires_at=timezone.now() + timedelta(days=30),
        )
        self.uri = (
            "hysteria2://11111111-1111-1111-1111-111111111111@example.com:443"
            "?sni=example.com&insecure=1#AD%20Poland"
        )

    def test_adfree_public_config_is_added_to_xray_profile(self):
        payload = build_xray_country_grouped_payload(
            self.subscription,
            [],
            [],
            adfree_public_uris=[self.uri],
        )
        configs = json.loads(payload)
        adfree = next(item for item in configs if item["remarks"] == ADFREE_PROFILE_NAME)

        self.assertIn("example.com", json.dumps(adfree))
        self.assertNotIn("allowInsecure", json.dumps(adfree))

    def test_adfree_public_config_is_added_to_clash_group(self):
        body = build_clash_yaml_payload(
            self.subscription,
            [],
            adfree_public_uris=[self.uri],
        )

        self.assertIn("AD Poland", body)
        self.assertIn("Без рекламы", body)

    def test_adfree_public_config_is_added_to_base64(self):
        payload = build_subscription_payload(
            self.subscription,
            [],
            adfree_public_uris=[self.uri],
        )
        decoded = unquote(base64.b64decode(payload).decode("utf-8"))

        self.assertIn("AD Poland", decoded)

    def test_api_keeps_ad_name_and_selects_public_config(self):
        WorkingPublicConfig.objects.create(
            source="test",
            uri=self.uri,
            protocol="hysteria2",
            country_code="PL",
            is_active=True,
        )
        serializer = ProbeReportSerializer(
            data={"configs": [{"uri": self.uri, "source": "test"}]}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        normalized = serializer.validated_data["normalized_configs"]
        self.assertEqual(normalized[0]["uri"], self.uri)
        self.assertIn(self.uri, _select_adfree_public_uris(limit=5))


@override_settings(
    ALLOWED_HOSTS=["sub.linkori.org", "linkori.org", "testserver"]
)
class ExpiredSubscriptionGatewayTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="expired_user", telegram_id=9801)
        self.plan = Plan.objects.create(
            code="expired_plan",
            name="1 месяц",
            duration_days=30,
            price_kopeks=15000,
            max_devices=3,
        )
        self.subscription = Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            max_devices=3,
            status=Subscription.Status.EXPIRED,
            expires_at=timezone.now() - timedelta(days=1),
        )

    def _get(self, user_agent="Happ/3.9.0", query=""):
        return self.client.get(
            f"/{self.subscription.sub_token}{query}",
            HTTP_HOST="sub.linkori.org",
            HTTP_ACCEPT="*/*",
            HTTP_USER_AGENT=user_agent,
        )

    def test_xray_payload_contains_renew_placeholder(self):
        response = self._get()

        self.assertEqual(response.status_code, 200)
        configs = json.loads(response.content.decode("utf-8"))
        self.assertEqual(configs[0]["remarks"], "Продлите подписку")
        outbounds = configs[0]["outbounds"]
        self.assertEqual(outbounds[0]["tag"], "Продлите подписку, чтобы вернуть токен")
        self.assertIn("127.0.0.1", json.dumps(outbounds))
        self.assertTrue(
            any(o.get("tag") == "blocked" and o.get("protocol") == "blackhole" for o in outbounds)
        )
        self.assertTrue(
            any(
                rule.get("outboundTag") == "blocked"
                and rule.get("port") == "443"
                and rule.get("ip") == ["geoip:google"]
                for rule in configs[0]["routing"]["rules"]
            )
        )

    def test_clash_payload_contains_renew_placeholder(self):
        response = self._get(user_agent="PrizrakBox/1.0", query="?format=clash")

        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8")
        self.assertIn("Продлите подписку, чтобы вернуть токен", body)
        self.assertIn("Продлите подписку", body)

    def test_base64_payload_contains_renew_placeholder(self):
        response = self._get(user_agent="curl/8.5", query="?format=uri")

        self.assertEqual(response.status_code, 200)
        decoded = unquote(base64.b64decode(response.content).decode("utf-8"))
        self.assertIn("Продлите подписку, чтобы вернуть токен", decoded)


class XrayTlsConfigTests(SimpleTestCase):
    def test_quic_google_blocked_in_xray_and_clash(self):
        config = _make_xray_group_config(
            "test",
            [{"tag": "pub-0", "protocol": "vless", "settings": {}}],
        )

        outbounds = config["outbounds"]
        blocked_tags = [
            outbound.get("tag")
            for outbound in outbounds
            if outbound.get("protocol") == "blackhole"
        ]
        self.assertEqual(blocked_tags, ["blocked"])
        # blackhole не должен попадать в выбор balancer.
        self.assertEqual(config["outbounds"][-2]["tag"], "blocked")
        self.assertEqual(config["outbounds"][-1]["tag"], "direct")

        rules = config["routing"]["rules"]
        quic_rule = {
            "type": "field",
            "network": "udp",
            "port": "443",
            "ip": ["geoip:google"],
            "outboundTag": "blocked",
        }
        self.assertIn(quic_rule, rules)
        catch_all_idx = next(
            i for i, rule in enumerate(rules) if rule.get("outboundTag") == "pub-0"
        )
        self.assertLess(rules.index(quic_rule), catch_all_idx)

        multi = _make_xray_group_config(
            "multi",
            [
                {"tag": "prem-0", "protocol": "vless", "settings": {}},
                {"tag": "pub-0", "protocol": "vless", "settings": {}},
            ],
        )
        balancer = multi["routing"]["balancers"][0]
        self.assertEqual(balancer["selector"], ["prem-"])
        self.assertNotIn("blocked", balancer["selector"])
        multi_rules = multi["routing"]["rules"]
        quic_idx = multi_rules.index(quic_rule)
        balancer_idx = next(i for i, rule in enumerate(multi_rules) if "balancerTag" in rule)
        self.assertLess(quic_idx, balancer_idx)

        clash_rules = _build_clash_rules()
        self.assertTrue(
            any(
                "GEOIP,google" in rule
                and "NETWORK,UDP" in rule
                and "DST-PORT,443" in rule
                and rule.endswith(",REJECT")
                for rule in clash_rules
            )
        )
        self.assertTrue(clash_rules[-1].startswith("MATCH,"))

    def test_allow_insecure_not_emitted(self):
        uris = [
            "hysteria2://11111111-1111-1111-1111-111111111111@example.com:443"
            "?sni=example.com&insecure=1#test",
            "vless://11111111-1111-1111-1111-111111111111@example.com:443"
            "?type=ws&security=tls&sni=example.com&insecure=1&path=/ws#test",
        ]

        for uri in uris:
            outbound = _uri_to_xray_outbound(uri, "test")
            self.assertIsNotNone(outbound, uri)
            self.assertNotIn("allowInsecure", json.dumps(outbound), uri)

    def test_pinned_cert_is_kept(self):
        pin = "a" * 64
        outbound = _uri_to_xray_outbound(
            f"hysteria2://11111111-1111-1111-1111-111111111111@example.com:443"
            f"?sni=example.com&insecure=1&pinSHA256={pin}#test",
            "test",
        )

        self.assertIsNotNone(outbound)
        tls_settings = outbound["streamSettings"]["tlsSettings"]
        self.assertEqual(tls_settings["pinnedPeerCertSha256"], pin)
