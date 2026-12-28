#!/usr/bin/env python3
"""小狗游戏厅入口：无参数开 GUI，有参数走 CLI。"""
import sys
from arcadecore.cli import main

if __name__ == "__main__":
    if len(sys.argv) > 1:
        raise SystemExit(main(sys.argv[1:]))
    from arcadecore.gui import run_gui
    run_gui()
