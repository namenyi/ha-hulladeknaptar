"""The towns whose calendar is a file in this integration: calendars/<year>/<town>.yaml."""

from __future__ import annotations

import asyncio
from pathlib import Path

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .calendar_file import TownCalendar
from .const import DOMAIN, LOGGER
from .schedule import InvalidFile, Place

LOCAL = "local"
KEY: HassKey[LocalSource] = HassKey(f"{DOMAIN}.{LOCAL}")
FOLDER = Path(__file__).parent / "calendars"


def read_folder(folder: Path) -> dict[str, dict[int, TownCalendar]]:
    """The usable calendars by town and year. Slow: not for the event loop."""
    found: dict[str, dict[int, TownCalendar]] = {}
    for path in sorted(folder.glob("*/*.yaml")):
        try:
            calendar = TownCalendar.from_text(path.read_text(encoding="utf-8"))
        except (InvalidFile, OSError, UnicodeDecodeError) as err:
            LOGGER.error("The calendar %s/%s is not usable: %s", path.parent.name, path.name, err)
        else:
            found.setdefault(calendar.town, {})[calendar.year] = calendar
    return found


class LocalSource:
    """The files; they only change with the integration, so they are read once."""

    key = LOCAL
    kinds = ()
    available = True
    last_sync = None
    online = False
    rolling = False
    first_day = None

    def __init__(self, hass: HomeAssistant) -> None:
        """Start without the files; they are read at the first use."""
        self._hass = hass
        self._lock = asyncio.Lock()
        self._towns: dict[str, dict[int, TownCalendar]] | None = None

    async def async_check(self, place: Place | None = None) -> None:
        """Read the files."""
        async with self._lock:
            if self._towns is None:
                self._towns = await self._hass.async_add_executor_job(read_folder, FOLDER)

    async def async_prepare(self, town: str) -> bool:
        """Everything is read already."""
        return True

    def _years(self, town: str) -> dict[int, TownCalendar]:
        this_year = dt_util.now().year
        return {year: calendar for year, calendar in (self._towns or {}).get(town, {}).items() if year >= this_year}

    def towns(self) -> dict[str, TownCalendar]:
        """The newest calendar of each town that still has one."""
        return {town: years[max(years)] for town in self._towns or {} if (years := self._years(town))}

    def years(self, place: Place) -> dict[int, TownCalendar]:
        """The calendars that should have the place."""
        return self._years(place.town)

    def credit(self, place: Place) -> tuple[str, str]:
        """Who publishes the days, and where. From an old calendar too, until there is a new one."""
        years = (self._towns or {}).get(place.town)
        return (years[max(years)].provider, years[max(years)].page) if years else ("", "")


@callback
def async_get_local(hass: HomeAssistant) -> LocalSource:
    """The one local source of this Home Assistant."""
    return hass.data.setdefault(KEY, LocalSource(hass))
