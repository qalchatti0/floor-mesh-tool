"""accdb.py - open an ETABS Access export and return plain rows (port of backend/src/parser/accessReader.js).

The web app reads the file with mdb-reader (Node). Here: access-parser (pure Python, no Access driver).
It needs no Microsoft Access Database Engine and runs the same on Windows and Linux.
read_access_tables(data) -> {table name: [ {column: value} ]}; a missing table is an empty list.
"""
from __future__ import annotations

import io
import os
import tempfile

NEEDED_TABLES = [
    "Story Definitions",
    "Point Object Connectivity",
    "Floor Object Connectivity",
    "Wall Object Connectivity",
    "Column Object Connectivity",
    "Beam Object Connectivity",
    "Area Assignments - Section Properties",
    "Area Assignments - Summary",
    "Area Load Assignments - Uniform",
    "Slab Property Definitions",
    "Frame Assignments - Section Properties",
]


class BadFile(ValueError):
    pass


def _parser_class():
    try:
        from access_parser import access_parser as ap
    except ImportError as e:
        raise BadFile("the Access reader is not installed: run  pip install -r local/requirements.txt") from e

    class Parser(ap.AccessParser):
        def _parse_file_header(self, db_data):
            # A newer writer can put a second byte after the version number (0x0103): only the low byte is the version.
            head = ap.ACCESSHEADER.parse(db_data)
            v = head.jet_version & 0xFF
            if v == ap.VERSION_3:
                self.version, self.page_size = 3, ap.PAGE_SIZE_V3
            else:
                self.version, self.page_size = ap.ALL_VERSIONS.get(v, 2010), ap.PAGE_SIZE_V4

    return Parser


def read_access_tables(data: bytes) -> dict:
    if len(data) < 2048 or data[:4] != b"\x00\x01\x00\x00":
        raise BadFile("Not a readable Access (.accdb/.mdb) file")
    Parser = _parser_class()
    fd, path = tempfile.mkstemp(suffix=".accdb")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        try:
            db = Parser(path)
            out = {}
            for name in NEEDED_TABLES:
                out[name] = _rows(db, name) if name in db.catalog else []
            return out
        except BadFile:
            raise
        except Exception as e:          # noqa: BLE001 - the parser raises many kinds on a damaged file
            raise BadFile(f"Not a readable Access (.accdb/.mdb) file: {e}") from e
    finally:
        os.remove(path)


def _rows(db, name: str) -> list[dict]:
    t = db.parse_table(name)
    if not t:
        return []
    cols = list(t.keys())
    n = {len(t[c]) for c in cols}
    if len(n) != 1:
        raise BadFile(f'table "{name}" could not be read whole: its columns have {sorted(n)} rows')
    return [dict(zip(cols, v)) for v in zip(*[t[c] for c in cols])]
