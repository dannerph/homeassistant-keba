"""Base for all keba entities."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from keba_kecontact.charging_station import ChargingStation

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# keba_kecontact requests report 2, 3 and 100 one after another every 5 s (every
# second for a while after a command), and every answer calls all callbacks of
# the charging station. Writing an unchanged state at most once per second still
# reports it once per request cycle. That keeps last_reported current, which
# helpers like the Riemann sum integral use for the time since the last value.
UNCHANGED_STATE_WRITE_INTERVAL = timedelta(seconds=1)


class KebaBaseEntity(Entity):
    """Common base for Keba charging station entities."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(
        self,
        charging_station: ChargingStation,
        description: EntityDescription,
    ) -> None:
        """Initialize sensor."""
        self._charging_station = charging_station
        self.entity_description = description

        cs_info = self._charging_station.device_info

        self._attr_name = f"{description.name}"
        self._attr_unique_id = f"{DOMAIN}-{cs_info.device_id}-{description.key}"

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, cs_info.device_id)},
            manufacturer=cs_info.manufacturer,
            model=cs_info.model,
            name=f"{cs_info.manufacturer} {cs_info.model}",
            sw_version=cs_info.sw_version,
            configuration_url=cs_info.webconfigurl,
        )

        # What update_callback last wrote to the state machine, and when
        self._written_state: tuple[Any, ...] | None = None
        self._written_at: datetime | None = None

    @callback
    def _async_update_attrs(self) -> None:
        """Update the entity from the cached charging station data.

        Entities that show charging station data override this.
        """

    async def async_update(self) -> None:
        """Get latest cached states from the device."""
        self._async_update_attrs()

    @callback
    def _async_state_snapshot(self) -> tuple[Any, ...]:
        """Return the parts of the entity that end up in the state machine."""
        state = self.state
        extra_state_attributes = self.extra_state_attributes
        return (
            # 16 and 16.0 are equal, but are written as different states
            type(state),
            state,
            self.capability_attributes,
            self.state_attributes,
            # Copy, as entities may change their attribute dict in place
            dict(extra_state_attributes)
            if extra_state_attributes is not None
            else None,
        )

    @callback
    def update_callback(self, *args: Any) -> None:
        """Write the state if it changed, or once per request cycle if not.

        Called by keba_kecontact in the event loop for every datagram of the
        charging station.
        """
        try:
            self._async_update_attrs()
            snapshot = self._async_state_snapshot()
            now = dt_util.utcnow()
            if (
                snapshot == self._written_state
                and self._written_at is not None
                and now - self._written_at < UNCHANGED_STATE_WRITE_INTERVAL
            ):
                return
            self.async_write_ha_state()
            self._written_state = snapshot
            self._written_at = now
        except Exception:
            # Do not stop the remaining callbacks of the charging station
            _LOGGER.exception("Update for %s fails", self.entity_id)

    async def async_added_to_hass(self) -> None:
        """Add callback after being added to hass.

        Show latest data after startup.
        """
        self._charging_station.add_callback(self.update_callback)
