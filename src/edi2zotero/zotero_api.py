"""
zotero_api.py

The Zotero Web API pieces edi2zotero needs: a client, one paginated scan of
the whole library, batched writes, a few comparison helpers and the audit
workbook sheets. Adapted from db2bibtex's zotero_sync module.
"""

from __future__ import annotations

import html
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

try:
    from pyzotero import zotero
except ImportError:  # pragma: no cover -- exercised via ZoteroDepsMissingError
    zotero = None

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font
except ImportError:  # pragma: no cover -- exercised via ZoteroDepsMissingError
    Workbook = None
    Font = None

log = logging.getLogger(__name__)

BATCH_SIZE = 50  # Zotero Web API maximum objects per write request
PAGE_SIZE = 100  # Zotero Web API maximum items per read request
PAGE_RETRIES = 5
RETRY_BASE_SEC = 5.0


class ZoteroDepsMissingError(RuntimeError):
    """Raised when pyzotero, requests or openpyxl is not importable."""


# ---------------------------------------------------------------------------
# Comparison helpers
# ---------------------------------------------------------------------------

def norm_text(value: Any) -> str:
    """Collapse whitespace so cosmetic differences don't count as changes."""
    return re.sub(r"\s+", " ", str(value or "")).strip()


def norm_doi(value: Any) -> str:
    """Lowercase a DOI and strip any resolver prefix ("https://doi.org/")."""
    doi = norm_text(value).lower()
    doi = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", doi)
    return re.sub(r"^doi:\s*", "", doi)


def doi_from_extra(extra: str) -> str:
    """DOI written as a "DOI: ..." line in Extra (types without a DOI field)."""
    m = re.search(r"^DOI:\s*(\S+)", extra or "", re.MULTILINE | re.IGNORECASE)
    return m.group(1) if m else ""


def item_doi(data: dict) -> str:
    """An item's DOI, from its DOI field or its Extra field."""
    return norm_doi(data.get("DOI") or doi_from_extra(data.get("extra", "")))


def creator_display_name(c: dict) -> str:
    """"First Last" for a two-field creator, the name for a single-field one."""
    name = (c.get("name") or "").strip()
    if name:
        return name
    first = (c.get("firstName") or "").strip()
    last = (c.get("lastName") or "").strip()
    return f"{first} {last}".strip() if first else last


def creators_key(creators: list) -> list:
    """Comparison key for a creator list: (type, "First Last") per creator,
    so "Smith, John" and a single-field "John Smith" compare equal."""
    return [(c.get("creatorType", "author"), norm_text(creator_display_name(c)).lower()) for c in creators]


def convert_type(old_data: dict, template: dict) -> dict:
    """Re-shape an item onto another item type's template, keeping every
    field the new type still has (the same rule as Zotero's own "Change
    Item Type")."""
    new_data = dict(template)
    for name, value in old_data.items():
        if name != "itemType" and name in new_data:
            new_data[name] = value
    for name in ("key", "version", "parentItem"):
        if name in old_data:
            new_data[name] = old_data[name]
    return new_data


def note_text(note_html: str) -> str:
    """A note's plain text: tags removed, entities decoded, whitespace collapsed."""
    return norm_text(html.unescape(re.sub(r"<[^>]+>", " ", note_html or "")))


# ---------------------------------------------------------------------------
# Client and library scan
# ---------------------------------------------------------------------------

def _require_zotero() -> None:
    if zotero is None:
        raise ZoteroDepsMissingError("pyzotero is required but is not importable. Install it with: pip install .")


def require_openpyxl() -> None:
    """Raise ZoteroDepsMissingError if openpyxl is missing."""
    if Workbook is None:
        raise ZoteroDepsMissingError(
            "openpyxl is required to write the audit workbook but is not importable. Install it with: pip install ."
        )


def get_client(library_id: str, library_type: str, api_key: str):
    """Build a pyzotero client."""
    _require_zotero()
    return zotero.Zotero(library_id, library_type, api_key)


@dataclass
class Library:
    """One scan of the Zotero library."""

    parents: dict = field(default_factory=dict)  # key -> item data
    # Parent key -> text of its first note that starts with the protect
    # prefix. Those items belong to another tool and are never touched.
    protected: dict = field(default_factory=dict)


