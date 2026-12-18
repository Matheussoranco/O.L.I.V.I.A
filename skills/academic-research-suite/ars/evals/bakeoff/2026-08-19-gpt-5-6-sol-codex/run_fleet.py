#!/usr/bin/env python3
import json, os, signal, subprocess, sys, time

from receipt_contract import validate_receipt, validate_row, verify_probe_bytes
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
PROBE = HERE / "probe_set.json"
OUT = Path(os.environ.get("ARS_BAKEOFF_OUT", str(HERE / "results")))
VERIFY = REPO / "scripts/cross_model_codex_verify.sh"
MODELS = {"gpt-5.5": "bk55", "gpt-5.6-sol": "bk56"}
REPEATS = 3
CONCURRENCY = 3
CALL_TIMEOUT = 420

refs = json.loads(verify_probe_bytes(PROBE.read_bytes()).decode("utf-8"))["references"]
TODAY = time.strftime("%Y-%m-%d")

if os.name != "posix":
    raise SystemExit(
        "UNSUPPORTED PLATFORM: the bakeoff fleet requires a POSIX environment "
        "(the #630 transport's process-group cleanup is POSIX-only). On "
        "Windows, run under WSL."
    )

OUT.mkdir(parents=True, exist_ok=True)
_LOCK_FH = open(OUT / ".fleet.lock", "a+")
try:
    import fcntl
    fcntl.flock(_LOCK_FH, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    raise SystemExit(f"FLEET LOCKED: another run_fleet.py holds {OUT / '.fleet.lock'}")

CARRIED_FAILURES: list[str] = []
jobs = []
_MODEL_ITEMS = list(MODELS.items())
_cell_plan = []
for ref_idx, ref in enumerate(refs):
    for r in range(1, REPEATS + 1):
        pair = _MODEL_ITEMS if (ref_idx + r) % 2 == 0 else list(reversed(_MODEL_ITEMS))
        for model, short in pair:
            _cell_plan.append((model, short, ref, r))

for model, short, ref, r in _cell_plan:
    out = OUT / model / f"{ref['id']}-r{r}.json"
    if out.exists():
        cell = json.loads(out.read_text(encoding="utf-8"))
        cell_day = str(cell.get("ts", ""))[:10]
        if cell_day != TODAY:
            raise SystemExit(
                f"STALE CELL: {out} is from {cell_day or 'unknown'}, not {TODAY}. "
                "Archive the output dir and run a fresh same-day fleet."
            )
        try:
            validate_row(cell, model, ref)
        except SystemExit as bad:
            raise SystemExit(f"RESUMED CELL INVALID: {bad}. Archive the output dir and rerun.")
        if cell.get("reasoning_effort") != "provider-default (env unset)":
            raise SystemExit(
                f"EFFORT UNPINNED CELL: {out} has reasoning_effort="
                f"{cell.get('reasoning_effort')!r}. Archive the output dir and rerun."
            )
        if cell.get("receipt") is None or cell.get("error"):
            CARRIED_FAILURES.append(f"{model}/{out.name}: {cell.get('error')}")
            print(f"[carried-failure] {out.name} ({cell.get('error')})", flush=True)
        continue
    jobs.append((model, short, ref, r, out))

expected_names = {f"{ref['id']}-r{r}.json" for ref in refs for r in range(1, REPEATS + 1)}
for model in MODELS:
    mdir = OUT / model
    if mdir.is_dir():
        stray = sorted(p.name for p in mdir.glob("*.json") if p.name not in expected_names)
        if stray:
            raise SystemExit(f"UNEXPECTED FILES in {mdir}: {stray[:5]} — archive the output dir and rerun.")
        orphans = sorted(p.name for p in mdir.glob("*.tmp"))
        if orphans:
            raise SystemExit(f"ORPHANED TEMP CELLS in {mdir}: {orphans[:5]} — inspect/archive before resuming.")

_present = {
    (model, ref["id"], r)
    for model in MODELS
    for ref in refs
    for r in range(1, REPEATS + 1)
    if (OUT / model / f"{ref['id']}-r{r}.json").exists()
}
_model_names = list(MODELS)
for ref in refs:
    for r in range(1, REPEATS + 1):
        sides = sum(1 for m in _model_names if (m, ref["id"], r) in _present)
        if sides == 1:
            raise SystemExit(
                f"HALF-COMPLETE PAIR: {ref['id']} r{r} has only one model's cell — "
                "resuming would break counterbalanced pairing. Archive the output dir and rerun."
            )

print(f"total pending calls: {len(jobs)}", flush=True)

def run_one(job):
    model, short, ref, r, out = job
    if STOP is not None and STOP.is_set():
        return f"{model} {ref['id']} r{r}: SKIPPED (termination requested) [CANCELLED]"
    out.parent.mkdir(parents=True, exist_ok=True)
    request = {
        "schema_version": "ars-codex-citation-request/1.0",
        "request_id": f"{short}-{ref['id']}-r{r}",
        "reference_text": ref["reference_text"],
        "citation_context": ref["citation_context"],
    }
    env = dict(os.environ)
    env["ARS_CROSS_MODEL_TRANSPORT"] = "codex"
    env["ARS_CROSS_MODEL"] = model
    env.pop("ARS_CROSS_MODEL_REASONING_EFFORT", None)
    env["TMPDIR"] = str(FLEET_TMP)
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, str(REPO / "scripts/cross_model_codex_transport.py"), "verify"],
            input=json.dumps(request, ensure_ascii=False), capture_output=True,
            text=True, encoding="utf-8", timeout=CALL_TIMEOUT, env=env, cwd=str(REPO),
            start_new_session=True,
        )
        wall = time.monotonic() - t0
        receipt = None
        err = None
        if proc.returncode == 0:
            try:
                receipt = json.loads(proc.stdout)
            except Exception as e:
                err = f"RECEIPT_PARSE: {e}; stdout head: {proc.stdout[:200]}"
            else:
                candidate_row = {
                    "model": model, "ref_id": ref["id"], "repeat": r,
                    "wall_seconds": round(wall, 2), "receipt": receipt,
                    "error": None, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    "reasoning_effort": "provider-default (env unset)",
                }
                try:
                    validate_row(candidate_row, model, ref)
                except SystemExit as bad:
                    err = f"RECEIPT_INVALID: {bad}"
                    receipt = None
        else:
            err = f"EXIT {proc.returncode}: {proc.stderr[:300]}"
    except subprocess.TimeoutExpired:
        wall = time.monotonic() - t0
        receipt, err = None, "CALL_TIMEOUT"
        TIMEOUT_OCCURRED.append(out.name)
    row = {"model": model, "ref_id": ref["id"], "repeat": r, "wall_seconds": round(wall, 2),
           "receipt": receipt, "error": err, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "reasoning_effort": "provider-default (env unset)"}
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.rename(out)
    v = receipt.get("verdict") if receipt else "ERR"
    s = receipt.get("searched") if receipt else "-"
    return f"{model} {ref['id']} r{r}: {v} searched={s} {wall:.0f}s" + (f" [{err}]" if err else "")

