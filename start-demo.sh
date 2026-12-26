#!/bin/bash
set -eu
cd "$(dirname "$0")"
bash build-live.sh
exec python3 -u live.py
