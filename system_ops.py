import os
import platform
import re
import shutil
import socket
import subprocess
from pathlib import Path

from settings import tr, free

HOME = Path("/var/lib/xad")
APP = Path("/opt/xray-autodeploy")
UI = Path("/usr/local/x-ui")
DB = Path("/etc/x-ui")
NG = Path("/etc/nginx/conf.d/xad.conf")
UNIT = Path("/etc/systemd/system/x-ui.service")
SSH = Path("/etc/ssh/sshd_config.d/01-xad.conf")
SOCKET = Path("/etc/systemd/system/ssh.socket.d/99-xad.conf")
JAIL = Path("/etc/fail2ban/jail.d/xad.local")
SSH_JAIL = Path("/etc/fail2ban/jail.d/zz-xad-ssh.local")
HOOK = Path("/etc/letsencrypt/renewal-hooks/deploy/xad")
WWW = Path("/var/www/xad")
MANAGER = Path("/usr/local/bin/xray-manager")
BEFORE = [Path("/etc/ufw/before.rules"), Path("/etc/ufw/before6.rules")]
TIMER = "xad-rescue"


def run(*args, check=True, data=None):
    p = subprocess.run(list(map(str, args)), text=True, input=data, capture_output=True)
    if check and p.returncode:
        raise RuntimeError(f"{args[0]} ({p.returncode}) " + (p.stderr[-500:] if args[0] != UI/"x-ui" else ""))
    return p.stdout.strip()


def put(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".xad-new")
    with tmp.open("x") as f:
        f.write(text)
    tmp.chmod(mode)
    tmp.replace(path)


def active(name):
    return run("systemctl", "is-active", name, check=False) == "active"


def check_dns(domain):
    local = set(re.findall(r"inet6? ([^/]+)/", run("ip", "-o", "addr")))
    remote = {r[4][0] for r in socket.getaddrinfo(domain, 443, type=socket.SOCK_STREAM)}
    print("DNS", domain, remote)
    if not remote <= local or not any(":" not in x for x in remote):
        raise ValueError(tr("Проверьте A/AAAA. Нужен прямой IPv4 без NAT.", "Check A/AAAA. Direct IPv4 required, NAT unsupported."))


def ssh_ports():
    """Use live listeners, including ssh.socket before sshd accepts a connection."""
    listeners = set()
    ports = set()
    for line in run("ss", "-Hlnpt").splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        number = fields[3].rsplit(":", 1)[-1]
        if number.isdecimal():
            listeners.add(int(number))
            if '"sshd",' in line:
                ports.add(int(number))
    if active("ssh.socket"):
        listen = run("systemctl", "show", "ssh.socket", "-p", "Listen", "--value")
        sockets = {int(p) for p in re.findall(r"(?:^|[:\s])(\d+)\s+\(Stream\)", listen)}
        if not sockets or not sockets <= listeners:
            raise ValueError(tr("Не удалось проверить порты ssh.socket. Проверьте systemctl status ssh.socket",
                                "Cannot verify ssh.socket listeners. Check systemctl status ssh.socket"))
        ports.update(sockets)
    if not ports:
        raise ValueError(tr("Не найден слушающий порт OpenSSH. Проверьте ss -ltnp",
                            "No OpenSSH listener found. Check ss -ltnp"))
    session = os.getenv("SSH_CONNECTION", "").split()
    if session and session[-1] not in {str(p) for p in ports}:
        raise ValueError(tr("Порт текущего сеанса SSH не найден среди слушающих портов",
                            "Current SSH session port is missing from listeners"))
    return sorted(ports)


def preserve_ssh(ports):
    if ports != [22]:
        return True
    configured = re.findall(r"^port\s+(\d+)", run("sshd", "-T"), re.M | re.I)
    return configured != ["22"]


def saved_ports():
    path = HOME / "original-ssh-ports"
    return list(map(int, path.read_text().split())) if path.exists() else [22]


