"""Binary sensor platform for ntopng integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN
from .coordinator import NtopngCoordinator, NtopngData


@dataclass(frozen=True, kw_only=True)
class NtopngBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes ntopng binary sensor entity."""

    value_fn: Callable[[NtopngData], bool | None]
    attr_fn: Callable[[NtopngData], dict[str, Any]] | None = None


BINARY_SENSOR_DESCRIPTIONS: tuple[NtopngBinarySensorEntityDescription, ...] = (
    NtopngBinarySensorEntityDescription(
        key="api_healthy",
        translation_key="api_healthy",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.health.api_healthy,
        attr_fn=lambda data: {
            "status": data.health.api_status,
            "reason": data.health.api_status_reason,
            "latency_ms": round(data.health.api_latency_ms, 1),
            "consecutive_errors": data.health.consecutive_errors,
        },
    ),
    NtopngBinarySensorEntityDescription(
        key="has_alerts",
        translation_key="has_alerts",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda data: data.engaged_alerts > 0,
        attr_fn=lambda data: {
            "total_alerts": data.engaged_alerts,
            "error": data.engaged_alerts_error,
            "warning": data.engaged_alerts_warning,
            "notice": data.engaged_alerts_notice,
        },
    ),
    NtopngBinarySensorEntityDescription(
        key="has_blacklisted_hosts",
        translation_key="has_blacklisted_hosts",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda data: data.host_aggregates.blacklisted_hosts > 0
        if data.host_aggregates.blacklisted_hosts is not None
        else None,
        attr_fn=lambda data: {
            "blacklisted_count": data.host_aggregates.blacklisted_hosts,
            "total_hosts_analyzed": data.host_aggregates.total_hosts_analyzed,
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ntopng binary sensors based on a config entry."""
    coordinator: NtopngCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[BinarySensorEntity] = []

    for description in BINARY_SENSOR_DESCRIPTIONS:
        entities.append(NtopngBinarySensor(coordinator, description))

    async_add_entities(entities)


class NtopngBinarySensor(CoordinatorEntity[NtopngCoordinator], BinarySensorEntity):
    """Representation of an ntopng binary sensor."""

    entity_description: NtopngBinarySensorEntityDescription
    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: NtopngCoordinator,
        description: NtopngBinarySensorEntityDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator)
        self.entity_description = description

        self._attr_unique_id = (
            f"{coordinator.base_url}_{coordinator.interface_id}_{description.key}"
        )

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information."""
        return DeviceInfo(
            identifiers={(DOMAIN, f"{self.coordinator.base_url}_{self.coordinator.interface_id}")},
            name=f"ntopng {self.coordinator.data.interface_name}",
            manufacturer="ntop",
            model="ntopng Network Monitor",
            sw_version=None,  # clears the "detected" that older versions stored
            configuration_url=self.coordinator.base_url,
        )

    @property
    def is_on(self) -> bool | None:
        """Return true if the binary sensor is on."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra state attributes."""
        if self.entity_description.attr_fn:
            return self.entity_description.attr_fn(self.coordinator.data)
        return None
