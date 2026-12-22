#!/bin/bash
# Run on an authorized VPS with TunKit Xray and Hysteria 2 already installed.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
script=$PWD/tests/hy2_modes.sh
units=(tunkit-hy2-apply.path tunkit-hy2-apply.service tunkit-hy2.service tunkit-hy2-panel.service)
paths=(
    /opt/tunkit-hy2 /etc/tunkit-hy2
    /var/lib/tunkit-hy2 /var/lib/tunkit-hy2-panel
    /var/lib/private/tunkit-hy2 /var/lib/private/tunkit-hy2-panel
    /etc/systemd/system/tunkit-hy2.service /etc/systemd/system/tunkit-hy2-panel.service
    /etc/systemd/system/tunkit-hy2-apply.service /etc/systemd/system/tunkit-hy2-apply.path
    /etc/nginx/conf.d/xad.conf /etc/nginx/conf.d/tunkit-hy2.conf
    /etc/nginx/tunkit-hy2/hysteria.locations
    /etc/letsencrypt/renewal-hooks/deploy/tunkit-hy2
)
present() { [[ -e "$1" || -L "$1" ]]; }

restore() {
    local backup=$1 path
    [[ "$backup" =~ ^/root/tunkit-modes-check.[a-zA-Z0-9]+$ && -d "$backup" ]]
    exec 9>"$backup/recovery.lock"
    flock 9
    if [[ -f "$backup/restored" ]]; then
        return
    fi
    if [[ -f "$backup/isolated" ]]; then
        systemctl disable --now tunkit-hy2-apply.path tunkit-hy2.service tunkit-hy2-panel.service || true
        systemctl stop tunkit-hy2-apply.service || true
        for path in "${paths[@]}"; do
            if present "$backup/old$path" || [[ -f "$backup/absent$path" ]]; then
                if present "$path"; then
                    mkdir -p -- "$backup/test$(dirname -- "$path")"
                    mv -- "$path" "$backup/test$path"
                fi
                if present "$backup/old$path"; then
                    mkdir -p -- "$(dirname -- "$path")"
                    mv -- "$backup/old$path" "$path"
                fi
            fi
        done
        systemctl daemon-reload
        nginx -t
        systemctl reload nginx
    fi
    systemctl start nginx x-ui tunkit-hy2-panel.service tunkit-hy2.service tunkit-hy2-apply.path
    systemctl enable tunkit-hy2-panel.service tunkit-hy2.service tunkit-hy2-apply.path
    systemctl stop "tunkit-modes-restore-${backup##*.}.timer" || true
    touch "$backup/restored"
}

if [[ "${1:-}" == restore ]]; then
    restore "$2"
    exit
fi

[[ "${1:-}" == --authorized-vps && $EUID == 0 ]]
backup=$(mktemp -d /root/tunkit-modes-check.XXXXXXXX)
python3 - "$backup/verify.json" <<'PY'
import json
import sys
from pathlib import Path
c = json.loads(Path("/var/lib/xad/state.json").read_text())
Path(sys.argv[1]).write_text(json.dumps({"domain": c["domain"], "ssh": 22}))
PY
if ! command -v zbarimg >/dev/null; then
    apt-get -o DPkg::Lock::Timeout=120 install -y --no-install-recommends zbar-tools
fi

echo '=== Xray + Hysteria 2 ==='
bash install.sh --lang ru --mode both --config "$backup/verify.json" --yes
python3 tests/hy2_vps.py both --settings

systemd-run --unit="tunkit-modes-restore-${backup##*.}" --on-active=7min /bin/bash "$script" restore "$backup"
trap 'restore "$backup"' EXIT

echo '=== Xray ==='
systemctl stop "${units[@]}"
bash install.sh --lang ru --mode xray --config "$backup/verify.json" --yes
python3 tests/hy2_vps.py xray

echo '=== Hysteria 2 ==='
systemctl disable --now tunkit-hy2-apply.path tunkit-hy2.service tunkit-hy2-panel.service
systemctl stop x-ui
touch "$backup/isolated"
for path in "${paths[@]}"; do
    if present "$path"; then
        mkdir -p -- "$backup/old$(dirname -- "$path")"
        mv -- "$path" "$backup/old$path"
    else
        mkdir -p -- "$backup/absent$(dirname -- "$path")"
        touch -- "$backup/absent$path"
    fi
done
systemctl daemon-reload
nginx -t
systemctl reload nginx
bash install.sh --lang ru --mode hy2 --config "$backup/verify.json" --yes
ss -Hltpn 'sport = :443' | grep -q nginx
python3 tests/hy2_vps.py hy2 --settings

restore "$backup"
trap - EXIT
python3 tests/hy2_vps.py both
echo 'All three modes passed. Original clients and services restored.'