def service_conflicts(verbose=True):
    reasons = {
        "firewalld": tr("уже управляет файерволлом", "already manages the firewall"),
        "nftables": tr("обнаружена служба сетевых правил", "network rules service is active"),
        "xray": tr("уже запущено ядро Xray", "Xray is already running"),
        "x-ui": tr("панель уже запущена", "panel is already running"),
    }
    issues = [f"{name}.service — {reason}" for name, reason in reasons.items() if active(name)]
    if active("docker"):
        try:
            ids = run("docker", "--host", "unix:///var/run/docker.sock", "ps", "-aq").splitlines()
        except (OSError, RuntimeError):
            issues.append(tr("Docker — не удалось проверить локальный Docker. Выполните docker ps -a",
                             "Docker — cannot inspect local engine. Run docker ps -a"))
        else:
            if ids:
                issues.append(tr("Docker — контейнеров, включая остановленные", "Docker — containers including stopped")
                              + f" {len(ids)}. " + tr("Проверьте docker ps -a перед изменением UFW.",
                                                       "Review docker ps -a before changing UFW."))
            elif verbose:
                print(tr("Docker запущен без контейнеров. Оставляем его включённым.",
                         "Docker is running without containers. Leaving it running."))
    return issues


def check_services(verbose=False):
    issues = service_conflicts(verbose)
    if issues:
        raise ValueError(tr("Конфликт служб", "Service conflicts") + "\n  " + "\n  ".join(issues))


