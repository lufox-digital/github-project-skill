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
    def test_input(self):
        classify = load("findings.py")["classify"]
        for invalid in ({}, "", None, [None]):
            with self.assertRaises(ValueError):
                classify(invalid, "a")
        self.assertEqual(classify([], "a"), [])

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
        accepted = dict(
            row, disposition="risk-accepted", verdict="confirmed", reason="déjà vu"
        )
        for value in ("   ", True, None):
            self.assertTrue(
                classify([dict(accepted, acceptance_reference=value)], "a")[0]["open"]
            )
        self.assertFalse(
            classify([dict(accepted, acceptance_reference="D1")], "a")[0]["open"]
        )
        group = classify([row, dict(row, id="second", verdict="duplicate")], "a")[0]
        self.assertFalse(group["open"])
        self.assertEqual(group["findings"][1]["canonical"], "f")
        self.assertTrue(classify([row], "b")[0]["open"])


if __name__ == "__main__":
    unittest.main()
