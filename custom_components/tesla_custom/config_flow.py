"""Tesla Config Flow."""

from http import HTTPStatus
import logging
import ssl
from typing import Any

from homeassistant import config_entries, core, exceptions
from homeassistant.components.hassio import SupervisorError, get_supervisor_client
from homeassistant.const import (
    CONF_ACCESS_TOKEN,
    CONF_CLIENT_ID,
    CONF_DOMAIN,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.httpx_client import SERVER_SOFTWARE, USER_AGENT
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
import httpx
from teslajsonpy import Controller as TeslaAPI, TeslaException
from teslajsonpy.const import AUTH_DOMAIN
from teslajsonpy.exceptions import IncompleteCredentials
import voluptuous as vol

from .const import (
    ATTR_POLLING_POLICY_ALWAYS,
    ATTR_POLLING_POLICY_CONNECTED,
    ATTR_POLLING_POLICY_NORMAL,
    AUTH_DOMAIN_CN,
    CONF_API_PROXY_CERT,
    CONF_API_PROXY_URL,
    CONF_CALLBACK_URL,
    CONF_ENABLE_TESLAMATE,
    CONF_EXPIRATION,
    CONF_INCLUDE_ENERGYSITES,
    CONF_INCLUDE_VEHICLES,
    CONF_POLLING_POLICY,
    CONF_REGION,
    CONF_WAKE_ON_START,
    DEFAULT_ENABLE_TESLAMATE,
    DEFAULT_POLLING_POLICY,
    DEFAULT_REGION,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_WAKE_ON_START,
    DOMAIN,
    MIN_SCAN_INTERVAL,
    OAUTH_CLIENT_ID,
    REGION_CN,
    REGION_GLOBAL,
)
from .oauth import (
    TeslaOAuthAuthError,
    TeslaOAuthConnectionError,
    async_exchange_oauth_code,
    build_authorize_url,
    extract_auth_code,
    generate_pkce_params,
)
from .util import create_tesla_ssl_context

_LOGGER = logging.getLogger(__name__)


def _get_auth_domain_for_region(region: str) -> str:
    """Return the Tesla auth domain for the given region."""
    if region == REGION_CN:
        return AUTH_DOMAIN_CN
    return AUTH_DOMAIN


def _get_region_for_auth_domain(auth_domain: str | None) -> str:
    """Infer the region identifier from the auth domain."""
    if isinstance(auth_domain, str) and "tesla.cn" in auth_domain.lower():
        return REGION_CN
    return REGION_GLOBAL


class TeslaConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Tesla."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the tesla flow."""
        self.username = None
        self.reauth = False
        self.use_proxy = False
        self.region = DEFAULT_REGION
        self._reauth_entry: config_entries.ConfigEntry | None = None
        self._code_verifier: str = ""
        self._auth_url: str = ""
        self._pkce_code: str = ""
        self._pkce_token_bundle: dict[str, Any] | None = None

    def _reset_pkce_state(self) -> None:
        """Clear PKCE challenge and cached token exchange state."""
        self._code_verifier = ""
        self._auth_url = ""
        self._pkce_code = ""
        self._pkce_token_bundle = None

    async def async_step_import(self, import_config):
        """Import a config entry from configuration.yaml."""
        return await self.async_step_credentials(import_config)

    async def async_step_user(self, user_input=None):
        """Handle the start of the config flow."""
        return self.async_show_menu(
            step_id="user",
            menu_options=["pkce_region", "manual_token", "proxy_credentials"],
        )

    async def async_step_pkce_region(self, user_input=None):
        """Select the Tesla account region before starting OAuth2 PKCE sign-in."""
        self.use_proxy = False
        if user_input is not None:
            self.region = user_input[CONF_REGION]
            self._reset_pkce_state()
            return await self.async_step_pkce_auth()

        return self.async_show_form(
            step_id="pkce_region",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_REGION, default=self.region): SelectSelector(
                        SelectSelectorConfig(
                            options=[REGION_GLOBAL, REGION_CN],
                            translation_key="region",
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
            last_step=False,
        )

    async def async_step_manual_token(self, user_input=None):
        """Route to the manual refresh token configuration step."""
        self.use_proxy = False
        return await self.async_step_credentials()

    async def async_step_proxy_credentials(self, user_input=None):
        """Route to the Fleet API Proxy configuration step."""
        self.use_proxy = True
        return await self.async_step_credentials()

    def _ensure_pkce_challenge(self, auth_domain: str) -> None:
        """Ensure valid PKCE parameters and authorize URL exist for this flow."""
        if not self._code_verifier or not self._auth_url:
            code_verifier, code_challenge, state = generate_pkce_params()
            self._code_verifier = code_verifier
            self._auth_url = build_authorize_url(code_challenge, state, auth_domain)

    async def async_step_pkce_auth(self, user_input=None):
        """Handle the OAuth2 PKCE browser sign-in step."""
        errors = {}
        auth_domain = _get_auth_domain_for_region(self.region)
        self._ensure_pkce_challenge(auth_domain)

        reauth_data = self._reauth_entry.data if self._reauth_entry else {}
        default_include_vehicles = bool(reauth_data.get(CONF_INCLUDE_VEHICLES, True))
        default_include_energysites = bool(
            reauth_data.get(CONF_INCLUDE_ENERGYSITES, True)
        )

        if user_input is not None:
            try:
                code = extract_auth_code(user_input[CONF_CALLBACK_URL])
            except ValueError:
                errors["base"] = "invalid_callback"
            else:
                token_bundle = None
                if self._pkce_token_bundle is not None and self._pkce_code == code:
                    token_bundle = self._pkce_token_bundle
                else:
                    self._pkce_code = ""
                    self._pkce_token_bundle = None
                    tesla_ssl_context = await self.hass.async_add_executor_job(
                        create_tesla_ssl_context
                    )
                    async with httpx.AsyncClient(
                        headers={USER_AGENT: SERVER_SOFTWARE},
                        timeout=60,
                        verify=tesla_ssl_context,
                    ) as async_client:
                        try:
                            token_bundle = await async_exchange_oauth_code(
                                async_client,
                                auth_domain,
                                code,
                                self._code_verifier,
                            )
                        except TeslaOAuthAuthError:
                            errors["base"] = "invalid_auth"
                            self._reset_pkce_state()
                        except TeslaOAuthConnectionError:
                            errors["base"] = "cannot_connect"
                        else:
                            self._pkce_code = code
                            self._pkce_token_bundle = token_bundle

                if token_bundle is not None:
                    token_email = token_bundle.get("email") or ""
                    account_id = token_bundle.get("account_id") or ""
                    existing_entry = None
                    username = ""

                    if self.reauth:
                        if (
                            self.username
                            and token_email
                            and token_email.lower() != self.username.lower()
                        ):
                            self._pkce_code = ""
                            self._pkce_token_bundle = None
                            return self.async_abort(reason="wrong_account")
                        username = self.username or token_email or account_id
                        existing_entry = (
                            self._reauth_entry
                            or self._async_entry_for_username(username)
                        )
                    else:
                        username = token_email or account_id
                        if not username:
                            errors["base"] = "invalid_auth"
                            self._reset_pkce_state()
                        else:
                            existing_entry = self._async_entry_for_username(username)
                            if existing_entry:
                                self._pkce_code = ""
                                self._pkce_token_bundle = None
                                return self.async_abort(reason="already_configured")

                    if not errors:
                        validate_data = {
                            CONF_USERNAME: username,
                            CONF_TOKEN: token_bundle["refresh_token"],
                            CONF_ACCESS_TOKEN: token_bundle["access_token"],
                            CONF_EXPIRATION: token_bundle["expiration"],
                            CONF_DOMAIN: auth_domain,
                            CONF_INCLUDE_VEHICLES: user_input[CONF_INCLUDE_VEHICLES],
                            CONF_INCLUDE_ENERGYSITES: user_input[
                                CONF_INCLUDE_ENERGYSITES
                            ],
                            CONF_CLIENT_ID: OAUTH_CLIENT_ID,
                        }
                        try:
                            info = await validate_input(self.hass, validate_data)
                            info.update({"initial_setup": True})
                        except CannotConnect:
                            errors["base"] = "cannot_connect"
                        except InvalidAuth:
                            errors["base"] = "invalid_auth"
                            self._reset_pkce_state()

                        if not errors:
                            self._pkce_code = ""
                            self._pkce_token_bundle = None
                            if existing_entry:
                                self.hass.config_entries.async_update_entry(
                                    existing_entry, data=info
                                )
                                await self.hass.config_entries.async_reload(
                                    existing_entry.entry_id
                                )
                                return self.async_abort(reason="reauth_successful")

                            return self.async_create_entry(title=username, data=info)

        self._ensure_pkce_challenge(auth_domain)
        callback_key = (
            vol.Required(CONF_CALLBACK_URL, default=user_input[CONF_CALLBACK_URL])
            if user_input is not None and self._pkce_token_bundle is not None
            else vol.Required(CONF_CALLBACK_URL)
        )
        return self.async_show_form(
            step_id="pkce_auth",
            data_schema=vol.Schema(
                {
                    callback_key: str,
                    vol.Required(
                        CONF_INCLUDE_VEHICLES, default=default_include_vehicles
                    ): bool,
                    vol.Required(
                        CONF_INCLUDE_ENERGYSITES, default=default_include_energysites
                    ): bool,
                }
            ),
            errors=errors,
            description_placeholders={"auth_url": self._auth_url},
        )

    async def async_step_credentials(self, user_input=None):
        """Handle the second step of the config flow."""
        errors = {}

        if user_input is not None:
            submitted_username = user_input[CONF_USERNAME]
            if self.reauth and self._reauth_entry is not None:
                target_username = (
                    self._reauth_entry.data.get(CONF_USERNAME) or self.username
                )
                if (
                    isinstance(target_username, str)
                    and isinstance(submitted_username, str)
                    and submitted_username.lower() != target_username.lower()
                ):
                    return self.async_abort(reason="wrong_account")
                existing_entry = self._reauth_entry
            else:
                existing_entry = self._async_entry_for_username(submitted_username)
            if existing_entry and not self.reauth:
                return self.async_abort(reason="already_configured")

            try:
                info = await validate_input(self.hass, user_input)
                # Used for only forcing cars awake on initial setup in async_setup_entry
                info.update({"initial_setup": True})
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except InvalidAuth:
                errors["base"] = "invalid_auth"

            if not errors:
                if existing_entry:
                    self.hass.config_entries.async_update_entry(
                        existing_entry, data=info
                    )
                    await self.hass.config_entries.async_reload(existing_entry.entry_id)
                    return self.async_abort(reason="reauth_successful")

                return self.async_create_entry(
                    title=user_input[CONF_USERNAME], data=info
                )

        return self.async_show_form(
            step_id="credentials",
            data_schema=await self._async_schema(api_proxy_enable=self.use_proxy),
            errors=errors,
            description_placeholders={},
        )

    async def async_step_reauth(self, data):
        """Handle configuration by re-auth."""
        self.username = data[CONF_USERNAME]
        self.reauth = True
        entry_id = self.context.get("entry_id")
        self._reauth_entry = (
            self.hass.config_entries.async_get_entry(entry_id) if entry_id else None
        ) or self._async_entry_for_username(self.username)
        if self._reauth_entry is not None:
            self.region = _get_region_for_auth_domain(
                self._reauth_entry.data.get(CONF_DOMAIN)
            )
            if self._reauth_entry.data.get(CONF_API_PROXY_URL):
                self.use_proxy = True
                return await self.async_step_credentials()
        return await self.async_step_user()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return OptionsFlowHandler()

    async def _async_schema(self, api_proxy_enable: bool):
        """Fetch schema with defaults."""
        reauth_data = self._reauth_entry.data if self._reauth_entry else {}
        default_domain = reauth_data.get(CONF_DOMAIN) or _get_auth_domain_for_region(
            self.region
        )
        default_include_vehicles = bool(reauth_data.get(CONF_INCLUDE_VEHICLES, True))
        default_include_energysites = bool(
            reauth_data.get(CONF_INCLUDE_ENERGYSITES, True)
        )

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME, default=self.username): str,
                vol.Required(CONF_TOKEN): str,
                vol.Required(CONF_DOMAIN, default=default_domain): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(
                                value=AUTH_DOMAIN,
                                label=f"Global ({AUTH_DOMAIN})",
                            ),
                            SelectOptionDict(
                                value=AUTH_DOMAIN_CN,
                                label=f"China Mainland ({AUTH_DOMAIN_CN})",
                            ),
                        ],
                        custom_value=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_INCLUDE_VEHICLES, default=default_include_vehicles
                ): bool,
                vol.Required(
                    CONF_INCLUDE_ENERGYSITES, default=default_include_energysites
                ): bool,
            }
        )

        if api_proxy_enable:
            api_proxy_url = reauth_data.get(CONF_API_PROXY_URL)
            api_proxy_cert = reauth_data.get(CONF_API_PROXY_CERT)
            client_id = reauth_data.get(CONF_CLIENT_ID)

            if not (api_proxy_url and api_proxy_cert and client_id):
                # autofill missing fields if HTTP Proxy is running as addon
                (
                    default_proxy_url,
                    default_proxy_cert,
                    default_client_id,
                ) = await self._async_get_proxy_defaults()
                api_proxy_url = api_proxy_url or default_proxy_url
                api_proxy_cert = api_proxy_cert or default_proxy_cert
                client_id = client_id or default_client_id

            schema = schema.extend(
                {
                    vol.Required(CONF_API_PROXY_URL, default=api_proxy_url): str,
                    vol.Required(CONF_API_PROXY_CERT, default=api_proxy_cert): str,
                    vol.Required(CONF_CLIENT_ID, default=client_id): str,
                }
            )
        return schema

    async def _async_get_proxy_defaults(
        self,
    ) -> tuple[str | None, str | None, str | None]:
        """Return proxy defaults from the Tesla HTTP Proxy add-on if available."""
        if not is_hassio(self.hass):
            return None, None, None

        _LOGGER.debug("Running in supervised environment")
        try:
            supervisor_client = get_supervisor_client(self.hass)
            addons = await supervisor_client.addons.list()
            addon_slug = next(
                (addon.slug for addon in addons if addon.name == "Tesla HTTP Proxy"),
                None,
            )
            if addon_slug is None:
                _LOGGER.debug("Tesla HTTP Proxy addon not found")
                return None, None, None

            addon_info = await supervisor_client.addons.addon_info(addon_slug)
        except (SupervisorError, KeyError) as err:
            _LOGGER.warning(
                "Unable to communicate with Tesla HTTP Proxy addon: %s",
                err,
            )
            return None, None, None

        _LOGGER.debug("Found addon: %s", addon_slug)
        client_id = (addon_info.options or {}).get("client_id")
        api_proxy_url = (
            f"https://{addon_info.hostname}" if addon_info.hostname else None
        )
        api_proxy_cert = "/share/tesla/selfsigned.pem"
        return api_proxy_url, api_proxy_cert, client_id

    @callback
    def _async_entry_for_username(self, username):
        """Find an existing entry for a username, preferring an exact match."""
        entries = self._async_current_entries()
        for entry in entries:
            if entry.data.get(CONF_USERNAME) == username:
                return entry
        if isinstance(username, str):
            username_lower = username.lower()
            for entry in entries:
                entry_username = entry.data.get(CONF_USERNAME)
                if (
                    isinstance(entry_username, str)
                    and entry_username.lower() == username_lower
                ):
                    return entry
        return None


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Handle a option flow for Tesla."""

    async def async_step_init(self, user_input=None):
        """Handle options flow."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        data_schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=self.config_entry.options.get(
                        CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                    ),
                ): vol.All(cv.positive_int, vol.Clamp(min=MIN_SCAN_INTERVAL)),
                vol.Optional(
                    CONF_WAKE_ON_START,
                    default=self.config_entry.options.get(
                        CONF_WAKE_ON_START, DEFAULT_WAKE_ON_START
                    ),
                ): bool,
                vol.Required(
                    CONF_POLLING_POLICY,
                    default=self.config_entry.options.get(
                        CONF_POLLING_POLICY, DEFAULT_POLLING_POLICY
                    ),
                ): vol.In(
                    [
                        ATTR_POLLING_POLICY_NORMAL,
                        ATTR_POLLING_POLICY_CONNECTED,
                        ATTR_POLLING_POLICY_ALWAYS,
                    ]
                ),
                vol.Optional(
                    CONF_ENABLE_TESLAMATE,
                    default=self.config_entry.options.get(
                        CONF_ENABLE_TESLAMATE, DEFAULT_ENABLE_TESLAMATE
                    ),
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=data_schema)


