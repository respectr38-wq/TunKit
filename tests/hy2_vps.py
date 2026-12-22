"""Verify an installed TunKit mode on its VPS without printing client credentials."""
import argparse
import base64
import contextlib
import json
import re
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hy2_options import DEFAULT as SERVER_DEFAULTS
from hy2_panel import public_base
from system_ops import active


HTTP = build_opener(ProxyHandler({}))


def command(*args):
    p = subprocess.run(args, capture_output=True, check=True, timeout=15)
    return p.stdout


def free(kind):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def proxy(root, executable, mode, config):
    path = root / f"{mode}.json"
    path.write_text(json.dumps(config))
    with (root / f"{mode}.log").open("wb") as log:
        proc = subprocess.Popen([executable, mode, "-c", path], stdout=log, stderr=subprocess.STDOUT)
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=8)


def test_https(proc, port, expected_ip):
    for _ in range(12):
        if proc.poll() is not None:
            raise RuntimeError(f"VPN test client exited with {proc.returncode}")
        result = subprocess.run(["curl", "-4fsS", "--max-time", "3", "--noproxy", "",
                                 "--socks5-hostname", f"127.0.0.1:{port}", "https://api.ipify.org"],
                                capture_output=True)
        if result.returncode == 0:
            assert result.stdout.decode().strip() == expected_ip
            return
        time.sleep(0.35)
    raise RuntimeError("HTTPS traffic did not pass through the VPN")


def test_udp(port):
    query = struct.pack("!6H", 0xC08E, 0x0100, 1, 0, 0, 0)
    query += b"\x07example\x03com\x00\x00\x01\x00\x01"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(6)
        sock.sendto(query, ("127.0.0.1", port))
        resp = sock.recv(4096)
    query_id, flags, questions, answers, _, _ = struct.unpack("!6H", resp[:12])
    assert query_id == 0xC08E and flags & 0x800F == 0x8000 and questions == 1 and answers


def test_xray(root):
    c = json.loads(Path("/var/lib/xad/state.json").read_text())
    domain = c["panel_domain"]
    port = c["port"]
    command("curl", "--noproxy", "*", "-fsS", "-o", "/dev/null", "--resolve",
            f"{domain}:{port}:127.0.0.1", f"https://{domain}:{port}/{c['path']}/")
    uri = urlsplit(Path("/var/lib/xad/client.txt").read_text().splitlines()[0])
    p = parse_qs(uri.query)
    local = free(socket.SOCK_STREAM)
    cfg = {"inbounds": [{"listen": "127.0.0.1", "port": local, "protocol": "socks"}],
           "outbounds": [{"protocol": "vless", "settings": {"vnext": [{
               "address": uri.hostname, "port": uri.port,
               "users": [{"id": uri.username, "encryption": "none", "flow": p["flow"][0]}],
           }]}, "streamSettings": {"network": "raw", "security": "reality",
                                   "realitySettings": {"serverName": p["sni"][0], "fingerprint": p["fp"][0],
                                                       "password": p["pbk"][0], "shortId": p["sid"][0]}}}]}
    xray = Path("/usr/local/x-ui/bin") / ("xray-linux-" + command("dpkg", "--print-architecture").decode().strip())
    with proxy(root, xray, "run", cfg) as client:
        test_https(client, local, socket.gethostbyname(uri.hostname))
    print("Xray: HTTPS panel and VLESS/REALITY TCP traffic OK", flush=True)


def test_hy2(root, options):
    c = json.loads(Path("/etc/tunkit-hy2/panel.json").read_text())
    base = f"https://{c['domain']}{public_base(c)}"
    credentials = f"{c.get('username', 'admin')}:{c['password']}"
    headers = {"Authorization": "Basic " + base64.b64encode(credentials.encode()).decode()}
    name = "test-" + secrets.token_hex(4)
    expected_ip = socket.gethostbyname(c["domain"])

    def request(path="", values=None):
        data = urlencode(values).encode() if values is not None else None
        with HTTP.open(Request(base + path, data=data, headers=headers), timeout=12) as res:
            return res.read()

    def token():
        return re.search(r'name="csrf" type="hidden" value="([^"]+)"', request().decode())[1]

    def change(settings):
        form = {k: ("1" if v is True else v) for k, v in settings.items() if v is not False}
        request("settings", {"csrf": token(), **form})
        for _ in range(25):
            page = request("settings").decode()
            if "Настройки применены." in page:
                current = json.loads(Path("/var/lib/tunkit-hy2-panel/applied.json").read_text())
                assert current["options"] == settings
                return
            if "Восстановлены предыдущие настройки" in page:
                raise RuntimeError("Core rejected the test configuration")
            time.sleep(.4)
        raise RuntimeError("Settings did not finish in time")

    before_path = Path("/var/lib/tunkit-hy2-panel/applied.json")
    before = json.loads(before_path.read_text())["options"] if before_path.is_file() else SERVER_DEFAULTS
    form = {"csrf": token(), "name": name}
    try:
        if options:
            change({**before, "speed_test": not before["speed_test"], "udp_idle": 75})
        page = request("add", form).decode()
        link = next(uri for uri in re.findall(r'value="(hysteria2://[^"]+)"', page) if uri.endswith("#" + name))
        image = root / "client.png"
        image.write_bytes(request("qr/" + name))
        assert command("zbarimg", "--quiet", "--raw", image).decode().strip() == link
        local, udp = free(socket.SOCK_STREAM), free(socket.SOCK_DGRAM)
        client = {"server": link, "socks5": {"listen": f"127.0.0.1:{local}"},
                  "udpForwarding": [{"listen": f"127.0.0.1:{udp}", "remote": "1.1.1.1:53"}]}
        with proxy(root, "/opt/tunkit-hy2/hysteria", "client", client) as proc:
            test_https(proc, local, expected_ip)
            test_udp(udp)
        print("Hysteria 2: HTTPS panel, decoded QR, TCP and UDP traffic OK", flush=True)
    finally:
        request("delete", {"csrf": token(), "name": name})
        if options:
            change(before)
            print("Panel settings applied and restored", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("xray", "hy2", "both"))
    parser.add_argument("--settings", action="store_true")
    a = parser.parse_args()
    assert active("x-ui") == (a.mode != "hy2")
    assert active("tunkit-hy2") == (a.mode != "xray")
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        if a.mode != "hy2":
            test_xray(root)
        if a.mode != "xray":
            test_hy2(root, a.settings)


if __name__ == "__main__":
    main()
