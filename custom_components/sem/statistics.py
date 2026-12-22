"""Persistent anonymous installation identity and statistics reporting for SEM."""

import asyncio
import logging
from uuid import uuid4

from aiohttp import ClientError, ClientSession, ClientTimeout
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}_statistics"
INSTALLATION_ID_KEY = "installation_id"

STATISTICS_URL = "https://sem-statistics-api.henrik-akerlund86.workers.dev/"
HEARTBEAT_INTERVAL = 24 * 60 * 60
REQUEST_TIMEOUT = 15


async def async_get_installation_id(hass: HomeAssistant) -> str:
    """Return the persistent installation ID, creating it when missing."""
    store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
    data = await store.async_load()
    data = data if isinstance(data, dict) else {}

    installation_id = data.get(INSTALLATION_ID_KEY)
    if not isinstance(installation_id, str) or not installation_id:
        installation_id = str(uuid4())
        data[INSTALLATION_ID_KEY] = installation_id
        await store.async_save(data)

    return installation_id


async def async_send_heartbeat(
    hass: HomeAssistant,
    installation_id: str,
) -> None:
    """Send an anonymous installation heartbeat to the SEM statistics API."""
    manifest = await hass.async_add_executor_job(
        _read_manifest_version
    )
    payload = {
        "installation_id": installation_id,
        "version": manifest,
    }

    timeout = ClientTimeout(total=REQUEST_TIMEOUT)

    try:
        async with ClientSession(timeout=timeout) as session:
            async with session.post(
                STATISTICS_URL,
                json=payload,
            ) as response:
                if response.status != 200:
                    _LOGGER.warning(
                        "SEM statistics heartbeat failed with HTTP %s",
                        response.status,
                    )
                    return

                result = await response.json(content_type=None)
                if result.get("status") != "success":
                    _LOGGER.warning(
                        "SEM statistics heartbeat returned an unexpected response"
                    )
                    return

        _LOGGER.debug("SEM statistics heartbeat sent successfully")

    except (ClientError, asyncio.TimeoutError, ValueError) as err:
        _LOGGER.debug("SEM statistics heartbeat could not be sent: %s", err)


def _read_manifest_version() -> str:
    """Read the installed SEM integration version from manifest.json."""
    import json
    from pathlib import Path

    manifest_path = Path(__file__).parent / "manifest.json"
    try:
        with manifest_path.open(encoding="utf-8") as manifest_file:
            manifest = json.load(manifest_file)
        version = manifest.get("version")
        return version if isinstance(version, str) else "unknown"
    except (OSError, ValueError):
        return "unknown"


async def async_heartbeat_loop(
    hass: HomeAssistant,
    installation_id: str,
) -> None:
    """Send a heartbeat immediately and then every 24 hours."""
    while True:
        await async_send_heartbeat(hass, installation_id)
        await asyncio.sleep(HEARTBEAT_INTERVAL)
