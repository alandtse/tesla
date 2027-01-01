"""Const file for Tesla cars."""

VERSION = "3.31.1"
CONF_EXPIRATION = "expiration"
CONF_INCLUDE_VEHICLES = "include_vehicles"
CONF_INCLUDE_ENERGYSITES = "include_energysites"
CONF_POLLING_POLICY = "polling_policy"
CONF_WAKE_ON_START = "enable_wake_on_start"
CONF_ENABLE_TESLAMATE = "enable_teslamate"
CONF_API_PROXY_ENABLE = "api_proxy_enable"
CONF_API_PROXY_URL = "api_proxy_url"
CONF_API_PROXY_CERT = "api_proxy_cert"
DOMAIN = "tesla_custom"
ATTRIBUTION = "Data provided by Tesla"
DATA_LISTENER = "listener"
DEFAULT_SCAN_INTERVAL = 660
DEFAULT_WAKE_ON_START = False
DEFAULT_ENABLE_TESLAMATE = False
ERROR_URL_NOT_DETECTED = "url_not_detected"
MIN_SCAN_INTERVAL = 10

PLATFORMS = [
    "sensor",
    "lock",
    "climate",
    "cover",
    "binary_sensor",
    "device_tracker",
    "switch",
    "button",
    "select",
    "update",
    "number",
    "text",
]


ATTR_PARAMETERS = "parameters"
ATTR_PATH_VARS = "path_vars"
ATTR_POLLING_POLICY_NORMAL = "normal"
ATTR_POLLING_POLICY_CONNECTED = "connected"
ATTR_POLLING_POLICY_ALWAYS = "always"
ATTR_VIN = "vin"
DEFAULT_POLLING_POLICY = ATTR_POLLING_POLICY_NORMAL
DISTANCE_UNITS_KM_HR = "km/hr"
SERVICE_API = "api"
SERVICE_SCAN_INTERVAL = "polling_interval"

TESLAMATE_STORAGE_VERSION = 1
TESLAMATE_STORAGE_KEY = f"{DOMAIN}_teslamate"

CONF_REGION = "region"
CONF_CALLBACK_URL = "callback_url"

REGION_GLOBAL = "global"
REGION_CN = "cn"
DEFAULT_REGION = REGION_GLOBAL

AUTH_DOMAIN_GLOBAL = "https://auth.tesla.com"
AUTH_DOMAIN_CN = "https://auth.tesla.cn"

OAUTH_CLIENT_ID = "ownerapi"
OAUTH_REDIRECT_URI = "https://auth.tesla.com/void/callback"
OAUTH_SCOPE = "openid email offline_access"
DEFAULT_TOKEN_TTL_SECONDS = 28800
