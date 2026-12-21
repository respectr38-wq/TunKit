import ipaddress
import json
import re
import secrets
import socket
import string
from getpass import getpass
from pathlib import Path

import versions

ROOT = Path(__file__).resolve().parent
DEFAULT = json.loads((ROOT / "config.example.json").read_text())
PROFILES = ("universal", "podkop", "sing-box", "xray", "mixed")
LANG = "ru"


def tr(ru, en):
    return ru if LANG == "ru" else en


def ask(ru, en, default=""):
    return input(tr(ru, en) + (f" [{default}]" if default else "") + " > ").strip() or default


def yes(ru, en, default=False):
    answer = ask(ru, en, "Y/n" if default else "y/N")
    return answer == "Y/n" or answer.lower() in ("y", "yes", "д", "да")


def wizard():
    c = DEFAULT.copy()
    print(tr("Создайте A-запись на публичный IPv4 VPS без проксирования. AAAA нужна только при рабочем IPv6.",
             "Point an unproxied A record at the VPS public IPv4. Use AAAA only with working IPv6."))
    c["domain"] = ask("Домен, например api.example.org", "Domain, e.g. api.example.org")
    mode = versions.menu(tr, tr("Как установить панель 3x-ui и ядро Xray?", "How should we install 3x-ui and Xray?"), [
        tr("Последние стабильные версии обоих компонентов — обновления выбираются отдельно",
           "Latest stable versions of both components — selected independently"),
        tr("Последняя панель с ядром из её комплекта — рекомендуем для первой установки",
           "Latest panel with its bundled core — recommended for first-time setup"),
        tr("Выбрать версию панели и ядра отдельно — если нужны конкретные версии",
           "Choose panel and core separately — for specific version requirements"),
    ], default="2")
    if mode == 1:
        c["core"] = "latest"
    elif mode == 3:
        for key in ("panel", "core"):
            c[key] = versions.choose(key, tr)
    print(tr("\nКлиент — это приложение или роутер для подключения к VPN.",
             "\nA client is the app or router you use to connect to the VPN."))
    print(tr("Выбор влияет только на подсказки. Все варианты используют VLESS + REALITY + TCP + Vision.",
             "This choice only changes the tips. All options use VLESS + REALITY + TCP + Vision."))
    choice = versions.menu(tr, tr("Как вы будете подключаться?", "How will you connect?"), [
        tr("Универсальный вариант — если пока не знаете, какое приложение выберете",
           "Universal — if you are unsure which app you will use"),
        tr("Podkop — через роутер с OpenWrt и Podkop", "Podkop — an OpenWrt router running Podkop"),
        tr("sing-box — через приложение на базе sing-box", "sing-box — an app powered by sing-box"),
        tr("Xray — через приложение на базе Xray", "Xray — an app powered by Xray"),
        tr("Несколько типов клиентов — например, роутер и приложение на телефоне",
           "Multiple client types — for example, a router and a phone app"),
    ])
    c["profile"] = PROFILES[choice-1]
    if yes("Настроить вручную? Enter для быстрой установки", "Customize? Enter for quick setup"):
        print(tr("Enter генерирует порты, логин, пароль и путь.", "Enter generates ports, username, password and path."))
        c["panel_domain"] = ask("Домен панели", "Panel domain", c["domain"])
        c["port"] = int(ask("HTTPS-порт панели", "Panel HTTPS port") or 0)
        c["ssh"] = int(ask("Новый порт SSH, 22 сохраняет прежний", "New SSH port, 22 keeps default") or 0)
        c["user"] = ask("Логин", "Username")
        c["password"] = getpass(tr("Пароль, 12–72 байта > ", "Password, 12–72 bytes > "))
        c["path"] = ask("Путь панели", "Panel path")
        c["admin"] = ask("IP администратора или сеть CIDR, пусто для всех", "Admin IP or CIDR, blank for all")
        c["ping"] = yes("Разрешить ping?", "Allow ping?")
        c["vpn"] = yes("Создать первого клиента?", "Create first client?", True)
        if c["vpn"]:
            c["client"] = ask("Имя клиента", "Client name", "user1")
            c["gb"] = int(ask("Лимит ГиБ, 0 без ограничения", "GiB limit, 0 unlimited", "0"))
            c["days"] = int(ask("Срок в днях, 0 бессрочно", "Days, 0 unlimited", "0"))
    return c


def random_text(n):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def free(port):
    try:
        with socket.socket() as sock:
            sock.bind(("", port))
        return True
    except OSError:
        return False


def normalize(data):
    if not isinstance(data, dict) or data.keys() - DEFAULT.keys() or not data.get("domain"):
        raise ValueError(tr("Проверьте поля JSON и домен", "Check JSON fields and domain"))
    c = {**DEFAULT, **data}
    for key, value in DEFAULT.items():
        if type(c[key]) is not type(value):
            raise ValueError(key)
    domain = c["domain"].lower().rstrip(".")
    if len(domain) > 253 or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain):
        raise ValueError(tr("Неверный домен", "Invalid domain"))
    c["domain"] = domain
    c["panel_domain"] = c["panel_domain"].lower().rstrip(".") or domain
    if len(c["panel_domain"]) > 253 or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", c["panel_domain"]):
        raise ValueError("panel_domain")
    for key in ("panel", "core"):
        if c[key] != "latest" and not (key == "core" and c[key] == "bundled"):
            c[key] = versions.tag(c[key])
    if c["profile"] not in PROFILES or not 0 <= c["gb"] <= 1000000 or not 0 <= c["days"] <= 36500:
        raise ValueError("profile / gb / days")
    if c["admin"]:
        c["admin"] = str(ipaddress.ip_network(c["admin"], strict=True))
    c["path"] = c["path"].strip("/") or random_text(24)
    c["user"] = c["user"] or random_text(12)
    c["password"] = c["password"] or random_text(32)
    for key in ("path", "user", "client"):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", c[key]):
            raise ValueError(key)
    if not 12 <= len(c["password"].encode()) <= 72 or not c["password"].isprintable():
        raise ValueError("password / пароль (12–72)")
    used = {8443, 20530, 62789, 2096}
    for key in ("ssh", "port"):
        if key == "ssh" and c[key] == 22:
            continue
        if not c[key]:
            for _ in range(100):
                p = 10000 + secrets.randbelow(22000)
                if p not in used and free(p):
                    c[key] = p
                    break
        if not 1024 <= c[key] <= 65535 or c[key] in used:
            raise ValueError(key)
        used.add(c[key])
    return c
