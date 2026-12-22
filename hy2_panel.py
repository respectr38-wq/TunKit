import base64
import hmac
import json
import os
import re
import secrets
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs
from urllib.request import ProxyHandler, Request, build_opener

from hy2_dashboard import CSS, JS, client_uri, dashboard, settings_page
from hy2_options import DEFAULT, from_form

USER = re.compile(r"[A-Za-z0-9_-]{1,32}")
LOCAL_HTTP = build_opener(ProxyHandler({}))
PUBLIC_BASE = "/hysteria/"


def public_base(settings):
    path = settings.get("path")
    return f"/{path}/" if path else PUBLIC_BASE


def new_client(name):
    return {"password": secrets.token_urlsafe(24), "id": name + "." + secrets.token_hex(8)}


def stats(settings, endpoint, data=None):
    req = Request(
        f"http://127.0.0.1:{settings['stats_port']}/{endpoint}",
        data=data,
        headers={"Authorization": settings["stats_secret"], "Content-Type": "application/json"},
    )
    with LOCAL_HTTP.open(req, timeout=3) as response:
        return json.load(response) if data is None else None


class Panel(HTTPServer):
    def __init__(self, settings, state):
        self.settings = settings
        self.db = state / "clients.json"
        self.pending = state / "apply.json"
        self.receipt = state / "applied.json"
        self.users = {}
        if self.db.exists():
            self.users = json.loads(self.db.read_text())
        elif settings.get("initial_client"):
            name = settings["initial_client"]
            self.save({name: new_client(name)})
        self.csrf = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", settings["panel_port"]), Handler)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(4)
        return sock, addr

    def write(self, path, value):
        fd, tmp = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, "w") as file:
                json.dump(value, file)
                file.flush()
                os.fsync(file.fileno())
            os.replace(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)

    def save(self, users):
        self.write(self.db, users)
        self.users = users

    def configuration(self):
        receipt = json.loads(self.receipt.read_text()) if self.receipt.exists() else {}
        pending = json.loads(self.pending.read_text()) if self.pending.exists() else {}
        if pending and pending.get("id") != receipt.get("id"):
            return pending["options"], "pending"
        return receipt.get("options", DEFAULT), receipt.get("status", "")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, body="", status=200, mime="text/plain", headers=None):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        self.send_header("Content-Type", mime if isinstance(body, bytes) else mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
                         "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def local_host(self):
        return re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?",
                            self.headers.get("Host", ""))

    def admin(self):
        if not self.local_host():
            self.reply(status=403)
            return False
        settings = self.server.settings
        username = settings.get("username", "admin")
        expected = b"Basic " + base64.b64encode(f"{username}:{settings['password']}".encode())
        if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected):
            self.reply(status=401, headers={"WWW-Authenticate": 'Basic realm="Hysteria 2"'})
            return False
        return True

    def route(self):
        path, _, query = self.path.partition("?")
        published = public_base(self.server.settings)
        base = published if path.startswith(published) else "/"
        notice = query.removeprefix("notice=") if query.startswith("notice=") else ""
        return base, path[len(base):], notice

    def do_GET(self):
        base, action, notice = self.route()
        if action not in {"", "panel.css", "panel.js", "settings"} and not action.startswith("qr/"):
            self.reply(status=404)
            return
        if not self.admin():
            return
        if action == "panel.css":
            self.reply(CSS, mime="text/css")
            return
        if action == "panel.js":
            self.reply(JS, mime="application/javascript")
            return
        s = self.server.settings
        if action == "settings":
            options, state = self.server.configuration()
            self.reply(settings_page(s, options, state, self.server.csrf, base), mime="text/html")
            return
        if action.startswith("qr/"):
            name = action.removeprefix("qr/")
            client = self.server.users.get(name)
            if not client or not client.get("enabled", True):
                self.reply(status=404)
                return
            try:
                qr = subprocess.run(["qrencode", "-t", "PNG", "-o", "-", "-s", "5", "-m", "4"],
                                    input=client_uri(s, name, client).encode(),
                                    capture_output=True, check=True, timeout=4)
            except (OSError, subprocess.SubprocessError):
                self.reply("Генератор QR-кодов недоступен.", status=503)
                return
            self.reply(qr.stdout, mime="image/png")
            return
        online, traffic = {}, {}
        try:
            for session, value in stats(s, "online").items():
                ident = session.rpartition(".")[0]
                online[ident] = online.get(ident, 0) + value
            for session, row in stats(s, "traffic").items():
                ident = session.rpartition(".")[0]
                tx, rx = traffic.get(ident, (0, 0))
                traffic[ident] = (tx + row["tx"], rx + row["rx"])
            available = True
        except (OSError, ValueError):
            available = False
        self.reply(dashboard(s, self.server.users, online, traffic, available,
                             self.server.csrf, base, notice), mime="text/html")

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= 4096:
            raise ValueError("Invalid content length")
        return self.rfile.read(length).decode()

    def do_POST(self):
        if self.path == "/auth/" + self.server.settings["auth_secret"] and self.local_host():
            try:
                auth = json.loads(self.body())["auth"]
                name, _, password = auth.partition(":")
                client = self.server.users.get(name)
                ok = (client and client.get("enabled", True)
                      and hmac.compare_digest(password.encode(), client["password"].encode()))
            except (ValueError, KeyError, TypeError, AttributeError):
                ok = False
            self.reply(json.dumps({"ok": True, "id": client["id"] + "." + secrets.token_hex(8)}
                                  if ok else {"ok": False}),
                       mime="application/json")
            return
        base, action, _ = self.route()
        if action not in {"add", "delete", "pause", "resume", "rotate", "settings"}:
            self.reply(status=404)
            return
        if not self.admin():
            return
        try:
            form = parse_qs(self.body(), max_num_fields=16)
        except ValueError:
            self.reply(status=400)
            return
        if not hmac.compare_digest(form.get("csrf", [""])[0].encode(), self.server.csrf.encode()):
            self.reply(status=403)
            return
        if action == "settings":
            if self.server.configuration()[1] == "pending":
                self.reply("Предыдущая настройка ещё применяется.", status=409)
                return
            try:
                options = from_form(form)
                self.server.write(self.server.pending, {"id": secrets.token_hex(16), "options": options})
            except ValueError as error:
                self.reply(str(error), status=400)
                return
            except OSError:
                self.reply("Не удалось сохранить настройки.", status=503)
                return
            self.reply(status=303, headers={"Location": base + "settings"})
            return
        name = form.get("name", [""])[0]
        if not USER.fullmatch(name):
            self.reply("Допустимы латинские буквы, цифры, дефис и подчёркивание.", status=400)
            return
        users = self.server.users.copy()
        if action == "add":
            if name in users:
                self.reply("Клиент с таким именем уже есть.", status=409)
                return
            users[name] = new_client(name)
        else:
            client = users.get(name)
            if client is None:
                if action == "delete":
                    self.reply(status=303, headers={"Location": base})
                else:
                    self.reply("Клиент не найден.", status=404)
                return
            if action != "resume":
                try:
                    online = stats(self.server.settings, "online")
                    sessions = [key for key in online if key.startswith(client["id"] + ".")]
                    if sessions:
                        stats(self.server.settings, "kick", json.dumps(sessions).encode())
                except OSError:
                    self.reply("API отключения недоступен. Повторите удаление после запуска службы.",
                               status=503)
                    return
            if action == "delete":
                del users[name]
            elif action == "rotate":
                users[name] = {**client, "password": secrets.token_urlsafe(24)}
            else:
                users[name] = {**client, "enabled": action == "resume"}
        try:
            self.server.save(users)
        except OSError:
            self.reply("Операция завершилась с ошибкой. Обновите список и повторите действие.",
                       status=503)
            return
        self.reply(status=303, headers={"Location": f"{base}?notice={action}"})


if __name__ == "__main__":
    config = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "panel.json"
    settings = json.loads(config.read_text())
    with Panel(settings, Path(os.environ["STATE_DIRECTORY"])) as server:
        server.serve_forever()
