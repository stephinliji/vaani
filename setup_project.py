"""Prepares the project. In the VS Code terminal: py -3.13 setup_project.py

It makes a private Python folder (.venv), installs the libraries, and creates your .env file.
Running it twice is safe: it never overwrites your keys.
"""

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")

supported = (3, 11) <= sys.version_info[:2] <= (3, 13)
if not supported and sys.platform == "win32":
    # Several Python versions can be installed at once. Try again with 3.13.
    try:
        sys.exit(subprocess.run(["py", "-3.13", str(Path(__file__).resolve())]).returncode)
    except FileNotFoundError:
        pass  # no "py" command, so show the message below
if not supported:
    sys.exit(f"You have Python {sys.version.split()[0]}. Install Python 3.13 from https://www.python.org/downloads/")

if not PYTHON.exists():
    print("Making the .venv folder")
    subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True)

print("Installing libraries. The first time takes a few minutes.")
subprocess.run([str(PYTHON), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")], check=True)

if not (ROOT / ".env").exists():
    shutil.copy(ROOT / ".env.example", ROOT / ".env")
    print("Created .env. Your keys go in that file.")

print("\nReady. Next, open run_demo.py and press the play button.")
