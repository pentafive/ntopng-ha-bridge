"""Sensor platform for ntopng integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    UnitOfDataRate,
    UnitOfInformation,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN
from .coordinator import NtopngCoordinator, NtopngData


@dataclass(frozen=True, kw_only=True)
class NtopngSensorEntityDescription(SensorEntityDescription):
    """Describes ntopng sensor entity."""

    value_fn: Callable[[NtopngData], Any]
    attr_fn: Callable[[NtopngData], dict[str, Any]] | None = None


# =============================================================================
# TRAFFIC SENSORS - Throughput and Volume
# =============================================================================

TRAFFIC_SENSOR_DESCRIPTIONS: tuple[NtopngSensorEntityDescription, ...] = (
    # Combined throughput (existing)
    NtopngSensorEntityDescription(
        key="throughput",
        translation_key="throughput",
        native_unit_of_measurement=UnitOfDataRate.BITS_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: round(data.throughput_bps, 2) if data.throughput_bps > 0 else 0,
        attr_fn=lambda data: {
            "packets_per_second": round(data.throughput_pps, 2),
            "interface_speed_mbps": data.speed_mbps,
        },
    ),
    # Upload throughput (NEW)
    NtopngSensorEntityDescription(
        key="throughput_upload",
        translation_key="throughput_upload",
        native_unit_of_measurement=UnitOfDataRate.BITS_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: round(data.throughput_upload_bps, 2),
        attr_fn=lambda data: {"packets_per_second": round(data.throughput_upload_pps, 2)},
    ),
    # Download throughput (NEW)
    NtopngSensorEntityDescription(
        key="throughput_download",
        translation_key="throughput_download",
        native_unit_of_measurement=UnitOfDataRate.BITS_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: round(data.throughput_download_bps, 2),
        attr_fn=lambda data: {"packets_per_second": round(data.throughput_download_pps, 2)},
    ),
    # Total bytes (existing)
    NtopngSensorEntityDescription(
        key="bytes_total",
        translation_key="bytes_total",
        native_unit_of_measurement=UnitOfInformation.BYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.bytes_total,
    ),
    # Bytes upload (NEW)
    NtopngSensorEntityDescription(
        key="bytes_upload",
        translation_key="bytes_upload",
        native_unit_of_measurement=UnitOfInformation.BYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.bytes_upload,
    ),
    # Bytes download (NEW)
    NtopngSensorEntityDescription(
        key="bytes_download",
        translation_key="bytes_download",
        native_unit_of_measurement=UnitOfInformation.BYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.bytes_download,
    ),
    # LAN to WAN (NEW)
    NtopngSensorEntityDescription(
        key="local2remote",
        translation_key="local2remote",
        native_unit_of_measurement=UnitOfInformation.BYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.local2remote,
    ),
    # WAN to LAN (NEW)
    NtopngSensorEntityDescription(
        key="remote2local",
        translation_key="remote2local",
        native_unit_of_measurement=UnitOfInformation.BYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.remote2local,
    ),
    # Total packets (existing)
    NtopngSensorEntityDescription(
        key="packets_total",
        translation_key="packets_total",
        native_unit_of_measurement="packets",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.packets_total,
    ),
    # Packet drops (existing)
    NtopngSensorEntityDescription(
        key="drops",
        translation_key="drops",
        native_unit_of_measurement="packets",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.drops,
        attr_fn=lambda data: {
            "drop_rate_percent": round(
                data.drops / max(data.packets_total, 1) * 100, 4
            )
            if data.packets_total > 0
            else 0.0,
        },
    ),
)

# =============================================================================
# NETWORK SENSORS - Hosts and Flows
# =============================================================================

NETWORK_SENSOR_DESCRIPTIONS: tuple[NtopngSensorEntityDescription, ...] = (
    NtopngSensorEntityDescription(
        key="active_hosts",
        translation_key="active_hosts",
        native_unit_of_measurement="hosts",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.num_hosts,
    ),
    NtopngSensorEntityDescription(
        key="local_hosts",
        translation_key="local_hosts",
        native_unit_of_measurement="hosts",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.num_local_hosts,
    ),
    NtopngSensorEntityDescription(
        key="active_flows",
        translation_key="active_flows",
        native_unit_of_measurement="flows",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.num_flows,
    ),
)

# =============================================================================
# ALERT SENSORS
# =============================================================================

ALERT_SENSOR_DESCRIPTIONS: tuple[NtopngSensorEntityDescription, ...] = (
    # Total engaged alerts (existing)
    NtopngSensorEntityDescription(
        key="engaged_alerts",
        translation_key="engaged_alerts",
        native_unit_of_measurement="alerts",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.engaged_alerts,
        attr_fn=lambda data: {
            "error": data.engaged_alerts_error,
            "warning": data.engaged_alerts_warning,
            "notice": data.engaged_alerts_notice,
        },
    ),
    # Error alerts (NEW)
    NtopngSensorEntityDescription(
        key="engaged_alerts_error",
        translation_key="engaged_alerts_error",
        native_unit_of_measurement="alerts",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.engaged_alerts_error,
    ),
    # Warning alerts (NEW)
    NtopngSensorEntityDescription(
        key="engaged_alerts_warning",
        translation_key="engaged_alerts_warning",
        native_unit_of_measurement="alerts",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.engaged_alerts_warning,
    ),
    # Alerted flows (NEW)
    NtopngSensorEntityDescription(
        key="alerted_flows",
        translation_key="alerted_flows",
        native_unit_of_measurement="flows",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.alerted_flows,
        attr_fn=lambda data: {
            "error": data.alerted_flows_error,
            "warning": data.alerted_flows_warning,
            "notice": data.alerted_flows_notice,
        },
    ),
)

# =============================================================================
# ANOMALY SENSORS (NEW)
# =============================================================================

ANOMALY_SENSOR_DESCRIPTIONS: tuple[NtopngSensorEntityDescription, ...] = (
    NtopngSensorEntityDescription(
        key="remote_hosts_anomalies",
        translation_key="remote_hosts_anomalies",
        native_unit_of_measurement="anomalies",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.remote_hosts_anomalies,
    ),
    NtopngSensorEntityDescription(
        key="local_hosts_anomalies",
        translation_key="local_hosts_anomalies",
        native_unit_of_measurement="anomalies",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.local_hosts_anomalies,
    ),
)

# =============================================================================
# TCP HEALTH SENSORS (NEW)
# =============================================================================

TCP_SENSOR_DESCRIPTIONS: tuple[NtopngSensorEntityDescription, ...] = (
    NtopngSensorEntityDescription(
        key="tcp_retransmissions",
        translation_key="tcp_retransmissions",
        native_unit_of_measurement="packets",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.tcp_stats.retransmissions,
    ),
    NtopngSensorEntityDescription(
        key="tcp_lost",
        translation_key="tcp_lost",
        native_unit_of_measurement="packets",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.tcp_stats.lost,
    ),
    NtopngSensorEntityDescription(
        key="tcp_out_of_order",
        translation_key="tcp_out_of_order",
        native_unit_of_measurement="packets",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.tcp_stats.out_of_order,
    ),
)

# =============================================================================
# SYSTEM SENSORS
# =============================================================================

SYSTEM_SENSOR_DESCRIPTIONS: tuple[NtopngSensorEntityDescription, ...] = (
    NtopngSensorEntityDescription(
        key="cpu_load",
        translation_key="cpu_load",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: round(data.cpu_load, 1) if data.cpu_load > 0 else None,
    ),
    NtopngSensorEntityDescription(
        key="memory_used",
        translation_key="memory_used",
        native_unit_of_measurement=UnitOfInformation.MEGABYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: round(data.mem_used_kb / 1024, 1) if data.mem_used_kb > 0 else None,
        attr_fn=lambda data: {
            "total_mb": round(data.mem_total_kb / 1024, 1) if data.mem_total_kb > 0 else None,
            "percent": round(data.mem_used_kb / max(data.mem_total_kb, 1) * 100, 1)
            if data.mem_total_kb > 0
            else None,
        },
    ),
    # Memory total (NEW)
    NtopngSensorEntityDescription(
        key="memory_total",
        translation_key="memory_total",
        native_unit_of_measurement=UnitOfInformation.MEGABYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: round(data.mem_total_kb / 1024, 1) if data.mem_total_kb > 0 else None,
    ),
    # ntopng memory (NEW)
    NtopngSensorEntityDescription(
        key="memory_ntopng",
        translation_key="memory_ntopng",
        native_unit_of_measurement=UnitOfInformation.MEGABYTES,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: round(data.mem_ntopng_resident_kb / 1024, 1)
        if data.mem_ntopng_resident_kb > 0
        else None,
        attr_fn=lambda data: {
            "virtual_mb": round(data.mem_ntopng_virtual_kb / 1024, 1)
            if data.mem_ntopng_virtual_kb > 0
            else None,
        },
    ),
    NtopngSensorEntityDescription(
        key="uptime",
        translation_key="uptime",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.uptime if data.uptime != "unknown" else None,
    ),
    # Uptime seconds (NEW)
    NtopngSensorEntityDescription(
        key="uptime_seconds",
        translation_key="uptime_seconds",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.uptime_sec if data.uptime_sec > 0 else None,
    ),
)

# =============================================================================
# FLOW AGGREGATE SENSORS (NEW)
# =============================================================================

FLOW_AGGREGATE_SENSOR_DESCRIPTIONS: tuple[NtopngSensorEntityDescription, ...] = (
    NtopngSensorEntityDescription(
        key="top_protocol",
        translation_key="top_protocol",
        value_fn=lambda data: data.flow_aggregates.top_l7_protocol,
        attr_fn=lambda data: {
            "flow_count": data.flow_aggregates.top_l7_protocol_flows,
            "total_flows_analyzed": data.flow_aggregates.total_flows_analyzed,
        },
    ),
    NtopngSensorEntityDescription(
        key="top_protocol_by_bytes",
        translation_key="top_protocol_by_bytes",
        value_fn=lambda data: data.flow_aggregates.top_l7_protocol_by_bytes,
        attr_fn=lambda data: {
            "bytes": data.flow_aggregates.top_l7_protocol_bytes,
            "bytes_formatted": _format_bytes(data.flow_aggregates.top_l7_protocol_bytes),
        },
    ),
    NtopngSensorEntityDescription(
        key="unique_countries",
        translation_key="unique_countries",
        native_unit_of_measurement="countries",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.flow_aggregates.unique_countries,
        attr_fn=lambda data: {"countries": data.flow_aggregates.countries_list},
    ),
    NtopngSensorEntityDescription(
        key="udp_flows",
        translation_key="udp_flows",
        native_unit_of_measurement="flows",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.flow_aggregates.udp_flows,
    ),
    NtopngSensorEntityDescription(
        key="tcp_flows",
        translation_key="tcp_flows",
        native_unit_of_measurement="flows",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.flow_aggregates.tcp_flows,
    ),
)

# =============================================================================
# HOST AGGREGATE SENSORS (NEW)
# =============================================================================

HOST_AGGREGATE_SENSOR_DESCRIPTIONS: tuple[NtopngSensorEntityDescription, ...] = (
    NtopngSensorEntityDescription(
        key="blacklisted_hosts",
        translation_key="blacklisted_hosts",
        native_unit_of_measurement="hosts",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.host_aggregates.blacklisted_hosts,
    ),
    NtopngSensorEntityDescription(
        key="total_risk_score",
        translation_key="total_risk_score",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.host_aggregates.total_risk_score,
        attr_fn=lambda data: {
            "hosts_analyzed": data.host_aggregates.total_hosts_analyzed,
            "hosts_with_alerts": data.host_aggregates.hosts_with_alerts,
        },
    ),
)

# =============================================================================
# HEALTH MONITORING SENSORS (Diagnostic)
# =============================================================================

HEALTH_SENSOR_DESCRIPTIONS: tuple[NtopngSensorEntityDescription, ...] = (
    NtopngSensorEntityDescription(
        key="api_status",
        translation_key="api_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.health.api_status.replace("_", " ").title(),
        attr_fn=lambda data: {
            "api_healthy": data.health.api_healthy,
            "reason": data.health.api_status_reason,
            "last_successful_poll": (
                datetime.fromtimestamp(data.health.last_successful_poll, tz=UTC).isoformat()
                if data.health.last_successful_poll > 0
                else None
            ),
            "consecutive_errors": data.health.consecutive_errors,
        },
    ),
    NtopngSensorEntityDescription(
        key="api_latency",
        translation_key="api_latency",
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: round(data.health.api_latency_ms, 1)
        if data.health.api_latency_ms > 0
        else None,
    ),
    NtopngSensorEntityDescription(
        key="total_polls",
        translation_key="total_polls",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.health.total_polls,
        attr_fn=lambda data: {
            "total_errors": data.health.total_errors,
            "error_rate_percent": round(
                data.health.total_errors / max(data.health.total_polls, 1) * 100, 2
            )
            if data.health.total_polls > 0
            else 0.0,
            "last_error": data.health.last_error or "None",
        },
    ),
    NtopngSensorEntityDescription(
        key="connection_status",
        translation_key="connection_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: "Connected" if data.connected else "Disconnected",
        attr_fn=lambda data: {
            "ntopng_version": data.version,
            "ntopng_edition": data.edition,
            "interface_name": data.interface_name,
            "interface_id": data.interface_id,
            "interface_speed_mbps": data.speed_mbps,
        },
    ),
)


def _format_bytes(bytes_val: int) -> str:
    """Format bytes to human-readable string."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(bytes_val) < 1024.0:
            return f"{bytes_val:.2f} {unit}"
        bytes_val /= 1024.0
    return f"{bytes_val:.2f} PB"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ntopng sensors based on a config entry."""
    coordinator: NtopngCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[SensorEntity] = []

    # Add all sensor groups
    for description in TRAFFIC_SENSOR_DESCRIPTIONS:
        entities.append(NtopngSensor(coordinator, description))

    for description in NETWORK_SENSOR_DESCRIPTIONS:
        entities.append(NtopngSensor(coordinator, description))

    for description in ALERT_SENSOR_DESCRIPTIONS:
        entities.append(NtopngSensor(coordinator, description))

    for description in ANOMALY_SENSOR_DESCRIPTIONS:
        entities.append(NtopngSensor(coordinator, description))

    for description in TCP_SENSOR_DESCRIPTIONS:
        entities.append(NtopngSensor(coordinator, description))

    for description in SYSTEM_SENSOR_DESCRIPTIONS:
        entities.append(NtopngSensor(coordinator, description))

    for description in FLOW_AGGREGATE_SENSOR_DESCRIPTIONS:
        entities.append(NtopngSensor(coordinator, description))

    for description in HOST_AGGREGATE_SENSOR_DESCRIPTIONS:
        entities.append(NtopngSensor(coordinator, description))

    for description in HEALTH_SENSOR_DESCRIPTIONS:
        entities.append(NtopngSensor(coordinator, description))

    async_add_entities(entities)


class NtopngSensor(CoordinatorEntity[NtopngCoordinator], SensorEntity):
    """Representation of an ntopng sensor."""

    entity_description: NtopngSensorEntityDescription
    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: NtopngCoordinator,
        description: NtopngSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description

        # Unique ID based on URL + interface + sensor key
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
            sw_version=self.coordinator.data.version,
            configuration_url=self.coordinator.base_url,
        )

    @property
    def native_value(self) -> Any:
        """Return the state of the sensor."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra state attributes."""
        if self.entity_description.attr_fn:
            return self.entity_description.attr_fn(self.coordinator.data)
        return None
