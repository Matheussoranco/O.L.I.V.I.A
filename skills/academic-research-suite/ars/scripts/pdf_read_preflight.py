
from __future__ import annotations

import argparse
import errno
import io
import json
import logging
import math
import os
import re
import secrets
import signal
import stat
import subprocess
import sys
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from audit_snapshot import sha256_hex
except ImportError:  # pragma: no cover - dual-path import (verify_submission_package precedent)
    from scripts.audit_snapshot import sha256_hex

try:
    import pypdf
except ImportError:
    pypdf = None

TOOL_VERSION = "pdf_read_preflight/1.0.0"
CONTENT_TOOL_VERSION = "pdf_read_preflight/1.1.0"
SCHEMA = "pdf_read_preflight/1"
CONTENT_SCHEMA = "pdf_content_classification/1"
WORKER_SCHEMA = "pdf_content_classifier_worker/1"
DIAGNOSTIC_SCHEMA = "pdf_content_classifier_diagnostic/1"

CLASSIFIER_WORKER = Path(__file__).with_name("pdf_content_classifier_worker.py")
CLASSIFIER_TIMEOUT_SECONDS = 5.0
CLASSIFIER_TEARDOWN_GRACE_SECONDS = 0.2
CLASSIFIER_STDOUT_LIMIT = 8_192
CLASSIFIER_STDERR_LIMIT = 4_096
CLASSIFIER_OPERATOR_DETAIL_LIMIT = 512
CLASSIFIER_MAX_PAGE_ENTRIES = 50_000

NODE_BUDGET = 50_000

PASS, FAIL, UNAVAILABLE = "PASS", "FAIL", "UNAVAILABLE"


class _WarningCollector(logging.Handler):

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


class _TreeProblem(Exception):
    pass


class _ClassifierProtocolError(Exception):
    pass


class _CappedPipeReader:

    def __init__(self, stream: Any, limit: int):
        self.stream = stream
        self.limit = limit
        self.buffer = bytearray()
        self.total = 0
        self.exceeded = threading.Event()
        self.done = threading.Event()
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            read_chunk = getattr(self.stream, "read1", self.stream.read)
            while True:
                chunk = read_chunk(4_096)
                if not chunk:
                    return
                self.total += len(chunk)
                remaining = self.limit + 1 - len(self.buffer)
                if remaining > 0:
                    self.buffer.extend(chunk[:remaining])
                if self.total > self.limit:
                    self.exceeded.set()
                    return
        except BaseException as exc:  # pragma: no cover - OS pipe failure
            self.error = exc
        finally:
            self.done.set()

    def join(self, timeout: float = 1.0) -> bool:
        self.thread.join(timeout)
        return not self.thread.is_alive()


class _InputWriter:

    def __init__(self, stream: Any, data: bytes):
        self.stream = stream
        self.data = data
        self.bytes_written = 0
        self.completed = False
        self.error: BaseException | None = None
        self.unexpected_error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            view = memoryview(self.data)
            while self.bytes_written < len(view):
                written = self.stream.write(view[self.bytes_written :])
                if not isinstance(written, int) or written <= 0:
                    raise OSError("worker stdin made no forward progress")
                self.bytes_written += written
            self.stream.flush()
            self.completed = True
        except (BrokenPipeError, OSError) as exc:
            self.error = exc
        except BaseException as exc:  # pragma: no cover - unexpected stream failure
            self.error = exc
            self.unexpected_error = exc
        finally:
            try:
                self.stream.close()
            except OSError:
                pass

    def join(self, timeout: float = 1.0) -> bool:
        self.thread.join(timeout)
        return not self.thread.is_alive()


def _content_state(
    *,
    requested: bool,
    status: str,
    reason: str,
    classification: str | None = None,
    confidence: float | None = None,
    pages_needing_ocr: list[int] | None = None,
) -> dict[str, Any]:
    return {
        "schema": CONTENT_SCHEMA,
        "requested": requested,
        "status": status,
        "reason": reason,
        "classification": classification,
        "confidence": confidence,
        "pages_needing_ocr": pages_needing_ocr,
    }


def _unavailable_content(reason: str) -> dict[str, Any]:
    return _content_state(requested=True, status="UNAVAILABLE", reason=reason)


def _strict_json_object(raw: bytes) -> dict[str, Any]:
    def reject_constant(value: str) -> Any:
        raise ValueError(f"non-finite JSON constant {value}")

    def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise _ClassifierProtocolError("worker result has duplicate keys")
            result[key] = value
        return result

    value = json.loads(
        raw.decode("utf-8", errors="strict"),
        parse_constant=reject_constant,
        object_pairs_hook=reject_duplicate_keys,
    )
    if not isinstance(value, dict):
        raise _ClassifierProtocolError("worker result is not an object")
    return value


