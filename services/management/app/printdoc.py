"""The page kit every FileGuard document is set in.

One place holds what the documents share: the Arabic type, the page furniture, the footer, the
rules and the colour handling. Each document then brings its own layout, because a register, a
single-page incident record and a weekly summary are not the same page and must not be forced into
one shape.

Nothing here draws a document. :mod:`gahar_doc`, :mod:`audit_doc` and the others do that, and each
of them calls ``css`` with its own accent so the family is recognisable without the reports looking
like one template refilled.
"""

from html import escape

FONT_BODY = '"Noto Naskh Arabic"'
FONT_HEAD = '"Noto Kufi Arabic"'
FONT_LATIN = '"Noto Sans Arabic"'

INK = "#1b1a1d"
MUTED = "#6d6a70"
RULE = "#e4dfe3"
SOFT = "#fbfafb"

MAGENTA = "#991a5f"  # the hospital's mark, used by the accreditation pack
TEAL = "#1a8c78"  # the audit register
SLATE = "#3f4a63"  # the incident record
PLUM = "#6b2d5b"  # the weekly report


def css(size="A4", accent=MAGENTA, footer="حزمة أدلة GAHAR  ·  مستشفى نيل الأمل", landscape=False):
    """The shared stylesheet, in the accent the document's own design calls for."""
    page = f"{size} landscape" if landscape else size
    return f"""
@page {{
  size: {page};
  margin: 16mm 14mm 18mm 14mm;
  @bottom-left {{
    content: "{footer}";
    font-family: {FONT_HEAD}; font-size: 7.5pt; color: #8b8790;
  }}
  @bottom-right {{
    content: counter(page) " من " counter(pages);
    font-family: {FONT_HEAD}; font-size: 7.5pt; color: #8b8790;
  }}
}}
@page cover {{ margin: 0; @bottom-left {{ content: "" }} @bottom-right {{ content: "" }} }}

html {{ font-family: {FONT_BODY}; color: {INK}; }}
body {{ margin: 0; direction: rtl; font-size: 10.5pt; line-height: 1.9; }}
h1, h2, h3, h4, .kufi {{ font-family: {FONT_HEAD}; font-weight: 500; line-height: 1.6; }}
.ltr {{ direction: ltr; unicode-bidi: isolate; text-align: left; }}
.num {{ font-variant-numeric: tabular-nums; direction: ltr; unicode-bidi: isolate; }}
.code {{ font-family: "DejaVu Sans Mono", monospace; font-size: 8pt; direction: ltr;
         unicode-bidi: isolate; }}
.page {{ page-break-after: always; }}
.page:last-child {{ page-break-after: auto; }}

.cover {{ page: cover; position: relative; }}
.cover .band {{ background: {accent}; color: #fff; padding: 22mm 18mm 12mm 18mm; }}
.cover .brand {{ font-family: {FONT_HEAD}; font-size: 9.5pt; opacity: .9 }}
.cover h1 {{ font-size: 25pt; margin: 8mm 0 2mm 0; font-weight: 600; }}
.cover .sub {{ font-size: 11.5pt; opacity: .95 }}
.cover .body {{ padding: 12mm 18mm 0 18mm }}
.cover .tiles {{ display: flex; gap: 5mm; margin-bottom: 8mm }}
.cover .tiles > div {{ flex: 1; border: 1px solid {RULE}; border-radius: 2.5mm; padding: 4.5mm }}
.cover .tiles .k {{ font-size: 8.5pt; color: {MUTED}; font-family: {FONT_HEAD} }}
.cover .tiles .v {{ font-size: 14pt; margin-top: 1mm }}
.cover .note {{ background: {SOFT}; border-right: 1.2mm solid {accent}; padding: 5mm 6mm;
                font-size: 9.8pt }}
.cover .note b {{ font-family: {FONT_HEAD}; font-weight: 500 }}
.cover .foot {{ position: absolute; left: 18mm; right: 18mm; bottom: 16mm; padding-top: 3mm;
                border-top: 1px solid {RULE}; font-size: 8.5pt; color: {MUTED} }}

.head {{ border-bottom: 1px solid {RULE}; padding-bottom: 3.5mm; margin-bottom: 5mm }}
.chip {{ display: inline-block; background: {accent}; color: #fff; font-family: {FONT_HEAD};
         font-size: 8.5pt; padding: 1mm 3mm; border-radius: 1.5mm; direction: ltr }}
.head h2 {{ font-size: 15pt; margin: 3mm 0 1mm 0; font-weight: 600 }}
.head .ref {{ font-size: 8.5pt; color: {MUTED}; font-family: {FONT_HEAD} }}

.lead {{ font-size: 10pt; color: #333136; margin: 0 0 4mm 0; line-height: 1.85 }}

.strip {{ display: flex; gap: 2.5mm; margin-bottom: 5mm }}
.strip .cell {{ flex: 1; background: {SOFT}; border-radius: 2mm; padding: 3.5mm 3mm;
                text-align: center }}
.strip .cell .v {{ font-family: {FONT_HEAD}; font-size: 17pt; color: {accent}; line-height: 1.2 }}
.strip .cell .k {{ font-size: 8pt; color: #514e56; margin-top: 1.5mm }}

table {{ width: 100%; border-collapse: collapse; font-size: 9pt }}
thead th {{ font-family: {FONT_HEAD}; font-weight: 500; font-size: 8pt; color: #fff;
            background: {accent}; padding: 1.8mm 2mm; text-align: right }}
tbody td {{ padding: 1.5mm 2mm; border-bottom: 1px solid #eceaee; vertical-align: top }}
tbody tr:nth-child(even) td {{ background: {SOFT} }}
td.n, th.n {{ text-align: left }}
.bar {{ height: 1.8mm; background: {SOFT}; border-radius: 1mm; margin-top: 1mm }}
.bar span {{ display: block; height: 1.8mm; background: {accent}; border-radius: 1mm }}
.empty {{ border: 1px dashed #d9d4da; border-radius: 2mm; padding: 6mm; text-align: center;
          color: {MUTED}; font-size: 9.5pt }}
.tbl-title {{ font-family: {FONT_HEAD}; font-size: 9.5pt; color: #514e56; margin: 0 0 2mm 0 }}

.cols {{ display: flex; gap: 6mm }}
.cols > div {{ flex: 1 }}
.day {{ background: {SOFT}; border-right: 1mm solid {accent}; padding: 1.5mm 3mm; margin: 4mm 0 2mm 0;
        font-family: {FONT_HEAD}; font-size: 9.5pt }}
.day span {{ color: {MUTED}; font-size: 8.5pt }}
"""


