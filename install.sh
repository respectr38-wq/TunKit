#!/usr/bin/env bash
set -eu
export XAD_CALLER_DIRECTORY="$PWD"
cd -- "$(dirname -- "$0")"
if ! command -v python3 >/dev/null; then
    echo 'Install Python first / Установите Python: apt update && apt install python3'
    exit 1
fi
exec python3 -I -B -c 'import sys; sys.path.insert(0, "."); import deploy; deploy.main()' "$@"
