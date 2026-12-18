from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
LINT = REPO / "scripts" / "check_cross_model_verification_sync.py"
DOC = REPO / "shared" / "cross_model_verification.md"

REINLINE_OLD = 'cites="$(jq -r -f "$GUARD/gemini_sources.jq" <<<"$body")"'
REINLINE_NEW = (
    'cites="$(jq -r \'[ .candidates[0].groundingMetadata.groundingSupports[]?'
    '.groundingChunkIndices[]? ]\' <<<"$body")"'
)


def _load_lint():
    spec = importlib.util.spec_from_file_location("xmv_sync_lint", LINT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _assert_lint_fails_on_mutation(tmp_path, monkeypatch, old: str, new: str):
    mod = _load_lint()
    mutated = DOC.read_text(encoding="utf-8").replace(old, new)
    assert mutated != DOC.read_text(encoding="utf-8"), f"mutation {old!r}→{new!r} was a no-op"
    fake = tmp_path / "cross_model_verification.md"
    fake.write_text(mutated, encoding="utf-8")
    monkeypatch.setattr(mod, "DOC", fake)
    assert mod.main() == 1


def test_lint_passes_real_tree():
    assert _load_lint().main() == 0


def test_required_filters_all_exist_on_disk():
    mod = _load_lint()
    for name in mod.REQUIRED_FILTERS:
        assert (mod.GUARD_DIR / name).is_file(), f"canonical filter absent: {name}"


@pytest.mark.parametrize(
    "old,new",
    [
        ("gemini_is_grounded.jq", "gemini_RENAMED.jq"),
        ("NOT_SEARCHED", "OK_FINE"),
        ("CROSS-MODEL-ERROR", "oops"),
    ],
    ids=["filter-ref-dropped", "not-searched-dropped", "cross-model-error-dropped"],
)
def test_lint_fails_on_doc_mutation(tmp_path, monkeypatch, old, new):
    _assert_lint_fails_on_mutation(tmp_path, monkeypatch, old, new)


def test_lint_fails_when_guard_reinlined(tmp_path, monkeypatch):
    _assert_lint_fails_on_mutation(tmp_path, monkeypatch, REINLINE_OLD, REINLINE_NEW)


def test_lint_fails_when_jq_f_only_in_comment(tmp_path, monkeypatch):
    _assert_lint_fails_on_mutation(
        tmp_path,
        monkeypatch,
        REINLINE_OLD,
        '# ' + REINLINE_OLD + '\n  cites="$(jq -r ".candidates[0].x" <<<"$body")"',
    )


def test_lint_fails_when_jq_f_only_in_trailing_comment(tmp_path, monkeypatch):
    _assert_lint_fails_on_mutation(
        tmp_path,
        monkeypatch,
        REINLINE_OLD,
        'cites="$(jq -r ".candidates[0].x" <<<"$body")"  # ' + REINLINE_OLD,
    )


def test_lint_fails_on_double_quoted_inline_grounding_jq(tmp_path, monkeypatch):
    _assert_lint_fails_on_mutation(
        tmp_path,
        monkeypatch,
        REINLINE_OLD,
        'cites="$(jq -r "[.candidates[0].groundingMetadata.groundingChunks[].web.uri]" <<<"$body")"',
    )



def test_lint_fails_if_compat_drops_normalizer_invocation(tmp_path, monkeypatch):
    _assert_lint_fails_on_mutation(
        tmp_path, monkeypatch,
        'printf \'%s\' "$text" | python3 "$GUARD/normalize_compat_verdict.py"',
        'first="$(printf \'%s\' "$text" | grep -oiE \'(NOT_FOUND|MISMATCH)\' | head -1)"',
    )


def test_lint_fails_if_normalizer_only_in_comment(tmp_path, monkeypatch):
    _assert_lint_fails_on_mutation(
        tmp_path, monkeypatch,
        'printf \'%s\' "$text" | python3 "$GUARD/normalize_compat_verdict.py"',
        '# normalize via python3 "$GUARD/normalize_compat_verdict.py"\n    echo "STATUS: $text"',
    )


def test_lint_fails_if_compat_block_identifier_lost_v2(tmp_path, monkeypatch):
    _assert_lint_fails_on_mutation(
        tmp_path, monkeypatch,
        'endpoint="${ARS_OPENAI_COMPAT_BASE_URL%/}/chat/completions"',
        'endpoint="$(build_endpoint)"',
    )


def test_lint_fails_if_openai_base_url_expansion_reintroduced(tmp_path, monkeypatch):
    _assert_lint_fails_on_mutation(
        tmp_path, monkeypatch,
        'endpoint="${ARS_OPENAI_COMPAT_BASE_URL%/}/chat/completions"',
        'endpoint="${OPENAI_BASE_URL:-https://api.openai.com}/v1/chat/completions"',
    )


def test_lint_fails_if_double_v1_reintroduced(tmp_path, monkeypatch):
    _assert_lint_fails_on_mutation(
        tmp_path, monkeypatch,
        'endpoint="${ARS_OPENAI_COMPAT_BASE_URL%/}/chat/completions"',
        'endpoint="${ARS_OPENAI_COMPAT_BASE_URL%/}/v1/v1/chat/completions"',
    )


def test_lint_allows_openai_base_url_in_prose(tmp_path, monkeypatch):
    mod = _load_lint()
    text = DOC.read_text(encoding="utf-8")
    injected = text.replace(
        "## API Call Patterns",
        "We deliberately never read `OPENAI_BASE_URL` here.\n\n## API Call Patterns",
        1,
    )
    assert injected != text
    fake = tmp_path / "cross_model_verification.md"
    fake.write_text(injected, encoding="utf-8")
    monkeypatch.setattr(mod, "DOC", fake)
    assert mod.main() == 0



def test_bash_blocks_includes_unterminated_final_block():
    mod = _load_lint()
    text = 'intro\n\n```bash\nendpoint="${OPENAI_BASE_URL:-x}/chat/completions"\n'
    blocks = mod._bash_blocks(text)
    recovered = [ln for b in blocks for ln in b]
    assert any("OPENAI_BASE_URL" in ln for ln in recovered), (
        "unterminated final ```bash block was dropped — its OPENAI_BASE_URL expansion would "
        f"escape the bash-scanning checks (fail-OPEN). Recovered lines: {recovered!r}"
    )
