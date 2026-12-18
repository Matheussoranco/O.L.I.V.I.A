from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

GUARD_DIR = Path(__file__).resolve().parent / "cross_model_verification"

OPENAI_GUARD = GUARD_DIR / "openai_has_completed_web_search.jq"
OPENAI_TEXT = GUARD_DIR / "openai_text.jq"
OPENAI_SOURCES = GUARD_DIR / "openai_sources.jq"
GEMINI_GUARD = GUARD_DIR / "gemini_is_grounded.jq"
GEMINI_SOURCES = GUARD_DIR / "gemini_sources.jq"

ALL_FILTERS = [OPENAI_GUARD, OPENAI_TEXT, OPENAI_SOURCES, GEMINI_GUARD, GEMINI_SOURCES]


_JQ_PATH = shutil.which("jq")


def _require_jq() -> str:
    assert _JQ_PATH is not None, (
        "jq is required to test the cross-model grounding guards but was not found on PATH. "
        "Install jq (it is the runtime the documented bash patterns depend on); do not skip."
    )
    return _JQ_PATH


def _run_jq_raw(filter_path: Path, json_text: str, *, raw: bool = False, exit_test: bool = False):
    jq = _require_jq()
    args = [jq]
    if exit_test:
        args.append("-e")
    if raw:
        args.append("-r")
    args += ["-f", str(filter_path)]
    proc = subprocess.run(args, input=json_text, capture_output=True, text=True)
    return proc.returncode, proc.stdout.strip()


def _run_jq(filter_path: Path, payload: dict, *, raw: bool = False, exit_test: bool = False):
    return _run_jq_raw(filter_path, json.dumps(payload), raw=raw, exit_test=exit_test)


def test_jq_version_diagnostic():
    jq = _require_jq()
    out = subprocess.run([jq, "--version"], capture_output=True, text=True).stdout.strip()
    print(f"jq under test: {out}")
    assert out.startswith("jq")


def test_all_canonical_filters_exist_and_parse():
    for f in ALL_FILTERS:
        assert f.is_file(), f"missing canonical filter: {f}"
        rc, _ = _run_jq_raw(f, "null")
        assert rc == 0, f"{f.name} did not compile+run cleanly on null input"



OPENAI_GROUNDED = {
    "output": [
        {"type": "web_search_call", "status": "completed"},
        {
            "type": "message",
            "content": [
                {
                    "type": "output_text",
                    "text": "VERIFIED",
                    "annotations": [
                        {"type": "url_citation", "url": "https://doi.org/10.1/a"},
                        {"type": "url_citation", "url": "https://example.org/b"},
                    ],
                }
            ],
        },
    ]
}

OPENAI_FROM_MEMORY = {
    "output": [
        {
            "type": "message",
            "content": [{"type": "output_text", "text": "VERIFIED", "annotations": []}],
        }
    ]
}

OPENAI_SEARCH_NO_CITATION = {
    "output": [
        {"type": "web_search_call", "status": "completed"},
        {
            "type": "message",
            "content": [{"type": "output_text", "text": "VERIFIED", "annotations": []}],
        },
    ]
}


def test_openai_grounded_passes_guard():
    rc, _ = _run_jq(OPENAI_GUARD, OPENAI_GROUNDED, exit_test=True)
    assert rc == 0


def test_openai_from_memory_fails_guard():
    rc, _ = _run_jq(OPENAI_GUARD, OPENAI_FROM_MEMORY, exit_test=True)
    assert rc != 0


def test_openai_grounded_extracts_text_and_sources():
    _, text = _run_jq(OPENAI_TEXT, OPENAI_GROUNDED, raw=True)
    assert text == "VERIFIED"
    _, sources = _run_jq(OPENAI_SOURCES, OPENAI_GROUNDED, raw=True)
    assert sources == "https://doi.org/10.1/a, https://example.org/b"


