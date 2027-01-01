"""DataUpdateCoordinator for ntopng integration."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    ALERT_BLACKLISTED_SERVER,
    API_FLOW_ALERTS,
    API_FLOWS_BY_L4,
    API_FLOWS_BY_L7,
    API_HEALTHY_THRESHOLD,
    API_HOSTS,
    API_INTERFACE_DATA,
    API_TRAFFIC_BY_L7,
    CONF_INTERFACE_ID,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    CONTACTS_WINDOW,
    DEFAULT_INTERFACE_ID,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    MAX_ALERTS,
    MAX_ROWS,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class HealthMetrics:
    """Health monitoring metrics."""

    api_healthy: bool = False
    api_status: str = "unknown"  # "healthy", "slow", "error", "disconnected"
    api_status_reason: str = ""
    last_successful_poll: float = 0.0
    last_poll_time: float = 0.0
    api_latency_ms: float = 0.0
    total_polls: int = 0
    total_errors: int = 0
    consecutive_errors: int = 0
    last_error: str = ""
    last_error_time: float = 0.0


@dataclass
class TcpStats:
    """TCP packet statistics."""

    retransmissions: int = 0
    lost: int = 0
    out_of_order: int = 0


@dataclass
class FlowAggregates:
    """Totals over all active flows. None is a value that could not be read."""

    top_l7_protocol: str | None = None
    top_l7_protocol_flows: int | None = None
    top_l7_protocol_by_bytes: str | None = None
    top_l7_protocol_bytes: int | None = None
    udp_flows: int | None = None
    tcp_flows: int | None = None
    total_flows_analyzed: int | None = None


@dataclass
class HostAggregates:
    """Totals over the active hosts. None is a value that could not be read."""

    blacklisted_hosts: int | None = None
    total_risk_score: int | None = None
    hosts_with_alerts: int | None = None
    total_hosts_analyzed: int | None = None
    unique_countries: int | None = None
    countries_list: list[str] | None = None
    contacted_blacklisted: list[str] | None = None


@dataclass
class NtopngData:
    """Data from ntopng."""

    # Interface stats
    interface_name: str = "unknown"
    uptime: str = "unknown"
    uptime_sec: int = 0
    speed_mbps: int = 0

    # Throughput (combined and directional)
    throughput_bps: float = 0.0
    throughput_pps: float = 0.0
    throughput_upload_bps: float = 0.0
    throughput_upload_pps: float = 0.0
    throughput_download_bps: float = 0.0
    throughput_download_pps: float = 0.0

    # Traffic volume
    bytes_total: int = 0
    packets_total: int = 0
    bytes_upload: int = 0
    bytes_download: int = 0
    local2remote: int = 0
    remote2local: int = 0
    drops: int = 0

    # Host/flow counts
    num_hosts: int = 0
    num_local_hosts: int = 0
    num_flows: int = 0

    # Alert metrics
    engaged_alerts: int = 0
    engaged_alerts_error: int = 0
    engaged_alerts_warning: int = 0
    engaged_alerts_notice: int = 0
    alerted_flows: int = 0
    alerted_flows_error: int = 0
    alerted_flows_warning: int = 0
    alerted_flows_notice: int = 0

    # Anomaly detection
    remote_hosts_anomalies: int = 0
    local_hosts_anomalies: int = 0

    # TCP health
    tcp_stats: TcpStats = field(default_factory=TcpStats)

    # System stats
    cpu_load: float = 0.0
    cpu_usage: float | None = None
    mem_used_kb: int = 0
    mem_total_kb: int = 0
    mem_ntopng_resident_kb: int = 0
    mem_ntopng_virtual_kb: int = 0

    # Connection state
    connected: bool = False

    # Health metrics
    health: HealthMetrics = field(default_factory=HealthMetrics)

    # Raw interface ID being monitored
    interface_id: int = 0

    # Aggregated flow data
    flow_aggregates: FlowAggregates = field(default_factory=FlowAggregates)

    # Aggregated host data
    host_aggregates: HostAggregates = field(default_factory=HostAggregates)


def _rows(answer: Any) -> list[dict[str, Any]]:
    """Return the rows of an answer. ntopng sends an empty list as [] or {}."""
    if isinstance(answer, list):
        return answer
    if answer == {}:
        return []
    raise TypeError(f"no list but {type(answer).__name__}")


def _read_flows_by_l4(answer: Any) -> dict[str, Any]:
    counts = {int(row["id"]): int(row["count"]) for row in _rows(answer)}
    return {
        "tcp_flows": counts.get(6, 0),
        "udp_flows": counts.get(17, 0),
        "total_flows_analyzed": sum(counts.values()),
    }


def _read_flows_by_l7(answer: Any) -> dict[str, Any]:
    if not (rows := _rows(answer)):
        return {}
    top = max(rows, key=lambda row: row["count"])
    return {"top_l7_protocol": top["name"], "top_l7_protocol_flows": top["count"]}


def _read_traffic_by_l7(answer: Any) -> dict[str, Any]:
    if not (rows := _rows(answer)):
        return {}
    top = max(rows, key=lambda row: row["tot_traffic"])
    return {
        "top_l7_protocol_by_bytes": top["application"]["label"],
        "top_l7_protocol_bytes": top["tot_traffic"],
    }


def _read_hosts(answer: Any) -> dict[str, Any]:
    rows = _rows(answer)
    countries = {row["host"].get("country") for row in rows} - {None, ""}
    return {
        "blacklisted_hosts": sum(bool(row["host"].get("is_blacklisted")) for row in rows),
        "total_risk_score": sum(row.get("score") or 0 for row in rows),
        "hosts_with_alerts": sum((row.get("alerts") or 0) > 0 for row in rows),
        "total_hosts_analyzed": len(rows),
        "unique_countries": len(countries),
        "countries_list": sorted(countries),
    }


def _read_contacts(answer: Any) -> dict[str, Any]:
    """Return the blacklisted servers that data was exchanged with.

    On an internet connection ntopng also raises this alert for scans it saw in
    the wrong direction. Those carry data one way only.
    """
    rows = _rows(answer["records"] if answer and isinstance(answer, dict) else answer)
    contacted = {
        row["flow"]["srv_ip"]["ip"]
        for row in rows
        if row["total_bytes"]["bytes_sent"] and row["total_bytes"]["bytes_rcvd"]
    }
    if not contacted and len(rows) >= MAX_ALERTS:
        return {}  # there are more alerts, so "none" would be a guess
    return {"contacted_blacklisted": sorted(contacted)}


def _cpu_usage(states: dict[str, float]) -> float | None:
    """Return how busy the processors are, in percent."""
    if "idle" not in states:
        return None
    return max(0.0, 100 - states["idle"] - states.get("iowait", 0))


class NtopngCoordinator(DataUpdateCoordinator[NtopngData]):
    """Coordinator for ntopng data."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        # Get scan interval from options, falling back to default
        scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )
        self.config_entry = entry
        self._url = entry.data.get(CONF_URL, "").rstrip("/")
        self._interface_id = entry.data.get(CONF_INTERFACE_ID, DEFAULT_INTERFACE_ID)
        self._verify_ssl = entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)

        # Auth - token takes precedence
        self._token = entry.data.get(CONF_TOKEN)
        self._username = entry.data.get(CONF_USERNAME, "")
        self._password = entry.data.get(CONF_PASSWORD, "")

        self._failing: set[str] = set()
        self._health = HealthMetrics()
        self._startup_time = time.time()

        self.data = NtopngData(interface_id=self._interface_id)

    @property
    def interface_id(self) -> int:
        """Return the monitored interface ID."""
        return self._interface_id

    @property
    def base_url(self) -> str:
        """Return the ntopng base URL."""
        return self._url

    def _request_failed(self, endpoint: str, problem: str) -> None:
        """Log a failure once, not again on every poll until it works."""
        level = logging.DEBUG if endpoint in self._failing else logging.ERROR
        self._failing.add(endpoint)
        _LOGGER.log(level, "ntopng request %s failed: %s", endpoint, problem)

    def _request_worked(self, endpoint: str) -> None:
        if endpoint in self._failing:
            self._failing.discard(endpoint)
            _LOGGER.info("ntopng request %s works again", endpoint)

    async def _async_api_request(self, endpoint: str, params: dict | None = None) -> Any:
        """Make an async API request to ntopng."""
        url = f"{self._url}{endpoint}"
        if params:
            param_str = "&".join(f"{k}={v}" for k, v in params.items())
            url = f"{url}?{param_str}"

        # Set up auth - token takes precedence
        headers: dict[str, str] = {}
        auth: aiohttp.BasicAuth | None = None

        if self._token:
            headers["Authorization"] = f"Token {self._token}"
        elif self._username and self._password:
            auth = aiohttp.BasicAuth(self._username, self._password)

        start_time = time.time()

        try:
            session = async_get_clientsession(self.hass, verify_ssl=self._verify_ssl)

            async with asyncio.timeout(30):
                async with session.get(
                    url, auth=auth, headers=headers if headers else None
                ) as response:
                    if endpoint == API_INTERFACE_DATA:
                        # the same request every time, so the values compare
                        self._health.api_latency_ms = (time.time() - start_time) * 1000

                    if response.status != 200:
                        self._request_failed(endpoint, f"HTTP {response.status}")
                        return None

                    data = await response.json()

                    # Check ntopng return code
                    rc = data.get("rc", -1)
                    if rc != 0:
                        rc_str = data.get("rc_str", "Unknown error")
                        self._request_failed(endpoint, f"rc={rc}: {rc_str}")
                        return None

        except TimeoutError:
            self._request_failed(endpoint, "timeout")
            return None
        except Exception as err:
            self._request_failed(endpoint, str(err) or type(err).__name__)
            return None

        return data.get("rsp", {})

    async def _async_read(
        self, endpoint: str, params: dict[str, str], read: Callable[[Any], dict[str, Any]]
    ) -> dict[str, Any]:
        """Make a secondary request and read its answer.

        Returns nothing when that fails: the sensors made from it are unknown
        then, and all others keep working.
        """
        answer = await self._async_api_request(
            endpoint, {"ifid": str(self._interface_id), **params}
        )
        if answer is None:
            return {}
        try:
            values = read(answer)
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            self._request_failed(endpoint, f"unexpected answer: {err!r}")
            return {}
        self._request_worked(endpoint)
        return values

    async def _async_fetch_flow_aggregates(self) -> FlowAggregates:
        """Fetch the totals over all active flows."""
        return FlowAggregates(
            **await self._async_read(API_FLOWS_BY_L4, {}, _read_flows_by_l4),
            **await self._async_read(API_FLOWS_BY_L7, {}, _read_flows_by_l7),
            **await self._async_read(
                API_TRAFFIC_BY_L7,
                {
                    "aggregation_criteria": "application_protocol",
                    "start": "0",
                    "length": str(MAX_ROWS),
                },
                _read_traffic_by_l7,
            ),
        )

    async def _async_fetch_host_aggregates(self) -> HostAggregates:
        """Fetch the active hosts and the blacklisted servers contacted lately."""
        now = int(time.time())
        return HostAggregates(
            # those with the highest score first
            **await self._async_read(
                API_HOSTS,
                {
                    "start": "0",
                    "length": str(MAX_ROWS),
                    "sort": "score",
                    "order": "desc",
                },
                _read_hosts,
            ),
            **await self._async_read(
                API_FLOW_ALERTS,
                {
                    "status": "historical",
                    "epoch_begin": str(now - CONTACTS_WINDOW),
                    "epoch_end": str(now),
                    "alert_id": f"{ALERT_BLACKLISTED_SERVER};eq",
                    "start": "0",
                    "length": str(MAX_ALERTS),
                },
                _read_contacts,
            ),
        )

    def _calculate_health_metrics(self, success: bool, error_msg: str = "") -> HealthMetrics:
        """Calculate current health metrics."""
        now = time.time()

        self._health.total_polls += 1
        self._health.last_poll_time = now

        if success:
            self._health.last_successful_poll = now
            self._health.consecutive_errors = 0
            self._health.api_healthy = True
            self._health.api_status = "healthy"
            self._health.api_status_reason = "API responding normally"
        else:
            self._health.total_errors += 1
            self._health.consecutive_errors += 1
            self._health.last_error = error_msg
            self._health.last_error_time = now

            # Determine status based on time since last success
            if self._health.last_successful_poll > 0:
                time_since_success = now - self._health.last_successful_poll
                if time_since_success > API_HEALTHY_THRESHOLD:
                    self._health.api_healthy = False
                    self._health.api_status = "disconnected"
                    self._health.api_status_reason = (
                        f"No successful poll for {int(time_since_success)}s"
                    )
                else:
                    self._health.api_healthy = True  # Still within threshold
                    self._health.api_status = "error"
                    self._health.api_status_reason = error_msg
            else:
                self._health.api_healthy = False
                self._health.api_status = "disconnected"
                self._health.api_status_reason = "Never successfully connected"

        return self._health

    async def _async_update_data(self) -> NtopngData:
        """Fetch data from ntopng."""
        # Fetch interface data (primary)
        params = {"ifid": str(self._interface_id)}
        data = await self._async_api_request(API_INTERFACE_DATA, params)

        if data is None:
            self._calculate_health_metrics(False, "Failed to fetch interface data")
            raise UpdateFailed("Failed to fetch interface data from ntopng")

        # Success - update health
        self._request_worked(API_INTERFACE_DATA)
        health = self._calculate_health_metrics(True)

        # Extract system stats
        sys_stats = data.get("system_host_stats", {})

        # Extract TCP stats
        tcp_raw = data.get("tcpPacketStats", {})
        tcp_stats = TcpStats(
            retransmissions=tcp_raw.get("retransmissions", 0),
            lost=tcp_raw.get("lost", 0),
            out_of_order=tcp_raw.get("out_of_order", 0),
        )

        # Extract throughput breakdown
        throughput = data.get("throughput", {})
        upload = throughput.get("upload", {})
        download = throughput.get("download", {})

        # Fetch flow aggregates (secondary API calls)
        flow_aggregates = await self._async_fetch_flow_aggregates()

        # Fetch host aggregates (secondary API call)
        host_aggregates = await self._async_fetch_host_aggregates()

        return NtopngData(
            # Interface info
            interface_name=data.get("ifname", "unknown"),
            uptime=data.get("uptime", "unknown"),
            uptime_sec=data.get("uptime_sec", 0),
            speed_mbps=data.get("speed", 0),
            # Throughput
            # ntopng calls it bps, but these are bytes per second
            throughput_bps=data.get("throughput_bps", 0.0) * 8,
            throughput_pps=data.get("throughput_pps", 0.0),
            throughput_upload_bps=upload.get("bps", 0.0) * 8,
            throughput_upload_pps=upload.get("pps", 0.0),
            throughput_download_bps=download.get("bps", 0.0) * 8,
            throughput_download_pps=download.get("pps", 0.0),
            # Traffic volume
            bytes_total=data.get("bytes", 0),
            packets_total=data.get("packets", 0),
            bytes_upload=data.get("bytes_upload", 0),
            bytes_download=data.get("bytes_download", 0),
            local2remote=data.get("local2remote", 0),
            remote2local=data.get("remote2local", 0),
            drops=data.get("drops", 0),
            # Counts
            num_hosts=data.get("num_hosts", 0),
            num_local_hosts=data.get("num_local_hosts", 0),
            num_flows=data.get("num_flows", 0),
            # Alerts
            engaged_alerts=data.get("engaged_alerts", 0),
            engaged_alerts_error=data.get("engaged_alerts_error", 0),
            engaged_alerts_warning=data.get("engaged_alerts_warning", 0),
            engaged_alerts_notice=data.get("engaged_alerts_notice", 0),
            alerted_flows=data.get("alerted_flows", 0),
            alerted_flows_error=data.get("alerted_flows_error", 0),
            alerted_flows_warning=data.get("alerted_flows_warning", 0),
            alerted_flows_notice=data.get("alerted_flows_notice", 0),
            # Anomalies
            remote_hosts_anomalies=data.get("num_remote_hosts_anomalies", 0),
            local_hosts_anomalies=data.get("num_local_hosts_anomalies", 0),
            # TCP stats
            tcp_stats=tcp_stats,
            # System stats
            cpu_load=sys_stats.get("cpu_load", 0.0),
            cpu_usage=_cpu_usage(sys_stats.get("cpu_states") or {}),
            mem_used_kb=sys_stats.get("mem_used", 0),
            mem_total_kb=sys_stats.get("mem_total", 0),
            mem_ntopng_resident_kb=sys_stats.get("mem_ntopng_resident", 0),
            mem_ntopng_virtual_kb=sys_stats.get("mem_ntopng_virtual", 0),
            # State
            connected=True,
            health=health,
            interface_id=self._interface_id,
            # Aggregates
            flow_aggregates=flow_aggregates,
            host_aggregates=host_aggregates,
        )

    async def async_test_connection(self) -> tuple[bool, str]:
        """Test the connection to ntopng.

        Returns tuple of (success, message).
        """
        params = {"ifid": str(self._interface_id)}
        data = await self._async_api_request(API_INTERFACE_DATA, params)
        if data is None:
            return False, "Failed to connect to ntopng API"

        ifname = data.get("ifname", "unknown")
        return True, f"Connected to ntopng (interface: {ifname})"
