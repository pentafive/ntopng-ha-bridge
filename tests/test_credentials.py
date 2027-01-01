"""Tokens and passwords in the dialogs, changing them, and what a failed request shows."""
from __future__ import annotations

import time
from unittest.mock import patch

import pytest
import voluptuous as vol
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import TextSelector
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ntopng import config_flow, coordinator
from custom_components.ntopng.const import (
    API_FLOW_ALERTS,
    API_FLOWS_BY_L4,
    API_FLOWS_BY_L7,
    API_HOSTS,
    API_INTERFACE_DATA,
    API_TRAFFIC_BY_L7,
    AUTH_BASIC,
    AUTH_TOKEN,
    DOMAIN,
)
from custom_components.ntopng.coordinator import NtopngCoordinator

URL = "https://ntopng.example:3001"
TOKEN_ENTRY = {"url": URL, "interface_id": 0, "verify_ssl": False, "token": "old-token"}
BASIC_ENTRY = {
    "url": URL,
    "interface_id": 0,
    "verify_ssl": False,
    "username": "monitor",
    "password": "old-password",
}
# As ntopng 6.6 answers
ANSWERS = {
    API_FLOWS_BY_L4: [{"id": 1, "count": 150}, {"id": 6, "count": 596}, {"id": 17, "count": 1098}],
    API_FLOWS_BY_L7: [{"name": "TLS", "count": 496}, {"name": "DNS", "count": 897}],
    API_TRAFFIC_BY_L7: [
        {"application": {"label": "DNS"}, "flows": "1,126", "tot_traffic": 2048},
        {"application": {"label": "QUIC.YouTube"}, "flows": "23", "tot_traffic": 57212577},
    ],
    API_HOSTS: [
        {"host": {"is_blacklisted": True, "country": "US"}, "score": 109, "alerts": 0},
        {"host": {"country": "DE"}, "score": 7, "alerts": 2},
        {"host": {"country": "US"}, "score": 0, "alerts": 0},
        {"host": {"country": ""}, "score": 0, "alerts": 0},
    ],
    API_FLOW_ALERTS: {
        "records": [
            {
                "flow": {"srv_ip": {"ip": address}},
                "total_bytes": {"bytes_sent": sent, "bytes_rcvd": received},
            }
            # a scan seen in the wrong direction, two real contacts with one
            # server, and a server that never answered
            for address, sent, received in (
                ("203.0.113.9", 0, 74),
                ("198.51.100.7", 900, 5000),
                ("198.51.100.7", 400, 700),
                ("198.51.100.8", 60, 0),
            )
        ]
    },
}
INTERFACE = {
    "ifname": "eth0",
    "num_flows": 1,
    "throughput_bps": 37500000.0,
    "throughput": {"download": {"bps": 37000000.0}, "upload": {"bps": 500000.0}},
    "system_host_stats": {"cpu_load": 0.58, "cpu_states": {"idle": 75.5, "iowait": 2.5}},
}


class FakeResponse:
    def __init__(self, status: int, body=None, location: str = "") -> None:
        self.status = status
        self.headers = {"Location": location}
        self._body = body

    async def json(self):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc) -> None:
        return None


class FakeSession:
    """Answers the connection test and remembers what was sent."""

    def __init__(self) -> None:
        self.response = FakeResponse(200, {"rc": 0, "rsp": [{"ifid": 0, "name": "eth0"}]})
        self.sent: list[tuple[str, str]] = []

    def get(self, url, *, auth=None, headers=None, **_kwargs):
        secret = (headers or {}).get("Authorization") or f"{auth.login}:{auth.password}"
        self.sent.append((url, secret))
        return self.response


@pytest.fixture
def session():
    fake = FakeSession()
    with patch.object(config_flow, "async_get_clientsession", lambda *_a, **_k: fake):
        yield fake


