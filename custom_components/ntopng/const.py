"""Constants for the ntopng integration."""

from typing import Final
from urllib.parse import urlparse

DOMAIN: Final = "ntopng"

# Configuration keys
CONF_URL: Final = "url"
CONF_USERNAME: Final = "username"
CONF_PASSWORD: Final = "password"
CONF_TOKEN: Final = "token"
CONF_INTERFACE_ID: Final = "interface_id"
CONF_VERIFY_SSL: Final = "verify_ssl"
CONF_SCAN_INTERVAL: Final = "scan_interval"

# Auth methods
AUTH_BASIC: Final = "basic"
AUTH_TOKEN: Final = "token"

# Default settings
DEFAULT_INTERFACE_ID: Final = 0
DEFAULT_VERIFY_SSL: Final = False
DEFAULT_SCAN_INTERVAL: Final = 60  # seconds

# API endpoints
API_INTERFACE_DATA: Final = "/lua/rest/v2/get/interface/data.lua"
API_INTERFACES: Final = "/lua/rest/v2/get/ntopng/interfaces.lua"
# ntopng counts all flows itself for these. The lists of single flows and hosts
# (flow/active.lua, host/active.lua) return only as many rows as the user last
# chose in the web interface, and asking for more changes that choice.
API_FLOWS_BY_L4: Final = "/lua/rest/v2/get/flow/l4/counters.lua"
API_FLOWS_BY_L7: Final = "/lua/rest/v2/get/flow/l7/counters.lua"
API_TRAFFIC_BY_L7: Final = "/lua/rest/v2/get/flow/aggregated_live_flows.lua"
API_HOSTS: Final = "/lua/rest/v2/get/host/active_list.lua"
API_FLOW_ALERTS: Final = "/lua/rest/v2/get/flow/alert/list.lua"
MAX_ROWS: Final = 1000
# ntopng's number for "Blacklisted Server Contact"
ALERT_BLACKLISTED_SERVER: Final = 13
CONTACTS_WINDOW: Final = 3600
# One alert is about 5 kB
MAX_ALERTS: Final = 100

# Health monitoring thresholds
API_HEALTHY_THRESHOLD: Final = 180  # 3 minutes without response = unhealthy

# Attribution
ATTRIBUTION: Final = "Data provided by ntopng"


def entry_unique_id(url: str, interface_id: int) -> str:
    """Return what identifies an entry: the server and the interface."""
    return f"{urlparse(url).netloc.rpartition('@')[2]}_{interface_id}"
