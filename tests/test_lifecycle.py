#!/usr/bin/env -S uv run --script
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Regression tests for local lifecycle contracts."""

import runpy
import unittest
from pathlib import Path


def load(name):
    return runpy.run_path(
        str(
            Path(__file__).resolve().parents[1] / "skills/github-project/scripts" / name
        )
    )


class LifecycleTests(unittest.TestCase):
    def test_approval_is_not_verification(self):
        classify = load("findings.py")["classify"]
        row = {
            "id": "f",
            "source": "bot",
            "root_cause": "scope",
            "evidence": "test",
            "revision": "a",
            "verdict": "refuted",
            "disposition": "rejected",
            "reason": "not applicable",
            "approved": True,
        }
        self.assertTrue(classify([row], "a")[0]["open"])
        row["verified_revision"] = "a"
        group = classify([row, dict(row, id="second", verdict="duplicate")], "a")[0]
        self.assertFalse(group["open"])
        self.assertEqual(group["findings"][1]["canonical"], "f")
        self.assertTrue(classify([row], "b")[0]["open"])


if __name__ == "__main__":
    unittest.main()