@pytest.fixture
def api():
    """Answers for the running integration; None is a failed request."""
    answers = {API_INTERFACE_DATA: INTERFACE, **ANSWERS}

    async def request(_self, endpoint, params):
        assert params["ifid"] in ("0", "1", "3")
        assert "perPage" not in params, "ntopng would save it as the user's setting"
        if endpoint == API_HOSTS:
            assert (params["start"], params["length"]) == ("0", "1000")
            assert (params["sort"], params["order"]) == ("score", "desc")
        if endpoint == API_FLOW_ALERTS:
            assert params["alert_id"] == "13;eq"
            assert int(params["epoch_end"]) - int(params["epoch_begin"]) == 3600
            assert abs(int(params["epoch_end"]) - time.time()) < 60
            assert (params["start"], params["length"]) == ("0", "100")
        return answers[endpoint]

    with patch.object(NtopngCoordinator, "_async_api_request", request):
        yield answers


def _field(result, name):
    (key,) = [k for k in result["data_schema"].schema if k == name]
    return key, result["data_schema"].schema[key]


def _prefilled(result) -> dict:
    """What the browser is sent as the content of the fields."""
    return {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description and "suggested_value" in key.description
    } | {
        str(key): key.default()
        for key in result["data_schema"].schema
        if not isinstance(key.default, vol.Undefined)
    }


async def _start(hass, method, entry=None):
    if entry:
        result = await entry.start_reconfigure_flow(hass)
    else:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"auth_method": method}
    )


async def _send(hass, result, **values):
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


async def _add(hass, data, **kwargs):
    kwargs = {"title": "ntopng - eth0", "unique_id": "ntopng.example:3001_0", **kwargs}
    entry = MockConfigEntry(domain=DOMAIN, data=data, **kwargs)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    return entry


@pytest.mark.parametrize("reconfigure", [False, True])
@pytest.mark.parametrize(("method", "name"), [(AUTH_TOKEN, "token"), (AUTH_BASIC, "password")])
async def test_secrets_are_masked(hass, api, session, method, name, reconfigure) -> None:
    entry = await _add(hass, TOKEN_ENTRY if name == "token" else BASIC_ENTRY) if reconfigure else None
    result = await _start(hass, method, entry)
    _key, field = _field(result, name)
    assert isinstance(field, TextSelector)
    assert field.config["type"] == "password"


async def test_an_error_keeps_what_was_typed_except_the_password(hass, session) -> None:
    session.response = FakeResponse(500)
    result = await _start(hass, AUTH_BASIC)
    assert _prefilled(result) == {"url": "https://", "username": "admin", "verify_ssl": False}
    result = await _send(hass, result, url=URL, username="monitor", password="hunter2")
    assert result["errors"] == {"base": "cannot_connect"}
    assert result["description_placeholders"]["error_detail"] == "HTTP error 500"
    assert _prefilled(result) == {"url": URL, "username": "monitor", "verify_ssl": False}
    assert "hunter2" not in str(result)


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (FakeResponse(401), "invalid_auth"),
        (FakeResponse(403), "invalid_auth"),
        (FakeResponse(302, location="/lua/login.lua"), "invalid_auth"),
        (FakeResponse(302, location="/lua/not_found.lua"), "cannot_connect"),
        (FakeResponse(404), "cannot_connect"),
        (FakeResponse(200, {"rc": -1, "rc_str": "NO"}), "cannot_connect"),
    ],
)
async def test_a_refused_login_is_told_apart(hass, session, response, error) -> None:
    session.response = response
    result = await _start(hass, AUTH_TOKEN)
    result = await _send(hass, result, url=URL, token="t")
    assert result["errors"] == {"base": error}


@pytest.mark.parametrize(
    ("typed", "shown"),
    [
        ("https://admin:hunter2@ntopng.example", "https://ntopng.example"),
        ("http://admin:hunter2@ntopng.example/x", "http://ntopng.example/x"),
        ("admin:hunter2@ntopng.example", "http://ntopng.example"),
        ("//admin:hunter2@ntopng.example", "http://ntopng.example"),
        ("https://admin:a/hunter2@ntopng.example", "https://ntopng.example"),
    ],
)
async def test_credentials_in_the_url_are_refused(hass, session, caplog, typed, shown) -> None:
    result = await _start(hass, AUTH_TOKEN)
    result = await _send(hass, result, url=typed, token="t")
    assert result["errors"] == {"base": "url_credentials"}
    assert not session.sent
    assert "hunter2" not in caplog.text
    assert _prefilled(result)["url"] == shown


