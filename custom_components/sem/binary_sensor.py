"""SEM license status binary sensor."""

from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .license_manager import SemLicenseManager


def _format_datetime(value: datetime | None) -> str | None:
    """Return a timezone-aware datetime as an ISO-8601 string."""
    return value.isoformat() if value is not None else None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities,
) -> None:
    """Set up the SEM license binary sensor."""
    license_manager = hass.data.get(DOMAIN, {}).get(
        "license_managers", {}
    ).get(entry.entry_id)

    if license_manager is None:
        return

    async_add_entities(
        [SemLicenseActiveBinarySensor(license_manager)]
    )


class SemLicenseActiveBinarySensor(BinarySensorEntity):
    """Represent whether SEM has a currently valid verified license."""

    _attr_has_entity_name = False
    _attr_name = "SEM License Active"
    _attr_unique_id = "sem_license_active"
    _attr_icon = "mdi:shield-key"
    _attr_should_poll = False

    def __init__(self, license_manager: SemLicenseManager) -> None:
        """Initialize the license status entity."""
        self._license_manager = license_manager

    @property
    def is_on(self) -> bool:
        """Return true only while the cached signed token is valid."""
        return self._license_manager.is_licensed

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose license and validation details for dashboards."""
        return {
            "status": self._license_manager.status,
            "license_type": self._license_manager.license_type,
            "valid_until": _format_datetime(
                self._license_manager.valid_until
            ),
            "days_remaining": self._license_manager.days_remaining,
            "last_checked": _format_datetime(
                self._license_manager.last_checked
            ),
            "last_api_check": _format_datetime(
                self._license_manager.last_api_check
            ),
            "token_expires_at": _format_datetime(
                self._license_manager.token_expires_at
            ),
            "last_error": self._license_manager.last_error,
        }

    async def async_added_to_hass(self) -> None:
        """Subscribe to license manager updates."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._license_manager.async_add_listener(
                self._handle_license_update
            )
        )

    @callback
    def _handle_license_update(self) -> None:
        """Write the entity state when license data changes."""
        self.async_write_ha_state()
