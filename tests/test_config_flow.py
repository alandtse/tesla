"""Test the Tesla config flow."""

from http import HTTPStatus
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlparse

from homeassistant import config_entries, setup
from homeassistant.components.hassio import SupervisorError
from homeassistant.const import (
    CONF_ACCESS_TOKEN,
    CONF_CLIENT_ID,
    CONF_DOMAIN,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_USERNAME,
)
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from teslajsonpy.const import AUTH_DOMAIN
from teslajsonpy.exceptions import IncompleteCredentials, TeslaException
import voluptuous as vol

from custom_components.tesla_custom.const import (
    ATTR_POLLING_POLICY_CONNECTED,
    AUTH_DOMAIN_CN,
    CONF_API_PROXY_CERT,
    CONF_API_PROXY_ENABLE,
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
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_WAKE_ON_START,
    DOMAIN,
    MIN_SCAN_INTERVAL,
    OAUTH_CLIENT_ID,
    OAUTH_REDIRECT_URI,
    REGION_CN,
    REGION_GLOBAL,
)
from custom_components.tesla_custom.oauth import (
    TeslaOAuthAuthError,
    TeslaOAuthConnectionError,
)

from .const import (
    TEST_ACCESS_TOKEN,
    TEST_API_PROXY_CERT,
    TEST_API_PROXY_URL,
    TEST_CLIENT_ID,
    TEST_TOKEN,
    TEST_USERNAME,
    TEST_VALID_EXPIRATION,
)


async def test_form(hass):
    """Test we get the form if user chooses no proxy."""
    await setup.async_setup_component(hass, "persistent_notification", {})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == "menu"
    assert result["step_id"] == "user"

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "manual_token"}
    )
    await hass.async_block_till_done()
    assert result2["type"] == "form"
    assert result2["step_id"] == "credentials"

    with (
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            return_value={
                "refresh_token": TEST_TOKEN,
                CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            },
        ),
        patch(
            "custom_components.tesla_custom.async_setup", return_value=True
        ) as mock_setup,
        patch(
            "custom_components.tesla_custom.async_setup_entry", return_value=True
        ) as mock_setup_entry,
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: TEST_TOKEN, CONF_USERNAME: TEST_USERNAME}
        )
        await hass.async_block_till_done()

    assert result3["type"] == "create_entry"
    assert result3["title"] == TEST_USERNAME
    assert result3["data"] == {
        CONF_USERNAME: TEST_USERNAME,
        CONF_TOKEN: TEST_TOKEN,
        CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
        CONF_EXPIRATION: TEST_VALID_EXPIRATION,
        CONF_DOMAIN: AUTH_DOMAIN,
        CONF_INCLUDE_VEHICLES: True,
        CONF_INCLUDE_ENERGYSITES: True,
        "initial_setup": True,
        CONF_API_PROXY_URL: None,
        CONF_API_PROXY_CERT: None,
        CONF_CLIENT_ID: "ownerapi",
    }
    assert len(mock_setup.mock_calls) == 1
    assert len(mock_setup_entry.mock_calls) == 1


def _schema_defaults(schema: vol.Schema) -> dict[str, object]:
    """Return default values configured on a voluptuous schema."""
    return {
        key.schema: key.default()
        for key in schema.schema
        if key.default is not vol.UNDEFINED
    }


def _make_supervisor_client(
    addons: list[SimpleNamespace],
    addon_info: SimpleNamespace | None = None,
) -> MagicMock:
    """Build a mock SupervisorClient with async addon methods."""
    client = MagicMock()
    client.addons.list = AsyncMock(return_value=addons)
    client.addons.addon_info = AsyncMock(return_value=addon_info)
    return client


