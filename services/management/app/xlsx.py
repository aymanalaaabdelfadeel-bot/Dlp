"""A minimal .xlsx writer: enough for the weekly report's detail sheets, and nothing more.

The management service installs on the hospital server with the Python standard library and no
third-party packages. One spreadsheet attachment is not a reason to change that, so this writes the
smallest package Excel and LibreOffice both open: a workbook, inline strings, numbers as numbers,
and a frozen header row.

Anything fancier than that (formulas, styles, shared strings, multiple views) belongs in a real
library. This file is deliberately not one.
"""

import io
import re
import zipfile
from xml.sax.saxutils import escape

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SHEET_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
)

# Characters XML 1.0 does not allow. A filename copied out of an event log can carry one, and one
# bad byte must not cost the whole report.
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    "{sheets}"
    "</Types>"
)

_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="xl/workbook.xml"/>'
    "</Relationships>"
)


def _text(value):
    return escape(_ILLEGAL.sub("", str(value)))


def _attr(value):
    return escape(_ILLEGAL.sub("", str(value)), {'"': "&quot;"})


def column(index):
    """0 -> A, 25 -> Z, 26 -> AA."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def sheet_name(name):
    """Excel's rules: at most 31 characters, and none of []:*?/\\ ."""
    cleaned = re.sub(r"[\[\]:*?/\\]", " ", str(name)).strip() or "Sheet"
    return cleaned[:31]


def _cell(reference, value):
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        value = "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f'<c r="{reference}"><v>{value}</v></c>'
    return (
        f'<c r="{reference}" t="inlineStr">'
        f'<is><t xml:space="preserve">{_text(value)}</t></is></c>'
    )


def _sheet_xml(rows):
    out = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        f'<worksheet xmlns="{MAIN}">',
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>",
        "<sheetData>",
    ]
    for row_index, row in enumerate(rows, start=1):
        cells = "".join(
            _cell(f"{column(index)}{row_index}", value) for index, value in enumerate(row)
        )
        out.append(f'<row r="{row_index}">{cells}</row>')
    out.append("</sheetData></worksheet>")
    return "".join(out)


def build(sheets):
    """`sheets` is [(name, rows)] and `rows` is a list of lists. Returns the .xlsx bytes."""
    overrides, entries, parts = [], [], []
    for index, (name, rows) in enumerate(sheets, start=1):
        overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
            f'ContentType="{SHEET_CONTENT_TYPE}"/>'
        )
        entries.append(
            f'<sheet name="{_attr(sheet_name(name))}" sheetId="{index}" r:id="rId{index}"/>'
        )
        parts.append((f"xl/worksheets/sheet{index}.xml", _sheet_xml(rows)))
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets>' + "".join(entries) + "</sheets></workbook>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{index}" Type="{REL}/worksheet" '
            f'Target="worksheets/sheet{index}.xml"/>'
            for index in range(1, len(parts) + 1)
        )
        + "</Relationships>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES.format(sheets="".join(overrides)))
        archive.writestr("_rels/.rels", _ROOT_RELS)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        for path, xml in parts:
            archive.writestr(path, xml)
    return buffer.getvalue()
