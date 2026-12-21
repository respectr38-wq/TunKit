#!/usr/bin/env bash
set -euo pipefail
test -f /.dockerenv && test "$(id -u)" = 0 || exit 2
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends fail2ban python3 openssh-server iproute2 ufw
mkdir -p /run/fail2ban /var/lib/xad
touch /var/log/auth.log
cat > /etc/fail2ban/jail.d/provider.local <<'EOF'
[sshd]
enabled = true
backend = polling
logpath = /var/log/auth.log
port = 22
maxretry = 7
EOF
fail2ban-client -x start
trap 'fail2ban-client stop' EXIT
python3 -B - <<'PY'
import system_ops as s

def verify(ports):
    assert s.run("fail2ban-client", "get", "sshd", "maxretry") == "7"
    actions = s.run("fail2ban-client", "get", "sshd", "actions").splitlines()[1:]
    assert actions
    for action in actions:
        value = s.run("fail2ban-client", "get", "sshd", "action", action.strip(), "port")
        print(action, value)
        assert value == ports

verify("22")
s.set_ssh_jail([22, 31234])
verify("22,31234")
s.set_ssh_jail([31234])
verify("31234")
s.restore_ssh_jail()
verify("22")
s.run("fail2ban-client","stop","sshd")
s.set_ssh_jail([22, 31234])
verify("22,31234")
s.restore_ssh_jail()
assert not s.ssh_jail_running()
PY
mkdir -p /run/sshd
printf 'Port 23232\nPort 24242\n' >/etc/ssh/sshd_config.d/provider.conf
sed -i 's/^port = 22$/port = 23232,24242/' /etc/fail2ban/jail.d/provider.local
fail2ban-client reload
PYTHONPATH=/src python3 -B tests/ssh_migration.py
ufw allow 80/tcp comment 'Existing HTTP rule'
ufw deny from 203.0.113.8 to any port 25 proto tcp
ufw --force enable
python3 -B - <<'PY'
import system_ops as s

original = s.ufw_rules()
assert s.existing_ufw()
s.managed_ufw_rule(("allow", "80/tcp"))
assert s.ufw_rules() == original
s.managed_ufw_rule(("allow", "443/tcp"))
s.managed_ufw_rule(("allow", "from", "192.0.2.0/24", "to", "any", "port", 38452, "proto", "tcp"))
s.run("ufw", "allow", "993/tcp")
assert len(s.ufw_rules()) == len(original) + 3
s.remove_managed_ufw_rules()
assert s.ufw_rules() == original + ["ufw allow 993/tcp"], s.ufw_rules()
assert s.run("ufw", "status").startswith("Status: active")
PY
