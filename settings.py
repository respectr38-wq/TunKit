import ipaddress
import json
import re
import secrets
import socket
import string
import sys
from getpass import getpass
from pathlib import Path

import versions

ROOT = Path(__file__).resolve().parent
DEFAULT = json.loads((ROOT / "config.example.json").read_text())
PROFILES = ("universal", "podkop", "sing-box", "xray", "mixed")
LANG = "ru"
SSH_CONFIRM_MINUTES = 10


def tr(ru, en):
    return ru if LANG == "ru" else en


def section(ru, en):
    line = "─" * 52
    print(f"\n{line}\n{tr(ru, en)}\n{line}")


def ask(ru, en, default=""):
    return input(tr(ru, en) + (f" [{default}]" if default else "") + " > ").strip() or default


def yes(ru, en, default=False):
    answer = ask(ru, en, "Y/n" if default else "y/N")
    return answer == "Y/n" or answer.lower() in ("y", "yes", "д", "да")


def pick(title, *options, default="1"):
    return versions.menu(tr, title, options, default)


def field(c, key, label, example, error):
    while True:
        prompt = label + tr(", например ", ", e.g. ") + example + " > "
        value = getpass(label + " > ") if key == "password" else input(prompt).strip()
        try:
            if key in ("port", "ssh", "gb", "days"):
                value = int(value)
                if value <= 0 or (key == "ssh" and value == 22):
                    raise ValueError
            elif not value or (key == "path" and not value.strip("/")):
                raise ValueError
            checked = normalize(dict(c, **{key: value}))
            if key in ("port", "ssh") and not free(value):
                raise ValueError
            if key == "password" and getpass(tr("Повторите пароль > ", "Repeat password > ")) != value:
                print(tr("Пароли не совпали. Повторите ввод.", "Passwords do not match. Try again."))
                continue
            c[key] = checked[key]
            return
        except ValueError:
            print(error)


def domain(c, key):
    field(c, key, tr("Домен без https:// и пути", "Domain without https:// or a path"),
          "api.example.org" if key == "domain" else "panel.example.org",
          tr("Введите имя своего домена без пробелов, порта и косых черт.",
             "Enter your domain name without spaces, port or slashes."))


def website_domain(c):
    section("Шаг 1. Домен сайта и VPN", "Step 1. Website and VPN domain")
    print(tr("В DNS своего домена создайте запись A. Например, для api.example.org укажите имя api\n"
             "и публичный IPv4 вашего VPS. Отключите проксирование. AAAA нужна только при рабочем IPv6.",
             "Create an A record in your DNS dashboard. For api.example.org use the name api\n"
             "and your VPS public IPv4. Disable proxying. Only use AAAA with working IPv6."))
    domain(c, "domain")


