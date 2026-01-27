"""DataUpdateCoordinator for ntopng integration."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    API_ACTIVE_FLOWS,
    API_ACTIVE_HOSTS,
    API_HEALTHY_THRESHOLD,
    API_INTERFACE_DATA,
    CONF_INTERFACE_ID,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DEFAULT_INTERFACE_ID,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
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
    """Aggregated data from active flows."""

    top_l7_protocol: str = "Unknown"
    top_l7_protocol_flows: int = 0
    top_l7_protocol_by_bytes: str = "Unknown"
    top_l7_protocol_bytes: int = 0
    unique_countries: int = 0
    countries_list: list[str] = field(default_factory=list)
    udp_flows: int = 0
    tcp_flows: int = 0
    icmp_flows: int = 0
    other_l4_flows: int = 0
    total_flows_analyzed: int = 0


@dataclass
class HostAggregates:
    """Aggregated data from active hosts."""

    blacklisted_hosts: int = 0
    total_risk_score: int = 0
    hosts_with_alerts: int = 0
    total_hosts_analyzed: int = 0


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
    mem_used_kb: int = 0
    mem_total_kb: int = 0
    mem_ntopng_resident_kb: int = 0
    mem_ntopng_virtual_kb: int = 0

    # ntopng info
    version: str = "unknown"
    edition: str = "Community"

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

        self._health = HealthMetrics()
        self._startup_time = time.time()
        self._ntopng_version: str | None = None
        self._ntopng_edition: str | None = None

        self.data = NtopngData(interface_id=self._interface_id)

    @property
    def interface_id(self) -> int:
        """Return the monitored interface ID."""
        return self._interface_id

    @property
    def base_url(self) -> str:
        """Return the ntopng base URL."""
        return self._url

    async def _async_api_request(self, endpoint: str, params: dict | None = None) -> dict | None:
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
                    latency_ms = (time.time() - start_time) * 1000
                    self._health.api_latency_ms = latency_ms

                    if response.status != 200:
                        _LOGGER.error("ntopng API error: HTTP %s", response.status)
                        return None

                    data = await response.json()

                    # Check ntopng return code
                    rc = data.get("rc", -1)
                    if rc != 0:
                        rc_str = data.get("rc_str", "Unknown error")
                        _LOGGER.error("ntopng API error: rc=%s: %s", rc, rc_str)
                        return None

                    return data.get("rsp", {})

        except TimeoutError:
            _LOGGER.error("ntopng API timeout: %s", url)
            return None
        except aiohttp.ClientError as err:
            _LOGGER.error("ntopng API connection error: %s", err)
            return None
        except Exception as err:
            _LOGGER.error("ntopng API error: %s", err)
            return None

    async def _async_fetch_ntopng_info(self) -> None:
        """Fetch ntopng version info (cached).

        Note: The /ntopng/info.lua endpoint doesn't exist in newer ntopng versions.
        We get basic info from the first successful API call instead.
        """
        if self._ntopng_version is not None:
            return

        # Version info will be populated on first successful data fetch
        # For now, mark as detected
        self._ntopng_version = "detected"
        self._ntopng_edition = "Community"
        _LOGGER.info("Connected to ntopng at %s", self._url)

    async def _async_fetch_flow_aggregates(self) -> FlowAggregates:
        """Fetch and aggregate active flow data."""
        aggregates = FlowAggregates()

        params = {"ifid": str(self._interface_id)}
        data = await self._async_api_request(API_ACTIVE_FLOWS, params)

        if not data:
            return aggregates

        flows = data.get("data", [])
        if not flows:
            return aggregates

        aggregates.total_flows_analyzed = len(flows)

        # Count protocols and bytes
        l7_counts: Counter[str] = Counter()
        l7_bytes: Counter[str] = Counter()
        l4_counts: Counter[str] = Counter()
        countries: set[str] = set()

        for flow in flows:
            proto = flow.get("protocol", {})
            l7 = proto.get("l7", "Unknown")
            l4 = proto.get("l4", "Unknown")
            flow_bytes = flow.get("bytes", 0)

            l7_counts[l7] += 1
            l7_bytes[l7] += flow_bytes
            l4_counts[l4] += 1

            # Collect countries from client and server
            client = flow.get("client", {})
            server = flow.get("server", {})
            if client.get("country"):
                countries.add(client["country"])
            if server.get("country"):
                countries.add(server["country"])

        # Top L7 protocol by flow count
        if l7_counts:
            top_proto, top_count = l7_counts.most_common(1)[0]
            aggregates.top_l7_protocol = top_proto
            aggregates.top_l7_protocol_flows = top_count

        # Top L7 protocol by bytes
        if l7_bytes:
            top_proto_bytes, top_bytes = l7_bytes.most_common(1)[0]
            aggregates.top_l7_protocol_by_bytes = top_proto_bytes
            aggregates.top_l7_protocol_bytes = top_bytes

        # L4 breakdown
        aggregates.udp_flows = l4_counts.get("UDP", 0)
        aggregates.tcp_flows = l4_counts.get("TCP", 0)
        aggregates.icmp_flows = l4_counts.get("ICMP", 0)
        aggregates.other_l4_flows = sum(
            c for proto, c in l4_counts.items() if proto not in ("UDP", "TCP", "ICMP")
        )

        # Countries
        aggregates.unique_countries = len(countries)
        aggregates.countries_list = sorted(countries)

        return aggregates

    async def _async_fetch_host_aggregates(self) -> HostAggregates:
        """Fetch and aggregate active host data."""
        aggregates = HostAggregates()

        params = {"ifid": str(self._interface_id)}
        data = await self._async_api_request(API_ACTIVE_HOSTS, params)

        if not data:
            return aggregates

        hosts = data.get("data", [])
        if not hosts:
            return aggregates

        aggregates.total_hosts_analyzed = len(hosts)

        for host in hosts:
            # Count blacklisted hosts
            if host.get("is_blacklisted"):
                aggregates.blacklisted_hosts += 1

            # Sum risk scores
            score = host.get("score", {})
            if isinstance(score, dict):
                aggregates.total_risk_score += score.get("total", 0)
            elif isinstance(score, int):
                aggregates.total_risk_score += score

            # Count hosts with alerts
            if host.get("num_alerts", 0) > 0:
                aggregates.hosts_with_alerts += 1

        return aggregates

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
        # Fetch ntopng info on first run
        await self._async_fetch_ntopng_info()

        # Fetch interface data (primary)
        params = {"ifid": str(self._interface_id)}
        data = await self._async_api_request(API_INTERFACE_DATA, params)

        if data is None:
            self._calculate_health_metrics(False, "Failed to fetch interface data")
            raise UpdateFailed("Failed to fetch interface data from ntopng")

        # Success - update health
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

        # Fetch flow aggregates (secondary API call)
        flow_aggregates = await self._async_fetch_flow_aggregates()

        # Fetch host aggregates (tertiary API call)
        host_aggregates = await self._async_fetch_host_aggregates()

        return NtopngData(
            # Interface info
            interface_name=data.get("ifname", "unknown"),
            uptime=data.get("uptime", "unknown"),
            uptime_sec=data.get("uptime_sec", 0),
            speed_mbps=data.get("speed", 0),
            # Throughput
            throughput_bps=data.get("throughput_bps", 0.0),
            throughput_pps=data.get("throughput_pps", 0.0),
            throughput_upload_bps=upload.get("bps", 0.0),
            throughput_upload_pps=upload.get("pps", 0.0),
            throughput_download_bps=download.get("bps", 0.0),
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
            mem_used_kb=sys_stats.get("mem_used", 0),
            mem_total_kb=sys_stats.get("mem_total", 0),
            mem_ntopng_resident_kb=sys_stats.get("mem_ntopng_resident", 0),
            mem_ntopng_virtual_kb=sys_stats.get("mem_ntopng_virtual", 0),
            # ntopng info
            version=self._ntopng_version or "unknown",
            edition=self._ntopng_edition or "Community",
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
