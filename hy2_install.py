#!/usr/bin/env python3
import argparse
import json
import os
import platform
import re
import shlex
import shutil
import socket
import ssl
import stat
import tempfile
import time
from pathlib import Path, PurePosixPath
from secrets import token_urlsafe
from urllib.error import HTTPError

from hy2_options import DEFAULT as SERVER_DEFAULTS
from hy2_options import configure
from hy2_panel import LOCAL_HTTP, PUBLIC_BASE, public_base, stats
from settings import random_text
from system_ops import HOME as XRAY_STATE
from system_ops import NG as XRAY_NGINX
from system_ops import active, put, run
from versions import download


APP = Path("/opt/tunkit-hy2")
CONFIG = Path("/etc/tunkit-hy2")
STATE = Path("/var/lib/tunkit-hy2")
PANEL_STATE = Path("/var/lib/tunkit-hy2-panel")
CORE = "tunkit-hy2.service"
PANEL = "tunkit-hy2-panel.service"
APPLY = "tunkit-hy2-apply.service"
WATCH = "tunkit-hy2-apply.path"
UNIT_DIR = Path("/etc/systemd/system")
HOOK = Path("/etc/letsencrypt/renewal-hooks/deploy/tunkit-hy2")
CERTBOT = Path("/etc/letsencrypt/live")
NGINX_INCLUDE = "    include /etc/nginx/tunkit-hy2/*.locations;\n"
NGINX_LOCATIONS = Path("/etc/nginx/tunkit-hy2/hysteria.locations")
STANDALONE_SITE = Path("/etc/nginx/conf.d/tunkit-hy2.conf")


def port(value):
    n = int(value)
    if not 1 <= n <= 65535:
        raise argparse.ArgumentTypeError("Port must be between 1 and 65535")
    return n


def parse():
    parser = argparse.ArgumentParser(description="Install and manage TunKit Hysteria 2")
    commands = parser.add_subparsers(dest="action", required=True)
    setup = commands.add_parser("install")
    setup.add_argument("--mode", choices=("standalone", "alongside-xray"), required=True)
    setup.add_argument("--domain", required=True, help="DNS name clients use")
    setup.add_argument("--port", type=port, default=443, help="Public UDP port")
    setup.add_argument("--panel-port", type=port, default=18083)
    setup.add_argument("--stats-port", type=port, default=18084)
    setup.add_argument("--version", default="latest")
    setup.add_argument("--path", default="", help="HTTPS panel path. Empty generates 24 random characters.")
    setup.add_argument("--cert", type=PurePosixPath)
    setup.add_argument("--key", type=PurePosixPath)
    setup.add_argument("--acme-email", help="Enable Let's Encrypt HTTP-01 on a standalone server")
    setup.add_argument("--dry-run", action="store_true")
    commands.add_parser("status")
    commands.add_parser("show", help="Display the panel URL, username and password")
    commands.add_parser("publish", help="Expose the panel over HTTPS on the existing TunKit domain")
    commands.add_parser("apply", help=argparse.SUPPRESS)
    return parser.parse_args()


def domain_name(value):
    domain = value.strip().lower().rstrip(".")
    labels = domain.split(".")
    if (len(labels) < 2 or len(domain) > 253 or not re.search("[a-z]", labels[-1])
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in labels)):
        raise ValueError("Provide a DNS name in ASCII (Punycode for IDNs)")
    return domain


def validate(a):
    a.domain = domain_name(a.domain)
    if a.panel_port < 1024 or a.stats_port < 1024 or a.panel_port == a.stats_port:
        raise ValueError("Select distinct TCP panel/metrics ports above 1023")
    if bool(a.cert) != bool(a.key) or bool(a.cert) == bool(a.acme_email):
        raise ValueError("Provide both --cert and --key, or --acme-email")
    if a.mode == "alongside-xray" and a.acme_email:
        raise ValueError("Alongside Xray, supply a certificate and key for the domain")
    if a.cert:
        for path in (a.cert, a.key):
            if not re.fullmatch(r"/[A-Za-z0-9_./-]+", path.as_posix()):
                raise ValueError("Use absolute Linux certificate paths without spaces or percent signs")
    a.path = a.path.strip("/") or random_text(24)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", a.path):
        raise ValueError("Panel path must contain 1–64 letters, digits, hyphens or underscores")