def test_openai_search_without_citation_yields_blank_sources():
    _, sources = _run_jq(OPENAI_SOURCES, OPENAI_SEARCH_NO_CITATION, raw=True)
    assert sources == ""



GEMINI_GROUNDED = {
    "candidates": [
        {
            "content": {"parts": [{"text": "VERIFIED"}]},
            "groundingMetadata": {
                "webSearchQueries": ["smith 2020 journal"],
                "groundingChunks": [
                    {"web": {"uri": "https://doi.org/10.1/a"}},
                    {"web": {"uri": "https://example.org/b"}},
                    {"web": {"uri": "https://uncited.org/c"}},
                ],
                "groundingSupports": [{"groundingChunkIndices": [0, 1]}],
            },
        }
    ]
}

GEMINI_SEARCH_NO_SUPPORT = {
    "candidates": [
        {
            "content": {"parts": [{"text": "VERIFIED"}]},
            "groundingMetadata": {
                "webSearchQueries": ["smith 2020"],
                "groundingChunks": [{"web": {"uri": "https://doi.org/10.1/a"}}],
            },
        }
    ]
}

GEMINI_NEGATIVE_INDEX = {
    "candidates": [
        {
            "content": {"parts": [{"text": "VERIFIED"}]},
            "groundingMetadata": {
                "webSearchQueries": ["q"],
                "groundingChunks": [
                    {"web": {"uri": "https://first.org"}},
                    {"web": {"uri": "https://last.org"}},
                ],
                "groundingSupports": [{"groundingChunkIndices": [-1]}],
            },
        }
    ]
}

GEMINI_STRING_INDEX = {
    "candidates": [
        {
            "content": {"parts": [{"text": "VERIFIED"}]},
            "groundingMetadata": {
                "webSearchQueries": ["q"],
                "groundingChunks": [{"web": {"uri": "https://a.org"}}],
                "groundingSupports": [{"groundingChunkIndices": ["0"]}],
            },
        }
    ]
}

GEMINI_OUT_OF_RANGE = {
    "candidates": [
        {
            "content": {"parts": [{"text": "VERIFIED"}]},
            "groundingMetadata": {
                "webSearchQueries": ["q"],
                "groundingChunks": [{"web": {"uri": "https://a.org"}}],
                "groundingSupports": [{"groundingChunkIndices": [5]}],
            },
        }
    ]
}


def test_gemini_grounded_passes_guard():
    rc, _ = _run_jq(GEMINI_GUARD, GEMINI_GROUNDED, exit_test=True)
    assert rc == 0


def test_gemini_search_without_support_fails_guard():
    rc, _ = _run_jq(GEMINI_GUARD, GEMINI_SEARCH_NO_SUPPORT, exit_test=True)
    assert rc != 0


def _gemini_supports(support_objs, chunks=None):
    return {
        "candidates": [
            {
                "content": {"parts": [{"text": "VERIFIED"}]},
                "groundingMetadata": {
                    "webSearchQueries": ["q"],
                    "groundingChunks": chunks if chunks is not None else [{"web": {"uri": "X"}}],
                    "groundingSupports": support_objs,
                },
            }
        ]
    }


@pytest.mark.parametrize(
    "support_objs",
    [
        [{}],
        [{"groundingChunkIndices": []}],
        [{"groundingChunkIndices": [-1]}],
        [{"groundingChunkIndices": ["0"]}],
        [{"groundingChunkIndices": [5]}],
    ],
    ids=["no-indices", "empty-indices", "negative", "string", "out-of-range"],
)
def test_gemini_guard_fails_closed_without_valid_supported_index(support_objs):
    rc, _ = _run_jq(GEMINI_GUARD, _gemini_supports(support_objs), exit_test=True)
    assert rc != 0


