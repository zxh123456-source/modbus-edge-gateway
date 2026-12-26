#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
bash build-live.sh
python3 test_receiver.py
python3 -u live.py --test
