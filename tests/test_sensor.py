"""Tests for the Tesla sensor device."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, PropertyMock

from homeassistant.components.sensor import (
    DOMAIN as SENSOR_DOMAIN,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    PERCENTAGE,
    STATE_UNKNOWN,
    UnitOfEnergy,
    UnitOfLength,
    UnitOfPower,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt
from homeassistant.util.unit_conversion import (
    DistanceConverter,
    PressureConverter,
    SpeedConverter,
)
import pytest
from pytest import MonkeyPatch

from custom_components.tesla_custom.sensor import (
    ENERGY_RESET_THRESHOLD_RATIO,
    TeslaCarChargerEnergy,
    TeslaEnergyBackupReserve,
    TeslaEnergyBattery,
    TeslaEnergyBatteryRemaining,
)

pytestmark = pytest.mark.asyncio

from .common import setup_platform
from .mock_data import car as car_mock_data, energysite as energysite_mock_data

ATTR_STATE_CLASS = "state_class"


async def test_registry_entries(hass: HomeAssistant) -> None:
    """Tests devices are registered in the entity registry."""
    await setup_platform(hass, SENSOR_DOMAIN)
    entity_registry = er.async_get(hass)

    entry = entity_registry.async_get("sensor.my_model_s_battery")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_battery"

    entry = entity_registry.async_get("sensor.my_model_s_charging_rate")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_charging_rate"

    entry = entity_registry.async_get("sensor.my_model_s_energy_added")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_energy_added"

    entry = entity_registry.async_get("sensor.my_model_s_odometer")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_odometer"

    entry = entity_registry.async_get("sensor.my_model_s_temperature_outside")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_temperature_outside"

    entry = entity_registry.async_get("sensor.my_model_s_temperature_inside")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_temperature_inside"

    entry = entity_registry.async_get("sensor.my_home_solar_power")
    assert entry.unique_id == "12345_solar_power"

    entry = entity_registry.async_get("sensor.my_home_grid_power")
    assert entry.unique_id == "12345_grid_power"

    entry = entity_registry.async_get("sensor.my_home_load_power")
    assert entry.unique_id == "12345_load_power"

    entry = entity_registry.async_get("sensor.battery_home_battery_power")
    assert entry.unique_id == "67890_battery_power"

    entry = entity_registry.async_get("sensor.battery_home_battery")
    assert entry.unique_id == "67890_battery"

    entry = entity_registry.async_get("sensor.battery_home_battery_remaining")
    assert entry.unique_id == "67890_battery_remaining"

    entry = entity_registry.async_get("sensor.battery_home_backup_reserve")
    assert entry.unique_id == "67890_backup_reserve"

    entry = entity_registry.async_get("sensor.my_model_s_arrival_time")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_arrival_time"

    entry = entity_registry.async_get("sensor.my_model_s_distance_to_arrival")
    assert entry.unique_id == f"{car_mock_data.VIN.lower()}_distance_to_arrival"


async def test_battery(hass: HomeAssistant) -> None:
    """Tests battery is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.battery_home_battery")
    assert float(state.state) == round(
        energysite_mock_data.BATTERY_SUMMARY["percentage_charged"]
    )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.BATTERY
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == PERCENTAGE


async def test_battery_power_value(hass: HomeAssistant) -> None:
    """Tests battery_power is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.battery_home_battery_power")
    assert float(state.state) == round(
        energysite_mock_data.BATTERY_DATA["power_reading"][0]["battery_power"]
    )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.POWER
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPower.WATT


async def test_battery_remaining(hass: HomeAssistant) -> None:
    """Tests battery remaining is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.battery_home_battery_remaining")
    assert float(state.state) == round(
        energysite_mock_data.SITE_CONFIG_POWERWALL["nameplate_energy"]
        * energysite_mock_data.BATTERY_SUMMARY["percentage_charged"]
        / 100
    )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.ENERGY_STORAGE
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfEnergy.WATT_HOUR


