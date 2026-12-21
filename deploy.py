import argparse
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import panel
import settings
import system_ops as s
import versions
from render import nginx
from settings import ROOT, tr, ask, yes, normalize, wizard


def report(c):
    print(f"\nhttps://{c['panel_domain']}:{c['port']}/{c['path']}/")
    print(c["user"], c["password"])
    if panel.LINK.exists():
        uri = panel.LINK.read_text().strip()
        print(uri)
        print(s.run("qrencode", "-t", "ANSIUTF8", data=uri))
    print(tr("Сохраните данные. Файлы доступны root в /var/lib/xad.",
             "Save these credentials. Root-only files in /var/lib/xad."))


def summary(c):
    print(json.dumps({k:v for k,v in c.items() if k not in ("password","path","user")}, indent=2))
    print(tr("Совместимость не проверена. Все профили используют VLESS TCP Vision.",
             "Compatibility unverified. All profiles use VLESS TCP Vision."))
    if c["profile"] in ("podkop","sing-box","mixed"):
        print(tr("Проверьте поддержку REALITY и Vision в сборке sing-box на роутере.",
                 "Check REALITY and Vision support in your router's sing-box build."))
    if not c["vpn"]:
        print(tr("Без VPN порт 443 занимает Nginx.", "Without VPN nginx owns port 443."))


def cleanup():
    if s.SSH.exists() or s.SOCKET.exists():
        s.rescue()
    if s.UNIT.exists():
        s.run("systemctl", "disable", "--now", "x-ui")
    if (s.HOME/"ufw").exists():
        s.run("ufw", "--force", "disable")
        shutil.copytree(s.HOME/"ufw", "/etc/ufw", dirs_exist_ok=True)
        shutil.copy2(s.HOME/"ufw-default", "/etc/default/ufw")
    for p in (s.NG,s.HOOK,s.UNIT,s.JAIL,s.MANAGER):
        p.unlink(missing_ok=True)
    s.run("systemctl","daemon-reload")
    if s.active("nginx"):
        s.reload_web()
    if s.active("fail2ban"):
        s.run("systemctl","restart","fail2ban")
    for p in (s.WWW,s.UI,s.DB,s.APP):
        if p.exists():
            shutil.rmtree(p)
    dest = s.HOME.with_name("xad-archive-"+str(time.time_ns()))
    s.HOME.rename(dest)
    print(tr("Архив и секреты", "Archive and credentials"), dest)


def install(c):
    logging.info("preflight")
    s.preflight(c)
    arch = s.run("dpkg","--print-architecture")
    if arch not in ("amd64","arm64"):
        raise ValueError(arch)
    with tempfile.TemporaryDirectory() as tmp:
        target, exe = versions.stage(c,arch,Path(tmp))
        print(c["panel"], s.run(exe,"version").splitlines()[0])
        if c["vpn"] and b"getApiToken" not in (target/"x-ui").read_bytes():
            raise ValueError(tr("Для автонастройки нужен релиз с -getApiToken", "Automatic setup requires -getApiToken"))
        s.HOME.mkdir(mode=0o700)
        try:
            logging.info("dependencies")
            s.packages()
            shutil.copy2("/etc/default/ufw", s.HOME/"ufw-default")
            shutil.copytree("/etc/ufw", s.HOME/"ufw-copy")
            (s.HOME/"ufw-copy").rename(s.HOME/"ufw")
            s.APP.mkdir()
            for name in ("install.sh","versions.py","settings.py","render.py","deploy.py",
                         "system_ops.py","panel.py","config.example.json"):
                shutil.copy2(ROOT/name, s.APP/name)
            shutil.copytree(ROOT/"site", s.APP/"site")
            s.put(s.MANAGER, '#!/bin/sh\nexec /bin/bash /opt/xray-autodeploy/install.sh "$@"\n', 0o755)
            logging.info("UFW and Fail2ban")
            s.firewall(c)
            logging.info("nginx and ACME")
            panel.web(c)
            shutil.copytree(target, s.UI)
            logging.info("3x-ui and Xray")
            panel.start(c)
            panel.save(c)
        except BaseException:
            logging.warning("install rollback")
            cleanup()
            raise
    print(tr("Установлено • xray-manager", "Installed • xray-manager"))
    if sys.stdout.isatty():
        report(c)
    print(f"ssh -p {c['ssh']} USER@{c['domain']}")
    logging.info("SSH")
    s.migrate(c["ssh"])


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