_GUARD_DERIVE_CASES = [
    (
        "multi-candidate-cand0-unsupported",
        [
            {"groundingMetadata": {"webSearchQueries": ["q"], "groundingChunks": [{"web": {"uri": "X"}}], "groundingSupports": [{"groundingChunkIndices": []}]}},
            {"groundingMetadata": {"webSearchQueries": ["q"], "groundingChunks": [{"web": {"uri": "Y"}}], "groundingSupports": [{"groundingChunkIndices": [0]}]}},
        ],
        False,
    ),
    (
        "fractional-index",
        [{"groundingMetadata": {"webSearchQueries": ["q"], "groundingChunks": [{"web": {"uri": "X"}}], "groundingSupports": [{"groundingChunkIndices": [0.5]}]}}],
        False,
    ),
    (
        "non-string-uri",
        [{"groundingMetadata": {"webSearchQueries": ["q"], "groundingChunks": [{"web": {"uri": 123}}], "groundingSupports": [{"groundingChunkIndices": [0]}]}}],
        False,
    ),
    (
        "legit-grounded",
        [{"groundingMetadata": {"webSearchQueries": ["q"], "groundingChunks": [{"web": {"uri": "A"}}], "groundingSupports": [{"groundingChunkIndices": [0]}]}}],
        True,
    ),
]


@pytest.mark.parametrize(
    "candidates,should_pass",
    [(c, p) for _, c, p in _GUARD_DERIVE_CASES],
    ids=[label for label, _, _ in _GUARD_DERIVE_CASES],
)
def test_gemini_guard_derives_from_extractor(candidates, should_pass):
    payload = {"candidates": candidates}
    rc, _ = _run_jq(GEMINI_GUARD, payload, exit_test=True)
    assert (rc == 0) == should_pass


def test_gemini_guard_pass_implies_sources_nonblank():
    for _, candidates, should_pass in _GUARD_DERIVE_CASES:
        payload = {"candidates": candidates}
        rc, _ = _run_jq(GEMINI_GUARD, payload, exit_test=True)
        _, src = _run_jq(GEMINI_SOURCES, payload, raw=True)
        if rc == 0:
            assert src != "", f"guard passed but sources blank for {candidates!r}"

    no_search = {"candidates": [{"groundingMetadata": {"groundingChunks": [{"web": {"uri": "X"}}], "groundingSupports": [{"groundingChunkIndices": [0]}]}}]}
    rc_ns, _ = _run_jq(GEMINI_GUARD, no_search, exit_test=True)
    _, src_ns = _run_jq(GEMINI_SOURCES, no_search, raw=True)
    assert rc_ns != 0 and src_ns != ""


def test_gemini_sources_only_from_supported_chunks():
    _, sources = _run_jq(GEMINI_SOURCES, GEMINI_GROUNDED, raw=True)
    assert sources == "https://doi.org/10.1/a, https://example.org/b"
    assert "uncited.org" not in sources


def test_gemini_negative_index_fails_closed():
    rc, sources = _run_jq(GEMINI_SOURCES, GEMINI_NEGATIVE_INDEX, raw=True)
    assert rc == 0
    assert sources == ""


def test_gemini_string_index_fails_closed():
    rc, sources = _run_jq(GEMINI_SOURCES, GEMINI_STRING_INDEX, raw=True)
    assert rc == 0
    assert sources == ""


def test_gemini_out_of_range_index_fails_closed():
    rc, sources = _run_jq(GEMINI_SOURCES, GEMINI_OUT_OF_RANGE, raw=True)
    assert rc == 0
    assert sources == ""



GEMINI_SUPPORTS_NOT_ARRAY = {
    "candidates": [
        {
            "content": {"parts": [{"text": "VERIFIED"}]},
            "groundingMetadata": {
                "webSearchQueries": ["q"],
                "groundingSupports": {"bogus": 1},
            },
        }
    ]
}

GEMINI_QUERIES_NOT_ARRAY = {
    "candidates": [
        {
            "content": {"parts": [{"text": "VERIFIED"}]},
            "groundingMetadata": {
                "webSearchQueries": "q",
                "groundingSupports": [{"groundingChunkIndices": [0]}],
            },
        }
    ]
}