def _validate_worker_result(payload: dict[str, Any], page_count: int) -> dict[str, Any]:
    expected = {
        "schema",
        "status",
        "reason",
        "classification",
        "confidence",
        "pages_needing_ocr",
    }
    if set(payload) != expected or payload.get("schema") != WORKER_SCHEMA:
        raise _ClassifierProtocolError("worker result has unknown or missing fields")

    status = payload.get("status")
    reason = payload.get("reason")
    classification = payload.get("classification")
    confidence = payload.get("confidence")
    pages = payload.get("pages_needing_ocr")

    if not isinstance(status, str):
        raise _ClassifierProtocolError("worker status is not a string")

    if status == "UNAVAILABLE":
        if not isinstance(reason, str) or reason not in {
            "DEPENDENCY_ABSENT",
            "CLASSIFIER_ERROR",
            "INVALID_CLASSIFIER_RESULT",
        }:
            raise _ClassifierProtocolError("unknown unavailable reason")
        if classification is not None or confidence is not None or pages is not None:
            raise _ClassifierProtocolError("unavailable worker result carries values")
        return _unavailable_content(reason)

    if status != "CLASSIFIED" or not isinstance(reason, str) or reason != "CLASSIFIED":
        raise _ClassifierProtocolError("invalid worker state transition")
    if not isinstance(classification, str) or classification not in {
        "TEXT_AVAILABLE",
        "OCR_RECOMMENDED",
    }:
        raise _ClassifierProtocolError("unknown classification")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise _ClassifierProtocolError("confidence is not finite and bounded")
    try:
        normalized_confidence = float(confidence)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _ClassifierProtocolError(
            "confidence is not finite and bounded"
        ) from exc
    if (
        not math.isfinite(normalized_confidence)
        or not 0.0 <= normalized_confidence <= 1.0
    ):
        raise _ClassifierProtocolError("confidence is not finite and bounded")
    if not isinstance(pages, list) or len(pages) > CLASSIFIER_MAX_PAGE_ENTRIES:
        raise _ClassifierProtocolError("OCR page list is not bounded")
    if any(isinstance(page, bool) or not isinstance(page, int) for page in pages):
        raise _ClassifierProtocolError("OCR page is not an integer")
    if pages != sorted(set(pages)):
        raise _ClassifierProtocolError("OCR pages are not sorted and unique")
    if any(page < 0 or page >= page_count for page in pages):
        raise _ClassifierProtocolError("OCR page is outside the structural page count")
    if classification == "TEXT_AVAILABLE" and pages:
        raise _ClassifierProtocolError("text-available result carries OCR pages")

    return _content_state(
        requested=True,
        status="CLASSIFIED",
        reason="CLASSIFIED",
        classification=classification,
        confidence=normalized_confidence,
        pages_needing_ocr=pages,
    )


def _bounded_operator_detail(raw: bytes) -> str:
    return raw[:CLASSIFIER_OPERATOR_DETAIL_LIMIT].decode("utf-8", errors="ignore")


def _diagnostic(
    reason: str,
    *,
    detail: bytes = b"",
    stdout_bytes: int = 0,
    stderr_bytes: int = 0,
) -> dict[str, Any]:
    return {
        "schema": DIAGNOSTIC_SCHEMA,
        "reason": reason,
        "untrusted_detail": _bounded_operator_detail(detail),
        "stdout_bytes_observed": stdout_bytes,
        "stderr_bytes_observed": stderr_bytes,
    }


def _kill_worker(proc: subprocess.Popen[bytes]) -> None:
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover - exercised on Windows CI only
            proc.kill()
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def _teardown_worker(
    proc: subprocess.Popen[bytes],
    *,
    stdout_reader: _CappedPipeReader | None = None,
    stderr_reader: _CappedPipeReader | None = None,
    input_writer: _InputWriter | None = None,
) -> None:
    deadline = time.monotonic() + CLASSIFIER_TEARDOWN_GRACE_SECONDS

    def remaining() -> float:
        return max(0.0, deadline - time.monotonic())

    _kill_worker(proc)
    try:
        proc.wait(timeout=remaining())
    except (OSError, subprocess.TimeoutExpired):
        _kill_worker(proc)
    for helper in (input_writer, stdout_reader, stderr_reader):
        if helper is not None:
            helper.join(remaining())


