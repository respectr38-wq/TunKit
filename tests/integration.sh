#!/usr/bin/env bash
# Only run in an ephemeral, isolated Ubuntu container.
set -euo pipefail
test -f /.dockerenv && test "$(id -u)" = 0 || exit 2
test ! -e /usr/local/x-ui
test ! -e /etc/x-ui
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends python3 nginx openssl ca-certificates curl iproute2
mkdir -p /etc/letsencrypt/live/api.example.com /var/lib/xad
cert=/etc/letsencrypt/live/api.example.com
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=api.example.com' \
  -addext 'subjectAltName=DNS:api.example.com' -keyout "$cert/privkey.pem" -out "$cert/fullchain.pem"
cp -r site /var/www/xad
python3 -B tests/smoke.py
