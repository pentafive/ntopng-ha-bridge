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
    AUTH_BASIC,
    AUTH_TOKEN,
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

CONF_AUTH_METHOD = "auth_method"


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
        self._auth_method: str = AUTH_TOKEN
        self._username: str = ""
        self._password: str = ""
        self._token: str = ""
        self._verify_ssl: bool = DEFAULT_VERIFY_SSL
        self._interfaces: list[dict] = []
        self._reconfig_entry: ConfigEntry | None = None

    async def _async_test_connection(
        self,
        url: str,
        auth_method: str,
        username: str = "",
        password: str = "",
        token: str = "",
        verify_ssl: bool = False,
    ) -> tuple[bool, str, list[dict]]:
        """Test connection to ntopng and fetch interfaces.

        Returns (success, message, interfaces).
        """
        url = url.rstrip("/")
        interfaces_url = f"{url}{API_INTERFACES}"

        # Set up auth based on method
        headers: dict[str, str] = {}
        auth: aiohttp.BasicAuth | None = None

        if auth_method == AUTH_TOKEN:
            headers["Authorization"] = f"Token {token}"
            _LOGGER.debug("Testing ntopng with token auth: %s", interfaces_url)
        else:
            auth = aiohttp.BasicAuth(username, password)
            _LOGGER.debug(
                "Testing ntopng with basic auth: %s (user: %s)", interfaces_url, username
            )

        try:
            session = async_get_clientsession(self.hass, verify_ssl=verify_ssl)

            # Test connectivity by fetching interfaces (works in all ntopng versions)
            async with session.get(
                interfaces_url,
                auth=auth,
                headers=headers if headers else None,
                ssl=verify_ssl if verify_ssl else False,
                timeout=aiohttp.ClientTimeout(total=15),
                allow_redirects=False,
            ) as response:
                _LOGGER.debug("ntopng response status: %s", response.status)

                # 302 redirect usually means auth failed
                if response.status == 302:
                    location = response.headers.get("Location", "")
                    if "login" in location.lower():
                        if auth_method == AUTH_TOKEN:
                            return False, "Token authentication failed", []
                        return (
                            False,
                            "Authentication failed - check username and password",
                            [],
                        )
                    if "not_found" in location.lower():
                        return (
                            False,
                            "API endpoint not found. Ensure ntopng 4.2+ is installed.",
                            [],
                        )
                    return False, f"Unexpected redirect to {location}", []

                if response.status == 401:
                    return False, "Invalid credentials (401 Unauthorized)", []

                if response.status == 404:
                    return (
                        False,
                        "API endpoint not found (404). Ensure ntopng 4.2+ is installed.",
                        [],
                    )

                if response.status != 200:
                    return False, f"HTTP error {response.status}", []

                try:
                    data = await response.json()
                except Exception as err:
                    return False, f"Invalid JSON response: {err}", []

                if data.get("rc", -1) != 0:
                    rc_str = data.get("rc_str", "Unknown error")
                    return False, f"ntopng API error: {rc_str}", []

                interfaces = data.get("rsp", [])
                if isinstance(interfaces, list) and interfaces:
                    _LOGGER.info(
                        "Connected to ntopng at %s, found %d interfaces",
                        url,
                        len(interfaces),
                    )
                    return True, "Connected successfully", interfaces

                return True, "Connected (no interfaces found)", []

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
        """Handle the initial step - auth method selection."""
        errors: dict[str, str] = {}

        if user_input is not None:
            auth_method = user_input.get(CONF_AUTH_METHOD, AUTH_TOKEN)
            self._auth_method = auth_method

            if auth_method == AUTH_TOKEN:
                return await self.async_step_token()
            return await self.async_step_basic()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_AUTH_METHOD, default=AUTH_TOKEN): vol.In(
                        {
                            AUTH_TOKEN: "API Token (recommended)",
                            AUTH_BASIC: "Username & Password",
                        }
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_token(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle token auth configuration."""
        errors: dict[str, str] = {}
        description_placeholders: dict[str, str] = {"error_detail": ""}

        if user_input is not None:
            url = user_input.get(CONF_URL, "").strip()
            token = user_input.get(CONF_TOKEN, "").strip()
            verify_ssl = user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)

            if error := validate_url(url):
                errors["base"] = error
            elif not token:
                errors["base"] = "token_required"
            else:
                success, message, interfaces = await self._async_test_connection(
                    url,
                    AUTH_TOKEN,
                    token=token,
                    verify_ssl=verify_ssl,
                )

                if not success:
                    errors["base"] = "cannot_connect"
                    description_placeholders["error_detail"] = message
                    _LOGGER.error("ntopng connection test failed: %s", message)
                else:
                    self._url = url
                    self._token = token
                    self._verify_ssl = verify_ssl
                    self._interfaces = interfaces

                    if interfaces and len(interfaces) > 1:
                        return await self.async_step_interface()
                    elif interfaces:
                        interface = interfaces[0]
                        return await self._async_create_entry(
                            interface.get("ifid", DEFAULT_INTERFACE_ID),
                            interface.get("name", interface.get("ifname", "unknown")),
                        )
                    else:
                        return await self._async_create_entry(
                            DEFAULT_INTERFACE_ID, "Default"
                        )

        return self.async_show_form(
            step_id="token",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_URL, default="https://"): str,
                    vol.Required(CONF_TOKEN): str,
                    vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): bool,
                }
            ),
            errors=errors,
            description_placeholders=description_placeholders,
        )

    async def async_step_basic(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle basic auth configuration."""
        errors: dict[str, str] = {}
        description_placeholders: dict[str, str] = {"error_detail": ""}

        if user_input is not None:
            url = user_input.get(CONF_URL, "").strip()
            username = user_input.get(CONF_USERNAME, "").strip()
            password = user_input.get(CONF_PASSWORD, "").strip()
            verify_ssl = user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)

            if error := validate_url(url):
                errors["base"] = error
            elif not username:
                errors["base"] = "username_required"
            elif not password:
                errors["base"] = "password_required"
            else:
                success, message, interfaces = await self._async_test_connection(
                    url,
                    AUTH_BASIC,
                    username=username,
                    password=password,
                    verify_ssl=verify_ssl,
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
                        return await self.async_step_interface()
                    elif interfaces:
                        interface = interfaces[0]
                        return await self._async_create_entry(
                            interface.get("ifid", DEFAULT_INTERFACE_ID),
                            interface.get("name", interface.get("ifname", "unknown")),
                        )
                    else:
                        return await self._async_create_entry(
                            DEFAULT_INTERFACE_ID, "Default"
                        )

        return self.async_show_form(
            step_id="basic",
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

            interface_name = "unknown"
            for iface in self._interfaces:
                if iface.get("ifid") == interface_id:
                    interface_name = iface.get("name", iface.get("ifname", "unknown"))
                    break

            return await self._async_create_entry(interface_id, interface_name)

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
        parsed = urlparse(self._url)
        unique_id = f"{parsed.netloc}_{interface_id}"

        # Build data based on auth method
        data: dict[str, Any] = {
            CONF_URL: self._url,
            CONF_INTERFACE_ID: interface_id,
            CONF_VERIFY_SSL: self._verify_ssl,
        }

        if self._auth_method == AUTH_TOKEN:
            data[CONF_TOKEN] = self._token
        else:
            data[CONF_USERNAME] = self._username
            data[CONF_PASSWORD] = self._password

        # Handle reconfigure
        if self._reconfig_entry:
            # Reload exactly once. The entry's update listener reloads it when
            # the data changed; without a listener (setup never finished) or
            # without a change, schedule the reload here. Read the listener
            # first: its reload can remove it before the update call returns.
            had_listener = bool(self._reconfig_entry.update_listeners)
            changed = self.hass.config_entries.async_update_entry(
                self._reconfig_entry,
                title=f"ntopng - {interface_name}",
                data=data,
            )
            if not (changed and had_listener):
                self.hass.config_entries.async_schedule_reload(
                    self._reconfig_entry.entry_id
                )
            return self.async_abort(reason="reconfigure_successful")

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=f"ntopng - {interface_name}",
            data=data,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration."""
        self._reconfig_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )

        if self._reconfig_entry is None:
            return self.async_abort(reason="reconfigure_failed")

        # Determine current auth method
        if CONF_TOKEN in self._reconfig_entry.data:
            self._auth_method = AUTH_TOKEN
        else:
            self._auth_method = AUTH_BASIC

        return await self.async_step_user(user_input)

    @staticmethod
    @callback
    def async_get_options_flow(_config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return NtopngOptionsFlow()


class NtopngOptionsFlow(OptionsFlow):
    """Handle options flow for ntopng.

    Home Assistant provides `self.config_entry`; assigning it raises on
    Home Assistant 2025.12 and newer.
    """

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
