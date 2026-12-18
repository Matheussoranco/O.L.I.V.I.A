#!/usr/bin/env bash
set -euo pipefail

if [[ "${ARS_UPDATE_CHECK:-}" == "0" ]]; then
  exit 0
fi

if [[ -z "${CLAUDE_PLUGIN_ROOT:-}" ]]; then
  exit 0
fi
LOCAL_MANIFEST="${CLAUDE_PLUGIN_ROOT}/.claude-plugin/plugin.json"
if [[ ! -r "${LOCAL_MANIFEST}" ]]; then
  exit 0
fi

VERSION_CORE_RE='^[0-9]+(\.[0-9]+){1,3}$'
VERSION_PRERELEASE_RE='^[0-9]+(\.[0-9]+){1,3}[-._](0|[1-9][0-9]*|(rc|alpha|beta|pre|dev|post|rev|build)([.-]?[0-9]+)?)$'
is_valid_version() {
  [[ ${#1} -le 32 ]] || return 1
  [[ "$1" =~ $VERSION_CORE_RE ]] && return 0
  [[ "$1" =~ $VERSION_PRERELEASE_RE ]]
}

VERSION_RE='"version"[[:space:]]*:[[:space:]]*"([0-9][0-9A-Za-z.+-]*)"'

extract_version() {
  local content="$1"
  if [[ "${content}" =~ ${VERSION_RE} ]]; then
    printf '%s' "${BASH_REMATCH[1]}"
  fi
}

LOCAL_CONTENT=""
{ LOCAL_CONTENT="$(cat "${LOCAL_MANIFEST}")" || true; } 2>/dev/null
LOCAL_VER="$(extract_version "${LOCAL_CONTENT}")"
if [[ -z "${LOCAL_VER}" ]] || ! is_valid_version "${LOCAL_VER}"; then
  exit 0
fi

if [[ -z "${ARS_UPDATE_CHECK_STATE_DIR:-}" && -z "${HOME:-}" ]]; then
  exit 0
fi
STATE_DIR="${ARS_UPDATE_CHECK_STATE_DIR:-$HOME/.cache/ars}"
CACHE_FILE="${STATE_DIR}/update-check"

if [[ -f "${CACHE_FILE}" ]]; then
  FRESH="$(find "${CACHE_FILE}" -mmin -1440 2>/dev/null || true)"
  if [[ -n "${FRESH}" ]]; then
    CACHED=""
    {
      while IFS= read -r CACHED || [[ -n "${CACHED}" ]]; do
        break
      done < "${CACHE_FILE}"
    } 2>/dev/null || true
    CACHED_STATE="${CACHED%% *}"
    _REST="${CACHED#* }"
    CACHED_LOCAL="${_REST%% *}"
    CACHED_REMOTE="${_REST#* }"
    if [[ "${CACHED}" != *" "*" "* ]]; then
      CACHED_STATE=""
      CACHED_LOCAL=""
      CACHED_REMOTE=""
    fi
    if [[ "${CACHED_LOCAL}" == "${LOCAL_VER}" ]] \
      && is_valid_version "${CACHED_LOCAL}" \
      && is_valid_version "${CACHED_REMOTE}"; then
      case "${CACHED_STATE}" in
        UP_TO_DATE)
          exit 0
          ;;
        UPDATE_AVAILABLE)
          printf 'UPDATE_AVAILABLE %s %s\n' "${CACHED_LOCAL}" "${CACHED_REMOTE}"
          exit 0
          ;;
      esac
    fi
  fi
fi

if ! command -v curl >/dev/null 2>&1; then
  exit 0
fi
REMOTE_URL="${ARS_UPDATE_CHECK_REMOTE_URL:-https://raw.githubusercontent.com/Imbad0202/academic-research-skills/main/.claude-plugin/plugin.json}"
CURL_RC=0
{ REMOTE_CONTENT="$(curl -fsSL --max-time 3 "${REMOTE_URL}")" || CURL_RC=$?; } 2>/dev/null
if [[ "${CURL_RC}" -ne 0 ]]; then
  exit 0
fi
REMOTE_VER="$(extract_version "${REMOTE_CONTENT}")"
if [[ -z "${REMOTE_VER}" ]] || ! is_valid_version "${REMOTE_VER}"; then
  exit 0
fi

mkdir -p "${STATE_DIR}" 2>/dev/null || exit 0
if [[ "${LOCAL_VER}" == "${REMOTE_VER}" ]]; then
  STATE="UP_TO_DATE"
else
  STATE="UPDATE_AVAILABLE"
fi
TMP_FILE="${CACHE_FILE}.tmp.$$"
{
  printf '%s %s %s\n' "${STATE}" "${LOCAL_VER}" "${REMOTE_VER}" > "${TMP_FILE}" \
    && mv -f "${TMP_FILE}" "${CACHE_FILE}"
} 2>/dev/null || { rm -f "${TMP_FILE}" 2>/dev/null || :; exit 0; }

if [[ "${STATE}" == "UPDATE_AVAILABLE" ]]; then
  printf 'UPDATE_AVAILABLE %s %s\n' "${LOCAL_VER}" "${REMOTE_VER}"
fi
exit 0
