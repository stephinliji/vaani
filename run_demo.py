"""Shows the sample call, then runs the tests. Free, and needs no keys.

In VS Code: open this file and press the play button at the top right.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")

if not PYTHON.exists():
    sys.exit("Run setup_project.py first.")

# Windows terminals do not always use UTF-8, which Malayalam and Hindi need.
os.environ["PYTHONUTF8"] = "1"
for title, command in {"SAMPLE CALL": ["vaani.chat", "--demo"], "TESTS": ["pytest", "-q"]}.items():
    print(f"\n===== {title} =====", flush=True)
    if subprocess.run([str(PYTHON), "-m", *command], cwd=ROOT).returncode:
        sys.exit(f"{title} failed. Copy the lines above and ask for help.")

print("\nEverything works.")
