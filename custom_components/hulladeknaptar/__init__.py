"""Waste collection days of the towns served by VERTIKAL Group and Szelektív Nonprofit Kft. (MOHU), with reminders and a card."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import CONF_PROVIDER, CONF_SLUG, CONF_TOWN, DOMAIN, PROVIDER_SZELEKTIV
from .coordinator import HulladekConfigEntry, HulladekCoordinator, bill_store, store
from .reminder import async_setup_reminders
from .source import KEY, async_get_source
from .szelektiv import async_remove_szelektiv_source

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.CALENDAR, Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the card and load it on every page."""
    await hass.http.async_register_static_paths([StaticPathConfig(f"/{DOMAIN}", str(Path(__file__).parent / "frontend"), True)])
    version = (await async_get_integration(hass, DOMAIN)).version
    add_extra_js_url(hass, f"/{DOMAIN}/load.js?v={version}")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HulladekConfigEntry) -> bool:
    """Set up a place."""
    coordinator = HulladekCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def new_day(now: datetime) -> None:
        coordinator.async_update_listeners()

    entry.async_on_unload(async_track_time_change(hass, new_day, 0, 0, 0))
    async_setup_reminders(hass, entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HulladekConfigEntry) -> bool:
    """Unload a place."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: HulladekConfigEntry) -> None:
    """Remove what is left of a place."""
    await store(hass, entry.entry_id).async_remove()
    await bill_store(hass, entry.entry_id).async_remove()
    if entry.data.get(CONF_PROVIDER) == PROVIDER_SZELEKTIV:
        await async_remove_szelektiv_source(hass, entry.data[CONF_TOWN], entry.data[CONF_SLUG])
    elif all(e.data.get(CONF_PROVIDER) == PROVIDER_SZELEKTIV for e in hass.config_entries.async_entries(DOMAIN)):
        await async_get_source(hass).async_remove()
        hass.data.pop(KEY)
    ir.async_delete_issue(hass, DOMAIN, f"place_not_found_{entry.entry_id}")