async def test_form_with_proxy(hass):
    """Test we get the form if user chooses to use proxy."""
    supervisor_client = _make_supervisor_client(
        addons=[SimpleNamespace(name="Tesla HTTP Proxy", slug="tesla_http_proxy")],
        addon_info=SimpleNamespace(
            hostname="http-proxy", options={"client_id": "test"}
        ),
    )

    await setup.async_setup_component(hass, "persistent_notification", {})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == "menu"
    assert result["step_id"] == "user"

    with (
        patch(
            "custom_components.tesla_custom.config_flow.is_hassio",
            return_value=True,
        ),
        patch(
            "custom_components.tesla_custom.config_flow.get_supervisor_client",
            return_value=supervisor_client,
        ),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "proxy_credentials"}
        )
        await hass.async_block_till_done()

    assert result2["type"] == "form"
    assert result2["step_id"] == "credentials"
    supervisor_client.addons.list.assert_awaited_once_with()
    supervisor_client.addons.addon_info.assert_awaited_once_with("tesla_http_proxy")
    defaults = _schema_defaults(result2["data_schema"])
    assert defaults[CONF_API_PROXY_URL] == "https://http-proxy"
    assert defaults[CONF_API_PROXY_CERT] == "/share/tesla/selfsigned.pem"
    assert defaults[CONF_CLIENT_ID] == "test"

    with (
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            return_value={
                "refresh_token": TEST_TOKEN,
                CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            },
        ),
        patch(
            "custom_components.tesla_custom.async_setup", return_value=True
        ) as mock_setup,
        patch(
            "custom_components.tesla_custom.async_setup_entry", return_value=True
        ) as mock_setup_entry,
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_TOKEN: TEST_TOKEN,
                CONF_USERNAME: TEST_USERNAME,
                CONF_CLIENT_ID: TEST_CLIENT_ID,
                CONF_API_PROXY_CERT: TEST_API_PROXY_CERT,
                CONF_API_PROXY_URL: TEST_API_PROXY_URL,
            },
        )
        await hass.async_block_till_done()

    assert result3["type"] == "create_entry"
    assert result3["title"] == TEST_USERNAME
    assert result3["data"] == {
        CONF_USERNAME: TEST_USERNAME,
        CONF_TOKEN: TEST_TOKEN,
        CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
        CONF_EXPIRATION: TEST_VALID_EXPIRATION,
        CONF_DOMAIN: AUTH_DOMAIN,
        CONF_INCLUDE_VEHICLES: True,
        CONF_INCLUDE_ENERGYSITES: True,
        "initial_setup": True,
        CONF_API_PROXY_URL: TEST_API_PROXY_URL,
        CONF_API_PROXY_CERT: TEST_API_PROXY_CERT,
        CONF_CLIENT_ID: TEST_CLIENT_ID,
    }
    assert len(mock_setup.mock_calls) == 1
    assert len(mock_setup_entry.mock_calls) == 1


async def test_form_with_proxy_non_hassio(hass):
    """Test proxy fields fall back to None when Supervisor is not running."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with (
        patch(
            "custom_components.tesla_custom.config_flow.is_hassio",
            return_value=False,
        ),
        patch(
            "custom_components.tesla_custom.config_flow.get_supervisor_client"
        ) as mock_get_client,
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "proxy_credentials"}
        )
        await hass.async_block_till_done()

    assert result2["type"] == "form"
    assert result2["step_id"] == "credentials"
    mock_get_client.assert_not_called()
    defaults = _schema_defaults(result2["data_schema"])
    assert defaults[CONF_API_PROXY_URL] is None
    assert defaults[CONF_API_PROXY_CERT] is None
    assert defaults[CONF_CLIENT_ID] is None


async def test_form_with_proxy_addon_missing(hass):
    """Test proxy fields fall back to None when the add-on is not installed."""
    supervisor_client = _make_supervisor_client(
        addons=[SimpleNamespace(name="Other Addon", slug="other_addon")]
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with (
        patch(
            "custom_components.tesla_custom.config_flow.is_hassio",
            return_value=True,
        ),
        patch(
            "custom_components.tesla_custom.config_flow.get_supervisor_client",
            return_value=supervisor_client,
        ),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "proxy_credentials"}
        )
        await hass.async_block_till_done()

    assert result2["type"] == "form"
    assert result2["step_id"] == "credentials"
    supervisor_client.addons.list.assert_awaited_once_with()
    supervisor_client.addons.addon_info.assert_not_called()
    defaults = _schema_defaults(result2["data_schema"])
    assert defaults[CONF_API_PROXY_URL] is None
    assert defaults[CONF_API_PROXY_CERT] is None
    assert defaults[CONF_CLIENT_ID] is None


@pytest.mark.parametrize(
    "failure_stage",
    ["get_client", "list_addons", "addon_info"],
)
async def test_form_with_proxy_supervisor_error(hass, failure_stage):
    """Test proxy fields fall back to None when Supervisor errors or is unavailable."""
    supervisor_client = _make_supervisor_client(
        addons=[SimpleNamespace(name="Tesla HTTP Proxy", slug="tesla_http_proxy")]
    )
    if failure_stage == "list_addons":
        supervisor_client.addons.list = AsyncMock(
            side_effect=SupervisorError("list failed")
        )
    elif failure_stage == "addon_info":
        supervisor_client.addons.addon_info = AsyncMock(
            side_effect=SupervisorError("info failed")
        )

    get_client_kwargs = (
        {"side_effect": KeyError("hassio")}
        if failure_stage == "get_client"
        else {"return_value": supervisor_client}
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    with (
        patch(
            "custom_components.tesla_custom.config_flow.is_hassio",
            return_value=True,
        ),
        patch(
            "custom_components.tesla_custom.config_flow.get_supervisor_client",
            **get_client_kwargs,
        ),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "proxy_credentials"}
        )
        await hass.async_block_till_done()

    assert result2["type"] == "form"
    assert result2["step_id"] == "credentials"
    defaults = _schema_defaults(result2["data_schema"])
    assert defaults[CONF_API_PROXY_URL] is None
    assert defaults[CONF_API_PROXY_CERT] is None
    assert defaults[CONF_CLIENT_ID] is None


async def test_form_invalid_auth(hass):
    """Test we handle invalid auth."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={"next_step_id": "manual_token"},
    )
    await hass.async_block_till_done()

    with patch(
        "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
        side_effect=TeslaException(401),
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_TOKEN: TEST_TOKEN, CONF_USERNAME: TEST_USERNAME},
        )

    assert result3["type"] == "form"
    assert result3["errors"] == {"base": "invalid_auth"}


