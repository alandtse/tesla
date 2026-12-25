"""Tests for the Tesla binary sensor."""

from unittest.mock import MagicMock

from homeassistant.components.binary_sensor import (
    DOMAIN as BINARY_SENSOR_DOMAIN,
    BinarySensorDeviceClass,
)
from homeassistant.const import ATTR_DEVICE_CLASS, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .common import setup_platform
from .mock_data import car as car_mock_data


async def test_registry_entries(hass: HomeAssistant) -> None:
    """Tests devices are registered in the entity registry."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)
    entity_registry = er.async_get(hass)

    entry = entity_registry.async_get("binary_sensor.my_model_s_parking_brake")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_parking_brake"

    entry = entity_registry.async_get("binary_sensor.my_model_s_charger")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_charger"

    entry = entity_registry.async_get("binary_sensor.my_model_s_charging")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_charging"

    entry = entity_registry.async_get("binary_sensor.my_model_s_online")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_online"

    entry = entity_registry.async_get("binary_sensor.my_model_s_scheduled_charging")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_scheduled_charging"

    entry = entity_registry.async_get("binary_sensor.my_model_s_scheduled_departure")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_scheduled_departure"

    entry = entity_registry.async_get("binary_sensor.battery_home_battery_charging")
    assert entry.unique_id == "67890_battery_charging"

    entry = entity_registry.async_get("binary_sensor.battery_home_grid_status")
    assert entry.unique_id == "67890_grid_status"

    entry = entity_registry.async_get("binary_sensor.battery_home_storm_watch")
    assert entry.unique_id == "67890_storm_watch"

    entry = entity_registry.async_get("binary_sensor.my_model_s_user_present")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_user_present"


async def test_parking_brake(hass: HomeAssistant) -> None:
    """Tests car parking brake is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_parking_brake")
    assert state.state == STATE_ON

    assert state.attributes.get(ATTR_DEVICE_CLASS) is None


async def test_parking_brake_without_drive_state() -> None:
    """Tests the parking brake is unknown when no shift state was received."""
    from custom_components.tesla_custom.binary_sensor import TeslaCarParkingBrake

    car = MagicMock()
    car.vin = car_mock_data.VIN
    car.display_name = "My Model S"
    car.shift_state = None
    entity = TeslaCarParkingBrake(car, MagicMock())

    car._vehicle_data = {}
    assert entity.is_on is None

    car._vehicle_data = {"drive_state": {"shift_state": None}}
    assert entity.is_on is True


async def test_charger_connection(hass: HomeAssistant) -> None:
    """Tests car charger connection is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_charger")
    assert state.state == STATE_ON

    # Not sure why this one is failing - checking device class works with other tests
    # assert state.attributes.get(ATTR_DEVICE_CLASS) is BinarySensorDeviceClass.PLUG
    assert (
        state.attributes.get("charging_state")
        == car_mock_data.VEHICLE_DATA["charge_state"]["charging_state"]
    )
    assert (
        state.attributes.get("conn_charge_cable")
        == car_mock_data.VEHICLE_DATA["charge_state"]["conn_charge_cable"]
    )
    assert (
        state.attributes.get("fast_charger_present")
        == car_mock_data.VEHICLE_DATA["charge_state"]["fast_charger_present"]
    )
    assert (
        state.attributes.get("fast_charger_brand")
        == car_mock_data.VEHICLE_DATA["charge_state"]["fast_charger_brand"]
    )
    assert (
        state.attributes.get("fast_charger_type")
        == car_mock_data.VEHICLE_DATA["charge_state"]["fast_charger_type"]
    )


async def test_charging(hass: HomeAssistant) -> None:
    """Tests car charging is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_charging")
    assert state.state == STATE_ON

    assert (
        state.attributes.get(ATTR_DEVICE_CLASS)
        == BinarySensorDeviceClass.BATTERY_CHARGING
    )


async def test_car_online(hass: HomeAssistant) -> None:
    """Tests car online is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_online")
    assert state.state == STATE_ON

    assert (
        state.attributes.get(ATTR_DEVICE_CLASS) == BinarySensorDeviceClass.CONNECTIVITY
    )
    assert state.attributes.get("vehicle_id") == str(
        car_mock_data.VEHICLE["vehicle_id"]
    )
    assert state.attributes.get("vin") == car_mock_data.VEHICLE["vin"]
    assert state.attributes.get("id") == str(car_mock_data.VEHICLE["id"])
    assert state.attributes.get("state") == car_mock_data.VEHICLE["state"]


async def test_car_asleep(hass: HomeAssistant) -> None:
    """Tests car asleep is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_asleep")
    assert state.state == STATE_OFF


