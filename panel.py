import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import versions
from render import inbound, nginx, share_address
from settings import tr
from system_ops import HOME, UI, DB, NG, UNIT, WWW, HOOK, run, put, reload_web, active

STATE = HOME/"state.json"
LINK = HOME/"client.txt"


def save(c):
    put(STATE, json.dumps(c, indent=2), 0o600)


def web(c):
    shutil.copytree(Path(__file__).parent/"site", WWW)
    for p in [WWW, *WWW.rglob("*")]:
        p.chmod(0o755 if p.is_dir() else 0o644)
    put(NG, nginx(c, False))
    run("systemctl", "enable", "--now", "nginx")
    reload_web()
    for domain in dict.fromkeys([c["domain"], c["panel_domain"]]):
        issue(domain)
    put(NG, nginx(c))
    put(HOOK, "#!/bin/sh\nnginx -t && systemctl reload nginx\n", 0o755)
    reload_web()
    run("systemctl", "enable", "--now", "certbot.timer")


def issue(domain):
    run("certbot", "certonly", "--webroot", "-w", WWW, "-d", domain,
        "--cert-name", domain, "--keep-until-expiring", "--non-interactive", "--agree-tos",
        "--register-unsafely-without-email")


def binary():
    return UI/"bin"/("xray-linux-"+run("dpkg","--print-architecture"))


def cli(*args):
    old = Path.cwd()
    try:
        os.chdir(UI)
        output = run(UI/"x-ui", *args)
        if re.search(r"(?i)failed|error info|panic:", output):
            raise RuntimeError("3x-ui CLI")
        return output
    finally:
        os.chdir(old)


def request(c, path="", token=None, body=None):
    con = http.client.HTTPConnection("127.0.0.1", 20530, timeout=8)
    try:
        headers = {"Host": c["panel_domain"], "X-Forwarded-Proto": "https"}
        if token:
            headers.update({"Authorization":"Bearer "+token, "Content-Type":"application/json"})
        con.request("POST" if body else "GET", "/"+c["path"]+"/"+path,
                    json.dumps(body) if body else None, headers)
        res = con.getresponse()
        data = res.read()
        if not 200 <= res.status < 400:
            raise RuntimeError(f"3x-ui API HTTP {res.status}")
        if token and not json.loads(data).get("success"):
            raise RuntimeError(tr("API отклонил подключение", "API rejected inbound"))
    finally:
        con.close()


def health(c, vpn=True):
    for _ in range(25):
        try:
            request(c)
            if vpn and c["vpn"]:
                with socket.create_connection(("127.0.0.1", 443), timeout=2):
                    pass
            if active("x-ui") and active("nginx"):
                return
        except (OSError, RuntimeError, http.client.HTTPException):
            pass
        time.sleep(1)
    raise RuntimeError("3x-ui / Xray / nginx: journalctl -u x-ui -n 30")


def start(c):
    put(UNIT, """[Unit]
Description=3x-ui
After=network.target nginx.service

[Service]
WorkingDirectory=/usr/local/x-ui
ExecStart=/usr/local/x-ui/x-ui
Restart=on-failure
RestartSec=5
UMask=0077

[Install]
WantedBy=multi-user.target
""")
    cli("migrate")
    cli("setting", "-username", c["user"], "-password", c["password"],
        "-port", 20530, "-listenIP", "127.0.0.1", "-webBasePath", "/"+c["path"]+"/")
    if "127.0.0.1" not in cli("setting","-getListen"):
        raise RuntimeError("3x-ui: listenIP")
    if c["vpn"]:
        token = re.search(r"apiToken:\s*(\S+)", cli("setting", "-getApiToken"))
        if not token:
            raise RuntimeError("3x-ui: -getApiToken")
        keys = run(binary(), "x25519")
        def key(label):
            m = re.search(label+r"[^:\n]*:\s*([\w-]{43})", keys, re.I)
            if not m:
                raise ValueError("X25519")
            return m[1]
        payload, uri = inbound(c, key("private"), key("(?:public|password)"))
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "--now", "x-ui")
    health(c, False)
    if c["vpn"]:
        request(c, "panel/api/inbounds/add", token[1], payload)
        health(c)
        put(LINK, uri+"\n", 0o600)
    run("curl", "--noproxy", "*", "--max-time", "10", "-fsS", "--resolve",
        c["domain"]+":443:127.0.0.1", "https://"+c["domain"]+"/api/v1/health")


def backups():
    return sorted(HOME.glob("backup-*"), reverse=True)