@pytest.mark.parametrize(
    ("data", "method", "secret"),
    [(TOKEN_ENTRY, AUTH_TOKEN, "Token old-token"), (BASIC_ENTRY, AUTH_BASIC, "monitor:old-password")],
)
async def test_reconfigure_keeps_a_secret_left_empty(hass, api, session, data, method, secret) -> None:
    entry = await _add(hass, data)
    result = await entry.start_reconfigure_flow(hass)
    key, _field_type = _field(result, "auth_method")
    assert key.default() == method
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"auth_method": method})
    assert "old-" not in str(_prefilled(result))
    assert _prefilled(result)["url"] == URL

    values = {k: v for k, v in data.items() if k in ("url", "username")}
    result = await _send(hass, result, **values, verify_ssl=True)
    assert result["reason"] == "reconfigure_successful"
    assert session.sent[-1][1] == secret
    assert entry.data == {**data, "verify_ssl": True}


async def test_changing_the_method_needs_the_new_secret(hass, api, session) -> None:
    entry = await _add(hass, TOKEN_ENTRY)
    result = await _start(hass, AUTH_BASIC, entry)
    assert _field(result, "password")[0].__class__.__name__ == "Required"
    result = await _send(hass, result, url=URL, username="monitor", password="")
    assert result["errors"] == {"base": "password_required"}
    result = await _send(hass, result, url=URL, username="monitor", password="new")
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**BASIC_ENTRY, "password": "new"}


async def test_a_new_address_keeps_the_entities(hass, api, session) -> None:
    entry = await _add(hass, TOKEN_ENTRY)
    entities, devices = er.async_get(hass), dr.async_get(hass)

    def ids():
        found = er.async_entries_for_config_entry(entities, entry.entry_id)
        return {e.entity_id: e.unique_id.rsplit("_0_", 1)[1] for e in found}

    before = ids()
    (device,) = dr.async_entries_for_config_entry(devices, entry.entry_id)

    result = await _start(hass, AUTH_TOKEN, entry)
    result = await _send(hass, result, url="https://new.example:3001/")

    assert result["reason"] == "reconfigure_successful"
    assert len(before) > 30
    assert ids() == before
    (after,) = dr.async_entries_for_config_entry(devices, entry.entry_id)
    assert after.id == device.id
    assert after.identifiers == {(DOMAIN, "https://new.example:3001_0")}
    assert entry.unique_id == "new.example:3001_0"
    assert hass.states.get("sensor.ntopng_eth0_udp_flows").state == "1098"


async def test_leftovers_of_an_earlier_address_change_do_not_block(hass, api, session) -> None:
    """Older versions left the first set of entities behind."""
    entry = await _add(hass, TOKEN_ENTRY)
    entities, devices = er.async_get(hass), dr.async_get(hass)
    old_device = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "https://new.example:3001_0")}
    )
    entities.async_get_or_create(
        "sensor",
        DOMAIN,
        "https://new.example:3001_0_udp_flows",
        config_entry=entry,
        device_id=old_device.id,
    )
    result = await _start(hass, AUTH_TOKEN, entry)
    result = await _send(hass, result, url="https://new.example:3001")
    assert result["reason"] == "reconfigure_successful"
    assert (
        entities.async_get("sensor.ntopng_eth0_udp_flows").unique_id
        == "https://new.example:3001_0_udp_flows"
    )
    assert len(dr.async_entries_for_config_entry(devices, entry.entry_id)) == 1


# Up to 2.0.1, reconfigure left the unique ID of the first address behind
@pytest.mark.parametrize("unique_id", ["other.example_0", "older.example_0"])
async def test_an_interface_that_is_set_up_is_refused(hass, api, session, unique_id) -> None:
    entry = await _add(hass, TOKEN_ENTRY)
    MockConfigEntry(
        domain=DOMAIN, unique_id=unique_id, data={**TOKEN_ENTRY, "url": "https://other.example/"}
    ).add_to_hass(hass)
    result = await _start(hass, AUTH_TOKEN, entry)
    result = await _send(hass, result, url="https://other.example")
    assert result["reason"] == "already_configured"
    assert entry.data == TOKEN_ENTRY
    result = await _start(hass, AUTH_TOKEN)
    result = await _send(hass, result, url="https://other.example", token="t")
    assert result["reason"] == "already_configured"


