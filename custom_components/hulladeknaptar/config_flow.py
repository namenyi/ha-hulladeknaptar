"""Setup in the UI: the town, then the street and the district where they matter; the reminders are options."""

from __future__ import annotations

from typing import Any
import unicodedata

from aiohttp import ClientError
import voluptuous as vol

from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    FileSelector,
    FileSelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TimeSelector,
)

from .bill import Bill, BillError, add_bill, read_pdf
from .const import (
    CONF_BILL,
    CONF_BILLS,
    CONF_DISTRICT,
    CONF_EVENING,
    CONF_EVENING_TIME,
    CONF_MORNING,
    CONF_MORNING_TIME,
    CONF_PROVIDER,
    CONF_SLUG,
    CONF_STREET,
    CONF_TARGETS,
    CONF_TOWN,
    DEFAULT_OPTIONS,
    DOMAIN,
    PAGE,
    PROVIDER_SZELEKTIV,
    SZELEKTIV_LIST,
)
from .coordinator import async_load_bills, async_save_bills
from .schedule import InvalidFile, Place, YearFile
from .source import async_get_source
from .szelektiv import async_get_szelektiv_source, async_get_towns, async_remove_szelektiv_source

REMINDERS = vol.Schema(
    {
        vol.Required(CONF_EVENING): BooleanSelector(),
        vol.Required(CONF_EVENING_TIME): TimeSelector(),
        vol.Required(CONF_MORNING): BooleanSelector(),
        vol.Required(CONF_MORNING_TIME): TimeSelector(),
        vol.Optional(CONF_TARGETS): EntitySelector(EntitySelectorConfig(domain="notify", multiple=True)),
    }
)


def _choice(field: str, options: list[str]) -> vol.Schema:
    """A short list or a search field.

    Not required for the form, because the frontend would choose the first one by itself, and the search field takes any
    text: the steps check the answer.
    """
    if len(options) < 5:
        config = SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
    else:
        config = SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN, custom_value=True)
    return vol.Schema({vol.Optional(field): SelectSelector(config)})


def _alphabetic(name: str) -> str:
    """Near enough to the Hungarian order: Á is with A."""
    return "".join(c for c in unicodedata.normalize("NFD", name.casefold()) if not unicodedata.combining(c))


class HulladekConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a place."""

    VERSION = 1

    def __init__(self) -> None:
        """Start empty."""
        self._file: YearFile | None = None
        self._towns: dict[str, str] = {}  # of Szelektív Nonprofit Kft., with the slugs of their pages
        self._town = ""
        self._slug: str | None = None
        self._street: str | None = None
        self._district: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """The reminders."""
        return OptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The provider."""
        return self.async_show_menu(step_id="user", menu_options=["vertikal", "szelektiv"])

    async def async_step_szelektiv(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The town, from Szelektív Nonprofit Kft."""
        if not self._towns:
            try:
                self._towns = await async_get_towns(self.hass)
            except ClientError, TimeoutError, ValueError, InvalidFile:
                return self.async_abort(reason="cannot_connect")
        errors = {}
        if user_input is not None and user_input.get(CONF_TOWN) not in self._towns:
            errors[CONF_TOWN] = "not_in_list"
        elif user_input is not None:
            self._town = user_input[CONF_TOWN]
            self._slug = self._towns[self._town]
            await self.async_set_unique_id(f"{PROVIDER_SZELEKTIV}|{self._slug}")
            self._abort_if_unique_id_configured()
            # Its calendar is only known now: there may be none, or one that cannot be read
            source = async_get_szelektiv_source(self.hass, self._town, self._slug)
            await source.async_check()
            if source.files:
                return await self.async_step_reminders()
            await async_remove_szelektiv_source(self.hass, self._town, self._slug)
            errors[CONF_TOWN] = "not_understood" if source.refused else "no_calendar" if source.answered else "not_reachable"
        return self.async_show_form(
            step_id="szelektiv",
            data_schema=_choice(CONF_TOWN, sorted(self._towns, key=_alphabetic)),
            errors=errors,
            description_placeholders={"page": SZELEKTIV_LIST},
        )

    async def async_step_vertikal(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The town, from VERTIKAL Group."""
        if self._file is None:
            source = async_get_source(self.hass)
            await source.async_check()
            # The newest one: in December the town may be new in next year's, or only that one is there
            self._file = source.files[max(source.files)] if source.files else None
            if self._file is None:
                return self.async_abort(reason="cannot_connect")
        errors = {}
        if user_input is not None and user_input.get(CONF_TOWN) not in self._file.towns:
            errors[CONF_TOWN] = "not_in_list"
        elif user_input is not None:
            self._town = user_input[CONF_TOWN]
            return await (self.async_step_street() if self._file.streets(self._town) else self._to_reminders())
        return self.async_show_form(
            step_id="vertikal",
            data_schema=_choice(CONF_TOWN, self._file.towns),
            errors=errors,
            description_placeholders={"page": PAGE},
        )

    async def async_step_street(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The street, in the towns with districts."""
        assert self._file
        streets = self._file.streets(self._town)
        errors = {}
        if user_input is not None and user_input.get(CONF_STREET) not in streets:
            errors[CONF_STREET] = "not_in_list"
        elif user_input is not None:
            self._street = user_input[CONF_STREET]
            several = len(self._file.districts(self._town, self._street)) > 1
            return await (self.async_step_district() if several else self._to_reminders())
        return self.async_show_form(
            step_id="street",
            data_schema=_choice(CONF_STREET, streets),
            errors=errors,
            description_placeholders={"town": self._town},
        )

    async def async_step_district(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The district, in the few streets with more than one."""
        assert self._file and self._street
        districts = self._file.districts(self._town, self._street)
        errors = {}
        if user_input is not None and user_input.get(CONF_DISTRICT) not in districts:
            errors[CONF_DISTRICT] = "not_in_list"
        elif user_input is not None:
            self._district = user_input[CONF_DISTRICT]
            return await self._to_reminders()
        return self.async_show_form(
            step_id="district",
            data_schema=_choice(CONF_DISTRICT, districts),
            errors=errors,
            description_placeholders={"street": self._street},
        )

    async def _to_reminders(self) -> ConfigFlowResult:
        await self.async_set_unique_id("|".join((self._town, self._street or "", self._district or "")))
        self._abort_if_unique_id_configured()
        return await self.async_step_reminders()

    async def async_step_reminders(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """When and where to remind."""
        if user_input is not None:
            data = {CONF_TOWN: self._town, CONF_STREET: self._street, CONF_DISTRICT: self._district}
            if self._slug:
                data |= {CONF_PROVIDER: PROVIDER_SZELEKTIV, CONF_SLUG: self._slug}
            place = Place(self._town, self._street, self._district)
            return self.async_create_entry(title=place.name, data=data, options={**DEFAULT_OPTIONS, **user_input})
        return self.async_show_form(
            step_id="reminders", data_schema=self.add_suggested_values_to_schema(REMINDERS, DEFAULT_OPTIONS)
        )


def _read_upload(hass: HomeAssistant, file_id: str, town: str) -> Bill:
    """Read the uploaded bill; Home Assistant deletes the PDF at the end."""
    with process_uploaded_file(hass, file_id) as path:
        return read_pdf(path, town)


def _forint(amount: int) -> str:
    return f"{amount:,}\u00a0Ft".replace(",", "\u00a0")


class OptionsFlow(OptionsFlowWithReload):
    """Change the reminders, add and delete bills."""

    _bill: Bill

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """What to do."""
        bills = await async_load_bills(self.hass, self.config_entry.entry_id)
        return self.async_show_menu(step_id="init", menu_options=["reminders", "bill", *(["delete_bills"] if bills else [])])

    async def async_step_reminders(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """When and where to remind."""
        if user_input is not None:
            return self.async_create_entry(data={CONF_TARGETS: [], **user_input})
        current = {**DEFAULT_OPTIONS, **self.config_entry.options}
        return self.async_show_form(step_id="reminders", data_schema=self.add_suggested_values_to_schema(REMINDERS, current))

    async def async_step_bill(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the PDF."""
        errors = {}
        if user_input is not None:
            town = self.config_entry.data[CONF_TOWN]
            try:
                self._bill = await self.hass.async_add_executor_job(_read_upload, self.hass, user_input[CONF_BILL], town)
            except BillError as err:
                errors[CONF_BILL] = err.key
            except ValueError:  # the uploaded file is not there any more
                errors[CONF_BILL] = "upload_failed"
            else:
                return await self.async_step_confirm()
        return self.async_show_form(
            step_id="bill",
            data_schema=vol.Schema({vol.Required(CONF_BILL): FileSelector(FileSelectorConfig(accept=".pdf,application/pdf"))}),
            errors=errors,
        )

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show what was read, and save it."""
        bill = self._bill
        if user_input is not None:
            entry_id = self.config_entry.entry_id
            await async_save_bills(self.hass, entry_id, add_bill(await async_load_bills(self.hass, entry_id), bill))
            self.hass.config_entries.async_schedule_reload(entry_id)
            return await self.async_step_saved()
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({}),
            description_placeholders={
                "period": f"{bill.start} – {bill.end}",
                "count": str(bill.count),
                "litres": str(bill.litres),
                "price": bill.unit_price.replace(".", ","),
                "gross": _forint(bill.gross),
                "payable": _forint(bill.payable),
                "due": str(bill.due),
            },
        )

    async def async_step_saved(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Go on with the next bill, or finish."""
        return self.async_show_menu(step_id="saved", menu_options=["bill", "finish"])

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The bills are saved already."""
        return self.async_abort(reason="bills_saved")

    async def async_step_delete_bills(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the bills to delete."""
        entry_id = self.config_entry.entry_id
        bills = await async_load_bills(self.hass, entry_id)
        if user_input is not None:
            chosen = user_input.get(CONF_BILLS, [])
            await async_save_bills(self.hass, entry_id, [b for b in bills if b.start.isoformat() not in chosen])
            self.hass.config_entries.async_schedule_reload(entry_id)
            return self.async_abort(reason="bills_deleted")
        options = [
            SelectOptionDict(value=b.start.isoformat(), label=f"{b.start} – {b.end} · {_forint(b.gross)}")
            for b in reversed(bills)
        ]
        config = SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST)
        return self.async_show_form(
            step_id="delete_bills", data_schema=vol.Schema({vol.Optional(CONF_BILLS): SelectSelector(config)})
        )