async def test_form_invalid_auth_incomplete_credentials(hass):
    """Test we handle invalid auth with incomplete credentials."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={"next_step_id": "manual_token"},
    )
    await hass.async_block_till_done()

    with patch(
        "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
        side_effect=IncompleteCredentials(401),
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: TEST_USERNAME, CONF_TOKEN: TEST_TOKEN},
        )

    assert result3["type"] == "form"
    assert result3["errors"] == {"base": "invalid_auth"}


async def test_form_cannot_connect(hass):
    """Test we handle cannot connect error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={"next_step_id": "manual_token"},
    )
    await hass.async_block_till_done()

    with patch(
        "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
        side_effect=TeslaException(code=HTTPStatus.NOT_FOUND),
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_TOKEN: TEST_TOKEN, CONF_USERNAME: TEST_USERNAME},
        )

    assert result3["type"] == "form"
    assert result3["errors"] == {"base": "cannot_connect"}


async def test_form_repeat_identifier(hass):
    """Test we handle repeat identifiers."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TEST_USERNAME,
        data={CONF_USERNAME: TEST_USERNAME, CONF_TOKEN: TEST_TOKEN},
        options=None,
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={"next_step_id": "manual_token"},
    )
    await hass.async_block_till_done()

    with patch(
        "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
        return_value={
            "refresh_token": TEST_TOKEN,
            CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
            CONF_EXPIRATION: TEST_VALID_EXPIRATION,
        },
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: TEST_USERNAME, CONF_TOKEN: TEST_TOKEN},
        )

    assert result3["type"] == "abort"
    assert result3["reason"] == "already_configured"


async def test_form_reauth(hass):
    """Test we handle reauth."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TEST_USERNAME,
        data={CONF_USERNAME: TEST_USERNAME, CONF_TOKEN: TEST_TOKEN},
        options=None,
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data={CONF_USERNAME: TEST_USERNAME},
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={"next_step_id": "manual_token"},
    )
    await hass.async_block_till_done()

    with patch(
        "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
        return_value={
            "refresh_token": TEST_TOKEN,
            CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
            CONF_EXPIRATION: TEST_VALID_EXPIRATION,
        },
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: TEST_USERNAME, CONF_TOKEN: "new-password"},
        )

    assert result3["type"] == "abort"
    assert result3["reason"] == "reauth_successful"