def _run_content_classifier(
    data: bytes,
    *,
    page_count: int,
    worker_path: Path = CLASSIFIER_WORKER,
    timeout: float = CLASSIFIER_TIMEOUT_SECONDS,
    worker_env: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    command = [sys.executable, str(worker_path)]
    stdout_reader: _CappedPipeReader | None = None
    stderr_reader: _CappedPipeReader | None = None
    input_writer: _InputWriter | None = None
    try:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            env=worker_env,
            start_new_session=(os.name == "posix"),
        )
    except OSError as exc:
        reason = "WORKER_LAUNCH_ERROR"
        detail = f"{type(exc).__name__}: {exc}".encode("utf-8", errors="replace")
        return _unavailable_content(reason), _diagnostic(reason, detail=detail)

    try:
        deadline = time.monotonic() + timeout

        def remaining() -> float:
            return max(0.0, deadline - time.monotonic())

        if proc.stdin is None or proc.stdout is None or proc.stderr is None:  # pragma: no cover
            reason = "WORKER_IO_ERROR"
            return _unavailable_content(reason), _diagnostic(reason)

        try:
            stdout_reader = _CappedPipeReader(proc.stdout, CLASSIFIER_STDOUT_LIMIT)
            stderr_reader = _CappedPipeReader(proc.stderr, CLASSIFIER_STDERR_LIMIT)
            input_writer = _InputWriter(proc.stdin, data)
        except Exception as exc:
            reason = "WORKER_IO_ERROR"
            detail = f"{type(exc).__name__}: {exc}".encode("utf-8", errors="replace")
            return _unavailable_content(reason), _diagnostic(reason, detail=detail)

        forced_reason: str | None = None

        returncode: int | None = None
        while True:
            returncode = proc.poll()
            observed_at = time.monotonic()
            if observed_at >= deadline:
                forced_reason = "WORKER_TIMEOUT"
                break
            if returncode is not None:
                break
            if stdout_reader.exceeded.is_set():
                forced_reason = "WORKER_STDOUT_LIMIT"
                break
            if stderr_reader.exceeded.is_set():
                forced_reason = "WORKER_STDERR_LIMIT"
                break
            time.sleep(0.005)

        _kill_worker(proc)
        if returncode is None and remaining() > 0:
            try:
                returncode = proc.wait(timeout=remaining())
            except subprocess.TimeoutExpired:
                if forced_reason is None:
                    forced_reason = "WORKER_TIMEOUT"

        stdout_closed = stdout_reader.join(remaining())
        stderr_closed = stderr_reader.join(remaining())
        input_closed = input_writer.join(remaining())
        io_closed = stdout_closed and stderr_closed and input_closed
        stdout = bytes(stdout_reader.buffer)
        stderr = bytes(stderr_reader.buffer)

        if stdout_reader.exceeded.is_set():
            forced_reason = "WORKER_STDOUT_LIMIT"
        elif stderr_reader.exceeded.is_set():
            forced_reason = "WORKER_STDERR_LIMIT"
        elif forced_reason is None:
            if (
                not io_closed
                or stdout_reader.error
                or stderr_reader.error
                or input_writer.unexpected_error
            ):
                forced_reason = "WORKER_IO_ERROR"

        if forced_reason is not None:
            return _unavailable_content(forced_reason), _diagnostic(
                forced_reason,
                detail=stderr,
                stdout_bytes=stdout_reader.total,
                stderr_bytes=stderr_reader.total,
            )
        if returncode is None:
            reason = "WORKER_TIMEOUT"
            return _unavailable_content(reason), _diagnostic(
                reason,
                detail=stderr,
                stdout_bytes=stdout_reader.total,
                stderr_bytes=stderr_reader.total,
            )
        if returncode < 0:
            reason = "WORKER_SIGNAL"
            return _unavailable_content(reason), _diagnostic(
                reason,
                detail=f"signal={-returncode}; ".encode("ascii") + stderr,
                stdout_bytes=stdout_reader.total,
                stderr_bytes=stderr_reader.total,
            )
        if returncode != 0:
            reason = "WORKER_NONZERO_EXIT"
            return _unavailable_content(reason), _diagnostic(
                reason,
                detail=f"exit={returncode}; ".encode("ascii") + stderr,
                stdout_bytes=stdout_reader.total,
                stderr_bytes=stderr_reader.total,
            )

        try:
            payload = _strict_json_object(stdout)
        except (UnicodeError, ValueError, RecursionError, _ClassifierProtocolError):
            reason = "WORKER_MALFORMED_OUTPUT"
            return _unavailable_content(reason), _diagnostic(
                reason,
                detail=stderr,
                stdout_bytes=stdout_reader.total,
                stderr_bytes=stderr_reader.total,
            )
        try:
            state = _validate_worker_result(payload, page_count)
        except _ClassifierProtocolError:
            reason = "WORKER_INVALID_OUTPUT"
            return _unavailable_content(reason), _diagnostic(
                reason,
                detail=stderr,
                stdout_bytes=stdout_reader.total,
                stderr_bytes=stderr_reader.total,
            )
        if state["status"] == "CLASSIFIED" and not input_writer.completed:
            reason = "WORKER_IO_ERROR"
            return _unavailable_content(reason), _diagnostic(
                reason,
                detail=stderr,
                stdout_bytes=stdout_reader.total,
                stderr_bytes=stderr_reader.total,
            )
        return state, _diagnostic(
            state["reason"],
            detail=stderr,
            stdout_bytes=stdout_reader.total,
            stderr_bytes=stderr_reader.total,
        )
    finally:
        _teardown_worker(
            proc,
            stdout_reader=stdout_reader,
            stderr_reader=stderr_reader,
            input_writer=input_writer,
        )


def _resolved_cli_path(path: str | os.PathLike[str]) -> Path:
    return Path(path).resolve(strict=False)


def _canonical_cli_path_key(path: str | os.PathLike[str]) -> str:
    absolute = os.path.abspath(os.fspath(path))
    return unicodedata.normalize("NFC", absolute).casefold()


