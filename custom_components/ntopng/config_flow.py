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
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .binary_sensor import BINARY_SENSOR_DESCRIPTIONS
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
    entry_unique_id,
)
from .sensor import SENSOR_DESCRIPTIONS

_LOGGER = logging.getLogger(__name__)

CONF_AUTH_METHOD = "auth_method"

PASSWORD_FIELD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
TITLE_PREFIX = "ntopng - "


def validate_url(url: str) -> str | None:
    """Validate URL format."""
    if not url:
        return "url_required"
    if "@" in url:
        # The address is shown on the device page and written to the log
        return "url_credentials"
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return "invalid_url_scheme"
        if not parsed.netloc:
            return "invalid_url"
    except Exception:
        return "invalid_url"
    return None


def without_credentials(url: str) -> str:
    """Return an address that may be sent back to the browser."""
    if "@" not in url:
        return url
    scheme = "https://" if url.startswith("https://") else "http://"
    return scheme + url.rpartition("@")[2]


@callback
def repair_unique_ids(hass: HomeAssistant) -> None:
    """Correct unique IDs of entries.

    Up to 2.0.1, a new address or interface left the old one behind. It can be
    the one another entry needs, so free them all first.
    """
    wrong = {
        entry: unique_id
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.unique_id
        != (unique_id := entry_unique_id(entry.data[CONF_URL], entry.data[CONF_INTERFACE_ID]))
    }
    for entry in wrong:
        if entry.unique_id is not None:
            hass.config_entries.async_update_entry(entry, unique_id=None)
    for entry, unique_id in wrong.items():
        if not hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id):
            hass.config_entries.async_update_entry(entry, unique_id=unique_id)


def _registry_prefix(url: str, interface_id: int) -> str:
    """Return what the IDs of an entry's device and entities start with."""
    return f"{url.rstrip('/')}_{interface_id}"


