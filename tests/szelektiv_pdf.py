"""A made-up calendar of Szelektív Nonprofit Kft., drawn as the real ones: a flipped page, two-byte glyphs, right to left."""

from io import BytesIO
from itertools import groupby

from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject

HEADS = [
    "Január",
    "Február",
    "Március",
    "Április",
    "Május",
    "Június",
    "Július",
    "Augusztus",
    "Szeptember",
    "Október",
    "November",
    "December",
]
COLUMNS = [168.8, 218, 271, 327.2, 381.4, 433.8, 488.4, 533.8, 584.8, 645.5, 694.9, 748.6]
SORTED = ["18", "22", "22", "19", "17", "21", "19", "16", "20", "18", "22", "20"]
GARDEN = ["13,27", "10", "3", "7", "5", "2", "7", "4", "1", "6", "3", "1"]
TREES = "A januári és februári zöldhulladékgyűjtés során kizárólag a díszitő elemektől mentes fenyőfákat szállítjuk el."


def texts(town="Egyfalva", year=2027, sorted_days=SORTED, garden=GARDEN, trees=TREES, weekday="csütörtök"):
    """The pieces of text and their places, in the order of the real file."""

    def row(y, days):
        return [(x + 7, y, day) for x, day in zip(COLUMNS, days, strict=True) if day][::-1]

    return [
        (358.9, 73.7, "Szelektív Nonprofit Kft Tel: +36 1 776 7777"),
        (379.2, 136.1, "Kérjük, a hulladékokat a szállítás napján reggel 5 óráig az ingatlanok elé szíveskedjenek "),
        (362.8, 535, f"{year}. évi hulladéknaptár"),
        (423.8, 506.8, town),
        *[(x, 224, head) for x, head in zip(COLUMNS, HEADS, strict=True)][::-1],
        (105.4, 228.7, "Hulladék "),
        (105.4, 219.1, "típusa:"),
        (59.5, 223.9, "Település"),
        *row(198, sorted_days),
        (105.4, 198.6, "szelektív"),
        (59.5, 186.1, town),
        *row(173.8, garden),
        (105.4, 174.4, "zöldhulladék"),
        (91.6, 476, "Házhoz menő szelektív hulladékgyűjtés:"),
        (91.6, 389, "Zöldhulladék gyűjtés:"),
        (127.6, 352.9, trees),
        (62.4, 133.4, f"Vegyes hulladékgyűjtési nap: {weekday}"),
        (90.8, 78, "Szolgáltató elérhetősége:"),
        (127.6, 263.2, "www.szelektivkft.hu honlapunkon érhető el az információ."),
    ]


def pdf(pieces) -> bytes:
    """Draw them."""
    writer = PdfWriter()
    page = writer.add_blank_page(841.92, 595.32)
    glyphs = {char: code for code, char in enumerate(sorted({c for *_, text in pieces for c in text}), 3)}

    def add(data):
        stream = StreamObject()
        stream.set_data(data.encode("ascii"))
        return writer._add_object(stream)

    chars = "\n".join(f"<{code:04X}> <{ord(char):04X}>" for char, code in glyphs.items())
    cmap = (
        "/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapType 2 def\n1 begincodespacerange\n<0000> <FFFF>\n"
        f"endcodespacerange\n{len(glyphs)} beginbfchar\n{chars}\nendbfchar\nendcmap end end"
    )
    name = NameObject
    descendant = DictionaryObject(
        {
            name("/Type"): name("/Font"),
            name("/Subtype"): name("/CIDFontType2"),
            name("/BaseFont"): name("/CIDFont+F1"),
            name("/DW"): NumberObject(550),
        }
    )
    font = DictionaryObject(
        {
            name("/Type"): name("/Font"),
            name("/Subtype"): name("/Type0"),
            name("/BaseFont"): name("/CIDFont+F1"),
            name("/Encoding"): name("/Identity-H"),
            name("/DescendantFonts"): ArrayObject([descendant]),
            name("/ToUnicode"): add(cmap),
        }
    )
    scale, top = 0.75 * 0.0335, 591.3638
    # The page is flipped in two steps, and the pieces of a row share one graphics state
    drawn = [f"q\n0.75 0 0 -0.75 0 {top} cm\n0 0 0 0 k\n0 0 m\n1122 0 l\nh\nf\nQ"]
    for y, row in groupby(pieces, lambda piece: piece[1]):
        drawn.append(f"q\n{scale} 0 0 -{scale} 0 {top} cm\n0 0 0 1 k\nBT\n/F1 320 Tf")
        for i, (x, _, text) in enumerate(row):
            # Kerning between the glyphs, as Print to PDF writes them
            shown = "4".join(f"<{glyphs[c]:04X}>" for c in text)
            drawn.append(("BT\n" if i else "") + f"1 0 0 -1 {x / scale:.4f} {(top - y) / scale:.4f} Tm\n[{shown}] TJ\nET")
        drawn.append("Q")
    page[name("/Resources")] = DictionaryObject({name("/Font"): DictionaryObject({name("/F1"): font})})
    page[name("/Contents")] = add("\n".join(drawn))
    out = BytesIO()
    writer.write(out)
    return out.getvalue()