def snapshot():
    dest = HOME/("backup-"+str(time.time_ns()))
    run("systemctl", "stop", "x-ui")
    try:
        with tempfile.TemporaryDirectory(dir=HOME) as tmp:
            for src in (UI, DB):
                shutil.copytree(src, Path(tmp)/("app" if src == UI else "db"))
            shutil.copy2(STATE, tmp)
            if LINK.exists():
                shutil.copy2(LINK, tmp)
            os.rename(tmp, dest)
    finally:
        run("systemctl", "start", "x-ui")
    print(dest)
    return dest


def restore(dest):
    if dest not in backups() or not (dest/"db/x-ui.db").is_file() or not (dest/"app/x-ui").is_file():
        raise ValueError("backup")
    run("systemctl", "stop", "x-ui")
    for src, dst in ((dest/"app", UI), (dest/"db", DB)):
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
    c = json.loads((dest/"state.json").read_text())
    current = json.loads(STATE.read_text())
    for key in ("port", "admin", "panel_domain", "ssh", "ping"):
        c[key] = current[key]
    save(c)
    if (dest/LINK.name).exists():
        shutil.copy2(dest/LINK.name, LINK)
    put(NG, nginx(c))
    reload_web()
    run("systemctl", "start", "x-ui")
    health(c)


def repair_share_address(c):
    if not c["vpn"] or not LINK.is_file():
        return
    client_id = urlsplit(LINK.read_text().strip()).username
    db_file = DB/"x-ui.db"
    if not client_id or not db_file.is_file():
        return
    with closing(sqlite3.connect(db_file)) as db, db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(inbounds)")}
        supports_share_address = {"share_addr_strategy", "share_addr"} <= columns
        client_columns = {row[1] for row in db.execute("PRAGMA table_info(clients)")}
        binding_columns = {row[1] for row in db.execute("PRAGMA table_info(client_inbounds)")}
        host_columns = {row[1] for row in db.execute("PRAGMA table_info(hosts)")}
        linked_inbounds = set()
        if {"id", "uuid"} <= client_columns and {"client_id", "inbound_id"} <= binding_columns:
            linked_inbounds = {
                row[0] for row in db.execute(
                    "SELECT ci.inbound_id FROM client_inbounds ci JOIN clients c ON c.id = ci.client_id WHERE c.uuid = ?",
                    (client_id,),
                )
            }
        rows = db.execute(
            "SELECT id, port, settings, stream_settings FROM inbounds WHERE protocol = ? AND remark = ?",
            ("vless", "Xray AutoDeploy"),
        ).fetchall()
        for inbound_id, port, client_settings, stream_settings in rows:
            clients = json.loads(client_settings).get("clients", [])
            stream = json.loads(stream_settings)
            owns_inbound = inbound_id in linked_inbounds or any(client.get("id") == client_id for client in clients)
            if stream.get("security") != "reality" or not owns_inbound:
                continue
            address = share_address(c["domain"], port)
            stream["externalProxy"] = address
            reality = stream.get("realitySettings", {})
            target = reality.get("target") or reality.get("dest")
            if target:
                reality["target"] = reality["dest"] = target
            updated_stream = json.dumps(stream)
            if updated_stream != stream_settings:
                db.execute("UPDATE inbounds SET stream_settings = ? WHERE id = ?", (updated_stream, inbound_id))
            if supports_share_address:
                db.execute(
                    "UPDATE inbounds SET share_addr_strategy = ?, share_addr = ? WHERE id = ?",
                    ("custom", c["domain"], inbound_id),
                )
            if {"id", "inbound_id", "address", "port"} <= host_columns:
                for host_id, hostname in db.execute("SELECT id, address FROM hosts WHERE inbound_id = ?", (inbound_id,)):
                    try:
                        ipaddress.ip_address((hostname or "").strip().strip("[]"))
                    except ValueError:
                        continue
                    db.execute("UPDATE hosts SET address = ?, port = ? WHERE id = ?", (c["domain"], port, host_id))


def update(c, change_panel, change_core):
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        selection = dict(c, core="bundled") if change_panel and not change_core else c
        target, exe = versions.stage(selection, run("dpkg", "--print-architecture"), Path(tmp),
                                     None if change_panel or c["core"] == "bundled" else UI)
        if change_panel and not change_core:
            c["panel"] = selection["panel"]
            shutil.copy2(binary(), exe)
            c["core"] = "v"+run(exe, "version").split()[1]
        print(run(exe, "version").splitlines()[0])
        old = snapshot()
        try:
            run("systemctl", "stop", "x-ui")
            if change_panel:
                shutil.rmtree(UI)
                shutil.copytree(target, UI)
                cli("migrate")
            else:
                shutil.copy2(exe, binary())
            repair_share_address(c)
            run("systemctl", "start", "x-ui")
            health(c)
            save(c)
        except BaseException:
            restore(old)
            raise
