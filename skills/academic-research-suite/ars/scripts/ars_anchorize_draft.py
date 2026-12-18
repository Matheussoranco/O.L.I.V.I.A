#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):  # pragma: no cover - direct CLI invocation
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts._block_parser import (
    BLOCK_ID_FORMAT,
    BlockParseError,
    ParsedDocument,
    atomic_write_bytes,
    base_draft_hash,
    parse_document,
)

_EXCERPT_MAX = 80
MANIFEST_FORMAT_VERSION = "1.0"


def _line_eol(text: str, span_start: int) -> str:
    nl = text.find("\n", span_start)
    if nl == -1:
        return "\n"
    return "\r\n" if nl > span_start and text[nl - 1] == "\r" else "\n"


def _anchorize(text: str) -> tuple[str, int]:
    parsed = parse_document(text)
    next_num = parsed.next_fresh_id_num()
    newly_labeled = 0
    pieces: list[str] = []
    pos = 0
    for block in parsed.blocks:
        start = block.full_start
        pieces.append(text[pos:start])
        if block.block_id is None:
            marker_id = BLOCK_ID_FORMAT.format(next_num)
            next_num += 1
            newly_labeled += 1
            pieces.append(f"<!--block:{marker_id}-->{_line_eol(text, block.span[0])}")
        pieces.append(text[start : block.span[1]])
        pos = block.span[1]
    pieces.append(text[pos:])
    return "".join(pieces), newly_labeled


def anchorize_text(text: str) -> str:
    return _anchorize(text)[0]


def build_manifest(anchored_raw: bytes, parsed: ParsedDocument) -> dict:
    blocks = []
    for block in parsed.blocks:
        excerpt = block.first_line
        if len(excerpt) > _EXCERPT_MAX:
            excerpt = excerpt[: _EXCERPT_MAX - 1] + "…"
        blocks.append(
            {
                "block_id": block.block_id,
                "old_hash": block.norm_hash,
                "first_line_excerpt": excerpt,
            }
        )
    return {
        "manifest_format_version": MANIFEST_FORMAT_VERSION,
        "base_draft_hash": base_draft_hash(anchored_raw),
        "blocks": blocks,
    }


def anchorize_file(draft_path: Path, manifest_path: Path) -> dict:
    raw = draft_path.read_bytes()
    text = raw.decode("utf-8")

    anchored, newly_labeled = _anchorize(text)
    changed = anchored != text
    anchored_raw = anchored.encode("utf-8")
    if changed:
        atomic_write_bytes(draft_path, anchored_raw)

    reparsed = parse_document(anchored)
    unlabeled = [b for b in reparsed.blocks if b.block_id is None]
    if unlabeled:  # pragma: no cover - self-check
        raise AssertionError("anchorize self-check failed: unlabeled block survived")

    manifest = build_manifest(anchored_raw, reparsed)
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    atomic_write_bytes(manifest_path, manifest_bytes)

    return {
        "changed": changed,
        "blocks_total": len(reparsed.blocks),
        "blocks_newly_labeled": newly_labeled,
        "manifest_path": str(manifest_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("draft", type=Path, help="markdown draft to anchorize (modified in place)")
    parser.add_argument(
        "--manifest-out",
        type=Path,
        default=None,
        help="block manifest output path (default: <draft>.block-manifest.json)",
    )
    args = parser.parse_args(argv)

    manifest_path = args.manifest_out or Path(str(args.draft) + ".block-manifest.json")
    try:
        summary = anchorize_file(args.draft, manifest_path)
    except BlockParseError as exc:
        print(f"REJECTED [{exc.kind}]: {exc}", file=sys.stderr)
        return 2

    print(
        "anchorize ok: {total} blocks ({new} newly labeled, {state}) -> manifest {mpath}".format(
            total=summary["blocks_total"],
            new=summary["blocks_newly_labeled"],
            state="file updated" if summary["changed"] else "already anchored",
            mpath=summary["manifest_path"],
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
