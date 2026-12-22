"""Persistent anonymous installation identity for SEM statistics."""

from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}_statistics"
INSTALLATION_ID_KEY = "installation_id"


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