async def test_energy_sensors_missing_readings() -> None:
    """Tests energy sensors report unknown, not raise, on a partial payload."""
    energysite = MagicMock()
    energysite.energysite_id = 67890
    energysite.percentage_charged = None
    type(energysite).energy_left = PropertyMock(
        side_effect=TypeError("energy_left is derived from percentage_charged")
    )
    energysite.backup_reserve_percent = None
    energysite.battery_power = None

    battery = TeslaEnergyBattery(energysite, MagicMock())
    remaining = TeslaEnergyBatteryRemaining(energysite, MagicMock())
    reserve = TeslaEnergyBackupReserve(energysite, MagicMock())
    assert battery.native_value is None
    assert remaining.native_value is None
    assert reserve.native_value is None
    assert battery.icon
    assert remaining.icon
    assert reserve.icon

    energysite.percentage_charged = 96.8
    type(energysite).energy_left = PropertyMock(return_value=13068.4)
    energysite.backup_reserve_percent = 20.0
    energysite.battery_power = -500
    assert battery.native_value == 97
    assert remaining.native_value == 13068
    assert reserve.native_value == 20


async def test_backup_reserve(hass: HomeAssistant) -> None:
    """Tests backup reserve is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.battery_home_backup_reserve")
    assert float(state.state) == round(
        energysite_mock_data.BATTERY_DATA["backup"]["backup_reserve_percent"]
    )

    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == PERCENTAGE


async def test_battery_value(hass: HomeAssistant) -> None:
    """Tests battery is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_battery")
    assert (
        float(state.state)
        == car_mock_data.VEHICLE_DATA["charge_state"]["usable_battery_level"]
    )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.BATTERY
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == PERCENTAGE
    assert (
        state.attributes.get("raw_soc")
        == car_mock_data.VEHICLE_DATA["charge_state"]["battery_level"]
    )


async def test_charger_energy_value(hass: HomeAssistant) -> None:
    """Tests charger_energy is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_energy_added")
    assert (
        float(state.state)
        == car_mock_data.VEHICLE_DATA["charge_state"]["charge_energy_added"]
    )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.ENERGY
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.TOTAL_INCREASING
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfEnergy.KILO_WATT_HOUR


async def test_charger_energy_ignores_small_decrease() -> None:
    """Tests a small decrease reported by the API does not decrease the sensor."""
    car = MagicMock()
    car.vin = car_mock_data.VIN
    car.display_name = "My Model S"
    car.car_type = "models"
    car.car_version = "2026.20"
    car.id = 1
    entity = TeslaCarChargerEnergy(car, MagicMock())

    car.charge_energy_added = 21.38
    assert entity.native_value == 21.38
    car.charge_energy_added = 21.36
    assert entity.native_value == 21.38
    car.charge_energy_added = 21.4
    assert entity.native_value == 21.4
    # A reading exactly at the reset threshold keeps the last value
    car.charge_energy_added = ENERGY_RESET_THRESHOLD_RATIO * 21.4
    assert entity.native_value == 21.4
    # A reading below the reset threshold is a reset
    car.charge_energy_added = 18.0
    assert entity.native_value == 18.0
    # A new charging session restarts the counter
    car.charge_energy_added = 0.0
    assert entity.native_value == 0.0
    car.charge_energy_added = None
    assert entity.native_value is None


async def test_charger_energy_does_not_carry_over_sessions() -> None:
    """Tests a missed zero reading does not keep the previous session's total."""
    car = MagicMock()
    car.vin = car_mock_data.VIN
    car.display_name = "My Model S"
    car.car_type = "models"
    car.car_version = "2026.20"
    car.id = 1
    entity = TeslaCarChargerEnergy(car, MagicMock())

    car.charging_state = "Charging"
    car.charge_energy_added = 21.4
    assert entity.native_value == 21.4
    # The charger is unplugged and the zero reading is never polled
    car.charging_state = "Disconnected"
    car.charge_energy_added = None
    assert entity.native_value is None
    # A small decrease while disconnected is not published
    car.charge_energy_added = 21.36
    assert entity.native_value == 21.4
    # A zero reading while disconnected does not replace the held total
    car.charge_energy_added = 0.0
    assert entity.native_value == 21.4
    # Reconnected but the new session's energy has not been reported yet
    car.charging_state = "Charging"
    car.charge_energy_added = 21.4
    assert entity.native_value == 21.4
    car.charge_energy_added = 20.0
    assert entity.native_value == 20.0


