"""Tests for writing the states of Keba entities."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from keba_kecontact.charging_station import ChargingStation
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.keba.const import DOMAIN
from custom_components.keba.sensor import KebaSensor

from .conftest import REPORT_2, REPORT_3, receive

STATUS = "sensor.keba_p30_status"
POWER = "sensor.keba_p30_charging_power"
SESSION_ENERGY = "sensor.keba_p30_session_energy"
TOTAL_ENERGY = "sensor.keba_p30_total_energy"
SET_CURRENT = "sensor.keba_p30_set_current"
CHARGING = "binary_sensor.keba_p30_charging"
FAILSAFE = "binary_sensor.keba_p30_failsafe_mode"
AUTHENTICATION = "lock.keba_p30_authentication"
CHARGING_CURRENT = "number.keba_p30_charging_current"

# Charging with 11 kW, 1.2345 kWh in this session
REPORT_3_CHARGING = REPORT_3 | {"P": 11000000, "E pres": 12345}  # codespell:ignore pres


def last_reported(hass: HomeAssistant) -> dict[str, datetime]:
    """Return when each Keba entity in the state machine was last written.

    Writing an unchanged state only updates last_reported, in the same State object.
    """
    registry = er.async_get(hass)
    return {
        entry.entity_id: state.last_reported
        for entry in registry.entities.values()
        if entry.platform == DOMAIN
        and (state := hass.states.get(entry.entity_id)) is not None
    }


def reported_since(hass: HomeAssistant, before: dict[str, datetime]) -> set[str]:
    """Return the Keba entities that were written since the given times."""
    return {
        entity_id
        for entity_id, reported in last_reported(hass).items()
        if reported != before[entity_id]
    }


async def test_states_from_datagrams(
    hass: HomeAssistant, charging_station: ChargingStation
) -> None:
    """Test the entities show the received data."""
    assert hass.states.get(STATUS).state == "ready for charging"
    assert hass.states.get(CHARGING).state == "off"
    assert hass.states.get(AUTHENTICATION).state == "unlocked"
    assert hass.states.get(POWER).state == "0.0"
    assert hass.states.get(TOTAL_ENERGY).state == "12345.6789"

    set_current = hass.states.get(SET_CURRENT)
    assert set_current.state == "16.0"
    assert set_current.attributes["max_current_hardware"] == 16.0

    charging_current = hass.states.get(CHARGING_CURRENT)
    assert charging_current.state == "16.0"
    assert charging_current.attributes["max"] == 16

    failsafe = hass.states.get(FAILSAFE)
    assert failsafe.state == "on"
    assert failsafe.attributes["failsafe_timeout"] == "0"
    assert failsafe.attributes["fallback_current"] == "0.0"


async def test_changes_are_written_while_the_datagram_is_handled(
    hass: HomeAssistant, charging_station: ChargingStation
) -> None:
    """Test a change is in the state machine without waiting for other tasks."""
    await receive(charging_station, REPORT_2, State=3, Authreq=1)

    assert hass.states.get(STATUS).state == "charging"
    assert hass.states.get(CHARGING).state == "on"
    assert hass.states.get(AUTHENTICATION).state == "locked"


async def test_unchanged_data_is_not_written(
    hass: HomeAssistant,
    charging_station: ChargingStation,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test repeated reports do not write the entities again."""
    before = last_reported(hass)

    freezer.tick(timedelta(seconds=5))
    # Only the uptime changes, which no entity enabled by default shows
    await receive(charging_station, REPORT_2, Sec=1005)
    await receive(charging_station, REPORT_3, Sec=1005)
    await hass.async_block_till_done()

    assert reported_since(hass, before) == set()


async def test_only_changed_entities_are_written(
    hass: HomeAssistant,
    charging_station: ChargingStation,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test a report only writes the entities whose state it changed."""
    before = last_reported(hass)

    freezer.tick(timedelta(seconds=5))
    await receive(charging_station, REPORT_3_CHARGING)
    await hass.async_block_till_done()

    assert reported_since(hass, before) == {POWER, SESSION_ENERGY}
    assert hass.states.get(POWER).state == "11.0"
    assert hass.states.get(SESSION_ENERGY).state == "1.2345"


async def test_attribute_changes_are_written(
    hass: HomeAssistant, charging_station: ChargingStation
) -> None:
    """Test a change of an attribute alone is written."""
    await receive(charging_station, REPORT_2, **{"Curr HW": 32000})

    set_current = hass.states.get(SET_CURRENT)
    assert set_current.state == "16.0"
    assert set_current.attributes["max_current_hardware"] == 32.0
    assert hass.states.get(CHARGING_CURRENT).attributes["max"] == 32


async def test_failing_entity_does_not_stop_the_others(
    hass: HomeAssistant,
    charging_station: ChargingStation,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test an error in one entity does not keep the others from updating."""
    update_attrs = KebaSensor._async_update_attrs

    def fail_for_power(self: KebaSensor) -> None:
        if self.entity_description.key == "P":
            raise ValueError("broken")
        update_attrs(self)

    with patch.object(KebaSensor, "_async_update_attrs", fail_for_power):
        await receive(charging_station, REPORT_3_CHARGING)

    assert f"Update for {POWER} fails" in caplog.text
    assert hass.states.get(POWER).state == "0.0"
    assert hass.states.get(SESSION_ENERGY).state == "1.2345"
