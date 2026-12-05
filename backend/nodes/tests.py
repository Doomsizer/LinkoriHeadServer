from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from billing.models import Plan, Subscription, SubscriptionLocation
from billing.subscription_locations import (
    clear_location_cache,
    get_active_locations,
    get_subscription_country_rank,
)
from nodes.models import NodeInbound, VpnNode
from probes.models import WorkingPublicConfig
from nodes.xui_sync import (
    XuiSyncError,
    _sync_single_user_on_open_client,
    parse_xui_inbound,
    resolve_client_limit_ip,
    sync_user_subscription_on_panel,
)


class FakeResponse:
    def __init__(self, status_code: int = 200, data: dict | None = None):
        self.status_code = status_code
        self._data = data or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._data


class FakePanelClient:
    """Мини-заглушка API 3x-ui: хранит состояние клиента и применяет clients/add|update."""

    def __init__(self, state: dict, apply_limit_ip: bool = True):
        self.state = state
        self.apply_limit_ip = apply_limit_ip
        self.posts: list[tuple[str, dict]] = []

    def get(self, url, headers=None):
        if not self.state["exists"]:
            return FakeResponse(404, {})
        return FakeResponse(
            200,
            {
                "success": True,
                "obj": {
                    "client": dict(self.state["client"]),
                    "inboundIds": [1, 2],
                },
            },
        )

    def post(self, url, headers=None, json=None):
        self.posts.append((url, json))
        if "/clients/add" in url:
            client_data = dict(json["client"])
            client_data["uuid"] = client_data["id"]
            self.state["client"] = client_data
            self.state["exists"] = True
        elif "/clients/update/" in url:
            payload = dict(json)
            if not self.apply_limit_ip:
                payload["limitIp"] = 0
            self.state["client"].update(payload)
        return FakeResponse(200, {"success": True})


class ResolveClientLimitIpTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="tg_9001", telegram_id=9001)
        self.plan = Plan.objects.create(
            code="test_plan",
            name="Тест",
            duration_days=30,
            price_kopeks=100,
        )

    def _sub(self, max_devices: int, expires_in_days: int, status="active"):
        return Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            status=status,
            max_devices=max_devices,
            expires_at=timezone.now() + timedelta(days=expires_in_days),
        )

    def test_active_subscriptions_use_max_not_hardcoded_value(self):
        self._sub(max_devices=7, expires_in_days=1)
        self._sub(max_devices=13, expires_in_days=2)
        self.assertEqual(resolve_client_limit_ip(self.user), 13)

    def test_expired_subscription_is_not_used_while_active_exists(self):
        self._sub(max_devices=7, expires_in_days=1)
        self._sub(max_devices=25, expires_in_days=-1)
        self.assertEqual(resolve_client_limit_ip(self.user), 7)

    def test_no_active_subscription_falls_back_to_latest_and_never_widens(self):
        self._sub(max_devices=25, expires_in_days=-2)
        self._sub(max_devices=6, expires_in_days=-1)
        self.assertEqual(resolve_client_limit_ip(self.user), 6)

    def test_no_subscriptions_returns_none(self):
        self.assertIsNone(resolve_client_limit_ip(self.user))

    def test_zero_device_subscription_does_not_break_resolve(self):
        self._sub(max_devices=0, expires_in_days=1)
        self.assertEqual(resolve_client_limit_ip(self.user), 0)


class XuiClientLimitIpTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="tg_9002", telegram_id=9002)
        self.plan = Plan.objects.create(
            code="test_plan_2",
            name="Тест 2",
            duration_days=30,
            price_kopeks=100,
            max_devices=7,
        )
        self.sub = Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            status=Subscription.Status.ACTIVE,
            max_devices=7,
            expires_at=timezone.now() + timedelta(days=1),
        )
        self.expires_ms = int(self.sub.expires_at.timestamp() * 1000)
        self.node = SimpleNamespace(
            name="NL",
            panel_url="https://panel.example:2053",
            panel_api_token="token",
            panel_verify_ssl=True,
        )
        self.uuid = str(self.user.xray_uuid)

    def _sync(self, panel_client, limit_ip=7, enable=True):
        return _sync_single_user_on_open_client(
            client=panel_client,
            base_url="https://panel.example:2053",
            headers={},
            node=self.node,
            target_inbound_ids=[1],
            client_flow="",
            user=self.user,
            expires_at_ms=self.expires_ms,
            enable=enable,
            total_gb_bytes=0,
            limit_ip=limit_ip,
        )

    def test_new_client_gets_subscription_limit_in_add_payload(self):
        state = {"exists": False, "client": {}}
        panel = FakePanelClient(state)

        result = self._sync(panel)

        add_payload = next(json for url, json in panel.posts if "/clients/add" in url)
        self.assertEqual(add_payload["client"]["limitIp"], 7)
        self.assertNotEqual(add_payload["client"]["limitIp"], 0)
        self.assertEqual(result["added"], 1)
        # Дополнительного update не требуется: панель вернула тот же лимит.
        self.assertFalse(any("/clients/update/" in url for url, _ in panel.posts))

    def test_existing_client_with_zero_limit_is_corrected(self):
        state = {
            "exists": True,
            "client": {
                "id": self.uuid,
                "uuid": self.uuid,
                "auth": self.uuid,
                "email": "tg_9002",
                "flow": "",
                "enable": True,
                "expiryTime": self.expires_ms,
                "totalGB": 0,
                "tgId": 9002,
                "limitIp": 0,
            },
        }
        panel = FakePanelClient(state)

        result = self._sync(panel)

        self.assertEqual(result["updated"], 1)
        update_payload = next(json for url, json in panel.posts if "/clients/update/" in url)
        self.assertEqual(update_payload["limitIp"], 7)

    def test_sync_detects_limit_ip_drift_even_when_other_fields_match(self):
        state = {
            "exists": True,
            "client": {
                "id": self.uuid,
                "uuid": self.uuid,
                "auth": self.uuid,
                "email": "tg_9002",
                "flow": "",
                "enable": True,
                "expiryTime": self.expires_ms,
                "totalGB": 0,
                "tgId": 9002,
                "limitIp": 3,
            },
        }
        panel = FakePanelClient(state)

        self._sync(panel, limit_ip=7)

        self.assertEqual(panel.state["client"]["limitIp"], 7)

    def test_panel_ignoring_limit_ip_raises_error(self):
        state = {
            "exists": True,
            "client": {
                "id": self.uuid,
                "uuid": self.uuid,
                "auth": self.uuid,
                "email": "tg_9002",
                "flow": "",
                "enable": True,
                "expiryTime": self.expires_ms,
                "totalGB": 0,
                "tgId": 9002,
                "limitIp": 3,
            },
        }
        panel = FakePanelClient(state, apply_limit_ip=False)

        with self.assertRaisesRegex(XuiSyncError, "limitIp"):
            self._sync(panel, limit_ip=7)

    def test_limit_ip_is_taken_from_db_when_not_passed_explicitly(self):
        state = {
            "exists": True,
            "client": {
                "id": self.uuid,
                "uuid": self.uuid,
                "auth": self.uuid,
                "email": "tg_9002",
                "flow": "",
                "enable": True,
                "expiryTime": self.expires_ms,
                "totalGB": 0,
                "tgId": 9002,
                "limitIp": 0,
            },
        }
        panel = FakePanelClient(state)

        result = _sync_single_user_on_open_client(
            client=panel,
            base_url="https://panel.example:2053",
            headers={},
            node=self.node,
            target_inbound_ids=[1],
            client_flow="",
            user=self.user,
            expires_at_ms=self.expires_ms,
        )

        self.assertEqual(result["updated"], 1)
        self.assertEqual(panel.state["client"]["limitIp"], 7)

    def test_zero_limit_is_clamped_to_one_instead_of_unlimited(self):
        state = {
            "exists": True,
            "client": {
                "id": self.uuid,
                "uuid": self.uuid,
                "auth": self.uuid,
                "email": "tg_9002",
                "flow": "",
                "enable": True,
                "expiryTime": self.expires_ms,
                "totalGB": 0,
                "tgId": 9002,
                "limitIp": 0,
            },
        }
        panel = FakePanelClient(state)

        self._sync(panel, limit_ip=0)

        # limitIp=0 в 3x-ui означает "без ограничений" — так оставлять нельзя.
        self.assertEqual(panel.state["client"]["limitIp"], 1)

    @patch("nodes.xui_sync._sync_single_user_on_open_client")
    @patch("nodes.xui_sync._node_client_flow", return_value="")
    @patch("nodes.xui_sync._get_target_inbound_ids", return_value=[1])
    @patch("nodes.xui_sync.fetch_xui_inbounds", return_value=[])
    def test_panel_sync_propagates_explicit_limit(
        self, _fetch, _targets, _flow, sync_single
    ):
        sync_single.return_value = {"added": 0, "existing": 1, "attached": 0, "updated": 0}

        sync_user_subscription_on_panel(
            node=self.node,
            user=self.user,
            expires_at_ms=self.expires_ms,
            limit_ip=13,
        )

        self.assertEqual(sync_single.call_args.kwargs["limit_ip"], 13)