def _existing_paths_share_inode_or_error(
    parser: argparse.ArgumentParser,
    left: str | os.PathLike[str],
    right: str | os.PathLike[str],
) -> bool:
    try:
        return os.path.samefile(left, right)
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return False
        parser.error(f"cannot safely compare CLI paths: {exc}")


def _reject_cli_write_aliases(
    parser: argparse.ArgumentParser,
    *,
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str] | None,
    diagnostic_path: str | os.PathLike[str] | None,
) -> None:
    if output_path is None and diagnostic_path is None:
        return

    write_paths = [
        path for path in (output_path, diagnostic_path) if path is not None
    ]
    try:
        resolved_writes = {path: _resolved_cli_path(path) for path in write_paths}
    except (OSError, RuntimeError) as exc:
        parser.error(f"cannot safely resolve CLI write paths: {exc}")

    try:
        resolved_input: Path | None = _resolved_cli_path(input_path)
    except (OSError, RuntimeError):
        resolved_input = None

    input_lexical_key = _canonical_cli_path_key(input_path)
    input_resolved_key = (
        _canonical_cli_path_key(resolved_input) if resolved_input is not None else None
    )

    for label, path in (
        ("--output", output_path),
        ("--classifier-diagnostics", diagnostic_path),
    ):
        if path is None:
            continue
        resolved = resolved_writes[path]
        if (
            _canonical_cli_path_key(path) == input_lexical_key
            or (
                input_resolved_key is not None
                and _canonical_cli_path_key(resolved) == input_resolved_key
            )
            or (
                resolved_input is not None
                and _existing_paths_share_inode_or_error(parser, path, input_path)
            )
        ):
            parser.error(f"{label} must not alias the input PDF")

    if output_path is not None and diagnostic_path is not None:
        if (
            _canonical_cli_path_key(output_path)
            == _canonical_cli_path_key(diagnostic_path)
            or _canonical_cli_path_key(resolved_writes[output_path])
            == _canonical_cli_path_key(resolved_writes[diagnostic_path])
            or _existing_paths_share_inode_or_error(
                parser, output_path, diagnostic_path
            )
        ):
            parser.error("--output and --classifier-diagnostics must not alias")


def _require_open_inode_at(
    opened: os.stat_result,
    directory_fd: int,
    name: str,
    *,
    require_directory: bool = False,
) -> None:
    current = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    expected_kind = stat.S_ISDIR if require_directory else stat.S_ISREG
    if (
        (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)
        or not expected_kind(current.st_mode)
    ):
        raise OSError(errno.ESTALE, "anchored staging inode changed")


