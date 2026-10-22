"""CSV exports that are safe to open in a spreadsheet (internal #114). (Was
dashboard._SafeCsvWriter / _csv_writer.)"""
from __future__ import annotations

import csv
import io


class SafeCsvWriter:
    """csv.writer whose text cells can't run as spreadsheet formulas
    (internal #114): a cell starting with = + - @ tab or CR is prefixed with an
    apostrophe. Device labels come from the captive portal, where a kid
    types them, so an exported CSV otherwise let a kid plant a formula
    that runs when a parent opens the file."""

    _FORMULA_START = ("=", "+", "-", "@", "\t", "\r")

    def __init__(self, buf) -> None:
        self._writer = csv.writer(buf)

    def writerow(self, row) -> None:
        self._writer.writerow(
            ["'" + c if isinstance(c, str) and c.startswith(self._FORMULA_START) else c for c in row]
        )


def csv_writer(buf) -> SafeCsvWriter:
    return SafeCsvWriter(buf)


def csv_response_text(header: list[str], rows) -> str:
    buf = io.StringIO()
    writer = csv_writer(buf)
    writer.writerow(header)
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()