async def test_import(hass):
    """Test import step."""

    with patch(
        "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
        return_value={
            "refresh_token": TEST_TOKEN,
            CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
            CONF_EXPIRATION: TEST_VALID_EXPIRATION,
        },
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_IMPORT},
            data={
                CONF_TOKEN: TEST_TOKEN,
                CONF_USERNAME: TEST_USERNAME,
                CONF_INCLUDE_VEHICLES: True,
                CONF_INCLUDE_ENERGYSITES: True,
                CONF_API_PROXY_ENABLE: False,
                CONF_API_PROXY_CERT: None,
                CONF_API_PROXY_URL: None,
                CONF_CLIENT_ID: "ownerapi",
            },
        )
    assert result["type"] == "create_entry"
    assert result["title"] == TEST_USERNAME
    assert result["data"][CONF_ACCESS_TOKEN] == TEST_ACCESS_TOKEN
    assert result["data"][CONF_TOKEN] == TEST_TOKEN
    assert result["description_placeholders"] is None


async def test_option_flow(hass):
    """Test config flow options."""
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=None)
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)

    assert result["type"] == "form"
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_SCAN_INTERVAL: 350,
            CONF_WAKE_ON_START: True,
            CONF_POLLING_POLICY: ATTR_POLLING_POLICY_CONNECTED,
            CONF_ENABLE_TESLAMATE: True,
        },
    )
    assert result["type"] == "create_entry"
    assert result["data"] == {
        CONF_SCAN_INTERVAL: 350,
        CONF_WAKE_ON_START: True,
        CONF_POLLING_POLICY: ATTR_POLLING_POLICY_CONNECTED,
        CONF_ENABLE_TESLAMATE: True,
    }


async def test_option_flow_defaults(hass):
    """Test config flow options."""
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=None)
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)

    assert result["type"] == "form"
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={}
    )
    assert result["type"] == "create_entry"
    assert result["data"] == {
        CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
        CONF_WAKE_ON_START: DEFAULT_WAKE_ON_START,
        CONF_POLLING_POLICY: DEFAULT_POLLING_POLICY,
        CONF_ENABLE_TESLAMATE: DEFAULT_ENABLE_TESLAMATE,
    }


async def test_option_flow_input_floor(hass):
    """Test config flow options."""
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=None)
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)

    assert result["type"] == "form"
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={CONF_SCAN_INTERVAL: 1}
    )
    assert result["type"] == "create_entry"
    assert result["data"] == {
        CONF_SCAN_INTERVAL: MIN_SCAN_INTERVAL,
        CONF_WAKE_ON_START: DEFAULT_WAKE_ON_START,
        CONF_POLLING_POLICY: DEFAULT_POLLING_POLICY,
        CONF_ENABLE_TESLAMATE: DEFAULT_ENABLE_TESLAMATE,
    }


async def test_form_oauth_pkce_global(hass):
    """Test global region default OAuth2 PKCE flow and token storage shape."""
    await setup.async_setup_component(hass, "persistent_notification", {})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] == "menu"
    assert result["step_id"] == "user"

    result_region = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "pkce_region"}
    )
    assert result_region["type"] == "form"
    assert result_region["step_id"] == "pkce_region"
    assert result_region["last_step"] is False

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_REGION: REGION_GLOBAL}
    )
    await hass.async_block_till_done()
    assert result2["type"] == "form"
    assert result2["step_id"] == "pkce_auth"
    auth_url = result2["description_placeholders"]["auth_url"]
    assert auth_url.startswith(f"{AUTH_DOMAIN}/oauth2/v3/authorize?")

    with (
        patch(
            "custom_components.tesla_custom.config_flow.async_exchange_oauth_code",
            return_value={
                CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
                "refresh_token": TEST_TOKEN,
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
                "email": TEST_USERNAME,
                "account_id": "test-account-id",
            },
        ) as mock_exchange,
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            return_value={
                "refresh_token": TEST_TOKEN,
                CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            },
        ),
        patch(
            "custom_components.tesla_custom.async_setup", return_value=True
        ) as mock_setup,
        patch(
            "custom_components.tesla_custom.async_setup_entry", return_value=True
        ) as mock_setup_entry,
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CALLBACK_URL: f"{OAUTH_REDIRECT_URI}?code=test-auth-code",
                CONF_INCLUDE_VEHICLES: True,
                CONF_INCLUDE_ENERGYSITES: True,
            },
        )
        await hass.async_block_till_done()

    mock_exchange.assert_awaited_once()
    assert result3["type"] == "create_entry"
    assert result3["title"] == TEST_USERNAME
    assert result3["data"] == {
        CONF_USERNAME: TEST_USERNAME,
        CONF_TOKEN: TEST_TOKEN,
        CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
        CONF_EXPIRATION: TEST_VALID_EXPIRATION,
        CONF_DOMAIN: AUTH_DOMAIN,
        CONF_INCLUDE_VEHICLES: True,
        CONF_INCLUDE_ENERGYSITES: True,
        "initial_setup": True,
        CONF_API_PROXY_URL: None,
        CONF_API_PROXY_CERT: None,
        CONF_CLIENT_ID: OAUTH_CLIENT_ID,
    }
    assert len(mock_setup.mock_calls) == 1
    assert len(mock_setup_entry.mock_calls) == 1


