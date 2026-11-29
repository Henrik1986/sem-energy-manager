"""Enable and restore SEM automations based on license status."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.const import (
    EVENT_HOMEASSISTANT_STARTED,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .license_manager import SemLicenseManager


_LOGGER = logging.getLogger(__name__)

AUTOMATION_DOMAIN = "automation"
AUTOMATION_SERVICE_TURN_OFF = "turn_off"
AUTOMATION_SERVICE_TURN_ON = "turn_on"

STORE_VERSION = 1
STORE_KEY = "sem_license_automation_manager"

# Keep this list aligned with the premium automation IDs in automation.yaml.
LICENSE_REQUIRED_AUTOMATION_IDS = (
    "sem_scheduled_discharge_high_prices",
    "sem_control_solar_export_electricity_price",
    "sem_ev_charging_protection",
    "sem_waitmode_when_cheap",
    "sem_battery_use_12_00",
    "sem_battery_use_00_12",
    "sem_start_ev_charge_now",
    "sem_start_wallbox",
    "sem_stop_wallbox",
    "sem_start_easee_wallbox",
    "sem_stop_easee_wallbox",
    "sem_start_zaptec",
    "sem_stop_zaptec",
    "sem_zaptec_charging_completed",
    "sem_zaptec_charging_completed_2",
    "sem_store_start_and_end_time_ev_charge",
    "sem_reset_export_override_1_to_auto",
    "sem_reset_export_override_2_to_auto",
    "sem_ev_dynamic_choose",
)


class SemLicenseAutomationManager:
    """Enable premium automations only while a valid SEM license exists."""

    def __init__(
        self,
        hass: HomeAssistant,
        license_manager: SemLicenseManager,
    ) -> None:
        """Initialize the automation manager."""
        self._hass = hass
        self._license_manager = license_manager
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORE_VERSION,
            STORE_KEY,
        )
        self._managed_ids: set[str] = set()
        self._remove_license_listener: Any = None
        self._unsubscribers: list[Any] = []
        self._sync_lock = asyncio.Lock()
        self._started = False

    async def async_start(self) -> None:
        """Load managed automations and synchronize their state."""
        if self._started:
            return

        stored = await self._store.async_load()
        if isinstance(stored, dict):
            managed_ids = stored.get("managed_ids", [])
            if isinstance(managed_ids, list):
                self._managed_ids = {
                    item for item in managed_ids if isinstance(item, str)
                }

        self._started = True
        self._remove_license_listener = (
            self._license_manager.async_add_listener(
                self._handle_license_update
            )
        )
        self._unsubscribers.append(
            self._hass.bus.async_listen_once(
                EVENT_HOMEASSISTANT_STARTED,
                self._async_handle_homeassistant_started,
            )
        )
        self._unsubscribers.append(
            self._hass.bus.async_listen(
                "state_changed",
                self._handle_state_changed,
            )
        )

        # During startup, wait until YAML automations have been loaded.
        # When SEM is reloaded after HA has started, synchronize immediately.
        if self._hass.state == CoreState.running:
            await self.async_sync()

    async def async_stop(self) -> None:
        """Remove listeners when the SEM config entry is unloaded."""
        if not self._started:
            return

        self._started = False

        if self._remove_license_listener is not None:
            self._remove_license_listener()
            self._remove_license_listener = None

        for unsubscribe in self._unsubscribers:
            unsubscribe()

        self._unsubscribers.clear()

    @callback
    def _handle_license_update(self) -> None:
        """Synchronize automations after a license state update."""
        if self._started:
            self._hass.async_create_task(self.async_sync())

    @callback
    def _handle_state_changed(self, event: Event) -> None:
        """Enforce license checks when a premium automation is enabled."""
        if not self._started:
            return

        entity_id = event.data.get("entity_id")
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")

        if (
            not isinstance(entity_id, str)
            or not entity_id.startswith(f"{AUTOMATION_DOMAIN}.")
            or new_state is None
            or new_state.state != STATE_ON
            or (old_state is not None and old_state.state == STATE_ON)
        ):
            return

        registry_entry = er.async_get(self._hass).async_get(entity_id)
        if (
            registry_entry is None
            or registry_entry.unique_id not in LICENSE_REQUIRED_AUTOMATION_IDS
        ):
            return

        self._hass.async_create_task(
            self._async_enforce_license(registry_entry.unique_id)
        )

    async def _async_enforce_license(self, unique_id: str) -> None:
        """Turn off a premium automation enabled without a valid license."""
        if not self._started:
            return

        async with self._sync_lock:
            if self._license_manager.is_licensed:
                return

            await self._async_disable_premium_automation(
                unique_id,
                er.async_get(self._hass),
            )

    async def _async_handle_homeassistant_started(self, _event) -> None:
        """Run a final startup synchronization after all integrations load."""
        await self.async_sync()

    async def async_sync(self) -> None:
        """Apply the current license state to premium automations."""
        if not self._started:
            return

        async with self._sync_lock:
            if self._license_manager.is_licensed:
                await self._async_restore_managed_automations()
            else:
                await self._async_disable_premium_automations()

    def _get_automation_entity(
        self,
        unique_id: str,
        entity_registry: er.EntityRegistry,
    ) -> tuple[str | None, er.RegistryEntry | None]:
        """Resolve an automation unique ID to its current entity ID."""
        entity_id = entity_registry.async_get_entity_id(
            AUTOMATION_DOMAIN,
            AUTOMATION_DOMAIN,
            unique_id,
        )
        if entity_id is None:
            return None, None

        return entity_id, entity_registry.async_get(entity_id)

    async def _async_save_managed_ids(self) -> None:
        """Persist only automations that SEM itself has turned off."""
        await self._store.async_save(
            {"managed_ids": sorted(self._managed_ids)}
        )

    async def _async_disable_premium_automations(self) -> None:
        """Turn off premium automations that are currently enabled."""
        entity_registry = er.async_get(self._hass)

        for unique_id in LICENSE_REQUIRED_AUTOMATION_IDS:
            await self._async_disable_premium_automation(
                unique_id,
                entity_registry,
            )

    async def _async_disable_premium_automation(
        self,
        unique_id: str,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """Turn off one premium automation when its license is invalid."""
        entity_id, registry_entry = self._get_automation_entity(
            unique_id,
            entity_registry,
        )

        if entity_id is None or registry_entry is None:
            return

        # Do not manage automations explicitly disabled in the entity
        # registry by the user or by another Home Assistant setting.
        if registry_entry.disabled_by is not None:
            return

        state = self._hass.states.get(entity_id)
        if state is None or state.state != STATE_ON:
            return

        # Save before turning the automation off. If HA stops during
        # the service call, SEM still knows it must restore the entity.
        if unique_id not in self._managed_ids:
            self._managed_ids.add(unique_id)
            await self._async_save_managed_ids()

        try:
            await self._hass.services.async_call(
                AUTOMATION_DOMAIN,
                AUTOMATION_SERVICE_TURN_OFF,
                {"entity_id": entity_id},
                blocking=True,
            )
        except HomeAssistantError:
            _LOGGER.exception(
                "Could not disable premium SEM automation %s",
                entity_id,
            )
            return

        _LOGGER.debug(
            "Disabled premium SEM automation %s because no valid "
            "license is active",
            entity_id,
        )

    async def _async_restore_managed_automations(self) -> None:
        """Restore only automations that SEM previously turned off."""
        if not self._managed_ids:
            return

        entity_registry = er.async_get(self._hass)
        changed = False

        for unique_id in tuple(self._managed_ids):
            entity_id, registry_entry = self._get_automation_entity(
                unique_id,
                entity_registry,
            )

            # The automation may still be loading or temporarily unavailable
            # during an automation reload. Keep the ID pending in that case.
            if entity_id is None or registry_entry is None:
                continue

            # Respect a user's explicit disable in the entity registry.
            if registry_entry.disabled_by is not None:
                self._managed_ids.discard(unique_id)
                changed = True
                continue

            state = self._hass.states.get(entity_id)
            if state is None:
                # The automation may not have loaded yet. Keep it pending.
                continue

            if state.state == STATE_OFF:
                try:
                    await self._hass.services.async_call(
                        AUTOMATION_DOMAIN,
                        AUTOMATION_SERVICE_TURN_ON,
                        {"entity_id": entity_id},
                        blocking=True,
                    )
                except HomeAssistantError:
                    _LOGGER.exception(
                        "Could not restore premium SEM automation %s",
                        entity_id,
                    )
                    continue

                _LOGGER.debug(
                    "Restored premium SEM automation %s after license "
                    "validation",
                    entity_id,
                )

            # If it is already on, it may have been manually re-enabled.
            self._managed_ids.discard(unique_id)
            changed = True

        if changed:
            await self._async_save_managed_ids()