def preflight(c, original, external_f2b):
    osinfo = platform.freedesktop_os_release()
    if osinfo["VERSION_ID"] not in {"ubuntu": ["22.04", "24.04", "26.04"], "debian": ["12", "13"]}.get(osinfo["ID"], []):
        raise ValueError(str(osinfo))
    print(osinfo["PRETTY_NAME"], platform.machine(), shutil.disk_usage("/").free // 2**20, "MiB")
    if shutil.disk_usage("/").free < 2**31 or not active("ssh.service") and not active("ssh.socket"):
        raise ValueError("Disk / SSH")
    if ssh_ports() != original or (c["ssh"] != 22 and preserve_ssh(original)):
        raise ValueError(tr("Настройки SSH изменились. Запустите мастер повторно.",
                            "SSH settings changed. Restart the wizard."))
    check_services()
    if active("fail2ban") != external_f2b:
        raise ValueError(tr("Состояние Fail2ban изменилось. Повторите запуск.", "Fail2ban state changed. Retry setup."))
    for p in (UI, DB, APP, HOME, WWW, NG, SSH, SOCKET, JAIL, SSH_JAIL, HOOK, UNIT, MANAGER):
        if p.exists() or p.is_symlink():
            raise ValueError(f"{p} already exists / уже существует")
    if Path("/etc/nginx/nginx.conf").exists() and not Path("/var/lib/xad-packages").is_file():
        raise ValueError("Existing nginx / Уже установлен nginx")
    if not external_f2b and Path("/etc/fail2ban/jail.local").exists():
        raise ValueError("Fail2ban: /etc/fail2ban/jail.local")
    if shutil.which("ufw") and ("Status: active" in run("ufw", "status") or re.search("^ufw ", run("ufw", "show", "added"), re.M)):
        raise ValueError("Existing UFW rules / Уже настроен UFW")
    for port in (80, 443, 8443, 20530, c["port"], c["ssh"]):
        if port == 80 and Path("/var/lib/xad-packages").is_file() and active("nginx"):
            continue
        if port != 22 and (not free(port) or run("ss", "-Hln", f"sport = :{port}")):
            raise ValueError(f"Port / Порт {port}")
    for domain in {c["domain"], c["panel_domain"]}:
        check_dns(domain)


def packages(external_f2b):
    print(tr("Устанавливаю пакеты…", "Installing packages…"))
    os.environ["DEBIAN_FRONTEND"] = "noninteractive"
    run("apt-get", "update")
    extras = [] if external_f2b else ["fail2ban", "python3-systemd"]
    run("apt-get", "install", "-y", "nginx", "certbot", "ufw", *extras,
        "qrencode", "openssl", "ca-certificates", "curl", "iproute2")
    Path("/var/lib/xad-packages").touch()
    if "IPV6=yes" not in Path("/etc/default/ufw").read_text():
        raise ValueError("UFW IPv6 disabled / IPv6 отключён в UFW")
    for path in BEFORE:
        shutil.copy2(path, HOME/path.name)


def ping(enabled):
    for path in BEFORE:
        original = (HOME/path.name).read_text()
        chain = "ufw6-before-input" if "6" in path.name else "ufw-before-input"
        proto = "ipv6-icmp" if "6" in path.name else "icmp"
        marker = "-A " + chain + " "
        if marker not in original:
            raise ValueError(str(path))
        rule = f"{marker}-p {proto} --icmp{'v6' if '6' in path.name else ''}-type echo-request -j DROP\n"
        put(path, original if enabled else original.replace(marker, rule+marker, 1), 0o640)
    run("ufw", "reload")


def panel_rule(c, delete=False):
    args = ["--force", "delete"] if delete else []
    run("ufw", *args, "allow", "from", c["admin"] or "any", "to", "any", "port", c["port"], "proto", "tcp")


def firewall(c, original, external_f2b=False):
    if ssh_ports() != original:
        raise ValueError(tr("Порты SSH изменились перед включением UFW", "SSH ports changed before enabling UFW"))
    allowed = set(original)
    for port in allowed | {80, 443}:
        run("ufw", "allow", f"{port}/tcp")
    panel_rule(c)
    run("ufw", "default", "deny", "incoming")
    run("ufw", "default", "allow", "outgoing")
    ping(c["ping"])
    run("ufw", "--force", "enable")
    if external_f2b:
        return
    ports = ",".join(map(str, sorted(allowed)))
    put(JAIL, f"[sshd]\nenabled = true\nbackend = systemd\nport = {ports}\nmaxretry = 5\nbantime = 600\n")
    run("systemctl", "enable", "fail2ban")
    run("systemctl", "restart", "fail2ban")


def ssh_jail_running():
    return bool(re.search(r"\bsshd\b", run("fail2ban-client", "status")))


def set_ssh_jail(ports):
    """Keep local policies intact. Override only sshd during a managed migration."""
    snapshot = HOME/"sshd-jail-state"
    if not snapshot.exists():
        if SSH_JAIL.exists() or SSH_JAIL.is_symlink():
            raise ValueError(str(SSH_JAIL))
        put(snapshot, "active" if ssh_jail_running() else "inactive", 0o600)
    if SSH_JAIL.exists() and not SSH_JAIL.read_text().startswith("# Xray AutoDeploy\n"):
        raise ValueError(str(SSH_JAIL))
    values = ",".join(map(str, ports))
    put(SSH_JAIL, f"# Xray AutoDeploy\n[sshd]\nenabled = true\nport = {values}\n")
    run("fail2ban-client", "-t")
    if ssh_jail_running():
        run("fail2ban-client", "reload", "sshd")
    else:
        # A targeted reload cannot create a jail that is not running.
        run("fail2ban-client", "reload")
    run("fail2ban-client", "status", "sshd")
    actions = run("fail2ban-client", "get", "sshd", "actions").splitlines()[1:]
    for action in actions:
        current = run("fail2ban-client", "get", "sshd", "action", action.strip(), "port", check=False)
        if current and current.replace(" ", "") != values:
            raise RuntimeError(tr("Fail2ban не применил порты SSH", "Fail2ban did not apply SSH ports"))
    print(tr("Порты SSH в Fail2ban", "Fail2ban SSH ports"), values, flush=True)


def restore_ssh_jail():
    snapshot = HOME/"sshd-jail-state"
    if not snapshot.exists():
        return
    if SSH_JAIL.exists():
        if not SSH_JAIL.read_text().startswith("# Xray AutoDeploy\n"):
            raise ValueError(str(SSH_JAIL))
        SSH_JAIL.unlink()
    run("fail2ban-client", "-t")
    if snapshot.read_text() == "active":
        run("fail2ban-client", "reload", "sshd")
    elif ssh_jail_running():
        run("fail2ban-client", "stop", "sshd")
    snapshot.unlink()


def ssh_apply(ports):
    if ports:
        put(SSH, "".join(f"Port {p}\n" for p in ports))
        if (HOME/"socket").exists():
            put(SOCKET, "[Socket]\nListenStream=\n"+"".join(f"ListenStream={p}\n" for p in ports))
    else:
        SSH.unlink(missing_ok=True)
        SOCKET.unlink(missing_ok=True)
    run("sshd", "-t")
    run("systemctl", "daemon-reload")
    if (HOME/"socket").exists():
        run("systemctl", "restart", "ssh.socket")
        run("systemctl", "restart", "ssh.service")
    else:
        run("systemctl", "reload", "ssh.service")
    for port in ports or [22]:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            if not conn.recv(100).startswith(b"SSH-"):
                raise RuntimeError("SSH")


def rescue():
    for port in saved_ports():
        run("ufw", "allow", f"{port}/tcp")
    if saved_ports() != [22]:
        return
    ssh_apply([])
    target = HOME/"ssh-target"
    if target.exists():
        run("ufw", "--force", "delete", "allow", f"{int(target.read_text())}/tcp", check=False)
        target.unlink()
    restore_ssh_jail()
    (HOME/"pending").unlink(missing_ok=True)


def migrate(port):
    if port == 22:
        return
    if active("ssh.socket"):
        (HOME/"socket").touch()
    print(tr("Откройте TCP в панели хостинга. Не закрывайте текущий сеанс.",
             "Allow TCP at your provider. Keep this session open."), port, flush=True)
    (HOME/"pending").touch()
    try:
        set_ssh_jail([22, port])
        put(HOME/"ssh-target", str(port), 0o600)
        run("ufw", "allow", f"{port}/tcp")
        run("systemd-run", "--collect", "--unit="+TIMER, "--on-active=5m", MANAGER, "rescue")
        ssh_apply([22, port])
    except BaseException:
        rescue()
        raise
    print(tr("За 5 минут войдите во втором окне и выполните", "Within 5 minutes log in again and run"), flush=True)
    print(tr("В новом сеансе выполните команду подтверждения. Без неё SSH вернётся на порт 22.",
             "Run the confirmation command in the new session. Without it SSH will revert to port 22."))
    print("sudo --preserve-env=SSH_CONNECTION xray-manager confirm", flush=True)
    print(tr("Если вошли как root", "If logged in as root"), "→ xray-manager confirm")


def confirm(port):
    if not (HOME/"pending").exists() or os.getenv("SSH_CONNECTION", "").split()[-1:] != [str(port)] or not active(TIMER+".timer"):
        raise ValueError(tr("Подключитесь через новый порт до истечения таймера", "Connect on the new port before timeout"))
    try:
        run("systemctl", "stop", TIMER+".timer")
        if not (HOME/"pending").exists() or active(TIMER+".service"):
            raise RuntimeError("SSH timeout")
        ssh_apply([port])
        if run("ss", "-Hltn", "sport = :22"):
            raise RuntimeError("SSH 22 still active")
        set_ssh_jail([port])
        run("ufw", "--force", "delete", "allow", "22/tcp")
        (HOME/"pending").unlink()
    except BaseException:
        rescue()
        raise


def reload_web():
    run("nginx", "-t")
    run("systemctl", "reload", "nginx")
