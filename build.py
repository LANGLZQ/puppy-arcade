#!/usr/bin/env python3
import subprocess, sys
cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
       "--name", "puppy-arcade", "--collect-all", "arcadecore", "puppy_arcade.py"]
print("Running:", " ".join(cmd)); raise SystemExit(subprocess.call(cmd))
