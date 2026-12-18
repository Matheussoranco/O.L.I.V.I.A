#!/usr/bin/env bash

set -euo pipefail

if [[ "${BASH_VERSINFO[0]}" -lt 4 ]]; then
  printf '[run_codex_audit] error: Bash 4+ required (found %s). On macOS: brew install bash\n' \
    "${BASH_VERSION}" >&2
  exit 64
fi


if command -v sha256sum >/dev/null 2>&1; then
  _SHA256_CMD=(sha256sum)
else
  _SHA256_CMD=(shasum -a 256)
fi

_sha256() {
  "${_SHA256_CMD[@]}" "$1" | awk '{print $1}'
}

_sha256_str() {
  printf '%s' "$1" | "${_SHA256_CMD[@]}" | awk '{print $1}'
}

_atomic_write() {
  local path="$1"
  local tmp="${path}.tmp"
  if ! cat > "${tmp}" 2>/dev/null; then
    printf '[run_codex_audit] error: failed to write %s\n' "${tmp}" >&2
    exit 73
  fi
  if command -v python3 >/dev/null 2>&1; then
    if ! python3 -c "import os,sys; f=open(sys.argv[1],'rb'); os.fsync(f.fileno()); f.close()" "${tmp}" 2>/dev/null; then
      rm -f "${tmp}"
      printf '[run_codex_audit] error: fsync failed for %s\n' "${tmp}" >&2
      exit 73
    fi
  else
    sync
  fi
  if ! mv -f "${tmp}" "${path}" 2>/dev/null; then
    rm -f "${tmp}"
    printf '[run_codex_audit] error: rename failed for %s\n' "${path}" >&2
    exit 73
  fi
}

_extract_jsonl_thread_id() {
  local path="$1"
  if [[ ! -s "${path}" ]]; then
    printf ''
    return 0
  fi
  jq -r '
    select(.type == "thread.started")
    | .thread_id
    | select(type == "string")
    | select(test("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"))
  ' "${path}" 2>/dev/null \
    | head -1 \
    || printf ''
}

_codex_version() {
  local v
  v=$(codex --version 2>/dev/null \
    | awk 'match($0, /[0-9]+\.[0-9]+\.[0-9]+/) { print substr($0, RSTART, RLENGTH); exit }')
  if [[ -z "${v}" ]]; then
    printf '[run_codex_audit] error: cannot parse semver from `codex --version`\n' >&2
    exit 64
  fi
  printf '%s\n' "${v}"
}

