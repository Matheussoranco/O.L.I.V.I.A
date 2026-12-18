
from __future__ import annotations

import importlib
import importlib.util
import json
import math
import sys
from typing import Any

SCHEMA = "pdf_content_classifier_worker/1"
MAX_PAGE_ENTRIES = 50_000
MAX_OPERATOR_DETAIL_BYTES = 512


def _emit(payload: dict[str, Any]) -> None:
    raw = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    sys.stdout.buffer.write(raw + b"\n")
    sys.stdout.buffer.flush()


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "status": "UNAVAILABLE",
        "reason": reason,
        "classification": None,
        "confidence": None,
        "pages_needing_ocr": None,
    }


def _operator_detail(exc: BaseException) -> None:
    try:
        try:
            detail = str(exc)
        except BaseException:
            detail = "<unprintable exception>"
        text = f"{type(exc).__name__}: {detail}".encode(
            "utf-8",
            errors="replace",
        )[:MAX_OPERATOR_DETAIL_BYTES]
    except BaseException:
        text = b"unprintable classifier exception"
    try:
        sys.stderr.buffer.write(text)
        sys.stderr.buffer.flush()
    except BaseException:
        pass


def _normalize_result(classified: Any) -> dict[str, Any]:
    try:
        raw_pdf_type = classified.pdf_type
        raw_confidence = classified.confidence
        raw_pages = classified.pages_needing_ocr
    except BaseException as exc:
        _operator_detail(exc)
        return _unavailable("INVALID_CLASSIFIER_RESULT")

    if type(raw_pdf_type) is not str or not raw_pdf_type:
        return _unavailable("INVALID_CLASSIFIER_RESULT")
    if type(raw_confidence) not in (int, float):
        return _unavailable("INVALID_CLASSIFIER_RESULT")
    try:
        confidence = float(raw_confidence)
    except BaseException as exc:
        _operator_detail(exc)
        return _unavailable("INVALID_CLASSIFIER_RESULT")
    if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
        return _unavailable("INVALID_CLASSIFIER_RESULT")

    try:
        iterator = iter(raw_pages)
    except BaseException as exc:
        _operator_detail(exc)
        return _unavailable("INVALID_CLASSIFIER_RESULT")

    pages: list[int] = []
    seen: set[int] = set()
    try:
        for page in iterator:
            if len(pages) >= MAX_PAGE_ENTRIES:
                return _unavailable("INVALID_CLASSIFIER_RESULT")
            if type(page) is not int or page < 0:
                return _unavailable("INVALID_CLASSIFIER_RESULT")
            if page in seen:
                return _unavailable("INVALID_CLASSIFIER_RESULT")
            seen.add(page)
            pages.append(page)
    except BaseException as exc:
        _operator_detail(exc)
        return _unavailable("INVALID_CLASSIFIER_RESULT")

    pages.sort()
    classification = (
        "TEXT_AVAILABLE"
        if raw_pdf_type == "text_based" and not pages
        else "OCR_RECOMMENDED"
    )
    return {
        "schema": SCHEMA,
        "status": "CLASSIFIED",
        "reason": "CLASSIFIED",
        "classification": classification,
        "confidence": confidence,
        "pages_needing_ocr": pages,
    }


def main() -> int:
    try:
        pdf_inspector_spec = importlib.util.find_spec("pdf_inspector")
    except BaseException as exc:
        _operator_detail(exc)
        _emit(_unavailable("CLASSIFIER_ERROR"))
        return 0
    if pdf_inspector_spec is None:
        _emit(_unavailable("DEPENDENCY_ABSENT"))
        return 0

    try:
        pdf_inspector = importlib.import_module("pdf_inspector")
    except BaseException as exc:
        _operator_detail(exc)
        _emit(_unavailable("CLASSIFIER_ERROR"))
        return 0

    try:
        data = sys.stdin.buffer.read()
        classified = pdf_inspector.classify_pdf_bytes(data)
    except BaseException as exc:
        _operator_detail(exc)
        _emit(_unavailable("CLASSIFIER_ERROR"))
        return 0

    try:
        normalized = _normalize_result(classified)
    except BaseException as exc:
        _operator_detail(exc)
        normalized = _unavailable("INVALID_CLASSIFIER_RESULT")
    _emit(normalized)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