def config(a, panel):
    data = {
        "listen": f":{a.port}",
        "auth": {"type": "http", "http": {
            "url": f"http://127.0.0.1:{a.panel_port}/auth/{panel['auth_secret']}"}},
        "trafficStats": {"listen": f"127.0.0.1:{a.stats_port}", "secret": panel["stats_secret"]},
        "acl": {"inline": [
            f"reject({net})" for net in (
                "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
                "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
                "::/128", "::1/128", "fc00::/7", "fe80::/10",
            )
        ]},
    }
    if a.cert:
        credentials = f"/run/credentials/{CORE}"
        data["tls"] = {"cert": credentials + "/cert.pem", "key": credentials + "/key.pem",
                       "sniGuard": "strict"}
    else:
        data["acme"] = {"domains": [a.domain], "type": "http", "ca": "letsencrypt",
                        "email": a.acme_email, "dir": str(STATE / "acme")}
    return data


def unit(description, settings):
    return f"""[Unit]
Description={description}
After=network.target

[Service]
DynamicUser=yes
StateDirectoryMode=0700
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
Restart=on-failure
RestartSec=2s
{settings}
[Install]
WantedBy=multi-user.target
"""


def units(a):
    certificate = (f"LoadCredential=cert.pem:{a.cert}\nLoadCredential=key.pem:{a.key}\n"
                   if a.cert else "")
    capability = ("AmbientCapabilities=CAP_NET_BIND_SERVICE\n"
                  if a.port < 1024 or a.acme_email else "")
    core = unit("TunKit Hysteria 2", f"""StateDirectory=tunkit-hy2
LoadCredential=server.json:{CONFIG}/server.json
{certificate}{capability}ExecStart={APP}/hysteria server -c %d/server.json
""")
    core = core.replace("After=network.target", f"Wants={PANEL}\nAfter=network.target {PANEL}")
    panel = unit("TunKit Hysteria 2 panel", f"""StateDirectory=tunkit-hy2-panel
LoadCredential=panel.json:{CONFIG}/panel.json
ExecStart=/usr/bin/python3 {APP}/hy2_panel.py
""")
    apply = f"""[Unit]
Description=Apply TunKit Hysteria 2 settings

[Service]
Type=oneshot
UMask=0077
ExecStart=/usr/bin/python3 {APP}/hy2_install.py apply
"""
    watch = f"""[Unit]
Description=Watch TunKit Hysteria 2 configuration requests
After={PANEL}

[Path]
PathChanged={PANEL_STATE}/apply.json
Unit={APPLY}

[Install]
WantedBy=multi-user.target
"""
    return {CORE: core, PANEL: panel, APPLY: apply, WATCH: watch}


def preflight(a, check_certificate=True):
    if APP.exists() or CONFIG.exists() or any(
        run("systemctl", "show", "--property=LoadState", "--value", name, check=False) != "not-found"
        for name in (CORE, PANEL)
    ) or os.path.lexists(HOOK):
        raise RuntimeError("Hysteria 2 files or systemd units already exist")
    if a.acme_email and run("ss", "-Hltn", "sport = :80"):
        raise RuntimeError("TCP 80 is in use, supply existing TLS files instead")
    for kind, address, number in [
        (socket.SOCK_DGRAM, "::", a.port),
        (socket.SOCK_STREAM, "127.0.0.1", a.panel_port),
        (socket.SOCK_STREAM, "127.0.0.1", a.stats_port),
    ]:
        with socket.socket(socket.AF_INET6 if address == "::" else socket.AF_INET, kind) as sock:
            if address == "::":
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            if kind == socket.SOCK_STREAM:
                # The actual panel and traffic API can reopen a recently closed TCP listener.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((address, number))
            except OSError as error:
                protocol = "UDP" if kind == socket.SOCK_DGRAM else "TCP"
                raise RuntimeError(f"Unable to bind {protocol} port {number}: {error}") from error
    if not check_certificate:
        return
    if a.cert:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(a.cert, a.key, password="")
        run("openssl", "verify", "-partial_chain", "-verify_hostname", a.domain,
            "-trusted", a.cert, a.cert)
    else:
        socket.getaddrinfo(a.domain, a.port)


