#!/usr/bin/env python3
"""Zero-install cross-platform launcher for NkView."""

from __future__ import annotations

import os
import sys


def main() -> None:
    repo_root = os.path.dirname(os.path.abspath(__file__))
    for sub in ("nk_parser", "nkview"):
        path = os.path.join(repo_root, sub)
        if path not in sys.path:
            sys.path.insert(0, path)

    from nkview.app import run

    run()


if __name__ == "__main__":
    main()
