import argparse
import json
import logging
import os
import shlex
import shutil
import sys
import tempfile
import time
from pathlib import Path

import panel
import hy2_install
import hy2_setup
import settings
import system_ops as s
import versions
from render import nginx
from settings import ROOT, tr, ask, yes, normalize, wizard, section

APP_FILES = ("install.sh", "versions.py", "settings.py", "render.py", "deploy.py", "system_ops.py",
             "panel.py", "config.example.json", "hy2_install.py", "hy2_setup.py",
             "hy2_panel.py", "hy2_dashboard.py", "hy2_options.py")

def report(c, qr=True):
    section("Панель 3x-ui", "3x-ui panel")
    print(f"  https://{c['panel_domain']}:{c['port']}/{c['path']}/")
    print(tr("  Логин", "  Username"), c["user"])
    print(tr("  Пароль", "  Password"), c["password"])
    if panel.LINK.exists():
        section("Подключение VPN", "VPN connection")
        uri = panel.LINK.read_text().strip()
        print(tr("Импортируйте ссылку в VPN-приложение. Храните её в секрете.",
                 "Import the link into your VPN app. Keep it private."))
        print(uri)
        if qr:
            print()
            print(s.run("qrencode", "-t", "ANSIUTF8", data=uri))
    section("Управление", "Management")
    print("  xray-manager")
    print(tr("Данные доступа и QR-код доступны через", "Show credentials and QR code with"))
    print(f"  xray-manager show --lang {settings.LANG}")