def health(settings):
    if not all(active(name) for name in (CORE, PANEL)):
        raise RuntimeError("Hysteria 2 or its panel is not active")
    try:
        with LOCAL_HTTP.open(f"http://127.0.0.1:{settings['panel_port']}/", timeout=2):
            raise RuntimeError("Panel allowed access without credentials")
    except HTTPError as error:
        if error.code != 401:
            raise
    stats(settings, "online")


def wait_ready(settings, timeout=15):
    deadline = time.monotonic() + timeout
    while True:
        try:
            health(settings)
            return
        except (OSError, RuntimeError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.4)


def apply_configuration():
    def read_request(path):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd) as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
                raise ValueError(f"{path.name}: expected a small JSON file")
            return json.loads(source.read(4096))

    request = read_request(PANEL_STATE / "apply.json")
    if not re.fullmatch(r"[a-f0-9]{32}", request.get("id", "")):
        raise ValueError("Invalid request ID")
    config_path = CONFIG / "server.json"
    receipt = PANEL_STATE / "applied.json"
    previous = read_request(receipt) if receipt.is_file() else {}
    if previous.get("id") == request["id"]:
        return
    original = config_path.read_text()
    settings = json.loads((CONFIG / "panel.json").read_text())
    altered = configure(json.loads(original), request["options"])
    result = {"id": request["id"], "options": request["options"], "status": "applied"}
    put(config_path, json.dumps(altered), 0o600)
    try:
        run("systemctl", "restart", CORE)
        wait_ready(settings)
    except (OSError, RuntimeError) as error:
        print(f"Configuration rejected: {type(error).__name__}", flush=True)
        put(config_path, original, 0o600)
        result.update(status="error", options=previous.get("options", SERVER_DEFAULTS))
        try:
            run("systemctl", "restart", CORE)
            wait_ready(settings)
        except (OSError, RuntimeError):
            result["status"] = "failed"
    put(receipt, json.dumps(result))


def nginx_locations(port, base=PUBLIC_BASE):
    return f"""location = {base.rstrip('/')} {{
    absolute_redirect off;
    return 308 {base};
}}
location ^~ {base} {{
    client_max_body_size 4k;
    proxy_pass http://127.0.0.1:{port};
    proxy_set_header Host 127.0.0.1;
    proxy_set_header Connection "";
    proxy_redirect off;
    access_log off;
}}
"""


def publish(settings):
    health(settings)
    if not active("nginx") or not XRAY_NGINX.is_file():
        raise RuntimeError("Publication requires a running TunKit HTTPS site in Nginx")
    xray = json.loads((XRAY_STATE / "state.json").read_text())
    if xray["domain"] != settings["domain"]:
        raise RuntimeError("The TunKit HTTPS domain and Hysteria 2 domain must match")
    site = XRAY_NGINX.read_text()
    anchor = "    error_page 404 /404.html;\n"
    if site.count(anchor) != 1:
        raise RuntimeError(f"Unable to identify the website server in {XRAY_NGINX}")
    snippet = NGINX_LOCATIONS.read_text() if NGINX_LOCATIONS.exists() else None
    try:
        put(NGINX_LOCATIONS, nginx_locations(settings["panel_port"], public_base(settings)))
        if NGINX_INCLUDE not in site:
            put(XRAY_NGINX, site.replace(anchor, anchor + NGINX_INCLUDE))
        run("nginx", "-t")
        run("systemctl", "reload", "nginx")
    except (OSError, RuntimeError, KeyboardInterrupt):
        put(XRAY_NGINX, site)
        if snippet is None:
            NGINX_LOCATIONS.unlink(missing_ok=True)
        else:
            put(NGINX_LOCATIONS, snippet)
        run("systemctl", "reload", "nginx", check=False)
        raise
    print(f"https://{settings['domain']}{public_base(settings)}")


def panel_url(settings):
    base = public_base(settings)
    if any(file.is_file() and f"location ^~ {base} " in file.read_text()
           for file in (NGINX_LOCATIONS, STANDALONE_SITE)):
        return f"https://{settings['domain']}{base}"
    return f"http://127.0.0.1:{settings['panel_port']}/"


