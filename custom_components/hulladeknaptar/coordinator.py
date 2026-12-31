"""Keeps the days of one place."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .bill import Bill, summary
from .const import (
    CONF_DISTRICT,
    CONF_PROVIDER,
    CONF_SLUG,
    CONF_STREET,
    CONF_TOWN,
    DOMAIN,
    KINDS,
    LOGGER,
    PROVIDER_SZELEKTIV,
    RETRY_INTERVAL,
    UPDATE_INTERVAL,
)
from .schedule import Days, Pickup, Place, PlaceNotFound, pickups
from .source import Source, async_get_source
from .szelektiv import async_get_szelektiv_source

type HulladekConfigEntry = ConfigEntry[HulladekCoordinator]


def store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """The days of a place, for when a newer file does not have it any more."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}")


def bill_store(hass: HomeAssistant, entry_id: str) -> Store[list[dict[str, Any]]]:
    """The uploaded bills of a place."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.bills")


async def async_load_bills(hass: HomeAssistant, entry_id: str) -> list[Bill]:
    """The uploaded bills of a place, by period."""
    return [Bill.from_dict(bill) for bill in await bill_store(hass, entry_id).async_load() or []]


async def async_save_bills(hass: HomeAssistant, entry_id: str, bills: list[Bill]) -> None:
    """Keep these bills."""
    await bill_store(hass, entry_id).async_save([bill.as_dict() for bill in bills])


def entry_source(hass: HomeAssistant, entry: ConfigEntry) -> Source:
    """The source of a place."""
    if entry.data.get(CONF_PROVIDER) == PROVIDER_SZELEKTIV:
        return async_get_szelektiv_source(hass, entry.data[CONF_TOWN], entry.data[CONF_SLUG])
    return async_get_source(hass)


class HulladekCoordinator(DataUpdateCoordinator[Days]):
    """Days of every kind, sorted."""

    config_entry: HulladekConfigEntry

    def __init__(self, hass: HomeAssistant, entry: HulladekConfigEntry) -> None:
        """Set up the place from the entry."""
        super().__init__(hass, LOGGER, config_entry=entry, name=entry.title, update_interval=UPDATE_INTERVAL)
        self.place = Place(entry.data[CONF_TOWN], entry.data.get(CONF_STREET), entry.data.get(CONF_DISTRICT))
        self.source = entry_source(hass, entry)
        self._store = store(hass, entry.entry_id)
        self._years: dict[int, Days] = {}
        self.bills: list[Bill] = []

    async def _async_setup(self) -> None:
        saved = await self._store.async_load() or {}
        self._years = {
            int(year): {kind: [date.fromisoformat(d) for d in dates] for kind, dates in days.items()}
            for year, days in saved.items()
        }
        self.bills = await async_load_bills(self.hass, self.config_entry.entry_id)

    async def _async_update_data(self) -> Days:
        await self.source.async_check()
        self.update_interval = UPDATE_INTERVAL if self.source.available else RETRY_INTERVAL
        this_year = dt_util.now().year
        missing = False
        for year, file in self.source.files.items():
            try:
                self._years[year] = file.days(self.place)
            except PlaceNotFound:  # keep the days we have
                missing = True
        self._report_missing(missing)
        # Last year's days are for the bill of its last quarter, which comes in January
        self._years = {year: days for year, days in self._years.items() if year >= this_year - 1}
        if not self._years and not self.source.available and self.source.last_sync is None:
            raise UpdateFailed("The calendar is not available and there is no saved copy")
        saved = {
            str(year): {kind: [d.isoformat() for d in dates] for kind, dates in days.items()}
            for year, days in self._years.items()
        }
        await self._store.async_save(saved)
        return {kind: sorted(d for days in self._years.values() for d in days.get(kind, [])) for kind in KINDS}

    def _report_missing(self, missing: bool) -> None:
        issue = f"place_not_found_{self.config_entry.entry_id}"
        if not missing:
            ir.async_delete_issue(self.hass, DOMAIN, issue)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="place_not_found",
            translation_placeholders={"place": self.place.name, "page": self.source.page},
        )

    @property
    def bill_summary(self) -> dict[str, Any] | None:
        """The coming bill and the known ones; None without a bill."""
        return summary(self.bills, self.data, dt_util.now().date())

    @property
    def next_pickup(self) -> Pickup | None:
        """The next collection; today counts until midnight."""
        found = pickups(self.data, dt_util.now().date())
        return found[0] if found else None
