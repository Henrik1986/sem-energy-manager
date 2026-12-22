"""SEM integration setup and generic service registration."""

import asyncio
from pathlib import Path

import voluptuous as vol

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .license_automation_manager import SemLicenseAutomationManager
from .license_manager import SemLicenseManager
from .statistics import async_get_installation_id, async_heartbeat_loop
from .systems.adapters import create_system_adapters
from .systems.manager import SemSystemManager
from .systems.registry import SemEntityRegistry

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.SELECT,
    Platform.NUMBER,
]

SEM_COMMAND_SCHEMAS = {
    "set_battery_time_of_use_periods": vol.Schema(
        {vol.Required("periods"): str}
    ),
    "set_grid_export_power_limit": vol.Schema(
        {vol.Required("power"): vol.Any(str, int, float)}
    ),
    "reset_grid_export_power_limit": vol.Schema({}),
}


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the SEM integration and its system-independent services."""
    hass.data.setdefault(DOMAIN, {})

    logo_path = Path(__file__).parent / "brand" / "config_logo.webp"
    await hass.http.async_register_static_paths(
        [StaticPathConfig("/sem/config_logo.webp", str(logo_path), False)]
    )

    for command, schema in SEM_COMMAND_SCHEMAS.items():
        if not hass.services.has_service(DOMAIN, command):
            hass.services.async_register(
                DOMAIN,
                command,
                _create_command_handler(hass, command),
                schema=schema,
            )

    return True


def _create_command_handler(hass: HomeAssistant, command: str):
    """Create a handler for a generic SEM command."""

    async def handle_service(call: ServiceCall) -> None:
        managers = list(
            hass.data.get(DOMAIN, {}).get("system_managers", {}).values()
        )
        active_managers = [
            manager
            for manager in managers
            if manager.active_adapter is not None
        ]

        if len(active_managers) != 1:
            raise HomeAssistantError(
                "SEM needs exactly one active energy-system adapter "
                "to execute this command"
            )

        await active_managers[0].async_execute(
            command,
            dict(call.data),
        )

    return handle_service


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> bool:
    """Set up SEM and its registered energy-system adapters."""
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = entry.data

    # Create or restore the anonymous ID once per Home Assistant instance.
    installation_id = await async_get_installation_id(hass)
    hass.data[DOMAIN]["installation_id"] = installation_id

    # Start one heartbeat task for the whole Home Assistant installation.
    if "statistics_heartbeat_task" not in hass.data[DOMAIN]:
        task = hass.async_create_task(
            async_heartbeat_loop(hass, installation_id),
            "SEM statistics heartbeat",
        )
        hass.data[DOMAIN]["statistics_heartbeat_task"] = task

    entity_registries = hass.data[DOMAIN].setdefault(
        "entity_registries", {}
    )
    entity_registry = SemEntityRegistry()
    entity_registries[entry.entry_id] = entity_registry

    system_manager = SemSystemManager(hass, entity_registry)
    for adapter in create_system_adapters():
        system_manager.register_adapter(adapter)

    system_managers = hass.data[DOMAIN].setdefault(
        "system_managers", {}
    )
    system_managers[entry.entry_id] = system_manager
    system_manager.async_start()

    license_manager = SemLicenseManager(hass)
    license_managers = hass.data[DOMAIN].setdefault(
        "license_managers", {}
    )
    license_managers[entry.entry_id] = license_manager
    await license_manager.async_start()

    license_automation_manager = SemLicenseAutomationManager(
        hass,
        license_manager,
    )
    license_automation_managers = hass.data[DOMAIN].setdefault(
        "license_automation_managers", {}
    )
    license_automation_managers[entry.entry_id] = license_automation_manager
    await license_automation_manager.async_start()

    await hass.config_entries.async_forward_entry_setups(
        entry, PLATFORMS
    )

    return True


async def async_unload_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
) -> bool:
    """Unload SEM platforms and adapter tasks."""
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry, PLATFORMS
    )

    if unload_ok:
        license_automation_manager = hass.data[DOMAIN].get(
            "license_automation_managers", {}
        ).pop(entry.entry_id, None)

        if license_automation_manager is not None:
            await license_automation_manager.async_stop()

        license_manager = hass.data[DOMAIN].get(
            "license_managers", {}
        ).pop(entry.entry_id, None)

        if license_manager is not None:
            await license_manager.async_stop()

        system_manager = hass.data[DOMAIN].get(
            "system_managers", {}
        ).pop(entry.entry_id, None)

        if system_manager is not None:
            await system_manager.async_unload()

        hass.data[DOMAIN].pop(entry.entry_id, None)
        hass.data[DOMAIN].get("entity_registries", {}).pop(
            entry.entry_id, None
        )

        # Stop the heartbeat when the final SEM config entry is unloaded.
        if not hass.data[DOMAIN].get("system_managers"):
            heartbeat_task = hass.data[DOMAIN].pop(
                "statistics_heartbeat_task", None
            )
            if heartbeat_task is not None:
                heartbeat_task.cancel()

    return unload_ok
