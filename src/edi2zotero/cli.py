"""Command-line interface for edi2zotero.

Harvests a site's EDI data package DOIs from DataCite and keeps one Zotero
"Dataset" item per package on its newest revision. Dry-run by default.
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Optional

from edi2zotero import __version__
from edi2zotero.core import DEFAULT_AUDIT_PATH, Config, ZoteroDepsMissingError, load_config, run


def build_parser() -> argparse.ArgumentParser:
    """Build the argparse parser for the edi2zotero CLI."""
    parser = argparse.ArgumentParser(
        prog="edi2zotero",
        description=(
            "Harvest EDI data package citations (via DataCite) into Zotero as "
            "Dataset items, one per package on its newest revision. EDI wins for "
            "the fields it owns. Never deletes. Dry-run by default; pass --live to write."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", help="INI file with a [Zotero] section and an [EDI] section (see config.ini.example)")
    parser.add_argument("--library-id", help="Zotero library ID (overrides config)")
    parser.add_argument("--library-type", choices=["user", "group"], help="Zotero library type (overrides config)")
    parser.add_argument("--api-key", help="Zotero API key with write access (overrides config)")
    parser.add_argument("--scope", help="EDI scope to harvest, e.g. knb-lter-and (overrides config; required)")
    parser.add_argument(
        "--collection-name",
        help="Also keep every EDI Dataset in this top-level collection, created if missing "
        "(default: [EDI] collection_name; if unset, items go into the main library only)",
    )
    parser.add_argument(
        "--collection",
        help="Same, but by existing collection key (default: [EDI] collection_key; overrides a name)",
    )
    parser.add_argument(
        "--protect-note-prefix",
        help="Never touch an item with a child note starting with this text, e.g. one another "
        "tool manages (default: [EDI] protect_note_prefix; unset = no protection)",
    )
    parser.add_argument("--limit", type=int, help="Write at most this many items, for a cautious first live run")
    parser.add_argument("--live", action="store_true", help="Actually write to Zotero (default: dry run)")
    parser.add_argument("--audit-path", default=DEFAULT_AUDIT_PATH, help=f"Audit workbook path (default {DEFAULT_AUDIT_PATH})")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    return parser


def main(argv: Optional[list] = None) -> int:
    """CLI entry point. Returns a process exit code."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if not args.verbose:
        # pyzotero logs every request through httpx (httpx2 in newer releases).
        for name in ("httpx", "httpx2", "urllib3"):
            logging.getLogger(name).setLevel(logging.WARNING)

    try:
        file_cfg = load_config(args.config) if args.config else {}
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    library_id = args.library_id or file_cfg.get("library_id")
    library_type = args.library_type or file_cfg.get("library_type")
    api_key = args.api_key or file_cfg.get("api_key")
    scope = args.scope or file_cfg.get("scope")
    missing = [
        flag
        for flag, value in [
            ("--library-id", library_id),
            ("--library-type", library_type),
            ("--api-key", api_key),
            ("--scope", scope),
        ]
        if not value
    ]
    if missing:
        print(
            f"Missing required settings: {', '.join(missing)} (pass them directly, or use a --config file; "
            "see config.ini.example).",
            file=sys.stderr,
        )
        return 2

    cfg = Config(
        library_id=library_id,
        library_type=library_type,
        api_key=api_key,
        scope=scope,
        dry_run=not args.live,
        audit_path=args.audit_path,
        # A name given on the command line beats a key from the config file.
        collection_key=args.collection or (None if args.collection_name else file_cfg.get("collection_key")),
        collection_name=args.collection_name or file_cfg.get("collection_name"),
        limit=args.limit,
        protect_note_prefix=args.protect_note_prefix or file_cfg.get("protect_note_prefix"),
    )

    try:
        plan = run(cfg, progress_callback=print)
    except ZoteroDepsMissingError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 -- surfaced to the user, not swallowed
        print(f"error: edi2zotero failed: {exc}", file=sys.stderr)
        return 1

    return 1 if plan.counts().get("error") else 0


if __name__ == "__main__":
    sys.exit(main())