async def test_charger_power_value(hass: HomeAssistant) -> None:
    """Tests charger_power is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_charger_power")
    assert (
        float(state.state)
        == car_mock_data.VEHICLE_DATA["charge_state"]["charger_power"]
    )

    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT

    assert (
        state.attributes.get("charger_amps_request")
        == car_mock_data.VEHICLE_DATA["charge_state"]["charge_current_request"]
    )
    assert (
        state.attributes.get("charger_amps_actual")
        == car_mock_data.VEHICLE_DATA["charge_state"]["charger_actual_current"]
    )
    assert (
        state.attributes.get("charger_volts")
        == car_mock_data.VEHICLE_DATA["charge_state"]["charger_voltage"]
    )
    assert (
        state.attributes.get("charger_phases")
        == car_mock_data.VEHICLE_DATA["charge_state"]["charger_phases"]
    )


async def test_charger_rate_value(hass: HomeAssistant) -> None:
    """Tests charger_rate is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_charging_rate")

    if (
        state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        == UnitOfSpeed.KILOMETERS_PER_HOUR
    ):
        assert float(state.state) == pytest.approx(
            SpeedConverter.convert(
                car_mock_data.VEHICLE_DATA["charge_state"]["charge_rate"],
                UnitOfSpeed.MILES_PER_HOUR,
                UnitOfSpeed.KILOMETERS_PER_HOUR,
            ),
            rel=1e-5,
        )
    else:
        assert (
            state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfSpeed.MILES_PER_HOUR
        )
        assert (
            float(state.state)
            == car_mock_data.VEHICLE_DATA["charge_state"]["charge_rate"]
        )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.SPEED
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT

    assert (
        state.attributes.get("time_left")
        == car_mock_data.VEHICLE_DATA["charge_state"]["time_to_full_charge"]
    )


async def test_time_charge_complete_charging(
    hass: HomeAssistant, monkeypatch: MonkeyPatch
) -> None:
    """Tests time charge complete is the correct value."""
    mock_now = datetime(2022, 12, 1, 2, 3, 4, 0, timezone.utc)
    monkeypatch.setattr(dt, "utcnow", lambda: mock_now)
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_time_charge_complete")
    charge_complete = mock_now + timedelta(
        hours=float(car_mock_data.VEHICLE_DATA["charge_state"]["time_to_full_charge"])
    )
    charge_complete_str = datetime.strftime(charge_complete, "%Y-%m-%dT%H:%M:%S+00:00")

    assert state.state == charge_complete_str

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.TIMESTAMP
    assert state.attributes.get(ATTR_STATE_CLASS) is None

    mock_timetravel = mock_now + timedelta(minutes=2)
    monkeypatch.setattr(dt, "utcnow", lambda: mock_timetravel)

    state = hass.states.get("sensor.my_model_s_time_charge_complete")
    charge_complete = mock_now + timedelta(
        hours=float(car_mock_data.VEHICLE_DATA["charge_state"]["time_to_full_charge"])
    )
    charge_complete_str = datetime.strftime(charge_complete, "%Y-%m-%dT%H:%M:%S+00:00")

    minutes_to_full_charge = car_mock_data.VEHICLE_DATA["charge_state"][
        "minutes_to_full_charge"
    ]
    assert state.attributes.get("minutes_to_full_charge") == minutes_to_full_charge


async def test_time_charge_completed(hass: HomeAssistant) -> None:
    """Tests time charge complete is the correct value."""
    car_mock_data.VEHICLE_DATA["charge_state"]["time_to_full_charge"] = 0.0
    car_mock_data.VEHICLE_DATA["charge_state"]["charging_state"] = "Complete"
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_time_charge_complete")
    assert state.state == STATE_UNKNOWN


async def test_time_charge_stopped(hass: HomeAssistant) -> None:
    """Tests time charge complete is the correct value."""
    car_mock_data.VEHICLE_DATA["charge_state"]["time_to_full_charge"] = 0.0
    car_mock_data.VEHICLE_DATA["charge_state"]["charging_state"] = "Stopped"
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_time_charge_complete")
    assert state.state == STATE_UNKNOWN


