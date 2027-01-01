"""Reconfiguration through the real flow, with a real setup of the integration.

The connection test and the data fetch are replaced by fakes that yield, as
network calls do. That matters: the update listener's reload can run to
completion while the flow is still inside async_update_entry.
"""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.ntopng as integration
from custom_components.ntopng import config_flow
from custom_components.ntopng.const import (
    AUTH_TOKEN,
    CONF_INTERFACE_ID,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_URL,
    CONF_VERIFY_SSL,
    DOMAIN,
)
from custom_components.ntopng.coordinator import NtopngCoordinator, NtopngData

DATA = {
    CONF_URL: "https://ntopng.example:3001",
    CONF_INTERFACE_ID: 0,
    CONF_VERIFY_SSL: False,
    CONF_TOKEN: "old-token",
}


class FakeNtopng:
    """Counts real setups while standing in for the ntopng server."""

    def __init__(self) -> None:
        self.setups = 0
        self.fail = False
        self.tokens: list[str] = []
        self.interface_name = "eth0"


@pytest.fixture
def server() -> FakeNtopng:
    fake = FakeNtopng()
    real_setup = integration.async_setup_entry

    async def setup(hass, entry):
        fake.setups += 1
        return await real_setup(hass, entry)

    async def update(coordinator):
        await asyncio.sleep(0.01)
        fake.tokens.append(coordinator._token)
        if fake.fail:
            raise UpdateFailed("ntopng is down")
        return NtopngData()

    async def test_connection(_flow, _url, _auth_method, **_kwargs):
        await asyncio.sleep(0.01)
        return None, "", [{"ifid": 0, "name": fake.interface_name}]

    with (
        patch.object(integration, "async_setup_entry", setup),
        patch.object(NtopngCoordinator, "_async_update_data", update),
        patch.object(config_flow.NtopngConfigFlow, "_async_test_connection", test_connection),
    ):
        yield fake


async def _add_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, data=dict(DATA), title="ntopng - eth0", unique_id="ntopng.example:3001_0"
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry, token: str):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"auth_method": AUTH_TOKEN}
    )
    assert result["step_id"] == "reconfigure_token"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: DATA[CONF_URL], CONF_TOKEN: token, CONF_VERIFY_SSL: False}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    return result


@pytest.mark.parametrize("change", ["data", "title", "none"])
async def test_reconfigure_of_a_loaded_entry_sets_up_once(
    hass: HomeAssistant, server: FakeNtopng, change: str
) -> None:
    entry = await _add_entry(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert len(entry.update_listeners) == 1
    server.setups = 0
    token = "new-token" if change == "data" else "old-token"
    server.interface_name = "eth1" if change == "title" else "eth0"

    result = await _reconfigure(hass, entry, token)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert server.setups == 1
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data[CONF_TOKEN] == token
    assert server.tokens[-1] == token
    assert entry.title == "ntopng - eth0"  # could be a name the user chose
    assert len(entry.update_listeners) == 1
    await hass.config_entries.async_unload(entry.entry_id)


async def test_reconfigure_recovers_an_entry_whose_setup_was_failing(
    hass: HomeAssistant, server: FakeNtopng
) -> None:
    server.fail = True
    entry = await _add_entry(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not entry.update_listeners
    server.setups = 0
    server.fail = False

    result = await _reconfigure(hass, entry, "new-token")

    assert result["reason"] == "reconfigure_successful"
    assert server.setups == 1
    assert entry.state is ConfigEntryState.LOADED
    await hass.config_entries.async_unload(entry.entry_id)


async def test_options_change_on_a_loaded_entry_reloads_once(
    hass: HomeAssistant, server: FakeNtopng
) -> None:
    entry = await _add_entry(hass)
    server.setups = 0

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(flow["flow_id"], {CONF_SCAN_INTERVAL: 120})
    await hass.async_block_till_done(wait_background_tasks=True)

    assert server.setups == 1
    assert hass.data[DOMAIN][entry.entry_id].update_interval.total_seconds() == 120
    await hass.config_entries.async_unload(entry.entry_id)


async def test_first_time_setup_creates_the_entry(hass: HomeAssistant, server: FakeNtopng) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"auth_method": AUTH_TOKEN}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: DATA[CONF_URL], CONF_TOKEN: "first-token", CONF_VERIFY_SSL: False}
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_URL] == DATA[CONF_URL]
    assert result["data"][CONF_TOKEN] == "first-token"
    assert result["data"][CONF_INTERFACE_ID] == 0
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state is ConfigEntryState.LOADED
    assert server.setups == 1
    await hass.config_entries.async_unload(entry.entry_id)
