"""Tests for the ntopng options flow and reconfiguration."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ntopng.config_flow import NtopngConfigFlow
from custom_components.ntopng.const import (
    AUTH_TOKEN,
    CONF_INTERFACE_ID,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_URL,
    CONF_VERIFY_SSL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

ENTRY_DATA = {
    CONF_URL: "https://ntopng.example:3001",
    CONF_INTERFACE_ID: 0,
    CONF_VERIFY_SSL: False,
    CONF_TOKEN: "old-token",
}


def _entry(hass: HomeAssistant, **kwargs) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        title="ntopng - eth0",
        unique_id="ntopng.example:3001_0",
        **kwargs,
    )
    entry.add_to_hass(hass)
    return entry


async def test_options_flow_opens_and_saves(hass: HomeAssistant) -> None:
    """The Configure dialog opens; it crashed on Home Assistant 2025.12 and newer."""
    entry = _entry(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    (key,) = [k for k in result["data_schema"].schema if k == CONF_SCAN_INTERVAL]
    assert key.default() == DEFAULT_SCAN_INTERVAL

    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 120}
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_SCAN_INTERVAL: 120}


async def test_options_flow_shows_the_saved_interval(hass: HomeAssistant) -> None:
    entry = _entry(hass, options={CONF_SCAN_INTERVAL: 45})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    (key,) = [k for k in result["data_schema"].schema if k == CONF_SCAN_INTERVAL]
    assert key.default() == 45


@pytest.mark.parametrize("interval", [10, 3600])
async def test_options_flow_accepts_the_range_limits(hass: HomeAssistant, interval: int) -> None:
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: interval}
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_SCAN_INTERVAL] == interval


@pytest.mark.parametrize("interval", [9, 3601])
async def test_options_flow_rejects_out_of_range_interval(
    hass: HomeAssistant, interval: int
) -> None:
    entry = _entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_SCAN_INTERVAL: interval}
        )


def _reconfigure_flow(hass: HomeAssistant, entry: MockConfigEntry, token: str) -> NtopngConfigFlow:
    """A flow at its final step, as it is after the user confirmed new settings."""
    flow = NtopngConfigFlow()
    flow.hass = hass
    flow.flow_id = "test-flow"
    flow.handler = DOMAIN
    flow.context = {"source": "reconfigure", "entry_id": entry.entry_id}
    flow._url = ENTRY_DATA[CONF_URL]
    flow._auth_method = AUTH_TOKEN
    flow._token = token
    flow._verify_ssl = False
    flow._reconfig_entry = entry
    return flow


@pytest.mark.parametrize(
    ("has_listener", "token", "listener_calls", "scheduled"),
    [
        (True, "new-token", 1, 0),  # loaded entry, changed data: the listener reloads
        (True, "old-token", 0, 1),  # loaded entry, nothing changed: reload here
        (False, "new-token", 0, 1),  # setup never finished: no listener, reload here
        (False, "old-token", 0, 1),
    ],
)
async def test_reconfigure_reloads_exactly_once(
    hass: HomeAssistant, has_listener: bool, token: str, listener_calls: int, scheduled: int
) -> None:
    entry = _entry(hass)
    calls: list[str] = []

    async def listener(_hass: HomeAssistant, changed) -> None:
        calls.append(changed.entry_id)

    if has_listener:
        entry.add_update_listener(listener)
    flow = _reconfigure_flow(hass, entry, token)

    with patch.object(hass.config_entries, "async_schedule_reload") as schedule:
        result = await flow._async_create_entry(0)
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_TOKEN] == token
    assert entry.title == "ntopng - eth0"
    assert len(calls) == listener_calls
    assert schedule.call_count == scheduled
    assert len(calls) + schedule.call_count == 1


async def test_setup_registers_the_listener_that_reloads_on_change(hass: HomeAssistant) -> None:
    """The reload-once logic relies on setup registering an update listener."""
    entry = _entry(hass)
    coordinator = MagicMock()
    coordinator.async_config_entry_first_refresh = AsyncMock()
    with (
        patch("custom_components.ntopng.NtopngCoordinator", return_value=coordinator),
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()),
    ):
        from custom_components.ntopng import async_setup_entry

        assert await async_setup_entry(hass, entry) is True
    assert len(entry.update_listeners) == 1

    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        hass.config_entries.async_update_entry(entry, options={CONF_SCAN_INTERVAL: 300})
        await hass.async_block_till_done()
    reload.assert_awaited_once_with(entry.entry_id)


async def test_first_time_setup_aborts_on_a_duplicate(hass: HomeAssistant) -> None:
    entry = _entry(hass)  # already configured for this host and interface
    flow = NtopngConfigFlow()
    flow.hass = hass
    flow.flow_id = "test-flow"
    flow.handler = DOMAIN
    flow.context = {"source": "user"}
    flow._url = ENTRY_DATA[CONF_URL]
    flow._auth_method = AUTH_TOKEN
    flow._token = "another-token"

    with patch.object(flow, "_async_current_entries", return_value=[entry]):
        result = await flow._async_create_entry(0)
    assert result["reason"] == "already_configured"