async def test_swapped_unique_ids_are_corrected_together(hass, api, session) -> None:
    """Each entry has the ID another one needs, or keeps an address from being used."""
    urls = ["https://a.example", "https://b.example"]
    entries = [
        MockConfigEntry(domain=DOMAIN, unique_id=unique_id, data={**TOKEN_ENTRY, "url": url})
        for url, unique_id in zip(urls, ["b.example_0", "a.example_0"], strict=True)
    ]
    free = MockConfigEntry(
        domain=DOMAIN,
        unique_id="c.example_0",
        data={**TOKEN_ENTRY, "url": "https://d.example"},
        disabled_by=ConfigEntryDisabler.USER,
    )
    for entry in (*entries, free):
        entry.add_to_hass(hass)
    result = await _start(hass, AUTH_TOKEN)
    result = await _send(hass, result, url="https://c.example", token="t")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert [e.unique_id for e in (*entries, free)] == ["a.example_0", "b.example_0", "d.example_0"]


async def test_an_old_unique_id_is_corrected(hass, api) -> None:
    entry = await _add(hass, TOKEN_ENTRY, unique_id="older.example_0")
    assert entry.unique_id == "ntopng.example:3001_0"


async def test_an_address_that_starts_like_another(hass, api, session) -> None:
    """Only the entities of the old address move, whatever the new one looks like."""
    entry = await _add(hass, {**TOKEN_ENTRY, "url": f"{URL}/n", "interface_id": 1})
    entities = er.async_get(hass)
    new = f"{URL}/n_1_backup"
    for item in ("udp_flows", "tcp_flows"):
        entities.async_get_or_create("sensor", DOMAIN, f"{new}_1_{item}", config_entry=entry)
    session.response = FakeResponse(200, {"rc": 0, "rsp": [{"ifid": 1, "name": "eth0"}]})
    result = await _start(hass, AUTH_TOKEN, entry)
    result = await _send(hass, result, url=new)
    assert result["reason"] == "reconfigure_successful"
    found = er.async_entries_for_config_entry(entities, entry.entry_id)
    assert all(e.unique_id.startswith(f"{new}_1_") for e in found)
    assert entities.async_get("sensor.ntopng_eth0_udp_flows").unique_id == f"{new}_1_udp_flows"


