<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: Lufox Digital GmbH -->
# PR finding verification

Run in the private findings directory. Pass findings.py a private JSON array and the current full PR head. Preserve
each report with a unique id, source, root_cause, location, evidence,
revision, verdict, disposition and reason. Use PR-qualified identifiers when
aggregating output for retro. Group the same root cause at the same location.
Mark duplicates explicitly. Keep evidence for rejected advice.

Verdicts are confirmed, plausible, refuted, already-resolved, duplicate and
unverifiable. Investigate plausible and unverifiable findings by risk.
For a fix set disposition to fixed and provide resolution_revision. For
refuted findings use rejected. A risk-accepted disposition needs an external
acceptance_reference for that scope. Only populate verified_revision after
independent verification. Approval by a reviewer does not supply verification.
Re-run on each new head. Exit 1 means at least one group is open. Retain
prior outputs and advance the affected revision after rechecking stale rows.
This local check leaves forge discussions and required checks untouched.