class NodeDomainConnectHostTests(TestCase):
    def setUp(self):
        self.node = VpnNode.objects.create(
            name="NL-domain",
            country_code="NL",
            ip_address="198.51.100.10",
            domain="nl1.linkori.org",
            panel_url="https://panel.example:2053",
            panel_api_token="token",
        )

    def _reality(self):
        return {
            "id": 101,
            "protocol": "vless",
            "port": 443,
            "enable": True,
            "settings": {"clients": [{"flow": "xtls-rprx-vision"}]},
            "streamSettings": {
                "network": "tcp",
                "security": "reality",
                "realitySettings": {
                    "serverNames": ["www.microsoft.com"],
                    "shortIds": ["0123456789abcdef"],
                    "settings": {
                        "publicKey": "public-key",
                        "fingerprint": "chrome",
                        "spiderX": "/",
                    },
                },
            },
        }

    def _hysteria(self):
        return {
            "id": 102,
            "protocol": "hysteria",
            "port": 8443,
            "enable": True,
            "settings": {},
            "streamSettings": {
                "security": "tls",
                "tlsSettings": {
                    "serverName": "hy.example.com",
                    "alpn": ["h3"],
                    "settings": {"fingerprint": "chrome"},
                },
            },
        }

    def _ws(self):
        return {
            "id": 103,
            "protocol": "vless",
            "port": 8080,
            "enable": True,
            "settings": {"clients": []},
            "streamSettings": {
                "network": "ws",
                "security": "tls",
                "wsSettings": {
                    "path": "/ws",
                    "headers": {"Host": "cdn.example.com"},
                },
                "tlsSettings": {
                    "serverName": "cdn.example.com",
                    "alpn": ["http/1.1"],
                    "settings": {"fingerprint": "chrome"},
                },
            },
        }

    def test_reality_uses_domain_as_connect_host(self):
        parsed = parse_xui_inbound(self.node, self._reality())
        self.assertEqual(parsed["connect_host"], "nl1.linkori.org")

    def test_reality_falls_back_to_ip_without_domain(self):
        self.node.domain = ""
        parsed = parse_xui_inbound(self.node, self._reality())
        self.assertEqual(parsed["connect_host"], "198.51.100.10")

    def test_hysteria_uses_domain_as_connect_host(self):
        parsed = parse_xui_inbound(self.node, self._hysteria())
        self.assertEqual(parsed["connect_host"], "nl1.linkori.org")

    def test_hysteria_falls_back_to_ip_without_domain(self):
        self.node.domain = ""
        parsed = parse_xui_inbound(self.node, self._hysteria())
        self.assertEqual(parsed["connect_host"], "198.51.100.10")

    def test_ws_uses_domain_as_connect_host(self):
        parsed = parse_xui_inbound(self.node, self._ws())
        self.assertEqual(parsed["connect_host"], "nl1.linkori.org")

    def test_ws_falls_back_to_sni_without_domain(self):
        self.node.domain = ""
        parsed = parse_xui_inbound(self.node, self._ws())
        self.assertEqual(parsed["connect_host"], "cdn.example.com")


class ProvisioningLimitIpTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="tg_9003", telegram_id=9003)
        self.plan = Plan.objects.create(
            code="test_plan_3",
            name="Тест 3",
            duration_days=30,
            price_kopeks=100,
            max_devices=9,
        )
        self.sub = Subscription.objects.create(
            user=self.user,
            plan=self.plan,
            status=Subscription.Status.ACTIVE,
            max_devices=9,
            expires_at=timezone.now() + timedelta(days=1),
        )

    @patch("billing.tasks.sync_user_subscription_on_all_panels")
    def test_provision_uses_subscription_max_devices(self, sync_all):
        sync_all.return_value = {
            "nodes_total": 0,
            "clients_added": 0,
            "clients_existing": 0,
            "clients_attached": 0,
            "clients_updated": 0,
            "errors": [],
        }

        from billing.tasks import provision_subscription_to_panels

        provision_subscription_to_panels(str(self.sub.id))

        self.assertEqual(sync_all.call_args.kwargs["limit_ip"], 9)

    @patch("billing.tasks.sync_active_subscriptions_to_node")
    def test_node_sync_entry_uses_max_devices_across_active_subscriptions(self, sync_node):
        sync_node.return_value = {"added": 0, "updated": 0, "attached": 0, "errors": 0}
        node = VpnNode.objects.create(
            name="NL-test",
            country_code="NL",
            ip_address="198.51.100.10",
            panel_url="https://panel.example:2053",
            panel_api_token="token",
        )
        second = Plan.objects.create(
            code="test_plan_4",
            name="Тест 4",
            duration_days=30,
            price_kopeks=100,
            max_devices=5,
        )
        Subscription.objects.create(
            user=self.user,
            plan=second,
            status=Subscription.Status.ACTIVE,
            max_devices=5,
            expires_at=timezone.now() + timedelta(days=2),
        )

        from billing.tasks import provision_active_subscriptions_to_node

        provision_active_subscriptions_to_node(node.id)

        entries = sync_node.call_args.kwargs["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["limit_ip"], 9)


class SubscriptionEntriesTests(TestCase):
    def setUp(self):
        self.plan = Plan.objects.create(
            code="test_plan_entries",
            name="Тест entries",
            duration_days=30,
            price_kopeks=100,
            max_devices=10,
        )
        self.active_user = User.objects.create_user(username="tg_9101", telegram_id=9101)
        self.expired_user = User.objects.create_user(username="tg_9102", telegram_id=9102)

    def _sub(self, user, max_devices, expires_in_days, status="active"):
        return Subscription.objects.create(
            user=user,
            plan=self.plan,
            status=status,
            max_devices=max_devices,
            expires_at=timezone.now() + timedelta(days=expires_in_days),
        )

    def test_active_entries_have_enable_true_and_limit_from_subscription(self):
        self._sub(self.active_user, max_devices=4, expires_in_days=3)

        from billing.tasks import collect_subscription_entries

        entries = collect_subscription_entries(only_active=True)

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["user"], self.active_user)
        self.assertTrue(entries[0]["enable"])
        self.assertEqual(entries[0]["limit_ip"], 4)

    def test_all_users_include_expired_clients_as_disabled(self):
        self._sub(self.active_user, max_devices=4, expires_in_days=3)
        self._sub(self.expired_user, max_devices=2, expires_in_days=-3)

        from billing.tasks import collect_subscription_entries

        entries = collect_subscription_entries(only_active=False)
        by_user = {entry["user"].id: entry for entry in entries}

        self.assertEqual(len(by_user), 2)
        self.assertTrue(by_user[self.active_user.id]["enable"])
        self.assertFalse(by_user[self.expired_user.id]["enable"])
        self.assertEqual(by_user[self.expired_user.id]["limit_ip"], 2)

    def test_revoked_subscriptions_are_skipped_in_full_backfill(self):
        self._sub(self.active_user, max_devices=4, expires_in_days=3)
        self._sub(
            self.expired_user,
            max_devices=2,
            expires_in_days=3,
            status=Subscription.Status.REVOKED,
        )

        from billing.tasks import collect_subscription_entries

        entries = collect_subscription_entries(only_active=False)

        self.assertEqual([entry["user"].id for entry in entries], [self.active_user.id])


