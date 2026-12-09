"""Text that a spreadsheet reads as text, never as a formula.

A CSV cell starting with =, +, - or @ is a formula to Excel, LibreOffice and Sheets. File names,
account names and device names are chosen by people, so an export of them is an injection channel
into the machine of whoever opens it. Prefixing the cell with a single quote is the convention every
spreadsheet understands: the value stays visible, and it is not evaluated.

Every CSV export in the console goes through :func:`cell`, so a new export cannot forget it.
"""

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def cell(value):
    text = str(value if value is not None else "")
    return "'" + text if text.lstrip().startswith(FORMULA_PREFIXES) else text


def row(values):
    return [cell(value) for value in values]