def manage(c, cmd):
    if cmd == "menu":
        print(tr("""
1 Состояние     2 Данные и QR      3 Копия       4 Восстановить
5 Панель        6 Ядро             7 Оба         8 Версии
9 Ping         10 Продлить TLS    11 Журнал     12 Повторить смену SSH
13 Перезапуск  14 Логин и пароль  15 Путь       16 Порт, IP и домен панели
17 Удалить      0 Выход""",
                 """
1 Status       2 Credentials & QR  3 Backup      4 Restore
5 Panel        6 Core              7 Both        8 Versions
9 Ping        10 Renew TLS        11 Logs       12 Retry SSH
13 Restart    14 Credentials      15 Base path  16 Panel port, IP and domain
17 Uninstall   0 Exit"""))
        commands = "exit status show backup restore panel core both versions ping renew logs ssh restart password path access uninstall".split()
        cmd = commands[int(ask("Действие","Action","0"))]
    if cmd == "exit":
        return
    if cmd == "access":
        access(c)
    elif cmd == "confirm":
        s.confirm(c["ssh"])
    elif cmd == "ssh":
        if s.SSH.exists() or s.run("ss","-Hltn","sport = :22") == "":
            raise ValueError("SSH")
        s.migrate(c["ssh"])
    elif cmd == "show":
        report(c)
    elif cmd == "status":
        summary(c)
        for unit in ("nginx","x-ui","ssh","fail2ban","certbot.timer",s.TIMER+".timer"):
            print(unit, s.run("systemctl","is-active",unit, check=False))
        print(s.run("ufw","status"), s.run("ss","-ltn"), sep="\n")
        panel.health(c)
    elif cmd == "backup":
        panel.snapshot()
    elif cmd == "restore":
        copies = panel.backups()
        for i,p in enumerate(copies,1):
            print(i,p)
        dest = copies[int(ask("Номер копии","Backup number","1"))-1]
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
        if ask("Удалить сервисы и вернуть SSH 22? Введите DELETE", "Remove services and restore SSH 22? Type DELETE") == "DELETE":
            panel.snapshot()
            cleanup()
    else:
        raise ValueError(cmd)
    print("OK")


def main():
    parser = argparse.ArgumentParser(description="Xray AutoDeploy • RU / EN")
    parser.add_argument("command",nargs="?",default="menu" if ROOT == s.APP else "install")
    parser.add_argument("--lang",choices=["ru","en"])
    parser.add_argument("--config", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes",action="store_true")
    args = parser.parse_args()
    settings.LANG = args.lang or ("en" if args.yes or args.command in ("confirm","rescue") or not sys.stdin.isatty()
                                 else "en" if input("1 Русский • 2 English [1] > ") == "2" else "ru")
    try:
        if args.command == "install":
            c = normalize(json.loads(args.config.read_text(encoding="utf-8-sig")) if args.config else wizard())
            summary(c)
            if args.dry_run:
                return
            if not args.yes and not yes("Только чистый VPS. Откройте указанные порты у хостера. Принять условия Let's Encrypt и начать?",
                                         "Fresh VPS only. Allow listed ports at provider. Accept Let's Encrypt terms and start?"):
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
            if args.command != "rescue":
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            logging.info("start")
            if args.command == "install":
                install(c)
            elif args.command == "rescue":
                if (s.HOME/"pending").exists():
                    s.rescue()
            else:
                if (s.HOME/"pending").exists() and args.command not in ("confirm","status","show"):
                    raise ValueError("SSH: confirm / wait 5 min")
                manage(json.loads(panel.STATE.read_text()), args.command)
            logging.info("done")
    except (Exception, KeyboardInterrupt) as e:
        if logging.getLogger().handlers:
            logging.error("stopped: %s",type(e).__name__)
        sys.exit(tr("Остановка • ", "Stopped • ")+str(e))