class Raw(str):
    """Markup a document has already built and wants printed as markup, not as text."""


def raw(markup):
    return Raw(markup)


def esc(value):
    return escape(str(value if value is not None else ""))


def is_number(value):
    text = str(value).replace(",", "").strip()
    return bool(text) and text.replace(".", "", 1).isdigit()


def latin(value):
    """Text that is not Arabic keeps its own direction, so a number inside an English phrase stays
    where the phrase put it instead of being pushed to the other end of the line."""
    text = str(value if value is not None else "")
    if all(ord(character) < 128 for character in text):
        return Raw(f"<span class='ltr' style='display:inline-block'>{esc(text)}</span>")
    return esc(text)


def num(value):
    if not is_number(value):
        return esc(value)
    return f'<span class="num">{esc(value)}</span>'


def strip(metrics, accent=None):
    """A row of big numbers with a caption each."""
    cells = "".join(
        f"<div class='cell'><div class='v'>{num(value)}</div><div class='k'>{esc(label)}</div></div>"
        for label, value in metrics
    )
    return f"<div class='strip'>{cells}</div>"


def tiles(metrics):
    cells = "".join(
        f"<div><div class='k'>{esc(label)}</div><div class='v'>{num(value)}</div></div>"
        for label, value in metrics
    )
    return f"<div class='tiles'>{cells}</div>"


def table(headings, rows, widths=None, numeric=(), bars=None, title=None):
    """A table with the kit's furniture. ``numeric`` names the columns to align left."""
    head = "".join(
        f"<th class='{'n' if index in numeric else ''}'>{esc(heading)}</th>"
        for index, heading in enumerate(headings)
    )
    colgroup = ""
    if widths:
        colgroup = "<colgroup>" + "".join(f"<col style='width:{w}'>" for w in widths) + "</colgroup>"
    if not rows:
        body = (
            f"<tr><td colspan='{len(headings)}' class='empty'>لا توجد سجلات في هذه الفترة.</td></tr>"
        )
    else:
        peak = 0
        if bars is not None:
            values = [int(str(row[bars]).replace(",", "")) for row in rows if is_number(row[bars])]
            peak = max(values) if values else 0
        cells = []
        for row in rows:
            parts = []
            for index, value in enumerate(row):
                klass = "n" if index in numeric or is_number(value) else ""
                inner = str(value) if isinstance(value, Raw) else num(value)
                if bars is not None and index == bars and peak:
                    share = max(4, int(100 * int(str(value).replace(",", "")) / peak))
                    inner += f"<div class='bar'><span style='width:{share}%'></span></div>"
                parts.append(f"<td class='{klass}'>{inner}</td>")
            cells.append("<tr>" + "".join(parts) + "</tr>")
        body = "".join(cells)
    caption = f"<p class='tbl-title'>{esc(title)}</p>" if title else ""
    return f"{caption}<table>{colgroup}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def document(title, body, stylesheet, lang="ar"):
    return f"""<!DOCTYPE html>
<html lang="{lang}" dir="rtl"><head><meta charset="utf-8">
<title>{esc(title)}</title><style>{stylesheet}</style></head>
<body>{body}</body></html>"""


def build_pdf(page):
    """Print an HTML document to PDF bytes, with the same clear error the pack gives."""
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:  # pragma: no cover - depends on the machine
        raise RuntimeError(
            "Printing a report needs WeasyPrint with Pango and the Noto Arabic fonts. The Docker "
            "console image has both; a native Windows console needs the GTK runtime. "
            f"({exc})"
        ) from exc
    return HTML(string=page).write_pdf()
