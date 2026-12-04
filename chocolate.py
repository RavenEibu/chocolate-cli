#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 The chocolate-cli authors
"""Entry point wrapper for running chocolate-cli directly from the repository."""

import sys
from chocolate_cli.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
