"""Exercise the real Hysteria client/server, panel, and optional Xray TCP listener."""
import argparse
import base64
import contextlib
import json
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hy2_install import config
from hy2_options import DEFAULT as SERVER_DEFAULTS
from hy2_panel import LOCAL_HTTP, Panel, stats


class Echo(socketserver.BaseRequestHandler):
    def handle(self):
        body, sock = self.request
        sock.sendto(body, self.client_address)


class Origin(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        while self.rfile.readline() not in (b"", b"\r\n"):
            pass
        self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\nhy2\n")


def background(stack, server):
    stack.enter_context(server)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    stack.callback(thread.join)
    stack.callback(server.shutdown)
    return server.server_address[1]


def vacant(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def invoke(stack, root, name, cmd, data):
    cfg = root / (name + ".json")
    cfg.write_text(json.dumps(data))
    with (root / (name + ".log")).open("wb") as file:
        p = subprocess.Popen([*cmd, "-c", cfg], stdout=file, stderr=subprocess.STDOUT)

    def stop():
        if p.poll() is None:
            p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()

    stack.callback(stop)
    return p


def retry(check, *args):
    deadline = time.monotonic() + 10
    while True:
        try:
            return check(*args)
        except (OSError, AssertionError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


def request(url, headers=None, data=None, expected=200):
    try:
        with LOCAL_HTTP.open(Request(url, data, headers or {}), timeout=1) as response:
            assert response.status == expected
            return response.read().decode()
    except HTTPError as error:
        if error.code != expected:
            raise


def curl(*args):
    return subprocess.check_output(["curl", "-fsS", "--max-time", "3", *args],
                                   stderr=subprocess.STDOUT)


def exercise(root, args, cert, key, with_xray):
    with contextlib.ExitStack() as stack:
        address = "127.0.0.1"
        origin = background(stack, socketserver.TCPServer((address, 0), Origin))
        echo = background(stack, socketserver.UDPServer((address, 0), Echo))
        target_url = f"http://{address}:{origin}/"
        port = vacant(socket.SOCK_DGRAM)
        if with_xray:
            xray = {"inbounds": [{"listen": address, "port": port, "protocol": "dokodemo-door",
                                  "settings": {"address": address, "port": origin, "network": "tcp"}}],
                    "outbounds": [{"protocol": "freedom"}]}
            invoke(stack, root, "xray", [args.xray, "run"], xray)
            retry(request, f"http://{address}:{port}/")

        panel = {"domain": "hy2.test", "port": port, "panel_port": 0, "stats_port": vacant(),
                 "password": "test-admin-only", "auth_secret": "fixture-auth",
                 "stats_secret": "fixture-stats", "path": "Q2e7tV3JSMoke"}
        if with_xray:
            panel["username"] = "ExampleAdmin"
        dashboard = Panel(panel, root)
        panel["panel_port"] = background(stack, dashboard)
        settings = SimpleNamespace(domain=panel["domain"], port=port, panel_port=panel["panel_port"],
                                   stats_port=panel["stats_port"], cert=cert, key=key)
        server = config(settings, panel)
        server["tls"].update(cert=str(cert), key=str(key))
        # Permit only the two local fixtures in this process.
        server["acl"]["inline"][0:0] = [f"direct({address},tcp/{origin})",
                                       f"direct({address},udp/{echo})"]
        invoke(stack, root, "server", [args.hysteria, "server"], server)
        retry(stats, panel, "online")
        base = f"http://{address}:{panel['panel_port']}"
        request(base + "/", expected=401)
        request(base + "/", {"Host": "other.test"}, expected=403)
        request(f"http://{address}:{panel['stats_port']}/online", expected=401)
        if with_xray:
            old_basic = base64.b64encode(b"admin:test-admin-only").decode()
            request(base + "/", {"Authorization": f"Basic {old_basic}"}, expected=401)
        credentials = f"{panel.get('username', 'admin')}:{panel['password']}"
        basic = base64.b64encode(credentials.encode()).decode()
        headers = {"Authorization": f"Basic {basic}"}
        page = request(base + "/", headers)
        csrf = re.search(r'name="csrf" type="hidden" value="([^"]+)"', page)[1]
        request(base + "/add", headers, b"name=smoke", expected=403)
        form = urlencode({"csrf": csrf, "name": "smoke"}).encode()
        page = request(base + "/add", headers, form)
        assert "Служба отвечает" in page
        assert 'id="client-filters"' in page and 'data-state="offline"' in page
        assert 'aria-label="Ссылка и QR для smoke"' in page
        old_link = re.search(r'value="(hysteria2://[^"]+)"', page)[1]
        public = base + "/" + panel["path"] + "/"
        request(public, expected=401)
        assert "/" + panel["path"] + "/panel.css" in request(public, headers)
        request(base + "/hysteria/", headers, expected=404)
        assert "grid-template-columns" in request(public + "panel.css", headers)
        assert "clipboard" in request(public + "panel.js", headers)
        assert "Настройки Hysteria 2" in request(public + "settings", headers)
        request(public + "settings", headers, urlencode({"csrf": csrf, "up": "-1"}).encode(),
                expected=400)
        server_form = {key: ("1" if value is True else value) for key, value in SERVER_DEFAULTS.items()
                       if value is not False}
        server_form.update(csrf=csrf, speed_test="1")
        status = request(public + "settings", headers, urlencode(server_form).encode())
        assert "Настройки применяются" in status
        assert json.loads(dashboard.pending.read_text())["options"]["speed_test"] is True
        request(public + "qr/smoke", expected=401)
        if shutil.which("qrencode"):
            with LOCAL_HTTP.open(Request(public + "qr/smoke", headers=headers), timeout=5) as qr:
                assert qr.headers["Content-Type"] == "image/png"
                assert qr.read(8) == b"\x89PNG\r\n\x1a\n"
        request(public + "auth/fixture-auth", data=b'{"auth":"smoke"}', expected=404)
        paused = request(public + "pause", headers, form)
        assert "Доступ приостановлен" in paused and 'data-state="paused"' in paused
        assert 'aria-label="Ссылка и QR для smoke"' not in paused
        auth_endpoint = base + "/auth/fixture-auth"
        def accepted(link):
            creds = urlsplit(link).netloc.split("@")[0]
            return json.loads(request(auth_endpoint, data=json.dumps({"auth": creds}).encode()))["ok"]
        assert not accepted(old_link)
        resumed = request(public + "resume", headers, form)
        assert old_link in resumed and accepted(old_link)
        rotated = request(public + "rotate", headers, form)
        link = re.search(r'value="(hysteria2://[^"]+)"', rotated)[1]
        assert link != old_link and not accepted(old_link)
        uri = urlsplit(link)
        assert uri.hostname == panel["domain"] and uri.port == port
        assert parse_qs(uri.query) == {"sni": [panel["domain"]]}
        auth = uri.netloc.split("@")[0]
        # Connect locally while using the configured DNS name from the actual profile for TLS.
        local_uri = uri._replace(netloc=f"{auth}@{address}:{port}")
        client_port = vacant()
        udp_port = vacant(socket.SOCK_DGRAM)
        client = {
            "server": urlunsplit(local_uri), "tls": {"ca": str(cert)},
            "socks5": {"listen": f"{address}:{client_port}"},
            "udpForwarding": [{"listen": f"{address}:{udp_port}", "remote": f"{address}:{echo}"}],
        }
        proxy = ["--noproxy", "", "--socks5-hostname", f"{address}:{client_port}"]
        wrong_name = {**client, "server": urlunsplit(local_uri._replace(query="sni=other.test"))}
        assert invoke(stack, root, "wrong-sni", [args.hysteria, "client"], wrong_name).wait(5) != 0
        invoke(stack, root, "client", [args.hysteria, "client"], client)
        deadline = time.monotonic() + 10
        while True:
            try:
                assert curl(*proxy, target_url) == b"hy2\n"
                break
            except subprocess.CalledProcessError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.2)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(4)
            sock.sendto(b"quic-udp", (address, udp_port))
            assert sock.recv(256) == b"quic-udp"
        sessions = stats(panel, "online")
        session_id, = sessions
        assert session_id.startswith("smoke.") and sessions[session_id] == 1
        assert stats(panel, "traffic")[session_id]["tx"] > 0
        denied = subprocess.run(["curl", "-fsS", "--max-time", "3", *proxy, base],
                                capture_output=True)
        assert denied.returncode == 97, denied.stderr
        if with_xray:
            assert request(f"http://{address}:{port}/") == "hy2\n"

        request(base + "/delete", headers, form)
        assert "smoke" not in json.loads(dashboard.db.read_text())
        assert invoke(stack, root, "revoked", [args.hysteria, "client"], client).wait(5) != 0
        # A kick is applied by the core when the session next passes traffic.
        dropped = subprocess.run(["curl", "-fsS", "--max-time", "3", *proxy, target_url],
                                 capture_output=True)
        assert dropped.returncode != 0
        def disconnected():
            assert session_id not in stats(panel, "online")
        retry(disconnected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hysteria", type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--xray", type=lambda p: Path(p).resolve())
    parser.add_argument("--openssl", default="openssl")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        cert, key = root / "cert.pem", root / "key.pem"
        subprocess.run([args.openssl, "req", "-new", "-x509", "-newkey", "rsa:2048",
                        "-nodes", "-days", "1", "-subj", "/CN=hy2.test",
                        "-addext", "subjectAltName=DNS:hy2.test", "-out", cert, "-keyout", key],
                       check=True, capture_output=True)
        for with_xray in (False, True) if args.xray else (False,):
            label = "alongside-xray" if with_xray else "standalone"
            work = root / label
            work.mkdir()
            try:
                exercise(work, args, cert, key, with_xray)
            except Exception:
                for log in sorted(work.glob("*.log")):
                    print(log.name, log.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
                raise
            print(f"{label}: TLS/SNI, TCP, UDP, panel, stats and revocation OK")


if __name__ == "__main__":
    main()
