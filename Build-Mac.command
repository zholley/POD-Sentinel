#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3.12 -m venv .build-venv
. .build-venv/bin/activate
python -m pip install -r requirements.txt "pyinstaller>=6.12,<7"
python -m unittest
python launch.py --self-test
python packaging/build.py
python packaging/macos.py
open dist
