"""Starts stackview studio on any computer: Windows, macOS or Linux.

The first run makes a private Python folder (.venv) here and downloads the packages into it.
Later runs start at once. Nothing is installed outside this folder.
"""
import os
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = HERE / ".venv" / sys.platform
PY = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
WANT = (HERE / "requirements.txt").read_text(encoding="utf-8")
DONE = ENV / "ready.txt"


def ready() -> bool:
    return PY.exists() and DONE.exists() and DONE.read_text(encoding="utf-8") == WANT


def main() -> int:
    if sys.version_info < (3, 10):
        print(f"This needs Python 3.10 or newer. This one is {sys.version.split()[0]}.\nGet it from https://www.python.org/downloads/")
        return 1
    if not ready():
        print("First start: downloading the Python packages. This needs the internet and happens once.")
        try:
            venv.EnvBuilder(with_pip=True, clear=ENV.exists()).create(ENV)
            subprocess.run([str(PY), "-m", "pip", "install", "-q", "--disable-pip-version-check", "--only-binary", ":all:",
                            "-r", str(HERE / "requirements.txt")], check=True)
        except (subprocess.CalledProcessError, OSError) as e:
            print(f"\nThe packages could not be installed: {e}\nCheck the internet connection. On Ubuntu or Debian also run: sudo apt install python3-venv")
            return 1
        DONE.write_text(WANT, encoding="utf-8")
    try:
        return subprocess.run([str(PY), str(HERE / "studio.py"), *sys.argv[1:]]).returncode
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