GEMINI_CHUNKS_NOT_ARRAY = {
    "candidates": [
        {
            "content": {"parts": [{"text": "VERIFIED"}]},
            "groundingMetadata": {
                "groundingChunks": "oops",
                "groundingSupports": [{"groundingChunkIndices": [0]}],
            },
        }
    ]
}

GEMINI_URI_NOT_STRING = {
    "candidates": [
        {
            "content": {"parts": [{"text": "VERIFIED"}]},
            "groundingMetadata": {
                "groundingChunks": [{"web": {"uri": 123}}],
                "groundingSupports": [{"groundingChunkIndices": [0]}],
            },
        }
    ]
}


def test_gemini_guard_fails_closed_on_non_array_supports():
    rc, _ = _run_jq(GEMINI_GUARD, GEMINI_SUPPORTS_NOT_ARRAY, exit_test=True)
    assert rc != 0


def test_gemini_guard_fails_closed_on_non_array_queries():
    rc, _ = _run_jq(GEMINI_GUARD, GEMINI_QUERIES_NOT_ARRAY, exit_test=True)
    assert rc != 0


def test_gemini_sources_fails_closed_on_non_array_chunks():
    rc, sources = _run_jq(GEMINI_SOURCES, GEMINI_CHUNKS_NOT_ARRAY, raw=True)
    assert rc == 0
    assert sources == ""


def test_gemini_sources_fails_closed_on_non_string_uri():
    rc, sources = _run_jq(GEMINI_SOURCES, GEMINI_URI_NOT_STRING, raw=True)
    assert rc == 0
    assert sources == ""


OPENAI_URL_NOT_STRING = {
    "output": [
        {"type": "web_search_call", "status": "completed"},
        {
            "type": "message",
            "content": [
                {
                    "type": "output_text",
                    "text": "VERIFIED",
                    "annotations": [{"type": "url_citation", "url": True}],
                }
            ],
        },
    ]
}

OPENAI_URL_OBJECT = {
    "output": [
        {"type": "web_search_call", "status": "completed"},
        {
            "type": "message",
            "content": [
                {
                    "type": "output_text",
                    "text": "VERIFIED",
                    "annotations": [{"type": "url_citation", "url": {"n": 1}}],
                }
            ],
        },
    ]
}


def test_openai_sources_fails_closed_on_non_string_url():
    rc, sources = _run_jq(OPENAI_SOURCES, OPENAI_URL_NOT_STRING, raw=True)
    assert rc == 0
    assert sources == ""


def test_openai_sources_fails_closed_on_object_url():
    rc, sources = _run_jq(OPENAI_SOURCES, OPENAI_URL_OBJECT, raw=True)
    assert rc == 0
    assert sources == ""



GEMINI_CANDIDATES_NOT_ARRAY = {
    "candidates": {
        "0": {
            "groundingMetadata": {
                "webSearchQueries": ["q"],
                "groundingChunks": [{"web": {"uri": "https://leak.org"}}],
                "groundingSupports": [{"groundingChunkIndices": [0]}],
            }
        }
    }
}

OPENAI_OUTPUT_NOT_ARRAY = {
    "output": {
        "a": {"type": "web_search_call", "status": "completed"},
        "b": {
            "type": "message",
            "content": [
                {
                    "type": "output_text",
                    "text": "VERIFIED",
                    "annotations": [{"type": "url_citation", "url": "https://leak.org"}],
                }
            ],
        },
    }
}


def test_gemini_guard_fails_closed_on_non_array_candidates():
    rc, _ = _run_jq(GEMINI_GUARD, GEMINI_CANDIDATES_NOT_ARRAY, exit_test=True)
    assert rc != 0