async def test_form_oauth_pkce_china(hass):
    """Test China region OAuth2 PKCE auth domain and shared redirect URI."""
    await setup.async_setup_component(hass, "persistent_notification", {})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    result_region = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "pkce_region"}
    )
    assert result_region["type"] == "form"
    assert result_region["step_id"] == "pkce_region"
    assert result_region["last_step"] is False

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_REGION: REGION_CN}
    )
    await hass.async_block_till_done()
    assert result2["type"] == "form"
    assert result2["step_id"] == "pkce_auth"
    auth_url = result2["description_placeholders"]["auth_url"]
    assert auth_url.startswith(f"{AUTH_DOMAIN_CN}/oauth2/v3/authorize?")
    query = parse_qs(urlparse(auth_url).query)
    assert query["redirect_uri"] == [OAUTH_REDIRECT_URI]

    with (
        patch(
            "custom_components.tesla_custom.config_flow.async_exchange_oauth_code",
            return_value={
                CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
                "refresh_token": TEST_TOKEN,
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
                "email": TEST_USERNAME,
                "account_id": "test-account-id",
            },
        ) as mock_exchange,
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            return_value={
                "refresh_token": TEST_TOKEN,
                CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            },
        ),
        patch("custom_components.tesla_custom.async_setup", return_value=True),
        patch("custom_components.tesla_custom.async_setup_entry", return_value=True),
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CALLBACK_URL: f"{OAUTH_REDIRECT_URI}?code=cn-auth-code",
                CONF_INCLUDE_VEHICLES: True,
                CONF_INCLUDE_ENERGYSITES: False,
            },
        )
        await hass.async_block_till_done()

    assert mock_exchange.await_args.args[1] == AUTH_DOMAIN_CN
    assert result3["type"] == "create_entry"
    assert result3["data"][CONF_DOMAIN] == AUTH_DOMAIN_CN
    assert result3["data"][CONF_INCLUDE_ENERGYSITES] is False
    assert result3["data"][CONF_CLIENT_ID] == OAUTH_CLIENT_ID


@pytest.mark.parametrize(
    "selected_domain",
    [AUTH_DOMAIN_CN, "https://custom-auth.example.com"],
)
async def test_form_manual_token_domain_selector(hass, selected_domain):
    """Test manual token credentials step defaults to global and accepts CN or custom domains."""
    await setup.async_setup_component(hass, "persistent_notification", {})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "manual_token"}
    )
    await hass.async_block_till_done()
    assert result2["type"] == "form"
    assert result2["step_id"] == "credentials"
    defaults = _schema_defaults(result2["data_schema"])
    assert defaults[CONF_DOMAIN] == AUTH_DOMAIN

    with (
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            return_value={
                "refresh_token": TEST_TOKEN,
                CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            },
        ),
        patch("custom_components.tesla_custom.async_setup", return_value=True),
        patch("custom_components.tesla_custom.async_setup_entry", return_value=True),
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_USERNAME: TEST_USERNAME,
                CONF_TOKEN: TEST_TOKEN,
                CONF_DOMAIN: selected_domain,
            },
        )
        await hass.async_block_till_done()

    assert result3["type"] == "create_entry"
    assert result3["data"][CONF_DOMAIN] == selected_domain