def start_menu(preview=False):
    import platform
    try:
        system = platform.freedesktop_os_release()["PRETTY_NAME"]
    except (OSError, KeyError):
        system = platform.system()
    print("\n" + "=" * 54 + "\n  TunKit    •    " + tr("Главное меню", "Main menu"))
    print("  " + system + "  /  " + platform.machine())
    print("  " + tr("Свободно на диске", "Free disk space"), shutil.disk_usage(ROOT).free // 2**30, "GiB")
    print("=" * 54)
    installed = not preview and s.MANAGER.is_file() and panel.STATE.is_file()
    if preview:
        print(tr("Предпросмотр без установки", "Preview only. No installation."))
    elif installed:
        print(tr("Обнаружена установленная панель.", "An existing installation was found."))
    print(tr("  1. Xray — быстрая установка с автоматическим выбором портов.\n"
             "  2. Xray — пошаговая настройка версий, клиента, портов и защиты.\n"
             "  3. Управление установленным сервером\n  4. Диагностика сервера\n"
             "  5. Создать резервную копию\n  6. Восстановить из копии\n  7. Удалить Xray\n"
             "  8. Установить Hysteria 2\n  9. Установить Xray и Hysteria 2\n  0. Выход",
             "  1. Xray — quick install with automatic port selection.\n"
             "  2. Xray — guided versions, client, ports and security settings.\n"
             "  3. Manage existing installation\n  4. Server diagnostics\n"
             "  5. Create backup\n  6. Restore backup\n  7. Uninstall Xray\n"
             "  8. Install Hysteria 2\n  9. Install Xray and Hysteria 2\n  0. Exit"))
    if not installed:
        print(tr("Пункты 3 и 5–7 доступны после установки.", "Options 3 and 5–7 require an existing installation."))
    while True:
        n = ask("Введите номер", "Enter a number", "3" if installed else "1")
        if n == "0":
            return "exit"
        if n in ("8", "9"):
            return {"8": "hy2", "9": "both"}[n]
        if n in ("1", "2") and not installed:
            return "quick" if n == "1" else "guided"
        if n == "4" and not installed:
            if not preview and sys.platform == "linux":
                for issue in s.service_conflicts():
                    print("! " + issue)
                if s.active("fail2ban"):
                    print(tr("Fail2ban работает. При смене SSH обновим порты в правиле sshd.",
                             "Fail2ban is running. SSH migration will update the sshd jail ports."))
            print(tr("Проверка локальных TCP-портов. Внешний файерволл проверяется у хостера.",
                     "Local TCP port check. Check the external firewall with your provider."))
            for port in (80, 443, 8443, 20530):
                print(port, tr("свободен", "free") if settings.free(port) else tr("занят или недоступен", "busy or unavailable"))
            continue
        if installed and n in ("3","4","5","6","7"):
            return {"3":"menu","4":"status","5":"backup","6":"restore","7":"uninstall"}[n]
        print(tr("Выберите доступный пункт меню.", "Choose an available menu option."))


def summary(c, original=None):
    section("Проверьте параметры", "Review settings")
    def version(key):
        return {"latest": tr("последняя стабильная", "latest stable"),
                "bundled": tr("из комплекта панели", "bundled with panel")}.get(c[key], c[key])
    print(tr("Сайт", "Website"), "https://" + c["domain"])
    print("3x-ui", version("panel"), " / Xray", version("core"))
    print(tr("Панель", "Panel"), f"https://{c['panel_domain']}:{c['port']}/…")
    print(tr("Доступ к панели", "Panel access"), c["admin"] or tr("с любого IP", "any IP"))
    print()
    ports = original or s.saved_ports()
    if c["ssh"] != 22:
        if original is not None:
            ports = s.final_ports(original, s.source_port(original), c["ssh"])
        elif (s.HOME/"pending").exists():
            ports = sorted(ports + [c["ssh"]])
        elif (s.HOME/"ssh-target").exists():
            ports = s.final_ports(ports, s.saved_source(), c["ssh"])
    ping_status = tr("по правилам UFW", "existing UFW policy") if (s.HOME/"ufw-preserve").exists() else (
        tr("разрешён", "enabled") if c["ping"] else tr("отключён", "disabled"))
    print("SSH", ", ".join(map(str, ports)), " / Ping", ping_status)
    if c["vpn"]:
        print()
        print("VPN", c["profile"], " / VLESS + REALITY + TCP + Vision")
        print(tr("Имя подключения", "Connection name"), c["client"])
        print(tr("Трафик", "Traffic"), f"{c['gb']} GiB" if c["gb"] else tr("без лимита", "unlimited"))
        print(tr("Срок в днях", "Days"), c["days"] or tr("без ограничения", "unlimited"))
        print(tr("Совместимость клиента не проверена.", "Client compatibility is unverified."))
        if c["profile"] in ("podkop","sing-box","mixed"):
            print(tr("Проверьте поддержку REALITY и Vision в вашей сборке sing-box.",
                     "Check REALITY and Vision support in your sing-box build."))
    else:
        print(tr("Без VPN порт 443 занимает Nginx.", "Without VPN nginx owns port 443."))


def confirm_plan(c, original=(22,)):
    section("Перед установкой", "Before installation")
    required = {80, 443, c["port"], *original}
    if c["ssh"] != 22:
        required.add(c["ssh"])
    print(tr("Используйте чистый VPS со снимком и доступом к консоли. Установщик настроит UFW и Fail2ban.\n"
             "У хостера разрешите входящие TCP-порты",
             "Use a fresh VPS with a snapshot and console access. Setup configures UFW and Fail2ban.\n"
             "Allow these inbound TCP ports at your provider"), ", ".join(map(str, sorted(required))))
    if c["ssh"] != 22:
        print(tr(f"Не закрывайте текущий сеанс. После установки подтвердите вход через новый порт за {settings.SSH_CONFIRM_MINUTES} минут.\n"
                 "Без подтверждения таймер попытается вернуть исходный порт",
                 f"Keep this session open. After setup confirm a new SSH login within {settings.SSH_CONFIRM_MINUTES} minutes.\n"
                 "Otherwise the timer will attempt to restore the original port"), s.source_port(original))
    print("Let's Encrypt  https://letsencrypt.org/repository/")
    return settings.pick(tr("Начать установку?", "Start installation?"),
                         tr("Принять условия Let's Encrypt и установить", "Accept Let's Encrypt terms and install"),
                         tr("Отменить без установки", "Cancel without installing"), default="2") == 1


def cleanup():
    if s.SSH.exists() or s.SOCKET.exists() or (s.HOME/"sshd-jail-state").exists():
        s.rescue()
    if s.UNIT.exists():
        s.run("systemctl", "disable", "--now", "x-ui")
    if (s.HOME/"ufw-preserve").exists():
        s.remove_managed_ufw_rules()
    elif (s.HOME/"ufw").exists():
        restore_active = (s.HOME/"ufw-active").exists()
        if not restore_active:
            s.run("ufw", "--force", "disable")
        shutil.copytree(s.HOME/"ufw", "/etc/ufw", dirs_exist_ok=True)
        shutil.copy2(s.HOME/"ufw-default", "/etc/default/ufw")
        if restore_active:
            s.run("ufw", "reload")
    managed_jail = s.JAIL.exists() and not (s.HOME/"external-fail2ban").exists()
    if managed_jail:
        s.JAIL.unlink()
    for p in (s.NG,s.HOOK,s.UNIT,s.MANAGER):
        p.unlink(missing_ok=True)
    s.run("systemctl","daemon-reload")
    if s.active("nginx"):
        s.reload_web()
    if managed_jail and s.active("fail2ban"):
        s.run("systemctl","restart","fail2ban")
    for p in (s.WWW,s.UI,s.DB,s.APP):
        if p.exists():
            shutil.rmtree(p)
    dest = s.HOME.with_name("xad-archive-"+str(time.time_ns()))
    s.HOME.rename(dest)
    print(tr("Архив и секреты", "Archive and credentials"), dest)


def ssh_command(c):
    user = os.environ.get("SUDO_USER") or s.run("id", "-un")
    destination = shlex.quote(f"{user}@{c['domain']}")
    return f"ssh -p {c['ssh']} {destination}"


def migrate_ssh(c):
    section("Смена порта SSH", "SSH port migration")
    port = c["ssh"]
    s.migrate(port)
    print(tr(f"ВНИМАНИЕ! Открыт новый порт SSH {port}. Обязательно запишите его перед подтверждением.",
             f"WARNING! The new SSH port {port} is open. Write it down before confirming."), flush=True)
    lang = settings.LANG
    print(tr(f"На подтверждение есть {settings.SSH_CONFIRM_MINUTES} минут. Оставьте первый сеанс открытым.\n"
             "Если время истечёт, установщик попытается восстановить исходный порт.",
             f"You have {settings.SSH_CONFIRM_MINUTES} minutes to confirm. Keep the first session open.\n"
             "If the timer expires, the installer will attempt to restore the original port."))
    print(tr("\n  1. Войдите через новый порт из второго терминала",
             "\n  1. Connect on the new port from a second terminal"))
    print(f"     {ssh_command(c)}")
    print(tr("\n  2. Подтвердите смену порта в новом сеансе",
             "\n  2. Confirm the port change in the new session"))
    elevated = bool(os.environ.get("SUDO_USER") and os.environ["SUDO_USER"] != "root")
    confirm_prefix = "sudo --preserve-env=SSH_CONNECTION " if elevated else ""
    retry_prefix = "sudo " if elevated else ""
    print(f"     {confirm_prefix}xray-manager confirm --lang {lang}")
    print(tr("\n  3. После отката повторите попытку в сеансе на исходном порту",
             "\n  3. After rollback, retry from a session on the original port"))
    print(f"     {retry_prefix}xray-manager ssh --lang {lang}", flush=True)


def install(c, original, external_f2b):
    section("Установка компонентов", "Installing components")
    print(tr("[1/6] Проверка сервера, портов и DNS", "[1/6] Checking server, ports and DNS"), flush=True)
    logging.info("preflight")
    s.preflight(c, original, external_f2b)
    arch = s.run("dpkg","--print-architecture")
    if arch not in ("amd64","arm64"):
        raise ValueError(arch)
    with tempfile.TemporaryDirectory() as tmp:
        print(tr("[2/6] Загрузка и проверка панели и ядра", "[2/6] Downloading and verifying panel and core"), flush=True)
        target, exe = versions.stage(c,arch,Path(tmp))
        print(c["panel"], s.run(exe,"version").splitlines()[0])
        if c["vpn"] and b"getApiToken" not in (target/"x-ui").read_bytes():
            raise ValueError(tr("Для автонастройки нужен релиз с -getApiToken", "Automatic setup requires -getApiToken"))
        s.HOME.mkdir(mode=0o700)
        try:
            s.put(s.HOME / "original-ssh-ports", " ".join(map(str, original)), 0o600)
            if c["ssh"] != 22:
                s.put(s.HOME/"ssh-source", str(s.source_port(original)), 0o600)
            logging.info("dependencies")
            print(tr("[3/6] Установка зависимостей", "[3/6] Installing dependencies"), flush=True)
            if external_f2b:
                (s.HOME/"external-fail2ban").touch()
            if s.existing_ufw():
                (s.HOME/"ufw-preserve").touch()
                print(tr("Существующий UFW: сохраняем правила, политики и состояние ping.",
                         "Existing UFW: keeping rules, policies and ping settings."), flush=True)
            s.packages(external_f2b)
            s.check_services()
            shutil.copy2("/etc/default/ufw", s.HOME/"ufw-default")
            shutil.copytree("/etc/ufw", s.HOME/"ufw-copy")
            (s.HOME/"ufw-copy").rename(s.HOME/"ufw")
            s.APP.mkdir()
            for name in APP_FILES:
                shutil.copy2(ROOT/name, s.APP/name)
            shutil.copytree(ROOT/"site", s.APP/"site")
            s.put(s.MANAGER, '#!/bin/sh\nexec /bin/bash /opt/xray-autodeploy/install.sh "$@"\n', 0o755)
            logging.info("UFW and Fail2ban")
            print(tr("[4/6] Настройка UFW и защиты SSH", "[4/6] Configuring UFW and SSH protection"), flush=True)
            s.firewall(c, original, external_f2b)
            logging.info("nginx and ACME")
            print(tr("[5/6] Настройка сайта и выпуск сертификатов", "[5/6] Setting up website and certificates"), flush=True)
            panel.web(c)
            shutil.copytree(target, s.UI)
            logging.info("3x-ui and Xray")
            print(tr("[6/6] Запуск и проверка служб", "[6/6] Starting and checking services"), flush=True)
            panel.start(c)
            panel.save(c)
        except BaseException:
            logging.warning("install rollback")
            cleanup()
            raise


def finish_install(c):
    section("Установка завершена", "Installation complete")
    print(tr("Сайт", "Website"), "https://" + c["domain"])
    logging.info("SSH")
    if c["ssh"] != 22:
        migrate_ssh(c)
    if sys.stdout.isatty():
        report(c, qr=False)
    section("Установщик завершил работу", "Installer finished")
    if sys.stdout.isatty():
        print(tr("Данные доступа выше уже можно копировать.", "You can now copy the credentials above."))
    if c["ssh"] != 22:
        print(tr("Подтвердите новый порт из второго SSH-сеанса. Таймер отката продолжает работать.",
                 "Confirm the new port from a second SSH session. The rollback timer is still running."), flush=True)


def install_components(c, original, external_f2b, selected, existing_xray, hy):
    if selected == "both" and not hy2_install.CONFIG.exists():
        hy2_setup.preflight(hy)
    if selected != "hy2":
        if existing_xray:
            panel.health(c)
        else:
            install(c, original, external_f2b)
    if selected != "xray":
        if hy2_install.CONFIG.exists():
            hy2_setup.upgrade(hy)
        else:
            hy2_setup.setup(hy)
        if existing_xray and ROOT != s.APP:
            for name in APP_FILES:
                shutil.copy2(ROOT / name, s.APP / name)
    if selected != "hy2" and not existing_xray:
        finish_install(c)


def access(c):
    new = normalize(dict(c,
        port=int(ask("HTTPS-порт панели", "Panel HTTPS port", str(c["port"]))),
        panel_domain=ask("Домен панели", "Panel domain", c["panel_domain"]),
        admin=ask("IP/CIDR или * для всех", "IP/CIDR or * for all", c["admin"] or "*").replace("*","")))
    if new["port"] != c["port"] and not settings.free(new["port"]):
        raise ValueError("Port / Порт")
    if new["panel_domain"] != c["panel_domain"]:
        s.check_dns(new["panel_domain"])
    summary(new)
    if not yes("Проверили доступ у хостера? Применить?", "Provider firewall ready? Apply?"):
        return
    change = (new["port"],new["admin"]) != (c["port"],c["admin"])
    try:
        if new["panel_domain"] != c["panel_domain"]:
            s.put(s.NG,nginx(new,False))
            s.reload_web()
            panel.issue(new["panel_domain"])
        s.put(s.NG,nginx(new))
        s.reload_web()
        if change:
            s.panel_rule(new)
            s.panel_rule(c, True)
        panel.save(new)
    except BaseException:
        s.put(s.NG,nginx(c))
        s.reload_web()
        if change:
            s.panel_rule(c)
            s.panel_rule(new, True)
        raise


MANAGER_GROUPS = (
    ("Состояние и диагностика", "Status and diagnostics", (
        (1, "status", "Состояние сервера", "Server status"),
        (11, "logs", "Журналы Nginx и 3x-ui", "Nginx and 3x-ui logs"),
        (13, "restart", "Перезапустить службы", "Restart services"),
    )),
    ("Панель 3x-ui", "3x-ui panel", (
        (2, "show", "Данные доступа и QR-код", "Credentials and QR code"),
        (14, "password", "Изменить логин и пароль", "Change username and password"),
        (15, "path", "Изменить путь панели", "Change panel path"),
        (16, "access", "Настроить порт, IP и домен", "Configure port, IP and domain"),
    )),
    ("Версии и обновления", "Versions and updates", (
        (5, "panel", "Выбрать версию панели 3x-ui", "Choose 3x-ui panel version"),
        (6, "core", "Выбрать версию ядра Xray", "Choose Xray core version"),
        (7, "both", "Выбрать версии панели и ядра", "Choose panel and core versions"),
        (8, "versions", "Проверить установленные и доступные версии", "Check installed and available versions"),
    )),
    ("Сеть и сертификаты", "Network and certificates", (
        (9, "ping", "Настроить ответы на ping", "Configure ping replies"),
        (10, "renew", "Продлить сертификат TLS", "Renew TLS certificate"),
        (12, "ssh", "Повторить смену порта SSH", "Retry SSH port migration"),
    )),
    ("Резервные копии", "Backups", (
        (3, "backup", "Создать резервную копию", "Create backup"),
        (4, "restore", "Восстановить из копии", "Restore backup"),
    )),
    ("Удаление", "Uninstall", (
        (17, "uninstall", "Удалить установку", "Uninstall"),
    )),
)


def manager_menu():
    section("TunKit • Управление сервером", "TunKit • Server management")
    actions = {"0": "exit"}
    for ru, en, entries in MANAGER_GROUPS:
        print("\n" + tr(ru, en))
        for number, command, label_ru, label_en in entries:
            actions[str(number)] = command
            print(f"  {number:>2}. {tr(label_ru, label_en)}")
    print(tr("\n   0. Выход", "\n   0. Exit"))
    while True:
        number = ask("Пункт меню", "Menu option", "0")
        if number in actions:
            return actions[number]
        print(tr("Введите номер одного из пунктов меню.", "Enter one of the listed menu numbers."))


def manage(c, cmd):
    if cmd == "menu":
        cmd = manager_menu()
    for ru, en, entries in MANAGER_GROUPS:
        for _, command, label_ru, label_en in entries:
            if command == cmd and cmd != "show":
                section(f"{ru} / {label_ru}", f"{en} / {label_en}")
    if cmd == "exit":
        return
    if cmd == "access":
        access(c)
    elif cmd == "confirm":
        port = c["ssh"]
        s.confirm(port)
        print(tr(f"Порт SSH изменён на {port}. Используйте этот порт при следующих входах.",
                 f"SSH now uses port {port}. Use this port for future logins."))
    elif cmd == "ssh":
        if c["ssh"] == 22:
            print(tr("Смена SSH не запланирована", "No SSH migration scheduled"))
            return
        if s.SSH.exists() or s.SOCKET.exists() or s.ssh_ports() != s.saved_ports():
            raise ValueError("SSH")
        migrate_ssh(c)
    elif cmd == "show":
        report(c)
    elif cmd == "status":
        summary(c)
        section("Службы", "Services")
        for unit in ("nginx","x-ui","ssh","fail2ban","certbot.timer",s.TIMER+".timer"):
            print(unit, s.run("systemctl","is-active",unit, check=False))
        section("Файерволл", "Firewall")
        print(s.run("ufw","status"))
        section("Слушающие порты", "Listening ports")
        print(s.run("ss","-ltn"))
        panel.health(c)
    elif cmd == "backup":
        panel.snapshot()
    elif cmd == "restore":
        copies = panel.backups()
        if not copies:
            print(tr("Резервных копий пока нет.", "No backups yet."))
            return
        for i,p in enumerate(copies,1):
            print(f"  {i}. {p}")
        print(tr("  0. Отмена", "  0. Cancel"))
        while True:
            number = ask("Номер копии","Backup number","1")
            if number == "0":
                return
            if number in map(str, range(1, len(copies)+1)):
                break
            print(tr("Выберите номер из списка.", "Choose a listed number."))
        dest = copies[int(number)-1]
        if yes("Заменить панель и базу данных?", "Replace panel and database?"):
            old = panel.snapshot()
            try:
                panel.restore(dest)
            except BaseException:
                panel.restore(old)
                raise
    elif cmd == "versions":
        print(c["panel"], s.run(panel.binary(),"version").splitlines()[0])
        for key in versions.REPOS:
            print(key, "latest", versions.api(key,"/latest")["tag_name"])
    elif cmd in ("panel","core","both"):
        for key in versions.REPOS:
            if cmd in (key,"both"):
                c[key] = versions.choose(key,tr)
        summary(c)
        if yes("Применить с резервной копией?", "Back up and apply?"):
            panel.update(c,cmd!="core",cmd!="panel")
        else:
            print(tr("Отменено.", "Cancelled."))
            return
    elif cmd == "ping":
        c["ping"] = yes("Разрешить ping?", "Allow ping?")
        s.ping(c["ping"])
        panel.save(c)
    elif cmd == "renew":
        for domain in {c["domain"], c["panel_domain"]}:
            print(s.run("certbot","renew","--cert-name", domain))
    elif cmd == "logs":
        print(s.run("journalctl","-u","x-ui","-u","nginx","-n",50,"--no-pager"))
    elif cmd == "restart":
        s.reload_web()
        s.run("systemctl","restart","x-ui")
        panel.health(c)
    elif cmd in ("password","path"):
        if cmd == "password":
            c["user"] = ask("Логин","Username",c["user"])
            c["password"] = settings.getpass(tr("Пароль, Enter случайный > ","Password, Enter random > "))
        else:
            c["path"] = ask("Путь, Enter случайный","Path, Enter random")
        c = normalize(c)
        old = panel.snapshot()
        try:
            s.run("systemctl","stop","x-ui")
            panel.cli("setting","-webBasePath","/"+c["path"]+"/","-username",c["user"],"-password",c["password"])
            s.put(s.NG,nginx(c))
            s.reload_web()
            s.run("systemctl","start","x-ui")
            panel.health(c)
            panel.save(c)
            report(c)
        except BaseException:
            panel.restore(old)
            raise
    elif cmd == "uninstall":
        if ask("Удалить сервисы и восстановить исходные настройки SSH? Введите DELETE", "Remove services and restore original SSH settings? Type DELETE") == "DELETE":
            panel.snapshot()
            cleanup()
    else:
        raise ValueError(cmd)
    print("OK")


def main():
    parser = argparse.ArgumentParser(description="TunKit • RU / EN")
    parser.add_argument("command",nargs="?",default="menu" if ROOT == s.APP else "install")
    parser.add_argument("--lang",choices=["ru","en"])
    parser.add_argument("--config", type=Path)
    parser.add_argument("--mode", choices=["xray", "hy2", "both"])
    parser.add_argument("--hy2-port", type=int, default=443)
    parser.add_argument("--hy2-path", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes",action="store_true")
    args = parser.parse_args()
    settings.LANG = args.lang or ("en" if args.yes or args.command in ("confirm","rescue") or not sys.stdin.isatty()
                                 else "en" if input("1 Русский • 2 English [1] > ") == "2" else "ru")
    try:
        if args.command == "install":
            menu = "quick"
            selected = args.mode or "xray"
            if not args.config and not args.mode:
                menu = start_menu(args.dry_run)
                if menu == "exit":
                    return
                if menu in ("hy2", "both"):
                    selected = menu
                elif menu not in ("quick", "guided"):
                    os.execv(s.MANAGER, [str(s.MANAGER), menu, "--lang", settings.LANG])
                    return
            existing_xray = (not args.dry_run and s.MANAGER.is_file() and panel.STATE.is_file()
                             and selected in ("xray", "both"))
            original = [22]
            external_f2b = False
            if (selected != "hy2" and not existing_xray and not args.dry_run
                    and sys.platform == "linux" and os.geteuid() == 0):
                os.environ["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
                s.check_services(verbose=True)
                external_f2b = s.active("fail2ban")
                original = s.ssh_ports()
                print(tr("Текущие порты SSH", "Current SSH ports"), ", ".join(map(str, original)))
                if external_f2b:
                    print(tr("Fail2ban уже работает. При смене порта обновим правило sshd.",
                             "Fail2ban is running. Changing the port will update the sshd jail."))
            data = None
            hy = None
            if args.config:
                config_path = args.config
                caller = os.environ.get("XAD_CALLER_DIRECTORY")
                if caller and not config_path.is_absolute() and (Path(caller)/config_path).is_file():
                    config_path = Path(caller)/config_path
                data = json.loads(config_path.read_text(encoding="utf-8-sig"))
            if existing_xray:
                c = json.loads(panel.STATE.read_text())
                if data and normalize(data)["domain"] != c["domain"]:
                    raise ValueError("Existing Xray uses a different domain")
            elif selected == "hy2":
                if data is None:
                    data = {}
                    settings.website_domain(data)
                c = normalize(data)
            else:
                c = normalize(data if data is not None else wizard(quick=menu != "guided"))
            if selected != "hy2":
                summary(c, None if existing_xray else original)
            if selected == "both" and not c["vpn"]:
                raise ValueError("Both mode requires an enabled Xray VPN")
            if selected != "xray":
                hy = hy2_setup.parameters(c["domain"], "standalone" if selected == "hy2" else "alongside-xray",
                                          args.hy2_port, args.hy2_path)
                if (hy2_install.CONFIG / "panel.json").is_file() and not args.dry_run:
                    old_hy = json.loads((hy2_install.CONFIG / "panel.json").read_text())
                    hy.path = old_hy.get("path") or hy.path
                print(f"Hysteria 2 · UDP {hy.port} · https://{hy.domain}/{hy.path}/")
                print(f"TLS SNI · {hy.domain}")
            if args.dry_run:
                print(tr("Предпросмотр завершён. Установка не запускалась.", "Preview complete. No installation performed."))
                return
            if not args.yes:
                if selected != "hy2" and not existing_xray:
                    if not confirm_plan(c, original):
                        return
                elif not yes("Установить или проверить выбранные компоненты и принять условия Let's Encrypt?",
                             "Install or verify the selected services and accept the Let's Encrypt terms?"):
                    return
        elif args.dry_run:
            raise ValueError("--dry-run: install only")
        if sys.platform != "linux" or os.geteuid():
            raise ValueError("Linux root / Запустите через sudo на Linux")
        import fcntl
        os.environ.update(PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", LC_ALL="C.UTF-8")
        os.umask(0o077)
        logging.basicConfig(filename="/var/log/xray-autodeploy.log",level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(message)s")
        with open("/run/xad.lock","a") as lock:
            # Serialize timeout recovery with confirmation, including the final UFW change.
            fcntl.flock(lock, fcntl.LOCK_EX if args.command == "rescue" else fcntl.LOCK_EX | fcntl.LOCK_NB)
            logging.info("start")
            if args.command == "install":
                install_components(c, original, external_f2b, selected, existing_xray, hy)
            elif args.command == "rescue":
                if (s.HOME/"pending").exists():
                    s.rescue()
            else:
                if (s.HOME/"pending").exists() and args.command not in ("confirm","status","show"):
                    raise ValueError(tr("Подтвердите новый порт из второго SSH-сеанса или дождитесь отката.",
                                        "Confirm the new port from a second SSH session or wait for rollback."))
                manage(json.loads(panel.STATE.read_text()), args.command)
            logging.info("done")
    except (Exception, KeyboardInterrupt) as e:
        if logging.getLogger().handlers:
            logging.error("stopped: %s",type(e).__name__)
        sys.exit(tr("Остановка • ", "Stopped • ")+str(e))