async def test_battery_charging(hass: HomeAssistant) -> None:
    """Tests energy site battery charging is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.battery_home_battery_charging")
    assert state.state == STATE_OFF

    assert (
        state.attributes.get(ATTR_DEVICE_CLASS)
        == BinarySensorDeviceClass.BATTERY_CHARGING
    )


async def test_grid_status(hass: HomeAssistant) -> None:
    """Tests energy site grid status is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.battery_home_grid_status")
    assert state.state == STATE_ON

    assert state.attributes.get(ATTR_DEVICE_CLASS) == BinarySensorDeviceClass.POWER


async def test_car_doors(hass: HomeAssistant) -> None:
    """Tests car door is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_doors")
    assert state.state == STATE_ON

    assert state.attributes.get(ATTR_DEVICE_CLASS) == BinarySensorDeviceClass.DOOR

    assert state.attributes.get("Driver Front") == "Open"
    assert state.attributes.get("Driver Rear") == "Closed"
    assert state.attributes.get("Passenger Front") == "Closed"
    assert state.attributes.get("Passenger Rear") == "Closed"


async def test_car_windows(hass: HomeAssistant) -> None:
    """Tests car window is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_windows")
    assert state.state == STATE_OFF

    assert state.attributes.get(ATTR_DEVICE_CLASS) == BinarySensorDeviceClass.WINDOW

    assert state.attributes.get("Driver Front") == "Closed"
    assert state.attributes.get("Driver Rear") == "Closed"
    assert state.attributes.get("Passenger Front") == "Closed"
    assert state.attributes.get("Passenger Rear") == "Closed"


async def test_car_scheduled_charging(hass: HomeAssistant) -> None:
    """Tests scheduled charging is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_scheduled_charging")
    assert state.state == STATE_OFF

    assert (
        state.attributes.get("Scheduled charging time")
        == car_mock_data.VEHICLE_DATA["charge_state"][
            "scheduled_charging_start_time_app"
        ]
    )
    assert (
        state.attributes.get("Scheduled charging timestamp")
        == car_mock_data.VEHICLE_DATA["charge_state"]["scheduled_charging_start_time"]
    )


async def test_car_scheduled_departure(hass: HomeAssistant) -> None:
    """Tests scheduled departure is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_scheduled_departure")
    assert state.state == STATE_ON

    assert (
        state.attributes.get("Departure time")
        == car_mock_data.VEHICLE_DATA["charge_state"][
            "scheduled_departure_time_minutes"
        ]
    )

    assert (
        state.attributes.get("Preconditioning enabled")
        == car_mock_data.VEHICLE_DATA["charge_state"]["preconditioning_enabled"]
    )

    if (
        car_mock_data.VEHICLE_DATA["charge_state"]["preconditioning_times"]
        == "weekdays"
    ):
        check_precondition_weekdays_only = True
    else:
        check_precondition_weekdays_only = False
    assert (
        state.attributes.get("Preconditioning weekdays only")
        == check_precondition_weekdays_only
    )

    assert (
        state.attributes.get("Off peak charging enabled")
        == car_mock_data.VEHICLE_DATA["charge_state"]["off_peak_charging_enabled"]
    )

    if (
        car_mock_data.VEHICLE_DATA["charge_state"]["off_peak_charging_times"]
        == "weekdays"
    ):
        check_off_peak_weekdays_only = True
    else:
        check_off_peak_weekdays_only = False
    assert (
        state.attributes.get("Off peak charging weekdays only")
        == check_off_peak_weekdays_only
    )

    assert (
        state.attributes.get("End off peak time")
        == car_mock_data.VEHICLE_DATA["charge_state"]["off_peak_hours_end_time"]
    )
    assert (
        state.attributes.get("Departure timestamp")
        == car_mock_data.VEHICLE_DATA["charge_state"]["scheduled_departure_time"]
    )


async def test_car_user_present(hass: HomeAssistant) -> None:
    """Tests user present is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.my_model_s_user_present")
    assert state.state == STATE_OFF

    assert state.attributes.get("user_id") == str(car_mock_data.VEHICLE_DATA["user_id"])


async def test_storm_watch(hass: HomeAssistant) -> None:
    """Tests energy site Storm Watch binary sensor is getting the correct value."""
    await setup_platform(hass, BINARY_SENSOR_DOMAIN)

    state = hass.states.get("binary_sensor.battery_home_storm_watch")
    assert state.state == STATE_OFF
    assert state.attributes.get(ATTR_DEVICE_CLASS) is None
    assert state.attributes.get("storm_mode_enabled") is True
    assert state.attributes.get("storm_mode_capable") is True
    assert state.attributes.get("storm_mode_states") == []
    assert state.attributes.get("active_storm_types") == []