async def test_form_oauth_pkce_errors(hass):
    """Test callback parsing, connection, and auth error handling in PKCE flow."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "pkce_region"}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_REGION: REGION_GLOBAL}
    )
    initial_auth_url = result2["description_placeholders"]["auth_url"]

    result_invalid_callback = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_CALLBACK_URL: "https://auth.tesla.com/void/callback?state=only"},
    )
    assert result_invalid_callback["type"] == "form"
    assert result_invalid_callback["errors"] == {"base": "invalid_callback"}
    assert (
        result_invalid_callback["description_placeholders"]["auth_url"]
        == initial_auth_url
    )

    with patch(
        "custom_components.tesla_custom.config_flow.async_exchange_oauth_code",
        side_effect=TeslaOAuthConnectionError("network error"),
    ):
        result_conn_err = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_CALLBACK_URL: f"{OAUTH_REDIRECT_URI}?code=test-code"},
        )
    assert result_conn_err["type"] == "form"
    assert result_conn_err["errors"] == {"base": "cannot_connect"}
    assert result_conn_err["description_placeholders"]["auth_url"] == initial_auth_url

    with patch(
        "custom_components.tesla_custom.config_flow.async_exchange_oauth_code",
        side_effect=TeslaOAuthAuthError("invalid grant"),
    ):
        result_auth_err = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_CALLBACK_URL: f"{OAUTH_REDIRECT_URI}?code=expired-code"},
        )
    assert result_auth_err["type"] == "form"
    assert result_auth_err["errors"] == {"base": "invalid_auth"}
    assert result_auth_err["description_placeholders"]["auth_url"] != initial_auth_url


async def test_form_oauth_pkce_reauth(hass):
    """Test PKCE reauth preselects China region and updates tokens."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TEST_USERNAME,
        data={
            CONF_USERNAME: TEST_USERNAME,
            CONF_TOKEN: TEST_TOKEN,
            CONF_DOMAIN: AUTH_DOMAIN_CN,
            CONF_INCLUDE_VEHICLES: True,
            CONF_INCLUDE_ENERGYSITES: False,
        },
        options=None,
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data={CONF_USERNAME: TEST_USERNAME},
    )
    assert result["type"] == "menu"
    assert result["step_id"] == "user"

    result_region = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "pkce_region"}
    )
    assert result_region["type"] == "form"
    assert result_region["step_id"] == "pkce_region"
    assert result_region["last_step"] is False
    defaults = _schema_defaults(result_region["data_schema"])
    assert defaults[CONF_REGION] == REGION_CN

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_REGION: REGION_CN}
    )
    assert result2["type"] == "form"
    assert result2["step_id"] == "pkce_auth"

    with (
        patch(
            "custom_components.tesla_custom.config_flow.async_exchange_oauth_code",
            return_value={
                CONF_ACCESS_TOKEN: "new-access-token",
                "refresh_token": "new-refresh-token",
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
                "email": TEST_USERNAME.upper(),
                "account_id": "test-account-id",
            },
        ),
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            return_value={
                "refresh_token": "new-refresh-token",
                CONF_ACCESS_TOKEN: "new-access-token",
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            },
        ),
        patch.object(hass.config_entries, "async_reload", AsyncMock()),
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CALLBACK_URL: f"{OAUTH_REDIRECT_URI}?code=reauth-code",
                CONF_INCLUDE_VEHICLES: True,
                CONF_INCLUDE_ENERGYSITES: False,
            },
        )
        await hass.async_block_till_done()

    assert result3["type"] == "abort"
    assert result3["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] == "new-refresh-token"
    assert entry.data[CONF_ACCESS_TOKEN] == "new-access-token"
    assert entry.data[CONF_DOMAIN] == AUTH_DOMAIN_CN


async def test_form_oauth_pkce_reauth_wrong_account(hass):
    """Test PKCE reauth aborts with wrong_account for a different email."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TEST_USERNAME,
        data={
            CONF_USERNAME: TEST_USERNAME,
            CONF_TOKEN: TEST_TOKEN,
            CONF_DOMAIN: AUTH_DOMAIN,
        },
        options=None,
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data={CONF_USERNAME: TEST_USERNAME},
    )
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "pkce_region"}
    )
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_REGION: REGION_GLOBAL}
    )

    with patch(
        "custom_components.tesla_custom.config_flow.async_exchange_oauth_code",
        return_value={
            CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
            "refresh_token": TEST_TOKEN,
            CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            "email": "other-user@example.com",
            "account_id": "other-account-id",
        },
    ):
        result3 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CALLBACK_URL: f"{OAUTH_REDIRECT_URI}?code=wrong-account-code",
                CONF_INCLUDE_VEHICLES: True,
                CONF_INCLUDE_ENERGYSITES: True,
            },
        )

    assert result3["type"] == "abort"
    assert result3["reason"] == "wrong_account"


async def test_form_reauth_proxy_preserves_settings(hass):
    """Test proxy reauth skips the menu and preserves existing proxy settings."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TEST_USERNAME,
        data={
            CONF_USERNAME: TEST_USERNAME,
            CONF_TOKEN: TEST_TOKEN,
            CONF_DOMAIN: AUTH_DOMAIN_CN,
            CONF_INCLUDE_VEHICLES: True,
            CONF_INCLUDE_ENERGYSITES: False,
            CONF_API_PROXY_URL: TEST_API_PROXY_URL,
            CONF_API_PROXY_CERT: TEST_API_PROXY_CERT,
            CONF_CLIENT_ID: TEST_CLIENT_ID,
        },
        options=None,
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.tesla_custom.config_flow.TeslaConfigFlow."
        "_async_get_proxy_defaults",
        new_callable=AsyncMock,
    ) as mock_proxy_defaults:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": config_entries.SOURCE_REAUTH,
                "entry_id": entry.entry_id,
            },
            data={CONF_USERNAME: TEST_USERNAME},
        )
        await hass.async_block_till_done()

    mock_proxy_defaults.assert_not_awaited()
    assert result["type"] == "form"
    assert result["step_id"] == "credentials"
    defaults = _schema_defaults(result["data_schema"])
    assert defaults[CONF_DOMAIN] == AUTH_DOMAIN_CN
    assert defaults[CONF_INCLUDE_VEHICLES] is True
    assert defaults[CONF_INCLUDE_ENERGYSITES] is False
    assert defaults[CONF_API_PROXY_URL] == TEST_API_PROXY_URL
    assert defaults[CONF_API_PROXY_CERT] == TEST_API_PROXY_CERT
    assert defaults[CONF_CLIENT_ID] == TEST_CLIENT_ID

    with (
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            return_value={
                "refresh_token": "new-proxy-refresh-token",
                CONF_ACCESS_TOKEN: "new-proxy-access-token",
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            },
        ),
        patch.object(hass.config_entries, "async_reload", AsyncMock()),
    ):
        result2 = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_USERNAME: TEST_USERNAME,
                CONF_TOKEN: "new-proxy-refresh-token",
                CONF_DOMAIN: AUTH_DOMAIN_CN,
                CONF_INCLUDE_VEHICLES: True,
                CONF_INCLUDE_ENERGYSITES: False,
                CONF_API_PROXY_URL: TEST_API_PROXY_URL,
                CONF_API_PROXY_CERT: TEST_API_PROXY_CERT,
                CONF_CLIENT_ID: TEST_CLIENT_ID,
            },
        )
        await hass.async_block_till_done()

    assert result2["type"] == "abort"
    assert result2["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] == "new-proxy-refresh-token"
    assert entry.data[CONF_ACCESS_TOKEN] == "new-proxy-access-token"
    assert entry.data[CONF_DOMAIN] == AUTH_DOMAIN_CN
    assert entry.data[CONF_API_PROXY_URL] == TEST_API_PROXY_URL
    assert entry.data[CONF_API_PROXY_CERT] == TEST_API_PROXY_CERT
    assert entry.data[CONF_CLIENT_ID] == TEST_CLIENT_ID


async def test_form_oauth_pkce_validate_cannot_connect_retries_without_reexchange(hass):
    """Test PKCE reuses exchanged tokens after a transient validation failure."""
    await setup.async_setup_component(hass, "persistent_notification", {})
    callback_url = f"{OAUTH_REDIRECT_URI}?code=single-use-code"

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "pkce_region"}
    )
    result_pkce = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_REGION: REGION_GLOBAL}
    )
    initial_auth_url = result_pkce["description_placeholders"]["auth_url"]

    with (
        patch(
            "custom_components.tesla_custom.config_flow.async_exchange_oauth_code",
            return_value={
                CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
                "refresh_token": TEST_TOKEN,
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
                "email": TEST_USERNAME,
                "account_id": "test-account-id",
            },
        ) as mock_exchange,
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            side_effect=TeslaException(code=HTTPStatus.BAD_GATEWAY),
        ),
    ):
        result_retry = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CALLBACK_URL: callback_url,
                CONF_INCLUDE_VEHICLES: True,
                CONF_INCLUDE_ENERGYSITES: True,
            },
        )

    assert mock_exchange.await_count == 1
    assert result_retry["type"] == "form"
    assert result_retry["errors"] == {"base": "cannot_connect"}
    assert result_retry["description_placeholders"]["auth_url"] == initial_auth_url
    defaults = _schema_defaults(result_retry["data_schema"])
    assert defaults[CONF_CALLBACK_URL] == callback_url

    with (
        patch(
            "custom_components.tesla_custom.config_flow.async_exchange_oauth_code",
        ) as mock_exchange_retry,
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            return_value={
                "refresh_token": TEST_TOKEN,
                CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            },
        ),
        patch("custom_components.tesla_custom.async_setup", return_value=True),
        patch("custom_components.tesla_custom.async_setup_entry", return_value=True),
    ):
        result_ok = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_CALLBACK_URL: callback_url,
                CONF_INCLUDE_VEHICLES: True,
                CONF_INCLUDE_ENERGYSITES: True,
            },
        )
        await hass.async_block_till_done()

    mock_exchange_retry.assert_not_awaited()
    assert result_ok["type"] == "create_entry"
    assert result_ok["title"] == TEST_USERNAME
    assert result_ok["data"][CONF_TOKEN] == TEST_TOKEN
    assert result_ok["data"][CONF_ACCESS_TOKEN] == TEST_ACCESS_TOKEN
    assert result_ok["data"][CONF_CLIENT_ID] == OAUTH_CLIENT_ID


