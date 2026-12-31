"""The script that makes a calendar file, on a made-up calendar in the layout of MOHU Budapest."""

import importlib.util
from pathlib import Path

import pytest

from custom_components.hulladeknaptar.calendar_file import TownCalendar

SCRIPT = Path(__file__).parent.parent / "tools/calendars/convert.py"
spec = importlib.util.spec_from_file_location("convert", SCRIPT)
convert = importlib.util.module_from_spec(spec)
spec.loader.exec_module(convert)

THURSDAY = "7, 21 4, 18 4, 18 1, 15, 29 13, 27 10, 24 8, 22 5, 19 2, 16, 30 14, 28 11, 25 9, 23"
FRIDAY = "8, 22 5, 19 5, 19 2, 16, 30 14, 28 11, 25 9, 23 6, 20 3, 17 1, 15, 29 12, 26 10, 24"
TEXT = f"""2027. évi hulladéknaptár - Mintaváros
A januári / februári zöldhulladékgyűjtés során kizárólag a fenyőfákat szállítjuk el.
Településrész Hulladék típusa Január Február Március Április Május Június Július Augusztus Szeptember Október November December
szelektív {THURSDAY}
zöldhulladék     {THURSDAY}
szelektív {FRIDAY}
zöldhulladék {FRIDAY}
2027. évi hulladéknaptár - Mintaváros
MINTAVÁROS I. körzet - vegyes hulladék SZERDA
Fő utca - Bajcsy-
Zsilinszky utca - Hosszú
utca - Tó utca ( Fő utca - Kis utca közötti
rész) - Kati-major
minden hét
SZERDA
MINTAVÁROS - szelektív hulladék CSÜTÖRTÖK (Szelektív 1.)
Fő utca - Kati-major
MINTAVÁROS - szelektív hulladék PÉNTEK (Szelektív 2.)
Hosszú utca
- Tó utca
a hulladéknaptárban
"""


def test_convert():
    calendar = TownCalendar.from_text(convert.dump(convert.parse_mohu_budapest(TEXT)))
    assert (calendar.town, calendar.year) == ("Mintaváros", 2027)
    general, recycling = calendar.zonings
    assert general.districts[0].name == "I. körzet (szerda)"
    assert general.districts[0].streets == {
        "Fő utca": None, "Bajcsy-Zsilinszky utca": None, "Hosszú utca": None,
        "Tó utca": "Fő utca - Kis utca közötti rész", "Kati-major": None,
    }  # fmt: skip
    first, second = recycling.districts
    assert (first.name, list(first.streets)) == ("Szelektív 1. (csütörtök)", ["Fő utca", "Kati-major"])
    assert (second.name, list(second.streets)) == ("Szelektív 2. (péntek)", ["Hosszú utca", "Tó utca"])
    assert {d.month for d in first.days["fenyo"]} == {1, 2}
    assert min(first.days["zold"]).month == 3
    assert convert.target(calendar).parts[-2:] == ("2027", "mintavaros.yaml")


def test_remarks():
    text = TEXT.replace("Szelektív 1.)\nFő utca", "Szelektív 1.)\nFö utca")
    calendar = TownCalendar.from_text(convert.dump(convert.parse_mohu_budapest(text)))
    assert "'Fő utca' is in 'Vegyes hulladék' but not in 'Szelektív és zöldhulladék' (the same as 'Fö utca'?)" in convert.remarks(
        calendar
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("évi hulladéknaptár", "évi naptár"),
        (f"szelektív {THURSDAY}", f"szelektív {THURSDAY[:-6]}"),  # a month is missing
        (f"szelektív {THURSDAY}", f"szelektív 8{THURSDAY[1:]}"),  # a day is not a Thursday
        (f"szelektív {FRIDAY}\n", ""),
        ("MINTAVÁROS I. körzet - vegyes hulladék SZERDA", ""),
        ("CSÜTÖRTÖK (Szelektív 1.)", "HÉTFŐ (Szelektív 1.)"),
    ],
)
def test_not_understood(old, new):
    with pytest.raises(convert.NotUnderstood):
        convert.parse_mohu_budapest(TEXT.replace(old, new))