class _BoundSidecarOutput:

    _STAGE_PREFIX = ".ars-pdf-stage-"
    _STAGE_FILE = "payload"

    def __init__(self, path: Path):
        self.target_name = path.name
        self.parent_fd = -1
        self.parent_identity: os.stat_result | None = None
        self.stage_dir_name: str | None = None
        self.stage_dir_fd = -1
        self.stage_identity: os.stat_result | None = None
        self.stage_file_fd = -1

    @classmethod
    def bind(cls, path: Path) -> _BoundSidecarOutput:
        bound = cls(path)
        try:
            if os.name != "posix":
                raise OSError(
                    errno.ENOTSUP,
                    "anchored sidecar output requires POSIX dirfd operations",
                )
            if not bound.target_name or bound.target_name in {".", ".."}:
                raise OSError(errno.EINVAL, "sidecar output needs a file basename")
            resolved_parent = _resolved_cli_path(path.parent)
            bound.parent_fd = os.open(
                resolved_parent,
                os.O_RDONLY
                | getattr(os, "O_DIRECTORY", 0)
                | getattr(os, "O_NOFOLLOW", 0),
            )
            bound.parent_identity = os.fstat(bound.parent_fd)
            if not stat.S_ISDIR(bound.parent_identity.st_mode):
                raise OSError(errno.ENOTDIR, "sidecar output parent is not a directory")

            for _attempt in range(128):
                candidate = cls._STAGE_PREFIX + secrets.token_hex(8)
                try:
                    os.mkdir(candidate, 0o700, dir_fd=bound.parent_fd)
                except FileExistsError:
                    continue
                bound.stage_dir_name = candidate
                break
            else:  # pragma: no cover - 128 random collisions are not plausible
                raise OSError(errno.EEXIST, "cannot allocate private staging directory")

            bound.stage_dir_fd = os.open(
                bound.stage_dir_name,
                os.O_RDONLY
                | getattr(os, "O_DIRECTORY", 0)
                | getattr(os, "O_NOFOLLOW", 0),
                dir_fd=bound.parent_fd,
            )
            os.fchmod(bound.stage_dir_fd, 0o700)
            bound.stage_identity = os.fstat(bound.stage_dir_fd)
            _require_open_inode_at(
                bound.stage_identity,
                bound.parent_fd,
                bound.stage_dir_name,
                require_directory=True,
            )
            return bound
        except BaseException:
            bound.cleanup(suppress_errors=True)
            raise

    def publish(self, raw: bytes) -> None:
        if (
            self.parent_fd < 0
            or self.parent_identity is None
            or self.stage_dir_fd < 0
            or self.stage_identity is None
            or self.stage_dir_name is None
        ):
            raise OSError(errno.EBADF, "sidecar output binding is incomplete")

        current_parent = os.fstat(self.parent_fd)
        if (current_parent.st_dev, current_parent.st_ino) != (
            self.parent_identity.st_dev,
            self.parent_identity.st_ino,
        ):  # pragma: no cover
            raise OSError(errno.ESTALE, "sidecar output parent identity changed")
        _require_open_inode_at(
            self.stage_identity,
            self.parent_fd,
            self.stage_dir_name,
            require_directory=True,
        )

        self.stage_file_fd = os.open(
            self._STAGE_FILE,
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0),
            0o600,
            dir_fd=self.stage_dir_fd,
        )
        opened = os.fstat(self.stage_file_fd)
        offset = 0
        while offset < len(raw):
            written = os.write(self.stage_file_fd, raw[offset:])
            if written <= 0:  # pragma: no cover - defensive OS contract check
                raise OSError(errno.EIO, "sidecar staging write made no progress")
            offset += written
        os.fsync(self.stage_file_fd)

        _require_open_inode_at(opened, self.stage_dir_fd, self._STAGE_FILE)
        os.replace(
            self._STAGE_FILE,
            self.target_name,
            src_dir_fd=self.stage_dir_fd,
            dst_dir_fd=self.parent_fd,
        )
        installed = os.stat(
            self.target_name,
            dir_fd=self.parent_fd,
            follow_symlinks=False,
        )
        if (opened.st_dev, opened.st_ino) != (installed.st_dev, installed.st_ino):
            try:
                current = os.stat(
                    self.target_name,
                    dir_fd=self.parent_fd,
                    follow_symlinks=False,
                )
                if (current.st_dev, current.st_ino) == (
                    installed.st_dev,
                    installed.st_ino,
                ):
                    os.unlink(self.target_name, dir_fd=self.parent_fd)
                    os.fsync(self.parent_fd)
            except FileNotFoundError:
                pass
            raise OSError(errno.ESTALE, "published sidecar inode changed")
        os.fsync(self.parent_fd)

    def cleanup(self, *, suppress_errors: bool) -> OSError | None:
        first_error: OSError | None = None

        def record(action) -> None:
            nonlocal first_error
            try:
                action()
            except FileNotFoundError:
                pass
            except OSError as exc:
                if first_error is None:
                    first_error = exc

        if self.stage_file_fd >= 0:
            fd = self.stage_file_fd
            self.stage_file_fd = -1
            record(lambda: os.close(fd))
        if self.stage_dir_fd >= 0:
            record(
                lambda: os.unlink(
                    self._STAGE_FILE,
                    dir_fd=self.stage_dir_fd,
                )
            )
            fd = self.stage_dir_fd
            self.stage_dir_fd = -1
            record(lambda: os.close(fd))
        if self.stage_dir_name is not None and self.parent_fd >= 0:
            name = self.stage_dir_name
            self.stage_dir_name = None
            record(lambda: os.rmdir(name, dir_fd=self.parent_fd))
        if self.parent_fd >= 0:
            fd = self.parent_fd
            self.parent_fd = -1
            record(lambda: os.close(fd))
        return None if suppress_errors else first_error


def _write_local_diagnostic(path: Path, payload: dict[str, Any]) -> None:
    if os.name != "posix" or not callable(getattr(os, "fchmod", None)):
        raise OSError("private classifier diagnostics require POSIX fchmod")
    raw = (
        json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False, sort_keys=True)
        + "\n"
    ).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        offset = 0
        while offset < len(raw):
            offset += os.write(fd, raw[offset:])
        os.fsync(fd)
    finally:
        os.close(fd)


