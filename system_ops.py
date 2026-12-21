import os
import json
import ipaddress
import platform
import re
import shutil
import shlex
import socket
import subprocess
import time
from pathlib import Path

from settings import tr, free

HOME = Path("/var/lib/xad")
APP = Path("/opt/xray-autodeploy")
UI = Path("/usr/local/x-ui")
DB = Path("/etc/x-ui")
NG = Path("/etc/nginx/conf.d/xad.conf")
UNIT = Path("/etc/systemd/system/x-ui.service")
SSH = Path("/etc/systemd/system/ssh.service.d/99-xad.conf")
SOCKET = Path("/etc/systemd/system/ssh.socket.d/zz-xad.conf")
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


def ssh_ports(check_session=True):
    """Use live listeners, including ssh.socket before sshd accepts a connection."""
    listeners = set()
    ports = set()
    main_pid = run("systemctl", "show", "ssh.service", "-p", "MainPID", "--value", check=False)
    for line in run("ss", "-Hlnpt").splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        number = fields[3].rsplit(":", 1)[-1]
        if number.isdecimal():
            listeners.add(int(number))
            if '"sshd",' in line and (not main_pid.isdecimal() or main_pid == "0" or
                                      f'"sshd",pid={main_pid},' in line):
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
    if check_session and session and session[-1] not in {str(p) for p in ports}:
        raise ValueError(tr("Порт текущего сеанса SSH не найден среди слушающих портов",
                            "Current SSH session port is missing from listeners"))
    return sorted(ports)


def source_port(ports):
    session = os.getenv("SSH_CONNECTION", "").split()
    if len(ports) == 1:
        return ports[0]
    if len(session) == 4 and session[-1] in {str(p) for p in ports}:
        return int(session[-1])
    raise ValueError(tr("Несколько портов SSH. Запустите мастер из SSH-сеанса с сохранённой SSH_CONNECTION.",
                        "Multiple ports. Run from an SSH session preserving SSH_CONNECTION."))


def saved_source():
    path = HOME/"ssh-source"
    return int(path.read_text()) if path.exists() else source_port(saved_ports())


def final_ports(original, old, target):
    if old not in original or target in original:
        raise ValueError(tr("Проверьте исходный и новый порты SSH", "Check source and target SSH ports"))
    return sorted((set(original) - {old}) | {target})


def saved_ports():
    path = HOME / "original-ssh-ports"
    return list(map(int, path.read_text().split()))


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


def existing_ufw():
    if not shutil.which("ufw"):
        return False
    return run("ufw", "status").startswith("Status: active") or bool(ufw_rules())


def ufw_rules():
    return [line for line in run("ufw", "show", "added").splitlines() if line.startswith("ufw ")]


def ufw_rule_signature(args):
    args = list(map(str, args))
    if "comment" in args:
        args = args[:args.index("comment")]
    if args[:2] == ["allow", "in"]:
        args.pop(1)
    if len(args) == 2:
        return tuple(args)
    if len(args) == 9 and args[:2] == ["allow", "from"] and args[3:6] == ["to", "any", "port"] and args[7] == "proto":
        if args[2] == "any":
            return ("allow", f"{args[6]}/{args[8]}")
        return ("allow", str(ipaddress.ip_network(args[2], strict=False)), args[6], args[8])
    return tuple(args)


def managed_ufw_rule(args, delete=False):
    ledger = HOME/"ufw-managed.json"
    records = json.loads(ledger.read_text()) if ledger.exists() else {}
    key = shlex.join(list(map(str, args)))
    before = ufw_rules()
    if delete:
        for rule in records.get(key, []):
            if rule in before:
                run("ufw", "--force", "delete", *shlex.split(rule)[1:])
        records.pop(key, None)
    elif not any(ufw_rule_signature(shlex.split(rule)[1:]) == ufw_rule_signature(args) for rule in before):
        run("ufw", *args)
        existing_owned = set(records.get(key, [])) & set(before)
        records[key] = sorted(existing_owned | (set(ufw_rules()) - set(before)))
    put(ledger, json.dumps(records), 0o600)


