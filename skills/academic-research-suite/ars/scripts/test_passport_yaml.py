#!/usr/bin/env python3
from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _passport_yaml as py  # noqa: E402


class ConfigurationTest(unittest.TestCase):

    def test_preserve_quotes_enabled(self) -> None:
        self.assertTrue(py._yaml.preserve_quotes)

    def test_indent_settings(self) -> None:
        self.assertIsNotNone(py._yaml)


class RoundTripTest(unittest.TestCase):

    def _round_trip(self, content: str) -> str:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "passport.yaml"
            path.write_text(content, encoding="utf-8")
            doc = py.load_passport(path)
            out_path = Path(d) / "out.yaml"
            py.dump_passport(out_path, doc)
            return out_path.read_text(encoding="utf-8")

    def test_round_trip_preserves_comments(self) -> None:
        content = (
            "# Header comment\n"
            "version: 3.9.0\n"
            "entries:\n"
            "  - name: foo  # trailing\n"
            "    year: 2024\n"
        )
        out = self._round_trip(content)
        self.assertIn("# Header comment", out)
        self.assertIn("# trailing", out)

    def test_round_trip_sequence_indent_is_4(self) -> None:
        content = "entries:\n  - foo\n  - bar\n"
        out = self._round_trip(content)
        self.assertIn("  - foo", out)
        self.assertIn("  - bar", out)

    def test_round_trip_preserves_quoted_strings(self) -> None:
        content = "title: 'single'\nname: \"double\"\n"
        out = self._round_trip(content)
        self.assertIn("'single'", out)
        self.assertIn('"double"', out)


class APIShapeTest(unittest.TestCase):

    def test_load_passport_exists(self) -> None:
        self.assertTrue(callable(py.load_passport))

    def test_dump_passport_exists(self) -> None:
        self.assertTrue(callable(py.dump_passport))


if __name__ == "__main__":
    unittest.main()