class _BoundDiagnosticOutput:

    def __init__(self, path: Path):
        self.target_name = path.name
        self.parent_fd = -1
        self.parent_identity: os.stat_result | None = None

    @classmethod
    def bind(cls, path: Path) -> _BoundDiagnosticOutput:
        bound = cls(path)
        try:
            if os.name != "posix" or not callable(getattr(os, "fchmod", None)):
                raise OSError(
                    errno.ENOTSUP,
                    "private diagnostics require POSIX dirfd and fchmod",
                )
            if not bound.target_name or bound.target_name in {".", ".."}:
                raise OSError(errno.EINVAL, "diagnostic needs a file basename")
            resolved_parent = _resolved_cli_path(path.parent)
            bound.parent_fd = os.open(
                resolved_parent,
                os.O_RDONLY
                | getattr(os, "O_DIRECTORY", 0)
                | getattr(os, "O_NOFOLLOW", 0),
            )
            bound.parent_identity = os.fstat(bound.parent_fd)
            if not stat.S_ISDIR(bound.parent_identity.st_mode):
                raise OSError(errno.ENOTDIR, "diagnostic parent is not a directory")
            return bound
        except BaseException:
            bound.cleanup(suppress_errors=True)
            raise

    def publish(self, payload: dict[str, Any]) -> None:
        if self.parent_fd < 0 or self.parent_identity is None:
            raise OSError(errno.EBADF, "diagnostic parent binding is incomplete")
        current_parent = os.fstat(self.parent_fd)
        if (current_parent.st_dev, current_parent.st_ino) != (
            self.parent_identity.st_dev,
            self.parent_identity.st_ino,
        ):  # pragma: no cover - an open dirfd cannot normally change identity
            raise OSError(errno.ESTALE, "diagnostic parent identity changed")

        raw = (
            json.dumps(
                payload,
                indent=2,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
            )
            + "\n"
        ).encode("utf-8")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        fd = -1
        primary_error: BaseException | None = None
        created: os.stat_result | None = None
        close_succeeded = False
        try:
            fd = os.open(
                self.target_name,
                flags,
                0o600,
                dir_fd=self.parent_fd,
            )
            created = os.fstat(fd)
            os.fchmod(fd, 0o600)
            offset = 0
            while offset < len(raw):
                written = os.write(fd, raw[offset:])
                if written <= 0:  # pragma: no cover - defensive OS contract check
                    raise OSError(errno.EIO, "diagnostic write made no progress")
                offset += written
            os.fsync(fd)
        except BaseException as exc:
            primary_error = exc
        finally:
            if fd >= 0:
                try:
                    os.close(fd)
                    close_succeeded = True
                except OSError as exc:
                    if primary_error is None:
                        primary_error = exc

        if primary_error is None:
            try:
                os.fsync(self.parent_fd)
            except OSError as exc:
                primary_error = exc

        if primary_error is not None:
            if fd >= 0 and not close_succeeded:
                try:
                    os.close(fd)
                except OSError:
                    pass

            if created is not None:
                try:
                    current = os.stat(
                        self.target_name,
                        dir_fd=self.parent_fd,
                        follow_symlinks=False,
                    )
                    if (current.st_dev, current.st_ino) == (
                        created.st_dev,
                        created.st_ino,
                    ):
                        os.unlink(self.target_name, dir_fd=self.parent_fd)
                except (FileNotFoundError, OSError):
                    pass
                try:
                    os.fsync(self.parent_fd)
                except OSError:
                    pass
            raise primary_error

    def cleanup(self, *, suppress_errors: bool) -> OSError | None:
        if self.parent_fd < 0:
            return None
        fd = self.parent_fd
        self.parent_fd = -1
        try:
            os.close(fd)
        except OSError as exc:
            return None if suppress_errors else exc
        return None


def _kid_key(kid):
    ref = getattr(kid, "indirect_reference", None) or (
        kid if hasattr(kid, "idnum") else None
    )
    if ref is not None:
        return ("ref", ref.idnum, ref.generation)
    return ("id", id(kid))


def _walk_page_tree(node, visited, budget):
    count = 0
    stack = [node]
    while stack:
        if len(visited) > budget:
            raise _TreeProblem("page-tree node budget exceeded")
        current = stack.pop()
        key = _kid_key(current)
        if key in visited:
            raise _TreeProblem("page-tree cycle detected")
        visited.add(key)
        obj = current.get_object() if hasattr(current, "get_object") else current
        node_type = str(obj.get("/Type", ""))
        if node_type == "/Page":
            count += 1
        elif node_type == "/Pages":
            kids = obj.get("/Kids", [])
            stack.extend(kids)
        else:
            raise _TreeProblem(f"unexpected page-tree node type {node_type or '(none)'}")
    return count