_now_rfc3339_ms() {
  python3 -c "
import datetime
now = datetime.datetime.now(datetime.timezone.utc)
ms = now.strftime('%Y-%m-%dT%H:%M:%S') + '.{:03d}Z'.format(now.microsecond // 1000)
print(ms)
"
}

_random_4hex() {
  od -An -N2 -tx1 < /dev/urandom | tr -d ' \n'
}

_make_run_id() {
  local dt
  dt=$(python3 -c "
import datetime
now = datetime.datetime.now(datetime.timezone.utc)
print(now.strftime('%Y-%m-%dT%H-%M-%SZ'))
")
  printf '%s-%s\n' "${dt}" "$(_random_4hex)"
}

_duration_seconds() {
  python3 -c "
import datetime, sys
fmt = '%Y-%m-%dT%H:%M:%S.%fZ'
t0 = datetime.datetime.strptime(sys.argv[1], fmt)
t1 = datetime.datetime.strptime(sys.argv[2], fmt)
secs = (t1-t0).total_seconds()
if secs <= 0:
    secs = 0.001
print('{:.3f}'.format(secs))
" "$1" "$2"
}

_git_dirty() {
  if git diff --quiet 2>/dev/null && git diff --cached --quiet 2>/dev/null; then
    printf 'false'
  else
    printf 'true'
  fi
}

_to_repo_relative() {
  local p="$1"
  p="${p#./}"
  printf '%s' "${p}"
}

_validate_repo_relative() {
  local path="$1"
  local flag="$2"
  if [[ -z "${path}" ]]; then
    printf '[run_codex_audit] error: %s path must not be empty\n' "${flag}" >&2
    exit 64
  fi
  if [[ "${path}" == /* ]]; then
    printf '[run_codex_audit] error: %s path must be repo-relative (no leading /): %s\n' \
      "${flag}" "${path}" >&2
    exit 64
  fi
  if [[ "${path}" =~ [[:space:]] ]]; then
    printf '[run_codex_audit] error: %s path must not contain whitespace: %s\n' \
      "${flag}" "${path}" >&2
    exit 64
  fi
  if [[ "${path}" =~ (^|/)\.\.(/|$) ]]; then
    printf '[run_codex_audit] error: %s path must not contain .. segments: %s\n' \
      "${flag}" "${path}" >&2
    exit 64
  fi
}

_json_escape() {
  python3 -c "import json,sys; print(json.dumps(sys.argv[1]))" "$1"
}

_yaml_escape_oneline() {
  local s="$1"
  s="${s//\'/\'\'}"
  printf "'%s'" "${s}"
}

_check_dep() {
  local cmd="$1"
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    printf '[run_codex_audit] error: missing dependency: %s\n' "${cmd}" >&2
    exit 64
  fi
}

for _dep in git awk jq od tr uname sort head tee mv python3 codex; do
  _check_dep "${_dep}"
done

if ! command -v sha256sum >/dev/null 2>&1 && ! command -v shasum >/dev/null 2>&1; then
  printf '[run_codex_audit] error: missing dependency: sha256sum or shasum\n' >&2
  exit 64
fi

STAGE=""
AGENT=""
DELIVERABLE=""
SUPPORTING_CSV=""
ROUND=""
TARGET_ROUNDS="3"
PREV_FINDINGS=""
OUT_DIR="audit_artifacts"
BUNDLE_ID=""
DRY_RUN=false

_require_arg() {
  local flag="$1"
  if [[ $# -lt 3 || "$3" =~ ^-- ]]; then
    printf '[run_codex_audit] error: %s requires a value\n' "${flag}" >&2
    exit 64
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --stage)
      if [[ $# -lt 2 || "$2" =~ ^-- ]]; then
        printf '[run_codex_audit] error: --stage requires a value\n' >&2; exit 64
      fi
      STAGE="$2"; shift 2 ;;
    --agent)
      if [[ $# -lt 2 || "$2" =~ ^-- ]]; then
        printf '[run_codex_audit] error: --agent requires a value\n' >&2; exit 64
      fi
      AGENT="$2"; shift 2 ;;
    --deliverable)
      if [[ $# -lt 2 || "$2" =~ ^-- ]]; then
        printf '[run_codex_audit] error: --deliverable requires a value\n' >&2; exit 64
      fi
      DELIVERABLE="$2"; shift 2 ;;
    --supporting)
      if [[ $# -lt 2 || "$2" =~ ^-- ]]; then
        printf '[run_codex_audit] error: --supporting requires a value\n' >&2; exit 64
      fi
      SUPPORTING_CSV="$2"; shift 2 ;;
    --round)
      if [[ $# -lt 2 || "$2" =~ ^-- ]]; then
        printf '[run_codex_audit] error: --round requires a value\n' >&2; exit 64
      fi
      ROUND="$2"; shift 2 ;;
    --target-rounds)
      if [[ $# -lt 2 || "$2" =~ ^-- ]]; then
        printf '[run_codex_audit] error: --target-rounds requires a value\n' >&2; exit 64
      fi
      TARGET_ROUNDS="$2"; shift 2 ;;
    --previous-findings)
      if [[ $# -lt 2 || "$2" =~ ^-- ]]; then
        printf '[run_codex_audit] error: --previous-findings requires a value\n' >&2; exit 64
      fi
      PREV_FINDINGS="$2"; shift 2 ;;
    --output-dir)
      if [[ $# -lt 2 || "$2" =~ ^-- ]]; then
        printf '[run_codex_audit] error: --output-dir requires a value\n' >&2; exit 64
      fi
      OUT_DIR="$2"; shift 2 ;;
    --bundle-id)
      if [[ $# -lt 2 || "$2" =~ ^-- ]]; then
        printf '[run_codex_audit] error: --bundle-id requires a value\n' >&2; exit 64
      fi
      BUNDLE_ID="$2"; shift 2 ;;
    --dry-run)       DRY_RUN=true;       shift   ;;
    --bundle)
      printf '[run_codex_audit] error: --bundle is not a valid flag (use --bundle-id); see spec §4.2\n' >&2
      exit 64
      ;;
    --audit-template)
      printf '[run_codex_audit] error: --audit-template is not a valid flag; see spec §4.2\n' >&2
      exit 64
      ;;
    *)
      printf '[run_codex_audit] error: unknown flag: %s\n' "$1" >&2
      exit 64
      ;;
  esac
done


for _flag_name in STAGE AGENT DELIVERABLE ROUND; do
  _flag_val="${!_flag_name}"
  if [[ -z "${_flag_val}" ]]; then
    _flag_cli=$(printf '%s' "${_flag_name}" | tr 'A-Z_' 'a-z-')
    printf '[run_codex_audit] error: --%s is required\n' "${_flag_cli}" >&2
    exit 64
  fi
done

if ! [[ "${STAGE}" =~ ^[1-6]$ ]]; then
  printf '[run_codex_audit] error: --stage must be an integer 1-6 (got: %s)\n' "${STAGE}" >&2
  exit 64
fi

case "${AGENT}" in
  synthesis_agent|research_architect_agent|report_compiler_agent) ;;
  *)
    printf '[run_codex_audit] error: --agent must be one of synthesis_agent, research_architect_agent, report_compiler_agent (got: %s)\n' "${AGENT}" >&2
    exit 64
    ;;
esac

if [[ ! -f "${DELIVERABLE}" || ! -r "${DELIVERABLE}" ]]; then
  printf '[run_codex_audit] error: --deliverable not found or not readable: %s\n' "${DELIVERABLE}" >&2
  exit 64
fi

if ! [[ "${ROUND}" =~ ^[0-9]+$ ]] || [[ "${ROUND}" -lt 1 ]]; then
  printf '[run_codex_audit] error: --round must be an integer >= 1 (got: %s)\n' "${ROUND}" >&2
  exit 64
fi

if ! [[ "${TARGET_ROUNDS}" =~ ^[0-9]+$ ]] || [[ "${TARGET_ROUNDS}" -lt 1 ]]; then
  printf '[run_codex_audit] error: --target-rounds must be an integer >= 1 (got: %s)\n' "${TARGET_ROUNDS}" >&2
  exit 64
fi

if [[ "${ROUND}" -gt "${TARGET_ROUNDS}" ]]; then
  printf '[run_codex_audit] error: --round (%s) must be <= --target-rounds (%s)\n' \
    "${ROUND}" "${TARGET_ROUNDS}" >&2
  exit 64
fi

if [[ "${ROUND}" -gt 1 && -z "${PREV_FINDINGS}" ]]; then
  printf '[run_codex_audit] error: --previous-findings is required when --round > 1\n' >&2
  exit 64
fi

if [[ -n "${PREV_FINDINGS}" && ! -f "${PREV_FINDINGS}" ]]; then
  printf '[run_codex_audit] error: --previous-findings not found: %s\n' "${PREV_FINDINGS}" >&2
  exit 64
fi

declare -a SUPPORTING=()
if [[ -n "${SUPPORTING_CSV}" ]]; then
  IFS=',' read -ra SUPPORTING <<< "${SUPPORTING_CSV}"
  for _sup_path in "${SUPPORTING[@]}"; do
    if [[ ! -f "${_sup_path}" ]]; then
      printf '[run_codex_audit] error: --supporting path not found: %s\n' "${_sup_path}" >&2
      exit 64
    fi
  done
fi

if [[ -n "${PREV_FINDINGS}" ]]; then
  _pf_already_in=0
  for _s in "${SUPPORTING[@]+"${SUPPORTING[@]}"}"; do
    if [[ "${_s}" = "${PREV_FINDINGS}" ]]; then
      _pf_already_in=1
      break
    fi
  done
  if [[ "${_pf_already_in}" -eq 0 ]]; then
    SUPPORTING+=("${PREV_FINDINGS}")
  fi
fi

readonly AUDIT_TEMPLATE_PATH="shared/templates/codex_audit_multifile_template.md"
if [[ ! -f "${AUDIT_TEMPLATE_PATH}" ]]; then
  printf '[run_codex_audit] error: audit template not found: %s\n' "${AUDIT_TEMPLATE_PATH}" >&2
  exit 64
fi

DELIVERABLE=$(_to_repo_relative "${DELIVERABLE}")
_validate_repo_relative "${DELIVERABLE}" "--deliverable"
_norm_supporting=()
for _s in "${SUPPORTING[@]+"${SUPPORTING[@]}"}"; do
  _norm_sup=$(_to_repo_relative "${_s}")
  _validate_repo_relative "${_norm_sup}" "--supporting"
  _norm_supporting+=("${_norm_sup}")
done
SUPPORTING=("${_norm_supporting[@]+"${_norm_supporting[@]}"}")
if [[ -n "${PREV_FINDINGS}" ]]; then
  PREV_FINDINGS=$(_to_repo_relative "${PREV_FINDINGS}")
fi
_validate_repo_relative "${OUT_DIR}" "--output-dir"

if [[ "${DRY_RUN}" = true ]]; then
  printf '[run_codex_audit] dry-run: inputs valid; no files written\n'
  exit 0
fi

_CURRENT_RUN_ID=""
_OUT_DIR_FOR_TRAP=""

_cleanup_on_signal() {
  local rid="${_CURRENT_RUN_ID}"
  local odir="${_OUT_DIR_FOR_TRAP}"
  if [[ -n "${rid}" && -n "${odir}" ]]; then
    rm -f \
      "${odir}/${rid}.jsonl" \
      "${odir}/${rid}.meta.json" \
      "${odir}/${rid}.meta.json.tmp" \
      "${odir}/${rid}.verdict.yaml" \
      "${odir}/${rid}.verdict.yaml.tmp" \
      "${odir}/${rid}.audit_artifact_entry.json" \
      "${odir}/${rid}.audit_artifact_entry.json.tmp" \
      "${odir}/${rid}.stdout" \
      "${odir}/${rid}.stderr" \
      "${odir}/${rid}.manifest.txt" 2>/dev/null || true
  fi
  printf '[run_codex_audit] caught signal; cleaned up partial artifacts; exiting 75\n' >&2
  exit 75
}

trap '_cleanup_on_signal' SIGTERM SIGINT

_cleanup_partials_on_exit() {
  if [[ -n "${run_id:-}" && -n "${OUT_DIR:-}" ]]; then
    rm -f "${OUT_DIR}/${run_id}".*.tmp 2>/dev/null || true
  fi
}
trap '_cleanup_partials_on_exit' EXIT

run_id=$(_make_run_id)
_CURRENT_RUN_ID="${run_id}"

if ! mkdir -p "${OUT_DIR}" 2>/dev/null; then
  printf '[run_codex_audit] error: cannot create output dir: %s\n' "${OUT_DIR}" >&2
  exit 73
fi
_OUT_DIR_FOR_TRAP="${OUT_DIR}"

CODEX_VERSION=$(_codex_version)
GIT_SHA=$(git rev-parse --short HEAD 2>/dev/null || printf 'unknown')
GIT_DIRTY=$(_git_dirty)
HOSTNAME_VAL=$(uname -n)
CWD_VAL=$(pwd)

declare -a PRIMARY=("${DELIVERABLE}")


if [[ -n "${PREV_FINDINGS}" ]]; then
  _already_in_supporting=0
  for _s in "${SUPPORTING[@]+"${SUPPORTING[@]}"}"; do
    if [[ "${_s}" = "${PREV_FINDINGS}" ]]; then
      _already_in_supporting=1
      break
    fi
  done
  if [[ "${_already_in_supporting}" -eq 0 ]]; then
    SUPPORTING+=("${PREV_FINDINGS}")
  fi
fi

_snap_args=()
for _p in "${PRIMARY[@]}"; do
  _snap_args+=("--primary" "${_p}")
done
for _s in "${SUPPORTING[@]+"${SUPPORTING[@]}"}"; do
  _snap_args+=("--supporting" "${_s}")
done

SNAPSHOT_JSON_FILE="${OUT_DIR}/${run_id}.snapshot.tmp"
SNAPSHOT_STDERR_FILE="${OUT_DIR}/${run_id}.snapshot_stderr.tmp"
set +e
_prev_findings_arg=()
if [[ -n "${PREV_FINDINGS}" ]]; then
  _prev_findings_arg=(--previous-findings "${PREV_FINDINGS}")
fi

python3 scripts/audit_snapshot.py snapshot \
  "${_snap_args[@]}" \
  "${_prev_findings_arg[@]+"${_prev_findings_arg[@]}"}" \
  --audit-template "${AUDIT_TEMPLATE_PATH}" \
  --output-dir "${OUT_DIR}" \
  --run-id "${run_id}" \
  --round "${ROUND}" \
  --target-rounds "${TARGET_ROUNDS}" \
  --git-sha "${GIT_SHA}" \
  --stage "${STAGE}" \
  --agent "${AGENT}" \
  > "${SNAPSHOT_JSON_FILE}" \
  2> "${SNAPSHOT_STDERR_FILE}"
SNAPSHOT_EXIT=$?
set -e

if [[ "${SNAPSHOT_EXIT}" -ne 0 ]]; then
  cat "${SNAPSHOT_STDERR_FILE}" >&2
  rm -f "${SNAPSHOT_JSON_FILE}" "${SNAPSHOT_STDERR_FILE}"
  case "${SNAPSHOT_EXIT}" in
    64) exit 64 ;;
    2)  exit 73 ;;
    *)  exit "${SNAPSHOT_EXIT}" ;;
  esac
fi

BUNDLE_MANIFEST_SHA=$(python3 -c "
import json, sys
d = json.load(open(sys.argv[1]))
print(d['manifest_sha'])
" "${SNAPSHOT_JSON_FILE}")

AUDIT_TEMPLATE_SHA_PRE=$(python3 -c "
import json, sys
d = json.load(open(sys.argv[1]))
print(d['audit_template_sha'])
" "${SNAPSHOT_JSON_FILE}")

SHA_DELIVERABLE=$(python3 -c "
import json, sys
d = json.load(open(sys.argv[1]))
print(d['primary_files'][0]['sha'])
" "${SNAPSHOT_JSON_FILE}")

SNAPSHOT_PROMPT_PATH="${OUT_DIR}/${run_id}.prompt.txt"
SNAPSHOT_MANIFEST_PATH="${OUT_DIR}/${run_id}.manifest.txt"

rm -f "${SNAPSHOT_STDERR_FILE}"

BUNDLE_MUTATION_DETECTED=0
declare -a BUNDLE_MUTATION_FILES=()


PRE_CODEX_MUTATION_DETECTED=0

if ! : > "${OUT_DIR}/${run_id}.jsonl" 2>/dev/null; then
  printf '[run_codex_audit] error: cannot create jsonl placeholder: %s\n' \
    "${OUT_DIR}/${run_id}.jsonl" >&2
  exit 73
fi

STARTED_AT=$(_now_rfc3339_ms)
CODEX_EXIT=0
TEE_EXIT=0

if [[ "${PRE_CODEX_MUTATION_DETECTED}" -eq 0 ]]; then
  set +e
  codex exec \
    -m gpt-5.5 \
    -c 'model_reasoning_effort="xhigh"' \
    --json \
    - \
    2> "${OUT_DIR}/${run_id}.stderr" \
    < "${SNAPSHOT_PROMPT_PATH}" \
    | tee "${OUT_DIR}/${run_id}.stdout" > "${OUT_DIR}/${run_id}.jsonl"
  pipe=("${PIPESTATUS[@]}")
  CODEX_EXIT="${pipe[0]}"
  TEE_EXIT="${pipe[1]}"
  set -e
fi

ENDED_AT=$(_now_rfc3339_ms)

if [[ "${TEE_EXIT}" -ne 0 ]]; then
  rm -f \
    "${OUT_DIR}/${run_id}.jsonl" \
    "${OUT_DIR}/${run_id}.stdout" \
    "${OUT_DIR}/${run_id}.stderr" \
    "${OUT_DIR}/${run_id}.manifest.txt" 2>/dev/null || true
  printf '[run_codex_audit] error: tee write failed (exit %s); JSONL artifact may be corrupt\n' \
    "${TEE_EXIT}" >&2
  exit 73
fi

VERIFY_OUT_FILE="${OUT_DIR}/${run_id}.verify_stdout.tmp"
set +e
python3 scripts/audit_snapshot.py verify \
  --manifest "${SNAPSHOT_MANIFEST_PATH}" \
  > "${VERIFY_OUT_FILE}" \
  2>/dev/null
VERIFY_EXIT=$?
set -e

if [[ "${VERIFY_EXIT}" -eq 1 ]]; then
  while IFS= read -r _mutated_path; do
    if [[ -n "${_mutated_path}" ]]; then
      BUNDLE_MUTATION_DETECTED=1
      BUNDLE_MUTATION_FILES+=("${_mutated_path}")
    fi
  done < "${VERIFY_OUT_FILE}"
elif [[ "${VERIFY_EXIT}" -ne 0 ]]; then
  BUNDLE_MUTATION_DETECTED=1
  BUNDLE_MUTATION_FILES+=("(audit_snapshot.py verify failed: exit ${VERIFY_EXIT})")
  printf '[run_codex_audit] error: audit_snapshot verify failed (exit %s); forcing AUDIT_FAILED\n' "${VERIFY_EXIT}" >&2
fi
rm -f "${VERIFY_OUT_FILE}"


DURATION_S=$(_duration_seconds "${STARTED_AT}" "${ENDED_AT}")
JSONL_THREAD_ID=$(_extract_jsonl_thread_id "${OUT_DIR}/${run_id}.jsonl")

_primary_deliverables_json() {
  python3 -c "
import json, sys
d = json.load(open(sys.argv[1]))
print(json.dumps([{'path': f['path'], 'sha': f['sha']} for f in d['primary_files']]))
" "${SNAPSHOT_JSON_FILE}"
}

_supporting_context_json() {
  python3 -c "
import json, sys
d = json.load(open(sys.argv[1]))
print(json.dumps([{'path': f['path'], 'sha': f['sha']} for f in d['supporting_files']]))
" "${SNAPSHOT_JSON_FILE}"
}

_repo_relative_out_path() {
  local full="${OUT_DIR}/${run_id}.${1}"
  if [[ "${full}" == /* ]]; then
    local cwd_prefix="${CWD_VAL}/"
    full="${full#"${cwd_prefix}"}"
  fi
  full="${full#./}"
  printf '%s' "${full}"
}

STDOUT_PATH=$(_repo_relative_out_path "stdout")
STDERR_PATH=$(_repo_relative_out_path "stderr")

_bundle_id_sidecar_field=""
if [[ -n "${BUNDLE_ID}" ]]; then
  _bundle_id_sidecar_field="\"bundle_id\":$(_json_escape "${BUNDLE_ID}"),"
fi

_sidecar_json() {
  cat <<EOF
{
  "run_id": $(_json_escape "${run_id}"),
  "codex_cli_version": $(_json_escape "${CODEX_VERSION}"),
  "runner": {
    "hostname": $(_json_escape "${HOSTNAME_VAL}"),
    "cwd": $(_json_escape "${CWD_VAL}"),
    "git_sha": $(_json_escape "${GIT_SHA}"),
    "git_dirty": ${GIT_DIRTY}
  },
  "timing": {
    "started_at": $(_json_escape "${STARTED_AT}"),
    "ended_at": $(_json_escape "${ENDED_AT}"),
    "duration_seconds": ${DURATION_S}
  },
  "process": {
    "exit_code": ${CODEX_EXIT},
    "stdout_path": $(_json_escape "${STDOUT_PATH}"),
    "stderr_path": $(_json_escape "${STDERR_PATH}")
  },
  "stream": {
    "jsonl_thread_id": $(_json_escape "${JSONL_THREAD_ID}")
  },
  "prompt": {
    "audit_template_path": $(_json_escape "${AUDIT_TEMPLATE_PATH}"),
    "audit_template_sha": $(_json_escape "${AUDIT_TEMPLATE_SHA_PRE}"),
    "bundle": {
      ${_bundle_id_sidecar_field}
      "bundle_manifest_sha": $(_json_escape "${BUNDLE_MANIFEST_SHA}"),
      "primary_deliverables": $(_primary_deliverables_json),
      "supporting_context": $(_supporting_context_json)
    }
  }
}
EOF
}

_sidecar_json | _atomic_write "${OUT_DIR}/${run_id}.meta.json"

WRAPPER_EXIT_CODE="${CODEX_EXIT}"

_truncate_failure_reason() {
  local s="$1"
  s=$(printf '%s' "${s}" | tr -d '\n\r')
  if [[ "${#s}" -gt 500 ]]; then
    printf '%s...' "${s:0:497}"
  else
    printf '%s' "${s}"
  fi
}

_synthesize_failure_reason() {
  local exit_code="$1"
  local stderr_path="$2"
  local tail_msg=""
  if [[ -s "${stderr_path}" ]]; then
    tail_msg=$(grep -v '^[[:space:]]*$' "${stderr_path}" 2>/dev/null | tail -1 || true)
  fi
  local reason=""
  if [[ -n "${tail_msg}" ]]; then
    reason=$(printf 'codex exit %s: %s' "${exit_code}" "${tail_msg}")
  else
    reason=$(printf 'codex exit %s' "${exit_code}")
  fi
  _truncate_failure_reason "${reason}"
}

_emit_audit_failed_verdict() {
  local failure_reason="$1"
  cat <<EOF
run_id: $(_yaml_escape_oneline "${run_id}")
verdict_status: AUDIT_FAILED
round: ${ROUND}
target_rounds: ${TARGET_ROUNDS}
finding_counts:
  p1: 0
  p2: 0
  p3: 0
findings: []
failure_reason: $(_yaml_escape_oneline "${failure_reason}")
generated_at: $(_yaml_escape_oneline "${ENDED_AT}")
generated_by: 'scripts/run_codex_audit.sh'
generator_version: '1.0.0'
EOF
}

_parse_verdict_counts_from_yaml() {
  local verdict_path="$1"
  python3 -c "
import sys, re

content = open(sys.argv[1]).read()

def extract_int(key, text):
    m = re.search(r'^\s*' + key + r'\s*:\s*(\d+)', text, re.MULTILINE)
    return int(m.group(1)) if m else 0

p1 = extract_int('p1', content)
p2 = extract_int('p2', content)
p3 = extract_int('p3', content)

sm = re.search(r'^\s*verdict_status\s*:\s*(\S+)', content, re.MULTILINE)
status = sm.group(1).strip(\"'\") if sm else 'AUDIT_FAILED'

print('{} {} {} {}'.format(status, p1, p2, p3))
" "${verdict_path}"
}

AUDIT_FAILED_REASON=""

_probe_stderr=""
_probe_exit=0
_probe_stderr=$(python3 scripts/parse_audit_verdict.py \
  --probe "${OUT_DIR}/${run_id}.jsonl" 2>&1 >/dev/null) \
  || _probe_exit=$?

if [[ "${CODEX_EXIT}" -eq 0 ]] \
   && [[ "${BUNDLE_MUTATION_DETECTED}" -eq 0 ]] \
   && [[ "${_probe_exit}" -eq 0 ]]; then
  _verdict_yaml_content=""
  _full_parse_stderr_file="${OUT_DIR}/${run_id}.parse_stderr.tmp"
  if _verdict_yaml_content=$(python3 scripts/parse_audit_verdict.py \
        --jsonl "${OUT_DIR}/${run_id}.jsonl" \
        --round "${ROUND}" \
        --target-rounds "${TARGET_ROUNDS}" \
        2>"${_full_parse_stderr_file}"); then
    printf '%s' "${_verdict_yaml_content}" | _atomic_write "${OUT_DIR}/${run_id}.verdict.yaml"
    rm -f "${_full_parse_stderr_file}"
  else
    _full_parse_stderr=$(cat "${_full_parse_stderr_file}" 2>/dev/null || true)
    rm -f "${_full_parse_stderr_file}"
    AUDIT_FAILED_REASON=$(_truncate_failure_reason \
      "JSONL parse error: ${_full_parse_stderr:-full parse failed after probe passed}")
    _emit_audit_failed_verdict "${AUDIT_FAILED_REASON}" \
      | _atomic_write "${OUT_DIR}/${run_id}.verdict.yaml"
    if [[ "${WRAPPER_EXIT_CODE}" -eq 0 ]]; then
      WRAPPER_EXIT_CODE=70
    fi
  fi
else
  if [[ "${BUNDLE_MUTATION_DETECTED}" -eq 1 ]]; then
    AUDIT_FAILED_REASON=$(_truncate_failure_reason \
      "bundle file(s) mutated during audit run: ${BUNDLE_MUTATION_FILES[*]}")
  elif [[ "${CODEX_EXIT}" -ne 0 ]]; then
    AUDIT_FAILED_REASON=$(_synthesize_failure_reason \
      "${CODEX_EXIT}" "${OUT_DIR}/${run_id}.stderr")
  else
    AUDIT_FAILED_REASON=$(_truncate_failure_reason \
      "JSONL parse error: ${_probe_stderr:-no parseable agent_message found in JSONL stream}")
  fi

  _emit_audit_failed_verdict "${AUDIT_FAILED_REASON}" \
    | _atomic_write "${OUT_DIR}/${run_id}.verdict.yaml"

  if [[ "${WRAPPER_EXIT_CODE}" -eq 0 ]]; then
    WRAPPER_EXIT_CODE=70
  fi
fi


_verdict_info=$(_parse_verdict_counts_from_yaml "${OUT_DIR}/${run_id}.verdict.yaml")
read -r VERDICT_STATUS P1_COUNT P2_COUNT P3_COUNT <<< "${_verdict_info}"

_optional_bundle_id_entry_field=""
if [[ -n "${BUNDLE_ID}" ]]; then
  _optional_bundle_id_entry_field="\"bundle_id\":$(_json_escape "${BUNDLE_ID}"),"
fi

_optional_failure_reason_field=""
if [[ "${VERDICT_STATUS}" = "AUDIT_FAILED" ]]; then
  _optional_failure_reason_field="\"failure_reason\":$(_json_escape "${AUDIT_FAILED_REASON}"),"
fi

_proposal_entry_json() {
  cat <<EOF
{
  "stage": ${STAGE},
  "agent": $(_json_escape "${AGENT}"),
  "deliverable_path": $(_json_escape "${DELIVERABLE}"),
  "deliverable_sha": $(_json_escape "${SHA_DELIVERABLE}"),
  "run_id": $(_json_escape "${run_id}"),
  ${_optional_bundle_id_entry_field}
  "bundle_manifest_sha": $(_json_escape "${BUNDLE_MANIFEST_SHA}"),
  "artifact_paths": {
    "jsonl": $(_json_escape "$(_repo_relative_out_path "jsonl")"),
    "sidecar": $(_json_escape "$(_repo_relative_out_path "meta.json")"),
    "verdict": $(_json_escape "$(_repo_relative_out_path "verdict.yaml")")
  },
  "verdict": {
    "status": $(_json_escape "${VERDICT_STATUS}"),
    ${_optional_failure_reason_field}
    "round": ${ROUND},
    "target_rounds": ${TARGET_ROUNDS},
    "finding_counts": {
      "p1": ${P1_COUNT},
      "p2": ${P2_COUNT},
      "p3": ${P3_COUNT}
    }
  }
}
EOF
}

_proposal_entry_json | _atomic_write "${OUT_DIR}/${run_id}.audit_artifact_entry.json"

printf '[run_codex_audit] run_id=%s verdict=%s exit=%s\n' \
  "${run_id}" "${VERDICT_STATUS}" "${WRAPPER_EXIT_CODE}" >&2

[[ "${WRAPPER_EXIT_CODE}" -eq 0 ]] && exit 0 || exit "${WRAPPER_EXIT_CODE}"
