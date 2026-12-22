import argparse
import json
import shlex
import shutil
import tempfile
import time
from pathlib import Path

import hy2_install as h
from hy2_panel import public_base
from system_ops import check_dns, put, run, ufw_rule_signature


SITE = h.STANDALONE_SITE
WEBROOT = Path("/var/www/tunkit-hy2")


def parameters(domain, mode, udp_port, path):
    domain = h.domain_name(domain)
    cert = h.CERTBOT / domain
    a = argparse.Namespace(domain=domain, mode=mode, port=udp_port, path=path, panel_port=18083,
                           stats_port=18084, version="latest", cert=cert / "fullchain.pem",
                           key=cert / "privkey.pem", acme_email=None)
    if not 1 <= udp_port <= 65535:
        raise ValueError("Invalid Hysteria 2 UDP port")
    h.validate(a)
    return a


def standalone_web(a, panel=None):
    domain = a.domain
    text = f"""server {{
    listen 80;
    listen [::]:80;
    server_name {domain};
    location ^~ /.well-known/acme-challenge/ {{ root {WEBROOT}; }}
    location / {{ return 308 https://{domain}$request_uri; }}
}}
"""
    if panel:
        text += f"""server {{
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name {domain};
    ssl_certificate {a.cert};
    ssl_certificate_key {a.key};
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;
    {h.nginx_locations(a.panel_port, public_base(panel))}
    location / {{ return 404; }}
}}
"""
    put(SITE, text)
    run("nginx", "-t")
    run("systemctl", "enable", "--now", "nginx")
    run("systemctl", "reload", "nginx")


def firewall(rules, added):
    if not shutil.which("ufw") or not run("ufw", "status").startswith("Status: active"):
        return
    signatures = {ufw_rule_signature(shlex.split(line)[1:])
                  for line in run("ufw", "show", "added").splitlines() if line.startswith("ufw ")}
    for spec in rules:
        if ("allow", spec) not in signatures:
            run("ufw", "allow", spec, "comment", "TunKit-Hysteria2")
            added.append(spec)


def verify_https(panel):
    domain = panel["domain"]
    probe = ("curl", "--noproxy", "*", "-sS", "-m", "5", "-o", "/dev/null", "-w", "%{http_code}",
             "--resolve", f"{domain}:443:127.0.0.1", f"https://{domain}{public_base(panel)}")
    deadline = time.monotonic() + 4
    while True:
        result = run(*probe)
        if result == "401":
            return
        # A reload can briefly leave requests with workers that lack the new location.
        if result != "404" or time.monotonic() >= deadline:
            raise RuntimeError(f"HTTPS panel returned {result}, expected a login challenge")
        time.sleep(0.25)


def preflight(a):
    h.preflight(a, check_certificate=False)
    if a.mode == "standalone":
        if h.XRAY_NGINX.exists() or SITE.exists() or run("ss", "-Hltn", "sport = :443"):
            raise RuntimeError("Standalone HTTPS requires TCP 443 free and no TunKit Xray site")


def setup(a):
    standalone = a.mode == "standalone"
    if any(not shutil.which(name) for name in ("nginx", "certbot", "qrencode", "openssl", "curl", "ss")):
        run("apt-get", "update")
        run("apt-get", "-o", "DPkg::Lock::Timeout=120", "install", "-y",
            "nginx", "certbot", "qrencode", "openssl", "ca-certificates", "curl", "iproute2")
    preflight(a)
    check_dns(a.domain)
    added = []
    try:
        firewall([*(["80/tcp", "443/tcp"] if standalone else []), f"{a.port}/udp"], added)
        if standalone:
            WEBROOT.mkdir(parents=True, exist_ok=True)
            WEBROOT.chmod(0o755)
            standalone_web(a)
            if not a.cert.is_file():
                run("certbot", "certonly", "--webroot", "-w", WEBROOT, "--cert-name", a.domain, "-d", a.domain,
                    "--non-interactive", "--agree-tos", "--register-unsafely-without-email", "--keep-until-expiring")
            run("systemctl", "enable", "--now", "certbot.timer")
        panel = h.install(a)
        if standalone:
            standalone_web(a, panel)
        else:
            h.publish(panel)
        verify_https(panel)
    except (Exception, KeyboardInterrupt):
        if standalone and SITE.exists():
            SITE.unlink()
            run("systemctl", "reload", "nginx", check=False)
        if not h.CONFIG.exists():
            for spec in reversed(added):
                run("ufw", "--force", "delete", "allow", spec, "comment", "TunKit-Hysteria2", check=False)
        raise
    print(f"https://{a.domain}{public_base(panel)}")


def upgrade(a):
    stored_path = h.CONFIG / "panel.json"
    panel = json.loads(stored_path.read_text())
    if (panel["domain"], panel["port"]) != (a.domain, a.port):
        raise RuntimeError("Existing Hysteria 2 uses a different domain or UDP port")
    panel.setdefault("path", a.path)
    a.panel_port = panel["panel_port"]
    a.stats_port = panel["stats_port"]
    if not shutil.which("qrencode"):
        run("apt-get", "-o", "DPkg::Lock::Timeout=120", "install", "-y", "qrencode")
    source = Path(__file__).parent
    files = ("hy2_panel.py", "hy2_dashboard.py", "hy2_options.py", "hy2_install.py")
    changed = [*(h.APP / name for name in files), *(h.UNIT_DIR / name for name in (h.APPLY, h.WATCH)),
               h.NGINX_LOCATIONS, h.XRAY_NGINX, SITE, stored_path]
    with tempfile.TemporaryDirectory() as tmp:
        backups = {}
        for index, file in enumerate(changed):
            if file.is_file():
                backup = Path(tmp) / str(index)
                shutil.copy2(file, backup)
                backups[file] = backup
        try:
            for name in files:
                shutil.copyfile(source / name, h.APP / name)
                (h.APP / name).chmod(0o644)
            put(stored_path, json.dumps(panel), 0o600)
            units = h.units(a)
            for name in (h.APPLY, h.WATCH):
                put(h.UNIT_DIR / name, units[name])
            run("systemd-analyze", "verify", h.UNIT_DIR / h.APPLY, h.UNIT_DIR / h.WATCH)
            run("systemctl", "daemon-reload")
            run("systemctl", "restart", h.PANEL)
            run("systemctl", "enable", "--now", h.WATCH)
            h.wait_ready(panel)
            if a.mode == "standalone":
                if not SITE.is_file():
                    raise RuntimeError("Standalone upgrade requires a TunKit HTTPS site")
                standalone_web(a, panel)
            else:
                h.publish(panel)
            verify_https(panel)
        except (Exception, KeyboardInterrupt):
            for file in changed:
                if file in backups:
                    shutil.copy2(backups[file], file)
                else:
                    file.unlink(missing_ok=True)
            if h.UNIT_DIR / h.WATCH not in backups:
                run("systemctl", "disable", "--now", h.WATCH, check=False)
            run("systemctl", "daemon-reload", check=False)
            run("systemctl", "restart", h.PANEL, check=False)
            run("systemctl", "reload", "nginx", check=False)
            raise