@callback
def move_registry_entries(
    hass: HomeAssistant, entry: ConfigEntry, old: str, new: str
) -> None:
    """Keep the device and entities of an entry whose address changed.

    Their IDs contain the address. Without this, a new address would add a
    second set of entities and leave the first behind, with its history.
    """
    if old == new:
        return
    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    current = {
        entity.unique_id: entity.entity_id
        for entity in er.async_entries_for_config_entry(entities, entry.entry_id)
    }
    # Look for exact IDs: one address can be the start of another
    for item in (*SENSOR_DESCRIPTIONS, *BINARY_SENSOR_DESCRIPTIONS):
        if not (entity_id := current.get(f"{old}_{item.key}")):
            continue
        if leftover_id := current.get(f"{new}_{item.key}"):
            # left behind by an address change in an earlier version
            entities.async_remove(leftover_id)
        entities.async_update_entity(entity_id, new_unique_id=f"{new}_{item.key}")
    known = {
        identifier: device.id
        for device in dr.async_entries_for_config_entry(devices, entry.entry_id)
        for identifier in device.identifiers
    }
    if device_id := known.get((DOMAIN, old)):
        if leftover_id := known.get((DOMAIN, new)):
            devices.async_remove_device(leftover_id)
        devices.async_update_device(device_id, new_identifiers={(DOMAIN, new)})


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
    ) -> tuple[str | None, str, list[dict]]:
        """Test connection to ntopng and fetch interfaces.

        Returns (error key or None, detail for the user, interfaces).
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
                        return "invalid_auth", "", []
                    if "not_found" in location.lower():
                        return (
                            "cannot_connect",
                            "API endpoint not found. Ensure ntopng 4.2+ is installed.",
                            [],
                        )
                    return "cannot_connect", f"Unexpected redirect to {location}", []

                if response.status in (401, 403):
                    return "invalid_auth", "", []

                if response.status == 404:
                    return (
                        "cannot_connect",
                        "API endpoint not found (404). Ensure ntopng 4.2+ is installed.",
                        [],
                    )

                if response.status != 200:
                    return "cannot_connect", f"HTTP error {response.status}", []

                try:
                    data = await response.json()
                except Exception as err:
                    return "cannot_connect", f"Invalid JSON response: {err}", []

                if data.get("rc", -1) != 0:
                    rc_str = data.get("rc_str", "Unknown error")
                    return "cannot_connect", f"ntopng API error: {rc_str}", []

                interfaces = data.get("rsp", [])
                if isinstance(interfaces, list) and interfaces:
                    _LOGGER.info(
                        "Connected to ntopng at %s, found %d interfaces",
                        url,
                        len(interfaces),
                    )
                    return None, "", interfaces

                return None, "", []

        except aiohttp.ClientConnectorCertificateError as err:
            return (
                "cannot_connect",
                f"SSL certificate error: {err}. Try disabling 'Verify SSL'.",
                [],
            )
        except aiohttp.ClientConnectorError as err:
            return "cannot_connect", f"Connection failed to {url}: {err}", []
        except aiohttp.ClientError as err:
            return "cannot_connect", f"Connection error: {err}", []
        except Exception as err:
            _LOGGER.exception("Unexpected error testing ntopng connection")
            return "cannot_connect", f"Unexpected error: {err}", []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step - auth method selection."""
        errors: dict[str, str] = {}

        if user_input is not None:
            auth_method = user_input.get(CONF_AUTH_METHOD, AUTH_TOKEN)
            self._auth_method = auth_method

            if self._reconfig_entry:
                if auth_method == AUTH_TOKEN:
                    return await self.async_step_reconfigure_token()
                return await self.async_step_reconfigure_basic()
            if auth_method == AUTH_TOKEN:
                return await self.async_step_token()
            return await self.async_step_basic()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_AUTH_METHOD, default=self._auth_method): vol.In(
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
        return await self._async_step_connection("token", user_input)

    async def async_step_basic(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle basic auth configuration."""
        return await self._async_step_connection("basic", user_input)

    async def async_step_reconfigure_token(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address or the token of an entry."""
        return await self._async_step_connection("reconfigure_token", user_input)

    async def async_step_reconfigure_basic(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address, the username or the password of an entry."""
        return await self._async_step_connection("reconfigure_basic", user_input)

    async def _async_step_connection(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Ask for the address and credentials, and try them."""
        errors: dict[str, str] = {}
        error_detail = ""
        use_token = self._auth_method == AUTH_TOKEN
        secret_key = CONF_TOKEN if use_token else CONF_PASSWORD
        stored = self._reconfig_entry.data if self._reconfig_entry else {}
        shown = {CONF_URL: "https://", CONF_USERNAME: "admin", **stored}

        if user_input is not None:
            shown = user_input
            url = user_input.get(CONF_URL, "").strip()
            username = user_input.get(CONF_USERNAME, "").strip()
            # When reconfiguring, a secret that is left empty stays as it is
            secret = user_input.get(secret_key, "").strip() or stored.get(secret_key, "")
            verify_ssl = user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)

            if error := validate_url(url):
                errors["base"] = error
            elif not use_token and not username:
                errors["base"] = "username_required"
            elif not secret:
                errors["base"] = "token_required" if use_token else "password_required"
            else:
                credentials = (
                    {"token": secret}
                    if use_token
                    else {"username": username, "password": secret}
                )
                error, error_detail, interfaces = await self._async_test_connection(
                    url, self._auth_method, verify_ssl=verify_ssl, **credentials
                )
                if error:
                    errors["base"] = error
                    _LOGGER.error(
                        "ntopng connection test failed: %s", error_detail or error
                    )
                else:
                    self._url = url
                    self._verify_ssl = verify_ssl
                    self._interfaces = interfaces
                    if use_token:
                        self._token = secret
                    else:
                        self._username = username
                        self._password = secret

                    if len(interfaces) > 1:
                        return await self.async_step_interface()
                    interface = interfaces[0] if interfaces else {}
                    return await self._async_create_entry(
                        interface.get("ifid", DEFAULT_INTERFACE_ID)
                    )

        # A stored secret can be kept; without one it has to be typed
        secret_field = vol.Optional if stored.get(secret_key) else vol.Required
        fields: dict[Any, Any] = {vol.Required(CONF_URL): str}
        if not use_token:
            fields[vol.Required(CONF_USERNAME)] = str
        fields[secret_field(secret_key)] = PASSWORD_FIELD
        fields[vol.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL)] = bool

        # Never send a token or password back to the browser
        shown = {k: v for k, v in shown.items() if k not in (CONF_TOKEN, CONF_PASSWORD)}
        shown = {**shown, CONF_URL: without_credentials(shown.get(CONF_URL, ""))}
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), shown),
            errors=errors,
            description_placeholders={"error_detail": error_detail},
        )

    def _is_set_up(self, url: str, interface_id: int) -> bool:
        """Tell if another entry already monitors this interface."""
        return any(
            entry is not self._reconfig_entry
            and entry_unique_id(entry.data[CONF_URL], entry.data[CONF_INTERFACE_ID])
            == entry_unique_id(url, interface_id)
            for entry in self._async_current_entries()
        )

    def _interface_name(self, interface_id: int) -> str:
        for iface in self._interfaces:
            if iface.get("ifid") == interface_id:
                return iface.get("name", iface.get("ifname", "unknown"))
        return "unknown" if self._interfaces else "Default"

    async def async_step_interface(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle interface selection step."""
        if user_input is not None:
            interface_id = user_input.get(CONF_INTERFACE_ID, DEFAULT_INTERFACE_ID)

            return await self._async_create_entry(interface_id)

        interface_options = {
            iface.get("ifid", 0): f"{iface.get('name', iface.get('ifname', 'unknown'))} (ID: {iface.get('ifid', 0)})"
            for iface in self._interfaces
        }

        default = next(iter(interface_options), DEFAULT_INTERFACE_ID)
        if self._reconfig_entry:
            current = self._reconfig_entry.data.get(CONF_INTERFACE_ID)
            if current in interface_options:
                default = current

        return self.async_show_form(
            step_id="interface",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_INTERFACE_ID, default=default): vol.In(
                        interface_options
                    ),
                }
            ),
        )

    async def _async_create_entry(self, interface_id: int) -> ConfigFlowResult:
        """Create or change the config entry."""
        repair_unique_ids(self.hass)
        if self._is_set_up(self._url, interface_id):
            return self.async_abort(reason="already_configured")
        unique_id = entry_unique_id(self._url, interface_id)
        new_title = f"{TITLE_PREFIX}{self._interface_name(interface_id)}"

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
        if entry := self._reconfig_entry:
            move_registry_entries(
                self.hass,
                entry,
                _registry_prefix(entry.data[CONF_URL], entry.data[CONF_INTERFACE_ID]),
                _registry_prefix(self._url, interface_id),
            )
            # Keep a name the user gave the entry. Only the same server can
            # tell what the old interface is called.
            title = entry.title
            old_interface = entry.data[CONF_INTERFACE_ID]
            if (
                entry_unique_id(entry.data[CONF_URL], 0) == entry_unique_id(self._url, 0)
                and title == f"{TITLE_PREFIX}{self._interface_name(old_interface)}"
            ):
                title = new_title
            # Reload exactly once. The entry's update listener reloads it when
            # the data changed; without a listener (setup never finished) or
            # without a change, schedule the reload here. Read the listener
            # first: its reload can remove it before the update call returns.
            had_listener = bool(entry.update_listeners)
            changed = self.hass.config_entries.async_update_entry(
                entry, unique_id=unique_id, title=title, data=data
            )
            if not (changed and had_listener):
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
            return self.async_abort(reason="reconfigure_successful")

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=new_title,
            data=data,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration."""
        self._reconfig_entry = self._get_reconfigure_entry()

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