def remove_managed_ufw_rules():
    ledger = HOME/"ufw-managed.json"
    if ledger.exists():
        for key in json.loads(ledger.read_text()):
            managed_ufw_rule(shlex.split(key), delete=True)


def ssh_ufw(port, delete=False):
    args = ("allow", f"{port}/tcp")
    if (HOME/"ufw-preserve").exists():
        managed_ufw_rule(args, delete)
    elif delete:
        run("ufw", "--force", "delete", *args)
    else:
        run("ufw", *args)


def choose_site_port(c, original):
    preferred = c.get("site_port", 8443)
    reserved = {80, 443, 20530, 62789, 2096, c["port"], c["ssh"], *original}
    for port in dict.fromkeys((preferred, *range(8444, 8544))):
        if port not in reserved and free(port) and not run("ss", "-Hltn", f"sport = :{port}"):
            return port
    raise ValueError(tr("Не найден свободный внутренний порт Nginx", "No free internal Nginx port found"))


def preflight(c, original, external_f2b):
    osinfo = platform.freedesktop_os_release()
    if osinfo["VERSION_ID"] not in {"ubuntu": ["22.04", "24.04", "26.04"], "debian": ["12", "13"]}.get(osinfo["ID"], []):
        raise ValueError(str(osinfo))
    print(osinfo["PRETTY_NAME"], platform.machine(), shutil.disk_usage("/").free // 2**20, "MiB")
    if shutil.disk_usage("/").free < 2**31 or not active("ssh.service") and not active("ssh.socket"):
        raise ValueError("Disk / SSH")
    if ssh_ports() != original:
        raise ValueError(tr("Настройки SSH изменились. Запустите мастер повторно.",
                            "SSH settings changed. Restart the wizard."))
    if c["ssh"] != 22:
        old = source_port(original)
        final = final_ports(original, old, c["ssh"])
        if active("ssh.socket"):
            socket_override(socket_listeners(), final, old, c["ssh"])
        else:
            service_override(service_command(), final)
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
    for port in (80, 443, 20530, c["port"], c["ssh"]):
        if port == 80 and Path("/var/lib/xad-packages").is_file() and active("nginx"):
            continue
        if port != 22 and (not free(port) or run("ss", "-Hln", f"sport = :{port}")):
            raise ValueError(f"Port / Порт {port}")
    for domain in {c["domain"], c["panel_domain"]}:
        check_dns(domain)
    c["site_port"] = choose_site_port(c, original)
    print(tr("Внутренний HTTPS Nginx", "Internal Nginx HTTPS"), f"127.0.0.1:{c['site_port']}")


def packages(external_f2b):
    print(tr("Устанавливаю пакеты…", "Installing packages…"))
    os.environ["DEBIAN_FRONTEND"] = "noninteractive"
    run("apt-get", "update")
    extras = [] if external_f2b else ["fail2ban", "python3-systemd"]
    firewall_package = [] if shutil.which("ufw") else ["ufw"]
    print(tr("Если APT занят, жду освобождения блокировки до 120 секунд.",
             "If APT is busy, waiting up to 120 seconds for its lock."), flush=True)
    run("apt-get", "-o", "DPkg::Lock::Timeout=120", "install", "-y", "nginx", "certbot", *firewall_package, *extras,
        "qrencode", "openssl", "ca-certificates", "curl", "iproute2")
    Path("/var/lib/xad-packages").touch()
    if not (HOME/"ufw-preserve").exists() and "IPV6=yes" not in Path("/etc/default/ufw").read_text():
        raise ValueError("UFW IPv6 disabled / IPv6 отключён в UFW")
    for path in BEFORE:
        shutil.copy2(path, HOME/path.name)


def ping(enabled):
    if (HOME/"ufw-preserve").exists():
        raise ValueError(tr("Настройте ping вручную в существующем UFW", "Configure ping in the existing UFW configuration"))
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
    rule = ("allow", "from", c["admin"] or "any", "to", "any", "port", c["port"], "proto", "tcp")
    if (HOME/"ufw-preserve").exists():
        managed_ufw_rule(rule, delete)
        return
    args = ["--force", "delete"] if delete else []
    run("ufw", *args, *rule)


def firewall(c, original, external_f2b=False):
    if ssh_ports() != original:
        raise ValueError(tr("Порты SSH изменились перед включением UFW", "SSH ports changed before enabling UFW"))
    allowed = set(original)
    existing = (HOME/"ufw-preserve").exists()
    if existing:
        for port in (80, 443):
            managed_ufw_rule(("allow", f"{port}/tcp"))
    if not existing:
        for port in allowed | {80, 443}:
            run("ufw", "allow", f"{port}/tcp")
    panel_rule(c)
    if not existing:
        run("ufw", "default", "deny", "incoming")
        run("ufw", "default", "allow", "outgoing")
        ping(c["ping"])
    if not existing:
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


def service_command():
    unit = run("systemctl", "cat", "ssh.service")
    starts = re.findall(r"^ExecStart\s*=\s*([^\n]*)$", unit, re.M)
    if not starts or not re.fullmatch(r"/usr/sbin/sshd(?:\s+(?:-D|-e|\$SSHD_OPTS|-p\s*\d+))+", starts[-1].strip()):
        raise ValueError(tr("Нестандартная команда запуска ssh.service. Проверьте systemctl cat ssh.service",
                            "Custom ssh.service command. Check systemctl cat ssh.service"))
    if run("systemctl", "show", "ssh.service", "-p", "KillMode", "--value") != "process":
        raise ValueError("ssh.service: KillMode=process required to keep active sessions")
    return re.sub(r"\s+-p\s*\d+\b", "", starts[-1].strip())


def service_override(command, ports):
    # Command-line ports supersede every Port directive, including provider snippets.
    args = [arg for port in ports for arg in ("-p", str(port))]
    run("sshd", "-t", *args)
    config = run("sshd", "-T", *args)
    effective = {int(p) for p in re.findall(r"^listenaddress\s+\S+:(\d+)", config, re.M)}
    if effective != set(ports):
        raise ValueError(tr("ListenAddress задаёт отдельные порты. Проверьте sshd -T.",
                            "ListenAddress fixes individual ports. Check sshd -T."))
    return "[Service]\nExecStart=\nExecStart=" + command + " " + " ".join(args) + "\n"


def socket_listeners():
    if run("systemctl", "show", "ssh.service", "-p", "KillMode", "--value") != "process":
        raise ValueError("ssh.service: KillMode=process required to keep active sessions")
    listen = run("systemctl", "show", "ssh.socket", "-p", "Listen", "--value")
    return re.findall(r"(\S+) \(Stream\)", listen)


def socket_override(listeners, ports, old, target):
    lines = []
    for address in listeners:
        host, sep, number = address.rpartition(":")
        if not number.isdigit() or not re.fullmatch(r"[\da-fA-F.:\[\]*]*", host):
            raise ValueError("Unsupported ssh.socket ListenStream: " + address)
        prefix = "" if host == "*" else host + sep
        if int(number) in ports:
            lines.append(prefix + number)
        if int(number) == old:
            lines.append(prefix + str(target))
    if {int(a.rsplit(":", 1)[-1]) for a in lines} != set(ports):
        raise ValueError("ssh.socket: ListenStream / SSH ports")
    return "[Socket]\nListenStream=\n" + "".join(f"ListenStream={a}\n" for a in lines)


def ssh_apply(ports):
    use_socket = (HOME/"socket").exists()
    if not ports:
        SSH.unlink(missing_ok=True)
        SOCKET.unlink(missing_ok=True)
    elif use_socket:
        listeners = (HOME/"ssh-listeners").read_text().splitlines()
        put(SOCKET, socket_override(listeners, ports, saved_source(), int((HOME/"ssh-target").read_text())))
    else:
        put(SSH, service_override((HOME/"ssh-command").read_text(), ports))
    run("sshd", "-t")
    run("systemctl", "daemon-reload")
    units = ["ssh.socket", "ssh.service"] if use_socket else ["ssh.service"]
    run("systemctl", "restart", *units)
    expected = sorted(ports or saved_ports())
    for _ in range(25):
        try:
            if ssh_ports(check_session=False) == expected:
                return
        except ValueError:
            pass
        time.sleep(0.2)
    raise RuntimeError(tr("Не удалось подтвердить порты SSH", "Could not verify SSH listeners") + f" {expected}")


def rescue():
    original = saved_ports()
    if not (HOME/"ufw-preserve").exists():
        for port in original:
            ssh_ufw(port)
    if SSH.exists() or SOCKET.exists() or (HOME/"ssh-applied").exists():
        ssh_apply([])
        (HOME/"ssh-applied").unlink(missing_ok=True)
    target = HOME/"ssh-target"
    try:
        if target.exists():
            ssh_ufw(int(target.read_text()), delete=True)
            target.unlink()
    finally:
        restore_ssh_jail()
    (HOME/"pending").unlink(missing_ok=True)
    run("systemctl", "stop", TIMER+".timer", check=False)
    print(tr("Восстановлены порты SSH", "Restored SSH ports"), original, flush=True)


def migrate(port):
    if port == 22:
        return
    original = saved_ports()
    old = saved_source()
    final = final_ports(original, old, port)
    if ssh_ports() != original or not free(port):
        raise ValueError(tr("Изменились порты SSH или новый порт занят", "SSH ports changed or target port is busy"))
    if SSH.exists() or SOCKET.exists():
        raise ValueError("Existing SSH override")
    if active("ssh.socket"):
        listeners = socket_listeners()
        socket_override(listeners, final, old, port)
        put(HOME/"ssh-listeners", "\n".join(listeners), 0o600)
        (HOME/"socket").touch()
    else:
        (HOME/"socket").unlink(missing_ok=True)
        command = service_command()
        service_override(command, final)
        put(HOME/"ssh-command", command, 0o600)
    both = sorted(original + [port])
    print(tr("Не закрывайте текущий сеанс SSH.", "Keep your SSH session open."), old, "→", port, flush=True)
    (HOME/"pending").touch()
    try:
        run("systemd-run", "--collect", "--unit="+TIMER, "--on-active=5m", MANAGER, "rescue")
        set_ssh_jail(both)
        put(HOME/"ssh-target", str(port), 0o600)
        ssh_ufw(port)
        (HOME/"ssh-applied").touch()
        ssh_apply(both)
    except BaseException:
        rescue()
        raise
    print(tr("В течение 5 минут войдите во втором окне через новый порт. Без подтверждения вернётся порт",
             "Log in on the new port within 5 minutes. Without confirmation the original port will be restored"), old)
    print("sudo --preserve-env=SSH_CONNECTION xray-manager confirm", flush=True)
    print(tr("Если вошли как root", "If logged in as root"), "→ xray-manager confirm")


def confirm(port):
    if not (HOME/"pending").exists() or os.getenv("SSH_CONNECTION", "").split()[-1:] != [str(port)] or not active(TIMER+".timer"):
        raise ValueError(tr("Подключитесь через новый порт до истечения таймера", "Connect on the new port before timeout"))
    try:
        old = saved_source()
        final = final_ports(saved_ports(), old, port)
        ssh_apply(final)
        set_ssh_jail(final)
        ssh_ufw(old, delete=True)
        run("systemctl", "stop", TIMER+".timer")
        (HOME/"pending").unlink()
    except BaseException:
        rescue()
        raise


def reload_web():
    run("nginx", "-t")
    run("systemctl", "reload", "nginx")
