#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
set -euo pipefail
python3 "$(dirname "$0")/review-threads.py"