def _run_structural_preflight(path) -> tuple[dict[str, Any], bytes | None]:
    path = Path(path)
    result = {
        "schema": SCHEMA,
        "verdict": UNAVAILABLE,
        "file": str(path),
        "sha256": None,
        "declared_page_count": None,
        "enumerated_page_count": None,
        "reader_page_count": None,
        "warnings": [],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tool": TOOL_VERSION,
    }
    warnings = result["warnings"]

    try:
        data = path.read_bytes()
    except OSError as exc:
        warnings.append(f"unreadable: {exc}")
        return result, None
    result["sha256"] = sha256_hex(data)

    _PDF_WS = b"\x00\x09\x0a\x0c\x0d\x20"
    trailing_ok = True
    eof_at = data.rfind(b"%%EOF")
    if eof_at != -1 and data[eof_at + 5 :].translate(None, _PDF_WS):
        trailing_ok = False
        warnings.append(
            f"trailing-data: {len(data) - (eof_at + 5)} bytes after the final %%EOF "
            "include non-whitespace content (possible truncated incremental update)"
        )

    if pypdf is None:
        warnings.append("pypdf-not-installed: preflight cannot parse the document")
        return result, data

    collector = _WarningCollector()
    pypdf_logger = logging.getLogger("pypdf")
    pypdf_logger.addHandler(collector)
    try:
        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
        except Exception as exc:
            warnings.append(f"parse-error: {exc}")
            return result, data

        if getattr(reader, "is_encrypted", False):
            warnings.append("encrypted: preflight cannot verify an encrypted document")
            return result, data

        try:
            root = reader.trailer["/Root"].get_object()
            pages_node = root["/Pages"]
            pages_obj = pages_node.get_object()
            raw_count = pages_obj["/Count"]
            if isinstance(raw_count, bool) or not isinstance(raw_count, int):
                warnings.append(
                    f"page-tree-unresolvable: /Count is not an integer object "
                    f"({type(raw_count).__name__}: {raw_count!r})"
                )
                return result, data
            declared = int(raw_count)
        except Exception as exc:
            warnings.append(f"page-tree-unresolvable: {exc}")
            return result, data
        result["declared_page_count"] = declared

        try:
            enumerated = _walk_page_tree(pages_node, set(), NODE_BUDGET)
        except Exception as exc:
            warnings.append(f"page-tree-walk: {exc}")
            return result, data
        result["enumerated_page_count"] = enumerated

        try:
            reader_count = len(reader.pages)
        except Exception as exc:
            warnings.append(f"reader-page-list: {exc}")
            return result, data
        result["reader_page_count"] = reader_count

        try:
            xref_map = getattr(reader, "xref", None)
            if isinstance(xref_map, dict) and xref_map:
                known_objs = set()
                for gen_table in xref_map.values():
                    if isinstance(gen_table, dict):
                        known_objs.update(gen_table.keys())
                compressed = getattr(reader, "xref_objStm", None)
                if isinstance(compressed, dict):
                    known_objs.update(compressed.keys())
                _ws = rb"[\x00\t\n\x0c\r ]"
                _sep = rb"(?:" + _ws + rb"|%[^\r\n]*[\r\n])"
                _num = rb"[+-]?0*\d{1,10}"
                raw_offsets: dict[int, list[int]] = {}
                for m in re.finditer(
                    rb"(?:^|" + _sep + rb")" + _sep + rb"*(" + _num + rb")" + _sep + rb"+" + _num + _sep + rb"+obj\b",
                    data,
                ):
                    raw_offsets.setdefault(int(m.group(1)), []).append(m.start(1))
                orphaned = set(raw_offsets) - {int(n) for n in known_objs}
                if orphaned:
                    warnings.append(
                        "xref-coverage: object number(s) "
                        f"{sorted(orphaned)[:5]} present in the file but absent from "
                        "the active xref chain (possible stale startxref / "
                        "unreachable newer revision)"
                    )
                    trailing_ok = False
                direct_offsets = {}
                for gen_table in xref_map.values():
                    if isinstance(gen_table, dict):
                        for objnum, off in gen_table.items():
                            if isinstance(off, int) and int(objnum) in raw_offsets:
                                direct_offsets[int(objnum)] = off
                if direct_offsets and any(
                    off in raw_offsets[n] for n, off in direct_offsets.items()
                ):
                    superseded = sorted(
                        n
                        for n, off in direct_offsets.items()
                        if max(raw_offsets[n]) > off
                    )
                    if superseded:
                        warnings.append(
                            "xref-coverage: later unreferenced revision(s) of object "
                            f"number(s) {superseded[:5]} exist after the copy the "
                            "active xref chain references (possible stale startxref)"
                        )
                        trailing_ok = False
                if isinstance(compressed, dict):
                    compressed_superseded = []
                    for objnum, ref in compressed.items():
                        n = int(objnum)
                        if n not in raw_offsets or n in direct_offsets:
                            continue
                        container = ref[0] if isinstance(ref, (tuple, list)) and ref else None
                        container_off = None
                        if container is not None:
                            for gen_table in xref_map.values():
                                if (
                                    isinstance(gen_table, dict)
                                    and container in gen_table
                                    and isinstance(gen_table[container], int)
                                ):
                                    container_off = gen_table[container]
                                    break
                        if container_off is not None and max(raw_offsets[n]) > container_off:
                            compressed_superseded.append(n)
                    if compressed_superseded:
                        warnings.append(
                            "xref-coverage: direct replacement(s) of compressed object "
                            f"number(s) {sorted(compressed_superseded)[:5]} appear after "
                            "their object-stream container (possible stale startxref)"
                        )
                        trailing_ok = False
        except Exception as exc:
            warnings.append(f"xref-coverage-skipped: {exc}")
    finally:
        pypdf_logger.removeHandler(collector)
        warnings.extend(f"pypdf: {m}" for m in collector.messages)

    if not (declared == enumerated == reader_count):
        result["verdict"] = FAIL
        return result, data
    if declared <= 0:
        warnings.append("empty-page-tree: agreeing counts but zero pages")
        return result, data
    if collector.messages or not trailing_ok:
        return result, data
    result["verdict"] = PASS
    return result, data


