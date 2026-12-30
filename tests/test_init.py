"""Tests for the Tesla integration setup and device removal."""

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import (
    CONF_ACCESS_TOKEN,
    CONF_CLIENT_ID,
    CONF_DOMAIN,
    CONF_TOKEN,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from teslajsonpy.car import TeslaCar
from teslajsonpy.const import AUTH_DOMAIN
from teslajsonpy.energy import SolarPowerwallSite, SolarSite
from teslajsonpy.exceptions import IncompleteCredentials

from custom_components.tesla_custom import (
    TeslaDataUpdateCoordinator,
    async_remove_config_entry_device,
)
from custom_components.tesla_custom.base import device_identifier
from custom_components.tesla_custom.const import (
    CONF_EXPIRATION,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)

from .common import setup_mock_controller, setup_platform
from .const import (
    TEST_ACCESS_TOKEN,
    TEST_CLIENT_ID,
    TEST_TOKEN,
    TEST_USERNAME,
    TEST_VALID_EXPIRATION,
)
from .mock_data import car as car_mock_data, energysite as energysite_mock_data

# Mock data ids used across the helpers below.
CAR_ID = 12345678901234567  # car_mock_data.VEHICLE["id"]
SOLAR_SITE_ID = 12345
BATTERY_SITE_ID = 67890


def _make_car() -> TeslaCar:
    """Return a TeslaCar built from the shared mock data."""
    return TeslaCar(
        car_mock_data.VEHICLE,
        MagicMock(),
        car_mock_data.VEHICLE_DATA,
    )


def _make_solar_site() -> SolarSite:
    """Return a SolarSite built from the shared mock data."""
    return SolarSite(
        MagicMock(),
        energysite_mock_data.ENERGYSITE_SOLAR,
        energysite_mock_data.SITE_CONFIG_SOLAR,
        energysite_mock_data.SITE_DATA,
    )


def _make_battery_site() -> SolarPowerwallSite:
    """Return a SolarPowerwallSite built from the shared mock data."""
    return SolarPowerwallSite(
        MagicMock(),
        energysite_mock_data.ENERGYSITE_BATTERY,
        energysite_mock_data.SITE_CONFIG_POWERWALL,
        energysite_mock_data.BATTERY_DATA,
        energysite_mock_data.BATTERY_SUMMARY,
    )


def _device_entry(*identifiers) -> dr.DeviceEntry:
    """Build a minimal DeviceEntry-like object exposing only identifiers."""
    entry = MagicMock(spec=dr.DeviceEntry)
    entry.identifiers = set(identifiers)
    return entry


def _config_entry(entry_id: str = "test_entry") -> ConfigEntry:
    """Build a minimal ConfigEntry-like object exposing only entry_id."""
    entry = MagicMock(spec=ConfigEntry)
    entry.entry_id = entry_id
    return entry


def test_device_identifier_discriminates_by_type() -> None:
    """device_identifier uses car.id for cars and energysite_id for sites."""
    car = _make_car()
    solar = _make_solar_site()
    battery = _make_battery_site()

    assert device_identifier(car) == (DOMAIN, car.id)
    assert device_identifier(solar) == (DOMAIN, SOLAR_SITE_ID)
    assert device_identifier(battery) == (DOMAIN, BATTERY_SITE_ID)
    # Energy sites must not be identified by car-style ``id``.
    assert device_identifier(solar)[1] == solar.energysite_id
    assert device_identifier(battery)[1] == battery.energysite_id


def _entry_data():
    """Return an entry_data dict shaped like hass.data[DOMAIN][entry_id]."""
    return {
        "cars": {car_mock_data.VIN: _make_car()},
        "energysites": {
            SOLAR_SITE_ID: _make_solar_site(),
            BATTERY_SITE_ID: _make_battery_site(),
        },
    }


def _hass_with_entry(entry_id: str = "test_entry"):
    """Return a MagicMock hass whose data holds a loaded entry."""
    hass = MagicMock(spec=HomeAssistant)
    hass.data = {DOMAIN: {entry_id: _entry_data()}}
    return hass


async def test_remove_protects_live_car() -> None:
    """A device matching a live car must not be removable."""
    hass = _hass_with_entry()
    device = _device_entry((DOMAIN, CAR_ID))
    assert (
        await async_remove_config_entry_device(hass, _config_entry(), device) is False
    )


async def test_remove_protects_live_energy_site() -> None:
    """A device matching a live energy site must not be removable."""
    hass = _hass_with_entry()
    for site_id in (SOLAR_SITE_ID, BATTERY_SITE_ID):
        device = _device_entry((DOMAIN, site_id))
        assert (
            await async_remove_config_entry_device(hass, _config_entry(), device)
            is False
        )


async def test_remove_allows_orphan_device() -> None:
    """A device no longer provided by the integration is removable."""
    hass = _hass_with_entry()
    device = _device_entry((DOMAIN, 99999999999))
    assert await async_remove_config_entry_device(hass, _config_entry(), device) is True


async def test_remove_refuses_when_entry_not_loaded() -> None:
    """Removal must be refused while the config entry is not loaded."""
    hass = MagicMock(spec=HomeAssistant)
    hass.data = {DOMAIN: {}}
    device = _device_entry((DOMAIN, 99999999999))
    assert (
        await async_remove_config_entry_device(hass, _config_entry(), device) is False
    )

    # Also when DOMAIN itself is absent from hass.data.
    hass.data = {}
    assert (
        await async_remove_config_entry_device(hass, _config_entry(), device) is False
    )


async def test_remove_handles_id_coercion() -> None:
    """Identifier comparison is exact: a string id does not match an int id.

    The integration registers integer ids, so a device entry holding the
    string form is treated as an orphan (removable) rather than silently
    matching a live device.
    """
    hass = _hass_with_entry()
    device = _device_entry((DOMAIN, str(CAR_ID)))
    assert await async_remove_config_entry_device(hass, _config_entry(), device) is True


async def test_remove_protects_device_merged_with_foreign_domain() -> None:
    """A device with our live id plus a foreign-domain id stays protected.

    Device entries can carry identifiers from multiple integrations. As long
    as one of our live identifiers is present, the device must not be removed.
    """
    hass = _hass_with_entry()
    device = _device_entry((DOMAIN, CAR_ID), ("other_domain", "abc123"))
    assert (
        await async_remove_config_entry_device(hass, _config_entry(), device) is False
    )


async def test_remove_orphan_with_only_foreign_domain() -> None:
    """A device carrying only foreign-domain identifiers is removable."""
    hass = _hass_with_entry()
    device = _device_entry(("other_domain", "abc123"))
    assert await async_remove_config_entry_device(hass, _config_entry(), device) is True


@pytest.mark.parametrize("platform", ["binary_sensor"])
async def test_remove_with_real_loaded_entry(
    hass: HomeAssistant, platform: str
) -> None:
    """Integration test using the real setup fixture and device registry.

    Verifies the live car and energy-site devices created by setup are
    protected, while an orphaned device under the same entry is removable.
    """
    mock_entry, _ = await setup_platform(hass, platform)

    device_registry = dr.async_get(hass)

    entry_devices = dr.async_entries_for_config_entry(
        device_registry, mock_entry.entry_id
    )

    # The car must be registered and protected.
    car_device = next(
        (d for d in entry_devices if (DOMAIN, CAR_ID) in d.identifiers), None
    )
    assert car_device is not None
    assert await async_remove_config_entry_device(hass, mock_entry, car_device) is False

    # Every device the platform actually registered for this entry is live and
    # must be protected. Which energy sites register depends on the platform
    # (e.g. binary_sensor only creates entities for battery sites), so enumerate
    # the registry rather than assuming a fixed set.
    for device in entry_devices:
        assert await async_remove_config_entry_device(hass, mock_entry, device) is False

    # A stale device under the same entry (e.g. a car removed from the
    # account) is no longer provided and must be removable.
    orphan = device_registry.async_get_or_create(
        config_entry_id=mock_entry.entry_id,
        identifiers={(DOMAIN, 99999999999)},
    )
    assert await async_remove_config_entry_device(hass, mock_entry, orphan) is True


def test_config_entry_title_is_username() -> None:
    """Sanity check that the shared fixture username constant is wired."""
    assert TEST_USERNAME == "test-username"


def _controller_with_update_error(error: Exception):
    """Return a minimal controller for coordinator update tests."""
    controller = MagicMock()
    controller.is_token_refreshed.return_value = False
    controller.update = AsyncMock(side_effect=error)
    controller.get_last_update_time.return_value = datetime.now().timestamp()
    controller.get_last_wake_up_time.return_value = 0
    controller.is_car_online.return_value = True
    controller.update_interval = 660
    return controller


async def test_update_vehicles_key_error_reloads_entry(hass: HomeAssistant) -> None:
    """A new vehicle appearing during product refresh reloads the entry."""
    config_entry = _config_entry()
    controller = _controller_with_update_error(KeyError("VIN2"))
    hass.config_entries.async_reload = AsyncMock()
    hass.config_entries.async_schedule_reload = MagicMock()
    coordinator = TeslaDataUpdateCoordinator(
        hass,
        config_entry=config_entry,
        controller=controller,
        reload_lock=asyncio.Lock(),
        update_vehicles=True,
    )

    assert await coordinator._async_update_data() is None

    controller.update.assert_awaited_once_with(
        vins=set(), energy_site_ids=set(), update_vehicles=True
    )
    hass.config_entries.async_schedule_reload.assert_called_once_with("test_entry")
    hass.config_entries.async_reload.assert_not_awaited()


async def test_incomplete_credentials_reloads_entry_once(
    hass: HomeAssistant,
) -> None:
    """Coordinators sharing a lock schedule a single reload between them."""
    config_entry = _config_entry()
    controller = _controller_with_update_error(IncompleteCredentials(401))
    hass.config_entries.async_reload = AsyncMock()
    hass.config_entries.async_schedule_reload = MagicMock()
    reload_lock = asyncio.Lock()
    coordinators = [
        TeslaDataUpdateCoordinator(
            hass,
            config_entry=config_entry,
            controller=controller,
            reload_lock=reload_lock,
            **kwargs,
        )
        for kwargs in ({"vin": car_mock_data.VIN}, {"energy_site_id": 12345})
    ]

    for coordinator in coordinators:
        assert await coordinator._async_update_data() is None

    hass.config_entries.async_schedule_reload.assert_called_once_with("test_entry")
    hass.config_entries.async_reload.assert_not_awaited()


async def test_vehicle_key_error_is_not_swallowed(hass: HomeAssistant) -> None:
    """Vehicle-specific KeyErrors still surface as programming/data errors."""
    config_entry = _config_entry()
    controller = _controller_with_update_error(KeyError("VIN2"))
    hass.config_entries.async_reload = AsyncMock()
    coordinator = TeslaDataUpdateCoordinator(
        hass,
        config_entry=config_entry,
        controller=controller,
        reload_lock=asyncio.Lock(),
        vin=car_mock_data.VIN,
    )

    with pytest.raises(KeyError):
        await coordinator._async_update_data()

    hass.config_entries.async_reload.assert_not_awaited()


async def test_scheduled_refresh_reload_does_not_hang_unload(
    hass: HomeAssistant,
) -> None:
    """A reload triggered from a scheduled coordinator refresh must complete.

    The coordinator's interval refresh runs as a background task of the config
    entry. Unloading the entry cancels that task, so the refresh must not await
    the reload of its own entry or the entry is left in UNLOAD_IN_PROGRESS.
    """
    mock_entry = MockConfigEntry(
        domain=DOMAIN,
        title=TEST_USERNAME,
        data={
            CONF_USERNAME: TEST_USERNAME,
            CONF_ACCESS_TOKEN: TEST_ACCESS_TOKEN,
            CONF_TOKEN: TEST_TOKEN,
            CONF_EXPIRATION: TEST_VALID_EXPIRATION,
            CONF_DOMAIN: AUTH_DOMAIN,
            CONF_CLIENT_ID: TEST_CLIENT_ID,
        },
    )
    mock_entry.add_to_hass(hass)

    raised = []

    async def _update(*, vins, energy_site_ids, update_vehicles):
        # Yield like a real API call so the refresh task is registered with
        # the config entry before it fails.
        await asyncio.sleep(0)
        if update_vehicles and not raised:
            raised.append(True)
            raise KeyError("VIN2")
        return True

    with (
        patch("custom_components.tesla_custom.PLATFORMS", ["sensor"]),
        patch(
            "custom_components.tesla_custom.TeslaAPI", autospec=True
        ) as mock_controller,
    ):
        setup_mock_controller(mock_controller)
        mock_controller.return_value.connect.return_value = {
            "refresh_token": TEST_TOKEN,
            "access_token": TEST_ACCESS_TOKEN,
            "expiration": TEST_VALID_EXPIRATION,
        }
        mock_controller.return_value.is_token_refreshed.return_value = False
        mock_controller.return_value.update.side_effect = _update
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()
        assert mock_entry.state is ConfigEntryState.LOADED
        assert mock_controller.call_count == 1

        async_fire_time_changed(
            hass, dt_util.utcnow() + timedelta(seconds=MIN_SCAN_INTERVAL + 1)
        )
        await hass.async_block_till_done(wait_background_tasks=True)

        assert raised
        # The entry was reloaded: unloaded, then set up with a new controller.
        assert mock_entry.state is ConfigEntryState.LOADED
        assert mock_controller.call_count == 2