def wizard(quick=False):
    c = DEFAULT.copy()
    c["profile"] = "universal"
    website_domain(c)
    if quick:
        c["client"] = "tunkit"
        return c
    section("Шаг 2. Версии программ и тип клиента", "Step 2. Software versions and client type")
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
    section("Шаг 3. Панель управления", "Step 3. Admin panel")
    if pick(tr("По какому адресу открывать панель?", "Which domain should open the panel?"),
            tr("Использовать домен сайта", "Use the website domain") + " — " + c["domain"],
            tr("Отдельный домен с A-записью на этот VPS", "Separate domain pointing to this VPS")) == 2:
        domain(c, "panel_domain")
    port_error = tr("Нужен свободный порт от 1024 до 65535. Порты панели и SSH должны различаться.",
                    "Use a free port from 1024 to 65535. Panel and SSH ports must differ.")
    if pick(tr("Порт панели — число после двоеточия в адресе https://panel.example.org:38452/",
               "Panel port — the number after the colon in https://panel.example.org:38452/"),
            tr("Подобрать свободный порт автоматически", "Pick a free port automatically"),
            tr("Указать свой порт", "Enter a port")) == 2:
        field(c, "port", tr("Порт панели", "Panel port"), "38452", port_error)
    name_error = tr("Введите от 1 до 64 латинских букв, цифр, дефисов или подчёркиваний.",
                    "Use 1–64 ASCII letters, digits, hyphens or underscores.")
    for key, label, example in [
        ("user", tr("Логин администратора панели", "Panel administrator username"), "admin72"),
        ("password", tr("Пароль панели", "Panel password"), ""),
        ("path", tr("Путь панели — часть адреса после порта, например /office72/",
                    "Panel path — the part after the port, e.g. /office72/"), "office72"),
    ]:
        if pick(label, tr("Сгенерировать и показать в конце установки", "Generate and show after setup"),
                tr("Ввести вручную", "Enter manually")) == 2:
            if key == "password":
                print(tr("Ввод скрыт. Используйте уникальный пароль длиной 12–72 байта.",
                         "Input is hidden. Use a unique password of 12–72 bytes."))
            field(c, key, label, example, name_error if key != "password" else
                  tr("Нужны 12–72 байта печатных символов.", "Use 12–72 bytes of printable characters."))

    section("Шаг 4. Доступ и защита сервера", "Step 4. Server access and protection")
    if pick(tr("Кто сможет открыть страницу входа?", "Who can open the sign-in page?"),
            tr("Любой адрес — для меняющегося IP. Вход по логину и паролю",
               "Any address — for changing IPs. Login still requires credentials"),
            tr("Только мой постоянный внешний IP или сеть. При смене IP доступ пропадёт",
               "Only my static public IP or network. A different IP will lose access")) == 2:
        field(c, "admin", tr("Ваш внешний IP или сеть", "Your public IP or network"), "203.0.113.8",
              tr("Проверьте IP или сеть CIDR, например 203.0.113.0/24.",
                 "Check the IP or CIDR network, e.g. 203.0.113.0/24."))
    print(tr("SSH — подключение к серверу через терминал. При смене порта оставьте первое окно открытым.\n"
             f"На проверку входа во втором окне будет {SSH_CONFIRM_MINUTES} минут. Разрешите новый порт у хостера заранее.",
             "SSH connects your terminal to the server. Keep this window open if changing the port.\n"
             f"Allow the new port at your provider first. You will have {SSH_CONFIRM_MINUTES} minutes to confirm in another terminal."))
    ssh = pick(tr("Порт SSH", "SSH port"),
               tr("Выбрать свободный порт автоматически", "Pick a free port automatically"),
               tr("Указать свой порт", "Enter a port"),
               tr("Оставить текущие порты SSH без изменений", "Keep current SSH ports unchanged"))
    if ssh == 2:
        field(c, "ssh", tr("Новый порт SSH", "New SSH port"), "49217", port_error)
    elif ssh == 3:
        c["ssh"] = 22
    c["ping"] = pick(tr("Отвечать на ping? Это проверка доступности сервера по сети.",
                        "Reply to ping? This checks server reachability over the network."),
                     tr("Отключить ответы", "Disable replies"),
                     tr("Разрешить для диагностики и мониторинга", "Allow for diagnostics and monitoring")) == 2

    section("Шаг 5. Первое VPN-подключение", "Step 5. First VPN connection")
    c["vpn"] = pick(tr("Что настроить на порту 443?", "What should run on port 443?"),
                    tr("VPN и сайт — получить ссылку и QR-код", "VPN and website — get a link and QR code"),
                    tr("Только HTTPS-сайт без VPN", "HTTPS website only, without VPN")) == 1
    if c["vpn"]:
        if pick(tr("Имя подключения в панели", "Connection name in the panel"),
                tr("Оставить user1", "Keep user1"), tr("Задать имя устройства", "Enter a device name")) == 2:
            field(c, "client", tr("Имя подключения", "Connection name"), "phone1", name_error)
        for key, label, example, maximum in [
            ("gb", tr("Объём трафика в ГиБ", "Data allowance in GiB"), "100", 1000000),
            ("days", tr("Срок в днях с момента установки", "Days from installation"), "30", 36500),
        ]:
            if pick(label, tr("Без ограничения", "Unlimited"), tr("Установить лимит", "Set a limit")) == 2:
                field(c, key, label, example, tr("Введите целое число от 1 до ", "Enter an integer from 1 to ") + str(maximum))
    return c


def random_text(n):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def free(port):
    try:
        with socket.socket() as sock:
            if sys.platform == "linux":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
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
    if c["fingerprint"] not in ("chrome", "firefox"):
        raise ValueError("fingerprint")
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
    if not 1024 <= c["site_port"] <= 65535 or c["site_port"] in (20530, 62789, 2096):
        raise ValueError("site_port")
    used = {8443, c["site_port"], 20530, 62789, 2096}
    for key in ("ssh", "port"):
        if key == "ssh" and c[key] == 22:
            continue
        if not c[key]:
            for _ in range(100):
                p = 10000 + secrets.randbelow(22000)
                if p not in used and p != c["port"] and free(p):
                    c[key] = p
                    break
        if not 1024 <= c[key] <= 65535 or c[key] in used:
            raise ValueError(key)
        used.add(c[key])
    return c