def test_gemini_sources_fails_closed_on_non_array_candidates():
    rc, sources = _run_jq(GEMINI_SOURCES, GEMINI_CANDIDATES_NOT_ARRAY, raw=True)
    assert rc == 0
    assert sources == ""


def test_openai_guard_fails_closed_on_non_array_output():
    rc, _ = _run_jq(OPENAI_GUARD, OPENAI_OUTPUT_NOT_ARRAY, exit_test=True)
    assert rc != 0


def test_openai_sources_fails_closed_on_non_array_output():
    rc, sources = _run_jq(OPENAI_SOURCES, OPENAI_OUTPUT_NOT_ARRAY, raw=True)
    assert rc == 0
    assert sources == ""



OPENAI_CONTENT_NOT_ARRAY = {
    "output": [
        {"type": "web_search_call", "status": "completed"},
        {
            "type": "message",
            "content": {
                "x": {
                    "type": "output_text",
                    "text": "VERIFIED",
                    "annotations": [{"type": "url_citation", "url": "https://leak.org"}],
                }
            },
        },
    ]
}

OPENAI_ANNOTATIONS_NOT_ARRAY = {
    "output": [
        {
            "type": "message",
            "content": [
                {
                    "type": "output_text",
                    "text": "VERIFIED",
                    "annotations": {"x": {"type": "url_citation", "url": "https://leak.org"}},
                }
            ],
        }
    ]
}


def test_openai_sources_fails_closed_on_non_array_content():
    rc, sources = _run_jq(OPENAI_SOURCES, OPENAI_CONTENT_NOT_ARRAY, raw=True)
    assert rc == 0
    assert sources == ""


def test_openai_sources_fails_closed_on_non_array_annotations():
    rc, sources = _run_jq(OPENAI_SOURCES, OPENAI_ANNOTATIONS_NOT_ARRAY, raw=True)
    assert rc == 0
    assert sources == ""


def test_openai_text_fails_closed_on_non_array_content():
    rc, text = _run_jq(OPENAI_TEXT, OPENAI_CONTENT_NOT_ARRAY, raw=True)
    assert rc == 0
    assert text == ""


def test_openai_text_fails_closed_on_non_string_text():
    payload = {
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": {"bad": 1}}]}
        ]
    }
    rc, text = _run_jq(OPENAI_TEXT, payload, raw=True)
    assert rc == 0
    assert text == ""


@pytest.mark.parametrize(
    "filter_path,payload",
    [
        (OPENAI_GUARD, {"output": [5]}),
        (OPENAI_TEXT, {"output": [5]}),
        (OPENAI_SOURCES, {"output": [5]}),
        (OPENAI_TEXT, {"output": [{"type": "message", "content": [7]}]}),
        (OPENAI_SOURCES, {"output": [{"type": "message", "content": [7]}]}),
        (OPENAI_SOURCES, {"output": [{"type": "message", "content": [{"type": "output_text", "annotations": [9]}]}]}),
    ],
    ids=["guard-output", "text-output", "sources-output", "text-content", "sources-content", "sources-annotations"],
)
def test_openai_filters_skip_non_object_array_elements(filter_path, payload):
    rc, out = _run_jq(filter_path, payload, raw=(filter_path is not OPENAI_GUARD),
                      exit_test=(filter_path is OPENAI_GUARD))
    if filter_path is OPENAI_GUARD:
        assert rc != 0
    else:
        assert rc == 0 and out == ""


_GEMINI_NONOBJECT_CASES = [
    {"candidates": [5]},
    {"candidates": [{"groundingMetadata": 5}]},
    {"candidates": [{"groundingMetadata": {
        "webSearchQueries": ["q"],
        "groundingChunks": [{"web": {"uri": "https://ok.org"}}],
        "groundingSupports": [5],
    }}]},
    {"candidates": [{"groundingMetadata": {
        "webSearchQueries": ["q"],
        "groundingChunks": [5],
        "groundingSupports": [{"groundingChunkIndices": [0]}],
    }}]},
    {"candidates": [{"groundingMetadata": {
        "webSearchQueries": ["q"],
        "groundingChunks": [{"web": 5}],
        "groundingSupports": [{"groundingChunkIndices": [0]}],
    }}]},
]