async def test_grid_power_value(hass: HomeAssistant) -> None:
    """Tests grid_power is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_home_grid_power")
    assert float(state.state) == round(energysite_mock_data.SITE_DATA["grid_power"])

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.POWER
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPower.WATT


async def test_inside_temp_value(hass: HomeAssistant) -> None:
    """Tests inside_temp is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_temperature_inside")
    assert (
        float(state.state) == car_mock_data.VEHICLE_DATA["climate_state"]["inside_temp"]
    )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.TEMPERATURE
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfTemperature.CELSIUS


async def test_load_power_value(hass: HomeAssistant) -> None:
    """Tests load_power is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_home_load_power")
    assert float(state.state) == round(energysite_mock_data.SITE_DATA["load_power"])

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.POWER
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPower.WATT


async def test_odometer_value(hass: HomeAssistant) -> None:
    """Tests odometer is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_odometer")

    if state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfLength.KILOMETERS:
        assert float(state.state) == pytest.approx(
            DistanceConverter.convert(
                car_mock_data.VEHICLE_DATA["vehicle_state"]["odometer"],
                UnitOfLength.MILES,
                UnitOfLength.KILOMETERS,
            ),
            rel=1e-5,
        )

    else:
        assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfLength.MILES
        assert float(state.state) == pytest.approx(
            car_mock_data.VEHICLE_DATA["vehicle_state"]["odometer"], rel=1e-5
        )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.DISTANCE
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.TOTAL_INCREASING


async def test_outside_temp_value(hass: HomeAssistant) -> None:
    """Tests outside_temp is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_temperature_outside")
    assert (
        float(state.state)
        == car_mock_data.VEHICLE_DATA["climate_state"]["outside_temp"]
    )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.TEMPERATURE
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfTemperature.CELSIUS


async def test_range_value(hass: HomeAssistant) -> None:
    """Tests range is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_range")

    if state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfLength.KILOMETERS:
        assert float(state.state) == pytest.approx(
            DistanceConverter.convert(
                car_mock_data.VEHICLE_DATA["charge_state"]["battery_range"],
                UnitOfLength.MILES,
                UnitOfLength.KILOMETERS,
            ),
            rel=1e-5,
        )

    else:
        assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfLength.MILES
        assert (
            float(state.state)
            == car_mock_data.VEHICLE_DATA["charge_state"]["battery_range"]
        )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.DISTANCE
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT


async def test_distance_to_arrival_none(hass: HomeAssistant) -> None:
    """Tests distance to arrival returns unknown state when no active route."""
    original = car_mock_data.VEHICLE_DATA["drive_state"][
        "active_route_miles_to_arrival"
    ]
    car_mock_data.VEHICLE_DATA["drive_state"]["active_route_miles_to_arrival"] = None
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_distance_to_arrival")
    assert state
    assert state.state == STATE_UNKNOWN

    car_mock_data.VEHICLE_DATA["drive_state"][
        "active_route_miles_to_arrival"
    ] = original


async def test_range_attributes_not_available(hass: HomeAssistant) -> None:
    """Tests range attributes handle None correctly."""
    car_mock_data.VEHICLE_DATA["charge_state"]["est_battery_range"] = None

    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_range")

    est_range_miles = car_mock_data.VEHICLE_DATA["charge_state"]["est_battery_range"]

    assert state.attributes.get("est_battery_range_miles") == est_range_miles

    if est_range_miles is not None:
        est_range_km = DistanceConverter.convert(
            car_mock_data.VEHICLE_DATA["charge_state"]["est_battery_range"],
            UnitOfLength.MILES,
            UnitOfLength.KILOMETERS,
        )
    else:
        est_range_km = None

    assert state.attributes.get("est_battery_range_km") == est_range_km


