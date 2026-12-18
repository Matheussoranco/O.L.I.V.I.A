#!/usr/bin/env python3
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

_THIS = Path(__file__).resolve()
_REPO_ROOT = _THIS.parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.adapters._common import (  # noqa: E402
    ensure_unique_citekey,
    write_passport,
    write_rejection_log,
    now_iso,
)

ADAPTER_NAME = "zotero.py"
ADAPTER_VERSION = "1.1.0"

ZOTERO_ITEM_TYPE_TO_VENUE_TYPE = {
    "journalArticle": "journal-article",
    "conferencePaper": "conference-paper",
    "book": "book",
    "bookSection": "chapter",
    "thesis": "dissertation",
    "preprint": "preprint",
    "report": "report",
    "dataset": "dataset",
}


def map_venue_type(item_type: str | None) -> tuple[str, str]:
    vt = ZOTERO_ITEM_TYPE_TO_VENUE_TYPE.get((item_type or "").strip())
    if vt is None:
        return "unknown", "unknown"
    return vt, "adapter_declared"

RE_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")
RE_STRIP_HTML = re.compile(r"<[^>]+>")

_SEASONAL_PREFIXES = re.compile(
    r"^\s*(?:"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?"
    r"|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
    r"|spring|summer|fall|autumn|winter"
    r")\b",
    re.IGNORECASE,
)


class _AuthorsResult(NamedTuple):
    authors: list[dict] | None
    had_blank_literal: bool


def extract_authors(creators: list[dict]) -> _AuthorsResult:
    out: list[dict] = []
    had_blank_literal = False
    for c in creators or []:
        if c.get("creatorType") != "author":
            continue
        if "name" in c:
            literal = c["name"].strip()
            if not literal:
                had_blank_literal = True
                continue
            out.append({"literal": literal})
            continue
        family = (c.get("lastName") or "").strip()
        given = (c.get("firstName") or "").strip()
        if not family:
            continue
        entry: dict[str, str] = {"family": family}
        if given:
            entry["given"] = given
        out.append(entry)
    return _AuthorsResult(authors=out if out else None, had_blank_literal=had_blank_literal)


def extract_year(date_val: str | dict | None) -> int | None:
    if not date_val:
        return None

    if isinstance(date_val, dict):
        parts = date_val.get("date-parts")
        if parts and isinstance(parts, list) and parts[0]:
            try:
                return int(parts[0][0])
            except (TypeError, ValueError):
                return None
        return None

    date_str = str(date_val).strip()
    if not date_str:
        return None

    if _SEASONAL_PREFIXES.match(date_str):
        return None

    m = RE_YEAR.search(date_str)
    if m:
        return int(m.group(1))
    return None


def strip_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    doi = doi.strip()
    for prefix in ("doi:", "DOI:", "https://doi.org/", "http://doi.org/"):
        if doi.lower().startswith(prefix.lower()):
            doi = doi[len(prefix):]
            break
    return doi.strip() or None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path, required=True, help="BBT JSON export file")
    ap.add_argument("--passport", type=Path, required=True)
    ap.add_argument("--rejection-log", dest="rejection_log", type=Path, required=True)
    args = ap.parse_args()

    try:
        raw = args.input.read_text(encoding="utf-8")
    except FileNotFoundError:
        print(f"ERROR: input not found: {args.input}", file=sys.stderr)
        return 1
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"ERROR: input is not valid JSON: {e}", file=sys.stderr)
        return 1
    if not isinstance(data, list):
        print(f"ERROR: expected top-level JSON array, got {type(data).__name__}", file=sys.stderr)
        return 1

    entries: list[dict] = []
    rejected: list[dict] = []
    seen_keys: set[str] = set()

    for item in data:
        citekey = item.get("citationKey") or ""
        item_id = str(item.get("itemID") or "").strip()
        zotero_key = str(item.get("key") or "").strip()
        source_key = item_id or citekey or "<unknown>"

        missing: list[str] = []

        if not citekey:
            missing.append("citation_key")

        title = (item.get("title") or "").strip()
        if not title:
            missing.append("title")

        authors_result = extract_authors(item.get("creators", []))
        if authors_result.authors is None:
            missing.append("authors")

        date_val = item.get("date") or item.get("issued")
        year = extract_year(date_val)
        if not year:
            missing.append("year")

        if not item_id and not zotero_key:
            missing.append("source_pointer")

        if missing:
            if missing == ["authors"] and not authors_result.had_blank_literal:
                reason = "authors_unparseable"
            elif missing == ["year"]:
                reason = "year_unparseable"
            else:
                reason = "missing_required_field"
            rejected.append({
                "source": source_key,
                "reason": reason,
                "raw": item,
                "missing_fields": missing,
            })
            continue

        final_key = ensure_unique_citekey(citekey, seen_keys)

        source_pointer = (
            f"zotero://select/items/0_{item_id}"
            if item_id
            else f"zotero://select/items/{zotero_key}"
        )

        venue = (
            item.get("publicationTitle")
            or item.get("proceedingsTitle")
            or item.get("bookTitle")
            or None
        )

        entry: dict = {
            "citation_key": final_key,
            "title": title,
            "authors": authors_result.authors,
            "year": year,
            "source_pointer": source_pointer,
            "obtained_via": "zotero-bbt-export",
            "obtained_at": now_iso(),
            "adapter_name": ADAPTER_NAME,
            "adapter_version": ADAPTER_VERSION,
        }
        if venue:
            entry["venue"] = venue
        venue_type, venue_type_provenance = map_venue_type(item.get("itemType"))
        entry["venue_type"] = venue_type
        entry["venue_type_provenance"] = venue_type_provenance
        doi = strip_doi(item.get("DOI"))
        if doi:
            entry["doi"] = doi
        tags = [t.get("tag") for t in item.get("tags", []) if t.get("tag")]
        if tags:
            entry["tags"] = tags
        abstract = item.get("abstractNote")
        if abstract:
            entry["abstract"] = abstract
        notes = item.get("notes") or []
        if notes:
            plain = "\n\n".join(
                RE_STRIP_HTML.sub("", n.get("note", ""))
                for n in notes
                if n.get("note")
            )
            if plain.strip():
                entry["user_notes"] = plain

        entries.append(entry)

    write_passport(args.passport, entries)
    write_rejection_log(
        args.rejection_log,
        adapter_name=ADAPTER_NAME,
        adapter_version=ADAPTER_VERSION,
        rejected=rejected,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
