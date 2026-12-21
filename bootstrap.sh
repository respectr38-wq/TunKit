#!/usr/bin/env bash
set -euo pipefail

main() {
    local dry=0 arg
    local -a elevate=()
    for arg in "$@"; do
        if [[ $arg == --dry-run ]]; then dry=1; fi
    done
    if (( !dry && EUID != 0 )); then
        command -v sudo >/dev/null || { echo "Run as root / Запустите от root" >&2; return 1; }
        elevate=(sudo)
        if [[ -n ${SSH_CONNECTION:-} ]]; then
            elevate+=(--preserve-env=SSH_CONNECTION)
        fi
    fi
    if ! command -v python3 >/dev/null || ! command -v tar >/dev/null || ! command -v gzip >/dev/null; then
        if (( dry )); then
            echo "Required / Требуются: python3 tar gzip" >&2
            return 1
        fi
        "${elevate[@]}" apt-get update
        echo "If APT is busy, waiting up to 120 seconds / Если APT занят, ожидание до 120 секунд."
        "${elevate[@]}" apt-get -o DPkg::Lock::Timeout=120 install -y python3 tar gzip ca-certificates
    fi
    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    curl -q -fsSL --proto '=https' --retry 3 --connect-timeout 15 --max-time 120 \
        https://codeload.github.com/respectr38-wq/xray-autodeploy/tar.gz/refs/heads/main \
        -o "$work/project.tar.gz"
    tar -xzf "$work/project.tar.gz" --strip-components=1 --no-same-owner -C "$work"
    "${elevate[@]}" bash "$work/install.sh" "$@"
}

main "$@"