def _sweep_orphan_tempdirs() -> None:
    import shutil
    root = FLEET_TMP
    for d in root.glob("ars-codex-citation-*"):
        try:
            if d.is_dir() and d.stat().st_mtime >= FLEET_START - 5:
                shutil.rmtree(d, ignore_errors=True)
                print(f"[sweep] removed orphan temp dir {d}", flush=True)
        except OSError:
            pass


import tempfile as _tempfile
import threading as _threading
STOP = _threading.Event()
FLEET_TMP = Path(_tempfile.mkdtemp(prefix="ars-bakeoff-fleet-"))
FLEET_START = time.time()
TIMEOUT_OCCURRED: list[str] = []
def _terminate(signum, frame):
    if STOP is not None:
        STOP.set()
    raise SystemExit(128 + signum)

signal.signal(signal.SIGTERM, _terminate)
signal.signal(signal.SIGINT, _terminate)

done = 0
failures = 0
try:
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as ex:
        futs = {ex.submit(run_one, j): j for j in jobs}
        for f in as_completed(futs):
            done += 1
            try:
                line = f.result()
                print(f"[{done}/{len(jobs)}]", line, flush=True)
                if any(tag in line for tag in ("[CALL_TIMEOUT]", "[EXIT ", "[RECEIPT_PARSE", "[RECEIPT_INVALID", "[CANCELLED]")):
                    failures += 1
            except Exception as e:
                failures += 1
                model, short, ref, r_, out = futs[f]
                print(f"[{done}/{len(jobs)}] WORKER-ERROR {model} {ref['id']} r{r_}: {e!r}", flush=True)
                if not out.exists():
                    try:
                        out.parent.mkdir(parents=True, exist_ok=True)
                        out.write_text(json.dumps({
                            "model": model, "ref_id": ref["id"], "repeat": r_,
                            "wall_seconds": 0.0, "receipt": None,
                            "error": f"WORKER_EXCEPTION: {e!r}",
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                            "reasoning_effort": "provider-default (env unset)",
                        }, ensure_ascii=False, indent=1))
                    except OSError:
                        pass
finally:
    import shutil as _shutil
    _sweep_orphan_tempdirs()
    _shutil.rmtree(FLEET_TMP, ignore_errors=True)
failures += len(CARRIED_FAILURES)
fleet_dates = set()
for model in MODELS:
    for p in sorted((OUT / model).glob("*.json")):
        fleet_dates.add(str(json.loads(p.read_text(encoding="utf-8")).get("ts", ""))[:10])
if len(fleet_dates) > 1:
    raise SystemExit(f"MIXED-DATE FLEET: cells span {sorted(fleet_dates)} — archive and rerun in one calendar day.")
if failures:
    raise SystemExit(f"FLEET INCOMPLETE: {failures} of {len(jobs)} calls failed")
print("ALL DONE", flush=True)