class SubscriptionLocationDefaultsTests(TestCase):
    def setUp(self):
        clear_location_cache()

    def tearDown(self):
        clear_location_cache()

    def test_default_locations_match_requested_set(self):
        codes = [item["country_code"] for item in get_active_locations()]
        self.assertEqual(len(codes), 15)
        for code in ("US", "JP", "SG", "HK"):
            self.assertIn(code, codes)
        for code in ("CZ", "DK", "MD", "LT", "EU"):
            self.assertNotIn(code, codes)

    def test_seed_command_creates_default_locations(self):
        from io import StringIO

        from django.core.management import call_command

        call_command("seed_subscription_locations", stdout=StringIO())
        self.assertEqual(SubscriptionLocation.objects.count(), 15)

    def test_admin_rows_replace_defaults_and_keep_priority(self):
        SubscriptionLocation.objects.create(
            country_code="us",
            name="США",
            priority=1,
            lat=40.7128,
            lon=-74.006,
        )
        SubscriptionLocation.objects.create(
            country_code="JP",
            name="Япония",
            priority=2,
            lat=35.6762,
            lon=139.6503,
        )

        locations = get_active_locations()
        self.assertEqual([item["country_code"] for item in locations], ["US", "JP"])
        self.assertEqual(get_subscription_country_rank("US")[:2], (0, 0))
        self.assertEqual(get_subscription_country_rank("JP")[:2], (0, 1))
        self.assertEqual(get_subscription_country_rank("NL")[:2], (1, 1000))