def _run_preflight(
    path: str | Path,
    *,
    classify_content: bool = False,
    worker_path: Path = CLASSIFIER_WORKER,
    classifier_timeout: float = CLASSIFIER_TIMEOUT_SECONDS,
    worker_env: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    result, data = _run_structural_preflight(path)
    diagnostic = _diagnostic("NOT_REQUESTED")

    if not classify_content:
        return result, diagnostic
    result["tool"] = CONTENT_TOOL_VERSION
    result["verdict_scope"] = "STRUCTURE_ONLY"
    result["content_advisory"] = "CONTENT_UNAVAILABLE"
    result["content_classification"] = _unavailable_content("STRUCTURAL_NOT_PASS")
    if result["verdict"] != PASS or data is None:
        reason = "STRUCTURAL_NOT_PASS"
        result["content_advisory"] = "STRUCTURAL_UNAVAILABLE"
        result["content_classification"] = _unavailable_content(reason)
        return result, _diagnostic(reason)

    page_count = result["reader_page_count"]
    if isinstance(page_count, bool) or not isinstance(page_count, int) or page_count <= 0:
        reason = "STRUCTURAL_NOT_PASS"
        result["content_advisory"] = "STRUCTURAL_UNAVAILABLE"
        result["content_classification"] = _unavailable_content(reason)
        return result, _diagnostic(reason)

    state, diagnostic = _run_content_classifier(
        data,
        page_count=page_count,
        worker_path=worker_path,
        timeout=classifier_timeout,
        worker_env=worker_env,
    )
    result["content_classification"] = state
    if state["status"] == "CLASSIFIED":
        result["content_advisory"] = state["classification"]
    else:
        result["content_advisory"] = "CONTENT_UNAVAILABLE"
    return result, diagnostic


def run_preflight(path, *, classify_content: bool = False) -> dict[str, Any]:
    result, _diagnostic_payload = _run_preflight(
        path,
        classify_content=classify_content,
    )
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="PDF read-integrity preflight (#512): PASS/FAIL/UNAVAILABLE sidecar "
        "for page-anchor trust decisions."
    )
    parser.add_argument("pdf", help="path to the locally-read PDF")
    parser.add_argument(
        "--output",
        help="write the JSON sidecar here instead of stdout",
    )
    parser.add_argument(
        "--classify-content",
        action="store_true",
        help=(
            "opt in to the isolated optional text/OCR advisory; the structural "
            "verdict remains unchanged"
        ),
    )
    parser.add_argument(
        "--classifier-diagnostics",
        help=(
            "POSIX-only exclusive local 0600 JSON for bounded untrusted worker "
            "detail; requires --classify-content and is never referenced by the "
            "sidecar"
        ),
    )
    args = parser.parse_args(argv)

    if args.classifier_diagnostics and not args.classify_content:
        parser.error("--classifier-diagnostics requires --classify-content")
    if args.classifier_diagnostics and (
        os.name != "posix" or not callable(getattr(os, "fchmod", None))
    ):
        parser.error("--classifier-diagnostics requires POSIX fchmod")

    _reject_cli_write_aliases(
        parser,
        input_path=args.pdf,
        output_path=args.output,
        diagnostic_path=args.classifier_diagnostics,
    )

    bound_output: _BoundSidecarOutput | None = None
    bound_diagnostic: _BoundDiagnosticOutput | None = None
    try:
        if args.output:
            bound_output = _BoundSidecarOutput.bind(Path(args.output))
        if args.classifier_diagnostics:
            bound_diagnostic = _BoundDiagnosticOutput.bind(
                Path(args.classifier_diagnostics)
            )
    except OSError as exc:
        if bound_diagnostic is not None:
            bound_diagnostic.cleanup(suppress_errors=True)
        if bound_output is not None:
            bound_output.cleanup(suppress_errors=True)
        parser.error(f"cannot bind CLI output: {exc}")

    try:
        result, diagnostic = _run_preflight(
            args.pdf,
            classify_content=args.classify_content,
        )
        if bound_diagnostic is not None:
            try:
                bound_diagnostic.publish(diagnostic)
            except OSError as exc:
                parser.error(f"cannot create classifier diagnostic: {exc}")

        sidecar = json.dumps(
            result,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
        if bound_output is not None:
            try:
                bound_output.publish((sidecar + "\n").encode("utf-8"))
            except OSError as exc:
                parser.error(f"cannot publish sidecar output: {exc}")
        else:
            print(sidecar)
    except BaseException:
        if bound_diagnostic is not None:
            bound_diagnostic.cleanup(suppress_errors=True)
        if bound_output is not None:
            bound_output.cleanup(suppress_errors=True)
        raise

    if bound_diagnostic is not None:
        cleanup_error = bound_diagnostic.cleanup(suppress_errors=False)
        if cleanup_error is not None:
            if bound_output is not None:
                bound_output.cleanup(suppress_errors=True)
            parser.error(f"cannot clean diagnostic binding: {cleanup_error}")
    if bound_output is not None:
        cleanup_error = bound_output.cleanup(suppress_errors=False)
        if cleanup_error is not None:
            parser.error(f"cannot clean sidecar staging: {cleanup_error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