def install(a):
    preflight(a)
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
    if not arch:
        raise ValueError("Supported architectures are amd64 and arm64")
    username = random_text(12) if a.mode == "alongside-xray" else "admin"
    panel = {"domain": a.domain, "port": a.port, "panel_port": a.panel_port, "username": username,
             "stats_port": a.stats_port, "password": token_urlsafe(24),
             "auth_secret": token_urlsafe(32), "stats_secret": token_urlsafe(32), "path": a.path,
             "initial_client": "tunkit"}
    with tempfile.TemporaryDirectory() as stage:
        binary, release = download("hy2", a.version, f"hysteria-linux-{arch}", Path(stage))
        binary.chmod(0o755)
        run(binary, "version")
        install_files(a, panel, binary)
    print(f"Hysteria 2 {release} · {a.domain}:{a.port}/udp")
    print("Службы запущены. Для проверки извне подключите клиент по ссылке из панели.")
    print(f"Данные панели: sudo python3 {APP}/hy2_install.py show")
    return panel


def install_files(a, panel, binary):
    written = []
    directories = []
    units_written = []
    try:
        for path, mode in [(APP, 0o755), (CONFIG, 0o700)]:
            path.mkdir(mode=mode)
            path.chmod(mode)
            directories.append(path)
        shutil.copy2(binary, APP / "hysteria")
        source = Path(__file__).parent
        for name in ("hy2_panel.py", "hy2_dashboard.py", "hy2_install.py", "hy2_options.py", "versions.py", "system_ops.py",
                     "settings.py", "config.example.json"):
            shutil.copyfile(source / name, APP / name)
            (APP / name).chmod(0o644)
        put(CONFIG / "server.json", json.dumps(config(a, panel)), 0o600)
        put(CONFIG / "panel.json", json.dumps(panel), 0o600)
        for name, body in units(a).items():
            path = UNIT_DIR / name
            put(path, body)
            written.append(path)
            units_written.append(name)
        if (a.cert and a.cert.parent == a.key.parent and a.cert.parent.parent == CERTBOT
                and a.cert.name == "fullchain.pem" and a.key.name == "privkey.pem"):
            put(HOOK, '#!/bin/sh\n[ "$RENEWED_LINEAGE" = ' + shlex.quote(str(a.cert.parent))
                + f" ] || exit 0\n"
                + f"if [ -f {STANDALONE_SITE} ]; then\n"
                + "    nginx -t && systemctl reload nginx || exit 1\nfi\n"
                + f"exec systemctl try-restart {CORE}\n", 0o755)
            written.append(HOOK)
        run("systemd-analyze", "verify", *(UNIT_DIR / name for name in units_written))
        run("systemctl", "daemon-reload")
        run("systemctl", "start", PANEL, CORE)
        wait_ready(panel, 120 if a.acme_email else 20)
        run("systemctl", "enable", "--now", PANEL, CORE, WATCH)
    except (Exception, KeyboardInterrupt):
        if units_written:
            run("systemctl", "disable", "--now", *units_written, check=False)
        for path in written:
            path.unlink(missing_ok=True)
        for path in directories:
            shutil.rmtree(path)
        if units_written:
            run("systemctl", "daemon-reload", check=False)
        raise


def main():
    a = parse()
    if a.action == "install":
        validate(a)
        if a.dry_run:
            print(f"{a.mode} · {a.domain}:{a.port}/udp · панель 127.0.0.1:{a.panel_port}")
            print("TLS: " + ("сертификат из файлов" if a.cert else "ACME HTTP-01 на TCP 80"))
            return
    if platform.system() != "Linux" or os.geteuid() != 0:
        raise RuntimeError("Run as root on Linux with systemd")
    if a.action == "apply":
        apply_configuration()
        return
    if a.action == "install":
        import fcntl
        with open("/run/lock/tunkit-hy2.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            install(a)
        return
    settings = json.loads((CONFIG / "panel.json").read_text())
    if a.action == "status":
        health(settings)
        print(f"{CORE} и {PANEL} работают. UDP {settings['port']}.")
    elif a.action == "publish":
        publish(settings)
    else:
        print(f"{panel_url(settings)}\n{settings.get('username', 'admin')}\n{settings['password']}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error))