@override_settings(ALLOWED_HOSTS=["testserver"])
class PublicServerStatsTests(TestCase):
    def setUp(self):
        self.node = VpnNode.objects.create(
            name="NL-public-stats",
            country_code="NL",
            ip_address="198.51.100.70",
            panel_url="https://panel.example:2053",
            panel_api_token="token",
            is_enabled=True,
        )
        NodeInbound.objects.create(
            node=self.node,
            xui_inbound_id=1,
            protocol=NodeInbound.Protocol.VLESS_REALITY,
            display_name="[Pr 👑] Оранжевый",
            connect_host="198.51.100.70",
            connect_port=443,
            extra_params={"pbk": "pbk", "sni": "nl.example.com", "type": "tcp"},
            is_enabled=True,
            last_latency_ms=120,
        )

    def _public(self, source: str, uri: str, country: str, latency: int | None = 200, active: bool = True):
        return WorkingPublicConfig.objects.create(
            source=source,
            country_code=country,
            uri=uri,
            latency_ms=latency,
            is_active=active,
        )

    def test_map_stats_include_active_public_configs(self):
        de_uri = (
            "vless://11111111-1111-1111-1111-111111111111@198.51.100.80:443"
            "?type=tcp&security=tls&sni=de.example.com#DE public"
        )
        self._public("lte", de_uri, "DE", latency=200)
        # Тот же URI с другого стенда не должен удваивать сервер.
        self._public("wifi", de_uri, "DE", latency=210)
        self._public(
            "lte",
            "vless://22222222-2222-2222-2222-222222222222@198.51.100.81:443"
            "?type=tcp&security=tls&sni=us.example.com#US public",
            "US",
            latency=240,
        )
        # Неактивный конфиг не попадает на карту.
        self._public(
            "lte",
            "vless://33333333-3333-3333-3333-333333333333@198.51.100.82:443"
            "?type=tcp&security=tls&sni=fr.example.com#FR dead",
            "FR",
            latency=300,
            active=False,
        )
        # Страна вне списка доступных локаций не попадает ни в подписку, ни на карту.
        self._public(
            "lte",
            "vless://66666666-6666-6666-6666-666666666666@198.51.100.83:443"
            "?type=tcp&security=tls&sni=cz.example.com#CZ public",
            "CZ",
            latency=220,
        )
        # Копия нашего инбаунда не должна считаться внешним сервером.
        self._public(
            "lte",
            "vless://44444444-4444-4444-4444-444444444444@198.51.100.70:443"
            "?type=tcp&security=reality&sni=nl.example.com#NL own copy",
            "NL",
            latency=130,
        )

        response = self.client.get("/api/nodes/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        by_code = {item["country_code"]: item for item in payload["locations"]}

        self.assertEqual(set(by_code), {"NL", "DE", "US"})
        self.assertEqual(by_code["NL"]["servers"], 1)
        self.assertEqual(by_code["NL"]["configs"], 1)
        self.assertEqual(by_code["DE"]["servers"], 1)
        self.assertEqual(by_code["DE"]["configs"], 1)
        self.assertEqual(by_code["US"]["servers"], 1)
        self.assertEqual(by_code["DE"]["country_name"], "Германия")
        self.assertEqual(payload["total_locations"], 3)
        self.assertEqual(payload["total_servers"], 3)
        self.assertTrue(payload["has_latency"])


class NodeAutoProvisionSignalTests(TestCase):
    def _create_node(self, **overrides):
        data = {
            "name": "NL-auto",
            "country_code": "NL",
            "ip_address": "198.51.100.20",
            "panel_url": "https://panel.example:2053",
            "panel_api_token": "token",
        }
        data.update(overrides)
        return VpnNode.objects.create(**data)

    @patch("billing.tasks.provision_active_subscriptions_to_node.delay")
    def test_new_node_queues_user_provisioning_automatically(self, delay):
        with self.captureOnCommitCallbacks(execute=True):
            node = self._create_node()

        delay.assert_called_once_with(node.id)

    @patch("billing.tasks.provision_active_subscriptions_to_node.delay")
    def test_probe_uuid_update_does_not_trigger_provisioning(self, delay):
        node = self._create_node()
        delay.reset_mock()

        with self.captureOnCommitCallbacks(execute=True):
            node.probe_xray_uuid = "11111111-1111-1111-1111-111111111111"
            node.save(update_fields=["probe_xray_uuid"])

        delay.assert_not_called()

    @patch("billing.tasks.provision_active_subscriptions_to_node.delay")
    def test_enabling_disabled_node_queues_user_provisioning(self, delay):
        node = self._create_node(is_enabled=False)
        delay.reset_mock()

        with self.captureOnCommitCallbacks(execute=True):
            node.is_enabled = True
            node.save(update_fields=["is_enabled"])

        delay.assert_called_once_with(node.id)

    @patch("billing.tasks.provision_active_subscriptions_to_node.delay")
    def test_panel_connection_change_queues_user_provisioning(self, delay):
        node = self._create_node()
        delay.reset_mock()

        with self.captureOnCommitCallbacks(execute=True):
            node.panel_url = "https://panel2.example:2053"
            node.save(update_fields=["panel_url"])

        delay.assert_called_once_with(node.id)
