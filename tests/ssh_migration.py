"""Disposable container. Real sshd, sockets and Fail2ban, simulated systemd and UFW dry runs."""
import os
import shlex
import socket
import subprocess
import time
from pathlib import Path
from unittest.mock import patch

import system_ops as s

if not Path("/.dockerenv").exists():
    raise SystemExit(2)

real_run = s.run
server = None
allowed = {"23232/tcp", "24242/tcp"}


def restart():
    global server
    if server:
        server.terminate()
        server.wait(timeout=5)
    command = "/usr/sbin/sshd -D"
    if s.SSH.exists():
        command = s.SSH.read_text().split("ExecStart=")[-1].strip()
    server = subprocess.Popen(shlex.split(command))
    time.sleep(.25)
    assert server.poll() is None


def invoke(*args, **kwargs):
    if args[0] == "systemctl":
        if args[1] == "restart":
            restart()
        if args[1] == "cat":
            return "ExecStart=/usr/sbin/sshd -D"
        if args[1] == "show":
            return "process"
        if args[1] == "is-active" and args[2] == s.TIMER + ".timer":
            return "active"
        return ""
    if args[0] == "systemd-run":
        assert "--on-active=10m" in args
        return ""
    if args[0] == "ufw":
        real_run("ufw", "--dry-run", *args[1:])
        if "delete" in args:
            allowed.remove(args[-1])
        else:
            allowed.add(args[-1])
        return ""
    return real_run(*args, **kwargs)


def verify(ports):
    assert s.ssh_ports(False) == ports
    assert allowed == {f"{port}/tcp" for port in ports}
    for port in ports:
        with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
            assert sock.recv(100).startswith(b"SSH-")
    value = s.run("fail2ban-client", "get", "sshd", "action", "nftables", "port")
    assert set(map(int, value.split(","))) == set(ports), value
    print("Verified", ports)


try:
    restart()
    with patch.object(s, "run", invoke):
        os.environ["SSH_CONNECTION"] = "127.0.0.1 33333 127.0.0.1 23232"
        original = s.ssh_ports()
        (s.HOME/"original-ssh-ports").write_text(" ".join(map(str, original)))
        (s.HOME/"ssh-source").write_text(str(s.source_port(original)))
        verify([23232, 24242])
        s.migrate(31234)
        verify([23232, 24242, 31234])
        s.rescue()
        verify([23232, 24242])
        s.migrate(31234)
        os.environ["SSH_CONNECTION"] = "127.0.0.1 33333 127.0.0.1 31234"
        s.confirm(31234)
        verify([24242, 31234])
        s.rescue()
        verify([23232, 24242])
        os.environ["SSH_CONNECTION"] = "127.0.0.1 33333 127.0.0.1 23232"
        s.migrate(31234)
        os.environ["SSH_CONNECTION"] = "127.0.0.1 33333 127.0.0.1 31234"
        with patch.object(s, "set_ssh_jail", side_effect=RuntimeError("test failure")):
            try:
                s.confirm(31234)
            except RuntimeError as err:
                assert str(err) == "test failure"
            else:
                raise AssertionError("Expected failed confirmation")
        verify([23232, 24242])
        assert not (s.HOME/"pending").exists()
finally:
    if server:
        server.terminate()
        server.wait(timeout=5)