async def test_solar_power_value(hass: HomeAssistant) -> None:
    """Tests solar_power is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_home_solar_power")
    assert float(state.state) == round(energysite_mock_data.SITE_DATA["solar_power"])

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.POWER
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPower.WATT


async def test_tpms_pressure_sensor(hass: HomeAssistant) -> None:
    """Tests tpms sensors are getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state_fl = hass.states.get("sensor.my_model_s_tpms_front_left")
    prec = (
        len(state_fl.state) - state_fl.state.index(".") - 1
        if "." in state_fl.state
        else 0
    )
    assert float(state_fl.state) == round(
        PressureConverter.convert(
            round(car_mock_data.VEHICLE_DATA["vehicle_state"]["tpms_pressure_fl"], 2),
            UnitOfPressure.BAR,
            UnitOfPressure.PSI,
        ),
        prec,
    )

    assert state_fl.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.PRESSURE
    assert state_fl.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state_fl.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPressure.PSI

    assert (
        state_fl.attributes.get("tpms_last_seen_pressure_timestamp")
        == car_mock_data.VEHICLE_DATA["vehicle_state"][
            "tpms_last_seen_pressure_time_fl"
        ]
    )

    state_fr = hass.states.get("sensor.my_model_s_tpms_front_right")
    prec = (
        len(state_fr.state) - state_fr.state.index(".") - 1
        if "." in state_fr.state
        else 0
    )
    assert float(state_fr.state) == round(
        PressureConverter.convert(
            round(car_mock_data.VEHICLE_DATA["vehicle_state"]["tpms_pressure_fr"], 2),
            UnitOfPressure.BAR,
            UnitOfPressure.PSI,
        ),
        prec,
    )

    assert state_fr.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.PRESSURE
    assert state_fr.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state_fr.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPressure.PSI

    assert (
        state_fr.attributes.get("tpms_last_seen_pressure_timestamp")
        == car_mock_data.VEHICLE_DATA["vehicle_state"][
            "tpms_last_seen_pressure_time_fr"
        ]
    )

    state_rl = hass.states.get("sensor.my_model_s_tpms_rear_left")
    prec = (
        len(state_rl.state) - state_rl.state.index(".") - 1
        if "." in state_rl.state
        else 0
    )
    assert float(state_rl.state) == round(
        PressureConverter.convert(
            round(car_mock_data.VEHICLE_DATA["vehicle_state"]["tpms_pressure_rl"], 2),
            UnitOfPressure.BAR,
            UnitOfPressure.PSI,
        ),
        prec,
    )

    assert state_rl.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.PRESSURE
    assert state_rl.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state_rl.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPressure.PSI

    assert (
        state_rl.attributes.get("tpms_last_seen_pressure_timestamp")
        == car_mock_data.VEHICLE_DATA["vehicle_state"][
            "tpms_last_seen_pressure_time_rl"
        ]
    )

    state_rr = hass.states.get("sensor.my_model_s_tpms_rear_right")
    prec = (
        len(state_rr.state) - state_rr.state.index(".") - 1
        if "." in state_rr.state
        else 0
    )
    assert float(state_rr.state) == round(
        PressureConverter.convert(
            round(car_mock_data.VEHICLE_DATA["vehicle_state"]["tpms_pressure_rr"], 2),
            UnitOfPressure.BAR,
            UnitOfPressure.PSI,
        ),
        prec,
    )

    assert state_rr.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.PRESSURE
    assert state_rr.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state_rr.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPressure.PSI

    assert (
        state_rr.attributes.get("tpms_last_seen_pressure_timestamp")
        == car_mock_data.VEHICLE_DATA["vehicle_state"][
            "tpms_last_seen_pressure_time_rr"
        ]
    )


async def test_tpms_pressure_none(hass: HomeAssistant) -> None:
    """Tests tpms sensor data not available."""

    # Because all 4 corners share the same logic, it's enough to just test 1
    car_mock_data.VEHICLE_DATA["vehicle_state"]["tpms_pressure_fl"] = None
    car_mock_data.VEHICLE_DATA["vehicle_state"][
        "tpms_last_seen_pressure_time_fl"
    ] = None

    await setup_platform(hass, SENSOR_DOMAIN)

    state_fl = hass.states.get("sensor.my_model_s_tpms_front_left")
    assert state_fl.state == STATE_UNKNOWN

    assert state_fl.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.PRESSURE
    assert state_fl.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT
    assert state_fl.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPressure.PSI

    assert state_fl.attributes.get("tpms_last_seen_pressure_timestamp") is None


