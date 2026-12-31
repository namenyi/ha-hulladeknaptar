"""Where the calendars come from. A new online source is a class with these members and a line in SOURCES."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from typing import Protocol

from homeassistant.core import HomeAssistant, callback

from .local import LOCAL, async_get_local
from .schedule import VERTIKAL, Place, YearCalendar
from .source import async_get_source


class CalendarSource(Protocol):
    """A source of calendars, shared by its places."""

    key: str
    kinds: Collection[str]  # those that every place of the source has, even in a year without a day
    online: bool  # False when new days only come with a new version of the integration
    available: bool
    last_sync: datetime | None

    async def async_check(self) -> None:
        """See if there is anything new. Never fails: `available` tells whether it went well."""

    def towns(self) -> Mapping[str, YearCalendar]:
        """The towns to choose from, each with the calendar to set it up by."""

    def years(self, place: Place) -> Mapping[int, YearCalendar]:
        """The calendars that should have the place."""

    def credit(self, place: Place) -> tuple[str, str]:
        """Who publishes the days, and where."""


# When a town is in more than one, the first one is used
SOURCES: dict[str, Callable[[HomeAssistant], CalendarSource]] = {VERTIKAL: async_get_source, LOCAL: async_get_local}


@callback
def async_get(hass: HomeAssistant, key: str) -> CalendarSource:
    """A source by its key."""
    return SOURCES[key](hass)