@pytest.mark.parametrize(
    "payload",
    _GEMINI_NONOBJECT_CASES,
    ids=["candidates0", "groundingMetadata", "groundingSupports-elem", "groundingChunks-elem", "web"],
)
def test_gemini_guard_fails_closed_on_non_object_dereference(payload):
    rc, _ = _run_jq(GEMINI_GUARD, payload, exit_test=True)
    assert rc == 1, f"expected clean fail-closed (rc 1), got rc {rc} (rc 5 = jq crash)"


@pytest.mark.parametrize(
    "payload",
    _GEMINI_NONOBJECT_CASES,
    ids=["candidates0", "groundingMetadata", "groundingSupports-elem", "groundingChunks-elem", "web"],
)
def test_gemini_sources_fails_closed_on_non_object_dereference(payload):
    rc, sources = _run_jq(GEMINI_SOURCES, payload, raw=True)
    assert rc == 0, f"expected clean exit (rc 0), got rc {rc} (rc 5 = jq crash)"
    assert sources == "", f"malformed dereference must not fabricate a source, got {sources!r}"


@pytest.mark.parametrize(
    "root", [5, "x", True, [], {}, 1.5, None],
    ids=["int", "str", "bool", "array", "object", "float", "null"],
)
def test_gemini_filters_fail_closed_on_non_object_root(root):
    rc_g, _ = _run_jq(GEMINI_GUARD, root, exit_test=True)
    rc_s, sources = _run_jq(GEMINI_SOURCES, root, raw=True)
    assert rc_g != 5, f"guard crashed (rc 5) on root {root!r}"
    assert rc_g != 0, f"guard must not pass an ungrounded non-object root {root!r}"
    assert rc_s == 0 and sources == "", f"sources must be blank, no crash, on root {root!r} (got rc {rc_s}, {sources!r})"




def test_mutation_accept_all_guard_would_be_caught():
    jq = _require_jq()
    rc_real, _ = _run_jq(OPENAI_GUARD, OPENAI_FROM_MEMORY, exit_test=True)
    rc_mut = subprocess.run(
        [jq, "-e", "true"], input=json.dumps(OPENAI_FROM_MEMORY), capture_output=True, text=True
    ).returncode
    assert rc_real != 0, "real OpenAI guard should reject a from-memory response"
    assert rc_mut == 0, "accept-all mutant should pass it — confirms the fixture discriminates"

    rc_real_g, _ = _run_jq(GEMINI_GUARD, GEMINI_SEARCH_NO_SUPPORT, exit_test=True)
    rc_mut_g = subprocess.run(
        [jq, "-e", "true"],
        input=json.dumps(GEMINI_SEARCH_NO_SUPPORT),
        capture_output=True,
        text=True,
    ).returncode
    assert rc_real_g != 0
    assert rc_mut_g == 0


def test_mutation_naive_sources_would_leak_negative_index():
    jq = _require_jq()
    naive = (
        "(.candidates[0].groundingMetadata.groundingChunks // []) as $chunks "
        "| [ .candidates[0].groundingMetadata.groundingSupports[]?.groundingChunkIndices[]? ] "
        "| unique | [ .[] | $chunks[.].web.uri // empty ] | unique | join(\", \")"
    )
    naive_out = subprocess.run(
        [jq, "-r", naive],
        input=json.dumps(GEMINI_NEGATIVE_INDEX),
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert naive_out == "https://last.org"
    _, canonical_out = _run_jq(GEMINI_SOURCES, GEMINI_NEGATIVE_INDEX, raw=True)
    assert canonical_out == ""
    assert naive_out != canonical_out