@pytest.mark.parametrize(
    "submitted_username",
    ["user@example.com", "User@example.com"],
)
async def test_form_reauth_credentials_updates_target_entry_when_case_differs(
    hass,
    submitted_username,
):
    """Test credential reauth updates the target entry when emails differ only by case."""
    first_entry = MockConfigEntry(
        domain=DOMAIN,
        title="User@example.com",
        data={
            CONF_USERNAME: "User@example.com",
            CONF_TOKEN: "first-token",
            CONF_DOMAIN: AUTH_DOMAIN,
        },
        options=None,
    )
    second_entry = MockConfigEntry(
        domain=DOMAIN,
        title="user@example.com",
        data={
            CONF_USERNAME: "user@example.com",
            CONF_TOKEN: "second-token",
            CONF_DOMAIN: AUTH_DOMAIN,
        },
        options=None,
    )
    first_entry.add_to_hass(hass)
    second_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_REAUTH,
            "entry_id": second_entry.entry_id,
        },
        data={CONF_USERNAME: "user@example.com"},
    )
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "manual_token"}
    )

    mock_reload = AsyncMock()
    with (
        patch(
            "custom_components.tesla_custom.config_flow.TeslaAPI.connect",
            return_value={
                "refresh_token": "updated-second-token",
                CONF_ACCESS_TOKEN: "updated-second-access-token",
                CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            },
        ),
        patch.object(hass.config_entries, "async_reload", mock_reload),
    ):
        result_done = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_USERNAME: submitted_username,
                CONF_TOKEN: "updated-second-token",
                CONF_DOMAIN: AUTH_DOMAIN,
            },
        )
        await hass.async_block_till_done()

    assert result_done["type"] == "abort"
    assert result_done["reason"] == "reauth_successful"
    assert first_entry.data[CONF_TOKEN] == "first-token"
    assert second_entry.data[CONF_TOKEN] == "updated-second-token"
    mock_reload.assert_awaited_once_with(second_entry.entry_id)


async def test_form_reauth_credentials_wrong_account(hass):
    """Test credential reauth aborts with wrong_account for a different email."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TEST_USERNAME,
        data={
            CONF_USERNAME: TEST_USERNAME,
            CONF_TOKEN: TEST_TOKEN,
            CONF_DOMAIN: AUTH_DOMAIN,
        },
        options=None,
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data={CONF_USERNAME: TEST_USERNAME},
    )
    await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "manual_token"}
    )

    with patch(
        "custom_components.tesla_custom.config_flow.TeslaAPI.connect"
    ) as mock_connect:
        result_done = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_USERNAME: "other-user@example.com",
                CONF_TOKEN: "other-token",
                CONF_DOMAIN: AUTH_DOMAIN,
            },
        )

    mock_connect.assert_not_awaited()
    assert result_done["type"] == "abort"
    assert result_done["reason"] == "wrong_account"
    assert entry.data[CONF_USERNAME] == TEST_USERNAME
    assert entry.data[CONF_TOKEN] == TEST_TOKEN
