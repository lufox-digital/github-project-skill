#!/usr/bin/env -S uv run --script
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Group reviewer evidence by root cause and recheck it at the current revision."""

import argparse
import json
from pathlib import Path


def validate(row, ids):
    for field in (
        "id",
        "source",
        "root_cause",
        "evidence",
        "revision",
        "verdict",
        "disposition",
        "reason",
    ):
        if not isinstance(row[field], str) or not row[field].strip():
            raise ValueError(field)
    if row["id"] in ids:
        raise ValueError("duplicate ID")
    ids.add(row["id"])
    if row["verdict"] not in (
        "confirmed",
        "plausible",
        "refuted",
        "duplicate",
        "already-resolved",
        "unverifiable",
    ):
        raise ValueError("unknown verdict")


def disposition(row, head):
    acceptance = row.get("acceptance_reference")
    current = row.get("resolution_revision") or row["revision"]
    verified = row.get("verified_revision") == head == current
    closed = verified and (
        (row["verdict"] == "refuted" and row["disposition"] == "rejected")
        or (
            row["verdict"] in ("already-resolved", "confirmed")
            and row["disposition"] == "fixed"
            and row.get("resolution_revision") == head
        )
        or (
            row["disposition"] == "risk-accepted"
            and isinstance(acceptance, str)
            and bool(acceptance.strip())
        )
    )
    return current, verified, closed


def classify(rows, head):
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("expected an array of findings")
    groups = {}
    ids = set()
    for row in rows:
        validate(row, ids)
        key = (row["root_cause"], row.get("location", ""))
        group = groups.setdefault(key, [])
        current, verified, closed = disposition(row, head)
        group.append(
            dict(row, stale=current != head, verified=verified, unresolved=not closed)
        )
    output = []
    for key, items in sorted(groups.items()):
        canonical = next((r for r in items if r["verdict"] != "duplicate"), None)
        if not canonical:
            raise ValueError("missing canonical finding")
        for r in items:
            if r["verdict"] == "duplicate":
                r["canonical"] = canonical["id"]
                r["unresolved"] = canonical["unresolved"] or r["stale"]
        output.append(
            {
                "root_cause": key[0],
                "canonical": canonical["id"],
                "findings": items,
                "open": any(r["unresolved"] for r in items),
            }
        )
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("head")
    args = parser.parse_args()
    source = args.input.resolve()
    if not source.is_relative_to(Path.cwd()) or not source.is_file():
        parser.error("run in the private findings directory")
    try:
        groups = classify(json.loads(source.read_text(encoding="utf-8")), args.head)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(groups, sort_keys=True))
    raise SystemExit(int(any(g["open"] for g in groups)))