async def validate_input(hass: core.HomeAssistant, data) -> dict:
    """Validate the user input allows us to connect.

    Data has the keys from DATA_SCHEMA with values provided by the user.
    """

    config = {}
    tesla_ssl_context = await hass.async_add_executor_job(create_tesla_ssl_context)

    if api_proxy_cert := data.get(CONF_API_PROXY_CERT):
        try:
            await hass.async_add_executor_job(
                tesla_ssl_context.load_verify_locations, api_proxy_cert
            )
        except (FileNotFoundError, ssl.SSLError):
            _LOGGER.warning(
                "Unable to load custom SSL certificate from %s",
                api_proxy_cert,
            )

    async_client = httpx.AsyncClient(
        headers={USER_AGENT: SERVER_SOFTWARE}, timeout=60, verify=tesla_ssl_context
    )

    try:
        controller_kwargs = {
            "email": data[CONF_USERNAME],
            "refresh_token": data[CONF_TOKEN],
            "update_interval": DEFAULT_SCAN_INTERVAL,
            "expiration": data.get(CONF_EXPIRATION, 0),
            "auth_domain": data.get(CONF_DOMAIN, AUTH_DOMAIN),
            "polling_policy": data.get(CONF_POLLING_POLICY, DEFAULT_POLLING_POLICY),
            "api_proxy_cert": data.get(CONF_API_PROXY_CERT),
            "api_proxy_url": data.get(CONF_API_PROXY_URL),
            "client_id": data.get(CONF_CLIENT_ID),
        }
        if data.get(CONF_ACCESS_TOKEN):
            controller_kwargs[CONF_ACCESS_TOKEN] = data[CONF_ACCESS_TOKEN]
        controller = TeslaAPI(async_client, **controller_kwargs)
        result = await controller.connect(test_login=True)
        config[CONF_TOKEN] = result["refresh_token"]
        config[CONF_ACCESS_TOKEN] = result[CONF_ACCESS_TOKEN]
        config[CONF_EXPIRATION] = result[CONF_EXPIRATION]
        config[CONF_USERNAME] = data[CONF_USERNAME]
        config[CONF_DOMAIN] = data.get(CONF_DOMAIN, AUTH_DOMAIN)
        config[CONF_INCLUDE_VEHICLES] = data[CONF_INCLUDE_VEHICLES]
        config[CONF_INCLUDE_ENERGYSITES] = data[CONF_INCLUDE_ENERGYSITES]
        config[CONF_API_PROXY_URL] = data.get(CONF_API_PROXY_URL)
        config[CONF_API_PROXY_CERT] = data.get(CONF_API_PROXY_CERT)
        config[CONF_CLIENT_ID] = data.get(CONF_CLIENT_ID, "ownerapi")

    except IncompleteCredentials as ex:
        _LOGGER.error("Authentication error: %s %s", ex.message, ex)
        raise InvalidAuth() from ex
    except TeslaException as ex:
        if ex.code == HTTPStatus.UNAUTHORIZED or isinstance(ex, IncompleteCredentials):
            _LOGGER.error("Invalid credentials: %s", ex.message)
            raise InvalidAuth() from ex
        _LOGGER.error("Unable to communicate with Tesla API: %s", ex.message)
        raise CannotConnect() from ex
    finally:
        await async_client.aclose()
    _LOGGER.debug("Credentials successfully connected to the Tesla API")
    return config


class CannotConnect(exceptions.HomeAssistantError):
    """Error to indicate we cannot connect."""


class InvalidAuth(exceptions.HomeAssistantError):
    """Error to indicate there is invalid auth."""