def _fetch_page(zot, start: int, progress: Callable[[str], None]) -> list:
    """One page of items at an explicit offset, retried on failure.

    A full scan is many requests, and the Zotero API returns the odd
    transient 502/503; one of those must not throw the whole scan away.
    """
    for attempt in range(PAGE_RETRIES + 1):
        try:
            return zot.items(limit=PAGE_SIZE, start=start, sort="dateAdded", direction="asc")
        except Exception as exc:  # noqa: BLE001 -- retried, then re-raised
            if attempt == PAGE_RETRIES:
                raise
            wait = RETRY_BASE_SEC * 2**attempt
            progress(f"  Zotero request at offset {start} failed ({str(exc).strip().splitlines()[0][:80]}); retrying in {wait:.0f}s...")
            time.sleep(wait)
    return []  # pragma: no cover -- loop always returns or raises


def _paginate(zot, progress: Callable[[str], None]):
    """Yield every item, oldest first (so items added during the scan land
    at the end instead of shifting earlier pages)."""
    start = 0
    total = "?"
    pages = 0
    while True:
        page = _fetch_page(zot, start, progress)
        if start == 0:
            request = getattr(zot, "request", None)
            headers = getattr(request, "headers", None) or {}
            total = headers.get("Total-Results", "?") if hasattr(headers, "get") else "?"
        yield from page
        start += len(page)
        pages += 1
        if pages % 10 == 0:
            progress(f"  scanned {start} of {total} Zotero items...")
        if len(page) < PAGE_SIZE:
            return


def scan_library(
    zot, progress: Callable[[str], None] = lambda _msg: None, protect_note_prefix: Optional[str] = None
) -> Library:
    """Pull every item (parents and children) in one paginated scan.

    Args:
        zot: pyzotero client.
        progress: Progress callback.
        protect_note_prefix: Parents with a child note starting with this
            text are recorded in Library.protected.

    Children of trashed parents are still returned by the API, so a large
    trash makes this scan slower. They are ignored for matching.
    """
    lib = Library()
    prefix = norm_text(protect_note_prefix).lower() if protect_note_prefix else ""
    for item in _paginate(zot, progress):
        data = item["data"]
        item_type = data.get("itemType")
        if item_type == "note":
            parent = data.get("parentItem")
            if prefix and parent and parent not in lib.protected:
                text = note_text(data.get("note", ""))
                if text.lower().startswith(prefix):
                    lib.protected[parent] = text[:120]
        elif item_type not in ("attachment", "annotation"):
            lib.parents[data["key"]] = data
    return lib


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def post_items(zot, payload: list) -> "list[tuple[bool, str]]":
    """create_items() in batches; returns (ok, key-or-error) per object."""
    results = []
    for start in range(0, len(payload), BATCH_SIZE):
        chunk = payload[start : start + BATCH_SIZE]
        try:
            resp = zot.create_items(chunk)
        except Exception as exc:  # noqa: BLE001 -- whole batch failed; surfaced per item
            results.extend((False, str(exc)) for _ in chunk)
            continue
        successful = resp.get("successful", {}) or {}
        unchanged = resp.get("unchanged", {}) or {}
        failed = resp.get("failed", {}) or {}
        for i, obj in enumerate(chunk):
            idx = str(i)
            if idx in successful:
                results.append((True, successful[idx].get("key", obj.get("key", ""))))
            elif idx in unchanged:
                results.append((True, unchanged[idx] if isinstance(unchanged[idx], str) else obj.get("key", "")))
            else:
                err = failed.get(idx, {})
                results.append((False, f"{err.get('code', '')} {err.get('message', 'no result returned')}".strip()))
    return results


# ---------------------------------------------------------------------------
# Audit workbook
# ---------------------------------------------------------------------------

def new_workbook():
    """An empty openpyxl Workbook."""
    require_openpyxl()
    return Workbook()


def add_sheet(wb, title: str, headers: list, rows: list, widths: list, first: bool = False):
    """Add a sheet with a bold, frozen header row and set column widths."""
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.freeze_panes = "A2"
    for r in rows:
        ws.append(r)
    for i, width in enumerate(widths):
        ws.column_dimensions[chr(ord("A") + i)].width = width
    return ws
