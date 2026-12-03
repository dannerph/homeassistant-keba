"""Fixtures for the Keba tests."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, patch

from keba_kecontact.charging_station import ChargingStation
from keba_kecontact.charging_station_info import ChargingStationInfo
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from custom_components.keba.const import DOMAIN

HOST = "192.0.2.10"

REPORT_1 = {
    "ID": "1",
    "Product": "KC-P30-EC240422-E00",
    "Serial": "12345678",
    "Firmware": "P30 v 3.10.57 (240521-075029)",
    "COM-module": 0,
    "Backend": 0,
    "timeQ": 0,
    "Sec": 1000,
}

# Values as the charging station sends them (mA, mW, 0.1 Wh)
REPORT_2 = {
    "ID": "2",
    "State": 2,
    "Error1": 0,
    "Error2": 0,
    "Plug": 7,
    "AuthON": 0,
    "Authreq": 0,
    "Enable sys": 1,
    "Enable user": 1,
    "Max curr": 16000,
    "Max curr %": 1000,
    "Curr HW": 16000,
    "Curr user": 16000,
    "Curr FS": 0,
    "Tmo FS": 0,
    "Curr timer": 0,
    "Tmo CT": 0,
    "Setenergy": 0,
    "Output": 0,
    "Input": 0,
    "X2 phaseSwitch source": 0,
    "X2 phaseSwitch": 0,
    "Serial": "12345678",
    "Sec": 1000,
}

REPORT_3 = {
    "ID": "3",
    "U1": 230,
    "U2": 230,
    "U3": 230,
    "I1": 0,
    "I2": 0,
    "I3": 0,
    "P": 0,
    "PF": 0,
    "E pres": 0,  # codespell:ignore pres
    "E total": 123456789,
    "Serial": "12345678",
    "Sec": 1000,
}


class FakeKebaConnection:
    """Stand in for the UDP connection handler of keba_kecontact."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the fake connection."""
        self._hass = hass
        self.charging_station: ChargingStation | None = None

    async def setup_charging_station(self, host: str) -> ChargingStation:
        """Return a real charging station object without periodic requests."""
        self.charging_station = ChargingStation(
            self,
            ChargingStationInfo(host, REPORT_1),
            self._hass.loop,
            periodic_request=False,
        )
        return self.charging_station

    def get_charging_station(self, host: str) -> ChargingStation | None:
        """Return the charging station."""
        return self.charging_station

    def remove_charging_station(self, host: str) -> None:
        """Remove the charging station."""

    async def send(self, host: str, payload: str, blocking_time: float = 0.1) -> None:
        """Ignore commands to the charging station."""


async def receive(
    charging_station: ChargingStation, report: dict[str, Any], **changes: Any
) -> None:
    """Pass a report to the charging station like the UDP connection does."""
    await charging_station.datagram_received(json.dumps(report | changes))


@pytest.fixture
async def charging_station(hass: HomeAssistant) -> ChargingStation:
    """Set up the integration and return the charging station with first data."""
    connection = FakeKebaConnection(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: HOST})
    entry.add_to_hass(hass)
    with patch(
        "custom_components.keba.create_keba_connection",
        AsyncMock(return_value=connection),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert connection.charging_station is not None
    await receive(connection.charging_station, REPORT_2)
    await receive(connection.charging_station, REPORT_3)
    await hass.async_block_till_done()
    return connection.charging_station