async def test_disabled_and_renamed_entities_move_too(hass, api, session) -> None:
    entry = await _add(hass, TOKEN_ENTRY)
    entities = er.async_get(hass)
    entities.async_update_entity(
        "sensor.ntopng_eth0_udp_flows",
        new_entity_id="sensor.my_udp",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    result = await _start(hass, AUTH_TOKEN, entry)
    await _send(hass, result, url="https://new.example")
    moved = entities.async_get("sensor.my_udp")
    assert moved.unique_id == "https://new.example_0_udp_flows"
    assert moved.disabled_by is er.RegistryEntryDisabler.USER


@pytest.mark.parametrize(
    ("title", "after"),
    [("ntopng - Firewall", "ntopng - Firewall"), ("ntopng - eth3", "ntopng - eth0")],
)
async def test_reconfigure_offers_the_current_interface_and_keeps_a_chosen_name(
    hass, api, session, title, after
) -> None:
    session.response = FakeResponse(
        200, {"rc": 0, "rsp": [{"ifid": 0, "name": "eth0"}, {"ifid": 3, "name": "eth3"}]}
    )
    entry = await _add(
        hass, {**TOKEN_ENTRY, "interface_id": 3}, title=title, unique_id="ntopng.example:3001_3"
    )
    result = await _start(hass, AUTH_TOKEN, entry)
    result = await _send(hass, result, url=URL)
    assert result["step_id"] == "interface"
    assert _field(result, "interface_id")[0].default() == 3
    result = await _send(hass, result, interface_id=0)
    assert result["reason"] == "reconfigure_successful"
    assert entry.title == after


async def test_a_name_that_fits_the_new_server_is_kept(hass, api, session) -> None:
    session.response = FakeResponse(200, {"rc": 0, "rsp": [{"ifid": 0, "name": "eth9"}]})
    entry = await _add(hass, TOKEN_ENTRY, title="ntopng - eth9")
    session.response = FakeResponse(
        200, {"rc": 0, "rsp": [{"ifid": 0, "name": "eth9"}, {"ifid": 3, "name": "eth3"}]}
    )
    result = await _start(hass, AUTH_TOKEN, entry)
    result = await _send(hass, result, url="https://new.example")
    result = await _send(hass, result, interface_id=3)
    assert result["reason"] == "reconfigure_successful"
    assert entry.title == "ntopng - eth9"


FROM_REQUEST = {
    API_FLOWS_BY_L4: {
        "sensor.ntopng_eth0_udp_flows": "1098",
        "sensor.ntopng_eth0_tcp_flows": "596",
    },
    API_FLOWS_BY_L7: {"sensor.ntopng_eth0_top_protocol": "DNS"},
    API_TRAFFIC_BY_L7: {"sensor.ntopng_eth0_top_protocol_by_traffic": "QUIC.YouTube"},
    API_HOSTS: {
        "sensor.ntopng_eth0_unique_countries": "2",
        "sensor.ntopng_eth0_blacklisted_hosts": "1",
        "sensor.ntopng_eth0_total_risk_score": "116",
        "binary_sensor.ntopng_eth0_has_blacklisted_hosts": "on",
    },
    API_FLOW_ALERTS: {"sensor.ntopng_eth0_blacklisted_servers_contacted": "1"},
}


@pytest.mark.parametrize("answer", [None, "", False, "<html>", {"rows": 1}, [{"new": "layout"}]])
@pytest.mark.parametrize("failed", FROM_REQUEST)
async def test_a_failed_request_shows_unknown_instead_of_zero(hass, api, failed, answer) -> None:
    """Only the sensors made from that request; the others keep working."""
    api[failed] = answer
    await _add(hass, TOKEN_ENTRY)
    for request, sensors in FROM_REQUEST.items():
        for name, value in sensors.items():
            expected = "unknown" if request == failed else value
            assert hass.states.get(name).state == expected, name
    assert hass.states.get("sensor.ntopng_eth0_active_flows").state == "1"


async def test_attributes_say_what_was_counted(hass: HomeAssistant, api) -> None:
    await _add(hass, TOKEN_ENTRY)
    top = hass.states.get("sensor.ntopng_eth0_top_protocol").attributes
    assert (top["flow_count"], top["total_flows_analyzed"]) == (897, 1844)
    risk = hass.states.get("sensor.ntopng_eth0_total_risk_score").attributes
    assert (risk["hosts_analyzed"], risk["hosts_with_alerts"]) == (4, 1)
    traffic = hass.states.get("sensor.ntopng_eth0_top_protocol_by_traffic").attributes
    assert (traffic["bytes"], traffic["bytes_formatted"]) == (57212577, "54.56 MB")
    contacted = hass.states.get("sensor.ntopng_eth0_blacklisted_servers_contacted").attributes
    assert contacted["addresses"] == ["198.51.100.7"]
    countries = hass.states.get("sensor.ntopng_eth0_unique_countries").attributes
    assert countries["countries"] == ["DE", "US"]


@pytest.mark.parametrize("empty", [[], {}])
async def test_no_flows_or_hosts_is_a_real_zero(hass: HomeAssistant, api, empty) -> None:
    api.update(dict.fromkeys(ANSWERS, empty))
    await _add(hass, TOKEN_ENTRY)
    assert hass.states.get("sensor.ntopng_eth0_udp_flows").state == "0"
    assert hass.states.get("sensor.ntopng_eth0_blacklisted_hosts").state == "0"
    assert hass.states.get("sensor.ntopng_eth0_blacklisted_servers_contacted").state == "0"
    assert hass.states.get("binary_sensor.ntopng_eth0_has_blacklisted_hosts").state == "off"
    assert hass.states.get("sensor.ntopng_eth0_top_protocol").state == "unknown"


async def test_speeds_are_in_bits_and_cpu_in_percent(hass: HomeAssistant, api) -> None:
    """ntopng sends bytes per second under the name bps, and a load average."""
    await _add(hass, TOKEN_ENTRY)
    for name, value in (
        ("network_throughput", 300000000),
        ("download_speed", 296000000),
        ("upload_speed", 4000000),
        ("cpu_load", 22),
    ):
        assert float(hass.states.get(f"sensor.ntopng_eth0_{name}").state) == value
    assert hass.states.get("sensor.ntopng_eth0_cpu_load").attributes["load_average"] == 0.58
    api[API_INTERFACE_DATA] = {"ifname": "eth0"}
    await hass.data[DOMAIN][hass.config_entries.async_entries(DOMAIN)[0].entry_id].async_refresh()
    assert hass.states.get("sensor.ntopng_eth0_cpu_load").state == "unknown"


async def test_too_many_alerts_to_say_none(hass: HomeAssistant, api) -> None:
    scan = ANSWERS[API_FLOW_ALERTS]["records"][0]
    api[API_FLOW_ALERTS] = {"records": [scan] * 100}
    await _add(hass, TOKEN_ENTRY)
    name = "sensor.ntopng_eth0_blacklisted_servers_contacted"
    assert hass.states.get(name).state == "unknown"
    api[API_FLOW_ALERTS] = {"records": [scan] * 99}
    await hass.data[DOMAIN][hass.config_entries.async_entries(DOMAIN)[0].entry_id].async_refresh()
    assert hass.states.get(name).state == "0"


@pytest.mark.parametrize("problem", ["HTTP 500", "unexpected answer"])
async def test_requests_go_to_the_right_place_and_a_failure_is_logged_once(
    hass: HomeAssistant, caplog, problem
) -> None:
    get = "/lua/rest/v2/get/"
    answers = {
        get + "interface/data.lua": INTERFACE,
        get + "flow/l4/counters.lua": ANSWERS[API_FLOWS_BY_L4],
        get + "flow/l7/counters.lua": ANSWERS[API_FLOWS_BY_L7],
        get + "flow/aggregated_live_flows.lua": ANSWERS[API_TRAFFIC_BY_L7],
        get + "host/active_list.lua": ANSWERS[API_HOSTS],
        get + "flow/alert/list.lua": ANSWERS[API_FLOW_ALERTS],
    }
    broken = get + "flow/l4/counters.lua"
    down = True

    class Server:
        def get(self, url, **_kwargs):
            path = url.removeprefix(URL).partition("?")[0]
            if path == broken and down:
                if problem == "HTTP 500":
                    return FakeResponse(500)
                return FakeResponse(200, {"rc": 0, "rsp": [{"new": "layout"}]})
            return FakeResponse(200, {"rc": 0, "rsp": answers[path]})

    with patch.object(coordinator, "async_get_clientsession", lambda *_a, **_k: Server()):
        entry = await _add(hass, TOKEN_ENTRY)
        poll = hass.data[DOMAIN][entry.entry_id].async_refresh
        await poll()
        assert hass.states.get("sensor.ntopng_eth0_udp_flows").state == "unknown"
        assert hass.states.get("sensor.ntopng_eth0_top_protocol").state == "DNS"
        assert [r.levelname for r in caplog.records if problem in r.message].count("ERROR") == 1
        down = False
        await poll()
        assert hass.states.get("sensor.ntopng_eth0_udp_flows").state == "1098"
        assert caplog.text.count("works again") == 1
        await poll()
        assert caplog.text.count("works again") == 1
        down = True
        await poll()
        assert [r.levelname for r in caplog.records if problem in r.message].count("ERROR") == 2


async def test_the_made_up_version_is_cleared(hass: HomeAssistant, api) -> None:
    """Home Assistant keeps a stored version until it is set to nothing."""
    entry = MockConfigEntry(domain=DOMAIN, data=TOKEN_ENTRY)
    entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, f"{URL}_0")}, sw_version="detected"
    )
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert devices.async_get(device.id).sw_version is None


async def test_config_flow_result_types(hass: HomeAssistant, api, session) -> None:
    result = await _start(hass, AUTH_BASIC)
    result = await _send(hass, result, url=URL, username="monitor", password="old-password")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == BASIC_ENTRY