async def test_arrival_time(hass: HomeAssistant, monkeypatch: MonkeyPatch) -> None:
    """Tests arrival time is getting the correct value."""
    mock_now = datetime(2022, 12, 1, 2, 3, 4, 0, timezone.utc)
    monkeypatch.setattr(dt, "utcnow", lambda: mock_now)
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_arrival_time")
    arrival_time = mock_now + timedelta(
        minutes=round(
            float(
                car_mock_data.VEHICLE_DATA["drive_state"][
                    "active_route_minutes_to_arrival"
                ]
            ),
            2,
        )
    )
    arrival_time_str = datetime.strftime(arrival_time, "%Y-%m-%dT%H:%M:%S+00:00")

    assert state.state == arrival_time_str

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.TIMESTAMP
    assert state.attributes.get(ATTR_STATE_CLASS) is None
    assert (
        state.attributes.get("Energy at arrival")
        == car_mock_data.VEHICLE_DATA["drive_state"]["active_route_energy_at_arrival"]
    )
    assert state.attributes.get("Minutes traffic delay") == round(
        car_mock_data.VEHICLE_DATA["drive_state"]["active_route_traffic_minutes_delay"],
        1,
    )
    assert (
        state.attributes.get("Destination")
        == car_mock_data.VEHICLE_DATA["drive_state"]["active_route_destination"]
    )
    assert state.attributes.get("Minutes to arrival") == round(
        car_mock_data.VEHICLE_DATA["drive_state"]["active_route_minutes_to_arrival"],
        2,
    )


async def test_arrival_time_none(hass: HomeAssistant, monkeypatch: MonkeyPatch) -> None:
    """Tests arrival time is getting the correct value."""
    car_mock_data.VEHICLE_DATA["drive_state"]["active_route_minutes_to_arrival"] = None
    await setup_platform(hass, SENSOR_DOMAIN)
    state = hass.states.get("sensor.my_model_s_arrival_time")
    assert state.attributes.get("Minutes to arrival") == None


async def test_distance_to_arrival(hass: HomeAssistant) -> None:
    """Tests distance to arrival is getting the correct value."""
    await setup_platform(hass, SENSOR_DOMAIN)

    state = hass.states.get("sensor.my_model_s_distance_to_arrival")
    assert state
    assert state.state

    expected_miles = car_mock_data.VEHICLE_DATA["drive_state"][
        "active_route_miles_to_arrival"
    ]

    if expected_miles is None:
        assert state.state == STATE_UNKNOWN
        return

    assert (
        state.state != STATE_UNKNOWN
    ), f"Sensor returned unknown state despite valid mock data: {expected_miles}"

    if state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfLength.KILOMETERS:
        assert float(state.state) == pytest.approx(
            DistanceConverter.convert(
                expected_miles,
                UnitOfLength.MILES,
                UnitOfLength.KILOMETERS,
            ),
            abs=0.01,
        )
    else:
        assert state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfLength.MILES
        assert float(state.state) == pytest.approx(
            expected_miles,
            abs=0.01,
        )

    assert state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.DISTANCE
    assert state.attributes.get(ATTR_STATE_CLASS) == SensorStateClass.MEASUREMENT


async def test_shift_state_unsupported_value_is_unknown() -> None:
    """Tests unsupported shift values are unknown, while empty means parked."""
    from custom_components.tesla_custom.sensor import TeslaCarShiftState

    car = MagicMock()
    car.vin = car_mock_data.VIN
    car.display_name = "My Model S"
    car.car_type = "models"
    car.car_version = "2026.20"
    car.id = 1
    entity = TeslaCarShiftState(car, MagicMock())

    for raw, expected in ((None, "P"), ("", "P"), ("D", "D"), ("X", None)):
        car.shift_state = raw
        assert entity.native_value == expected


async def test_charger_energy_repeated_reconnect_keeps_stale_value() -> None:
    """Tests a second reconnect before fresh energy arrives keeps the stale value."""
    car = MagicMock()
    car.vin = car_mock_data.VIN
    car.display_name = "My Model S"
    car.car_type = "models"
    car.car_version = "2026.20"
    car.id = 1
    entity = TeslaCarChargerEnergy(car, MagicMock())

    car.charging_state = "Charging"
    car.charge_energy_added = 21.4
    assert entity.native_value == 21.4
    for _ in range(2):
        car.charging_state = "Disconnected"
        assert entity.native_value == 21.4
        # Reconnected but the delayed reading is still the previous total
        car.charging_state = "Charging"
        assert entity.native_value == 21.4
    # The fresh reading is published, not suppressed as a small dip
    car.charge_energy_added = 20.0
    assert entity.native_value == 20.0
