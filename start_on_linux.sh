#!/bin/bash
# Start stackview studio:  ./start_on_linux.sh
cd "$(dirname "$0")" && exec python3 start.py "$@"
