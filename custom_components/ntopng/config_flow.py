"""Config flow for ntopng integration."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    API_INTERFACES,
    API_NTOPNG_INFO,
    CONF_INTERFACE_ID,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_URL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DEFAULT_INTERFACE_ID,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def validate_url(url: str) -> str | None:
    """Validate URL format."""
    if not url:
        return "url_required"
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return "invalid_url_scheme"
        if not parsed.netloc:
            return "invalid_url"
    except Exception:
        return "invalid_url"
    return None


class NtopngConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for ntopng."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._url: str = ""
        self._username: str = ""
        self._password: str = ""
        self._verify_ssl: bool = DEFAULT_VERIFY_SSL
        self._interfaces: list[dict] = []
        self._reconfig_entry: ConfigEntry | None = None

    async def _async_test_connection(
        self, url: str, username: str, password: str, verify_ssl: bool
    ) -> tuple[bool, str, list[dict]]:
        """Test connection to ntopng and fetch interfaces.

        Returns (success, message, interfaces).
        """
        url = url.rstrip("/")
        info_url = f"{url}{API_NTOPNG_INFO}"
        interfaces_url = f"{url}{API_INTERFACES}"

        # Create Basic Auth
        auth = aiohttp.BasicAuth(username, password)

        try:
            session = async_get_clientsession(self.hass, verify_ssl=verify_ssl)

            _LOGGER.debug(
                "Testing ntopng connection: %s (user: %s)", info_url, username
            )

            # Test basic connectivity (don't follow redirects - detect auth failures)
            async with session.get(
                info_url,
                auth=auth,
                ssl=verify_ssl if verify_ssl else False,
                timeout=aiohttp.ClientTimeout(total=15),
                allow_redirects=False,
            ) as response:
                _LOGGER.debug("ntopng info response status: %s", response.status)

                # 302 redirect to login page means auth failed
                if response.status == 302:
                    location = response.headers.get("Location", "")
                    if "login" in location.lower():
                        return (
                            False,
                            "Authentication failed - redirected to login page. "
                            "Check username and password.",
                            [],
                        )
                    return False, f"Unexpected redirect to {location}", []

                if response.status == 401:
                    return False, "Invalid username or password (401 Unauthorized)", []

                if response.status == 404:
                    return (
                        False,
                        f"API endpoint not found (404). Tried: {info_url}. "
                        "Ensure ntopng 4.2+ with REST API v2.",
                        [],
                    )

                if response.status != 200:
                    return False, f"HTTP error {response.status} from {info_url}", []

                try:
                    data = await response.json()
                except Exception as err:
                    return False, f"Invalid JSON response: {err}", []

                if data.get("rc", -1) != 0:
                    rc_str = data.get("rc_str", "Unknown error")
                    return False, f"ntopng API error: {rc_str}", []

                version = data.get("rsp", {}).get("version", "unknown")
                _LOGGER.info("Connected to ntopng %s at %s", version, url)

            # Fetch interfaces
            _LOGGER.debug("Fetching interfaces: %s", interfaces_url)
            async with session.get(
                interfaces_url,
                auth=auth,
                ssl=verify_ssl if verify_ssl else False,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    if data.get("rc") == 0:
                        interfaces = data.get("rsp", [])
                        if isinstance(interfaces, list):
                            _LOGGER.debug("Found %d interfaces", len(interfaces))
                            return True, f"Connected to ntopng {version}", interfaces

            return True, f"Connected to ntopng {version}", []

        except aiohttp.ClientConnectorCertificateError as err:
            return (
                False,
                f"SSL certificate error: {err}. Try disabling 'Verify SSL'.",
                [],
            )
        except aiohttp.ClientConnectorError as err:
            return False, f"Connection failed to {url}: {err}", []
        except aiohttp.ClientError as err:
            return False, f"Connection error: {err}", []
        except Exception as err:
            _LOGGER.exception("Unexpected error testing ntopng connection")
            return False, f"Unexpected error: {err}", []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step - server configuration."""
        errors: dict[str, str] = {}
        description_placeholders: dict[str, str] = {"error_detail": ""}

        if user_input is not None:
            url = user_input.get(CONF_URL, "").strip()
            username = user_input.get(CONF_USERNAME, "").strip()
            password = user_input.get(CONF_PASSWORD, "").strip()
            verify_ssl = user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)

            # Validate URL
            if error := validate_url(url):
                errors["base"] = error
            elif not username:
                errors["base"] = "username_required"
            elif not password:
                errors["base"] = "password_required"
            else:
                # Test connection
                success, message, interfaces = await self._async_test_connection(
                    url, username, password, verify_ssl
                )

                if not success:
                    errors["base"] = "cannot_connect"
                    description_placeholders["error_detail"] = message
                    _LOGGER.error("ntopng connection test failed: %s", message)
                else:
                    self._url = url
                    self._username = username
                    self._password = password
                    self._verify_ssl = verify_ssl
                    self._interfaces = interfaces

                    if interfaces and len(interfaces) > 1:
                        # Multiple interfaces - let user choose
                        return await self.async_step_interface()
                    elif interfaces:
                        # Single interface - use it
                        interface = interfaces[0]
                        return await self._async_create_entry(
                            interface.get("ifid", DEFAULT_INTERFACE_ID),
                            interface.get("name", interface.get("ifname", "unknown")),
                        )
                    else:
                        # No interfaces found - use default
                        return await self._async_create_entry(
                            DEFAULT_INTERFACE_ID, "Default"
                        )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_URL, default="https://"): str,
                    vol.Required(CONF_USERNAME, default="admin"): str,
                    vol.Required(CONF_PASSWORD): str,
                    vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): bool,
                }
            ),
            errors=errors,
            description_placeholders=description_placeholders,
        )

    async def async_step_interface(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle interface selection step."""
        if user_input is not None:
            interface_id = user_input.get(CONF_INTERFACE_ID, DEFAULT_INTERFACE_ID)

            # Find interface name
            interface_name = "unknown"
            for iface in self._interfaces:
                if iface.get("ifid") == interface_id:
                    interface_name = iface.get("name", iface.get("ifname", "unknown"))
                    break

            return await self._async_create_entry(interface_id, interface_name)

        # Build interface options
        interface_options = {
            iface.get("ifid", 0): f"{iface.get('name', iface.get('ifname', 'unknown'))} (ID: {iface.get('ifid', 0)})"
            for iface in self._interfaces
        }

        return self.async_show_form(
            step_id="interface",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_INTERFACE_ID,
                        default=self._interfaces[0].get("ifid", DEFAULT_INTERFACE_ID)
                        if self._interfaces
                        else DEFAULT_INTERFACE_ID,
                    ): vol.In(interface_options),
                }
            ),
        )

    async def _async_create_entry(
        self, interface_id: int, interface_name: str
    ) -> ConfigFlowResult:
        """Create the config entry."""
        # Generate unique ID from URL + interface
        parsed = urlparse(self._url)
        unique_id = f"{parsed.netloc}_{interface_id}"

        # Handle reconfigure - update existing entry
        if self._reconfig_entry:
            self.hass.config_entries.async_update_entry(
                self._reconfig_entry,
                title=f"ntopng - {interface_name}",
                data={
                    CONF_URL: self._url,
                    CONF_USERNAME: self._username,
                    CONF_PASSWORD: self._password,
                    CONF_INTERFACE_ID: interface_id,
                    CONF_VERIFY_SSL: self._verify_ssl,
                },
            )
            await self.hass.config_entries.async_reload(self._reconfig_entry.entry_id)
            return self.async_abort(reason="reconfigure_successful")

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=f"ntopng - {interface_name}",
            data={
                CONF_URL: self._url,
                CONF_USERNAME: self._username,
                CONF_PASSWORD: self._password,
                CONF_INTERFACE_ID: interface_id,
                CONF_VERIFY_SSL: self._verify_ssl,
            },
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration of an existing entry."""
        self._reconfig_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )

        if self._reconfig_entry is None:
            return self.async_abort(reason="reconfigure_failed")

        errors: dict[str, str] = {}
        description_placeholders: dict[str, str] = {"error_detail": ""}

        if user_input is not None:
            url = user_input.get(CONF_URL, "").strip()
            username = user_input.get(CONF_USERNAME, "").strip()
            password = user_input.get(CONF_PASSWORD, "").strip()
            verify_ssl = user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)

            # Validate URL
            if error := validate_url(url):
                errors["base"] = error
            elif not username:
                errors["base"] = "username_required"
            elif not password:
                errors["base"] = "password_required"
            else:
                # Test connection
                success, message, interfaces = await self._async_test_connection(
                    url, username, password, verify_ssl
                )

                if not success:
                    errors["base"] = "cannot_connect"
                    description_placeholders["error_detail"] = message
                    _LOGGER.error("ntopng reconfigure connection test failed: %s", message)
                else:
                    self._url = url
                    self._username = username
                    self._password = password
                    self._verify_ssl = verify_ssl
                    self._interfaces = interfaces

                    if interfaces and len(interfaces) > 1:
                        # Multiple interfaces - let user choose
                        return await self.async_step_interface()
                    elif interfaces:
                        # Single interface - use it
                        interface = interfaces[0]
                        return await self._async_create_entry(
                            interface.get("ifid", DEFAULT_INTERFACE_ID),
                            interface.get("name", interface.get("ifname", "unknown")),
                        )
                    else:
                        # No interfaces found - use default
                        return await self._async_create_entry(
                            DEFAULT_INTERFACE_ID, "Default"
                        )

        # Pre-fill with existing config
        existing_data = self._reconfig_entry.data

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_URL, default=existing_data.get(CONF_URL, "https://")
                    ): str,
                    vol.Required(
                        CONF_USERNAME, default=existing_data.get(CONF_USERNAME, "admin")
                    ): str,
                    vol.Required(CONF_PASSWORD): str,
                    vol.Optional(
                        CONF_VERIFY_SSL,
                        default=existing_data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
                    ): bool,
                }
            ),
            errors=errors,
            description_placeholders=description_placeholders,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return NtopngOptionsFlow(config_entry)


class NtopngOptionsFlow(OptionsFlow):
    """Handle options flow for ntopng."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize options flow."""
        self.config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                    ): vol.All(vol.Coerce(int), vol.Range(min=10, max=3600)),
                }
            ),
        )
