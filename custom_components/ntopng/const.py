"""Constants for the ntopng integration."""

from typing import Final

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
API_ACTIVE_HOSTS: Final = "/lua/rest/v2/get/host/active.lua"
API_ACTIVE_FLOWS: Final = "/lua/rest/v2/get/flow/active.lua"

# Health monitoring thresholds
API_HEALTHY_THRESHOLD: Final = 180  # 3 minutes without response = unhealthy

# Attribution
ATTRIBUTION: Final = "Data provided by ntopng"
