import base64
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch
from contextlib import closing, redirect_stdout
from urllib.parse import parse_qs, urlsplit

import deploy
import hy2_install
import hy2_setup
from hy2_panel import Handler, Panel
from hy2_dashboard import client_uri
import panel
import render
import settings
import system_ops as s
import versions


def config(**kw):
    return settings.normalize(dict(settings.DEFAULT, **kw))


class Project(unittest.TestCase):
    def test_combined_hysteria_install_generates_admin_username(self):
        for mode, username in (("alongside-xray", "RandomUser42"), ("standalone", "admin")):
            with self.subTest(mode=mode):
                args = hy2_setup.parameters("vpn.example.org", mode, 443, "")
                with patch.object(hy2_install, "preflight"), \
                        patch.object(hy2_install.platform, "machine", return_value="x86_64"), \
                        patch.object(hy2_install, "random_text", return_value="RandomUser42") as generate, \
                        patch.object(hy2_install, "download", return_value=(Mock(), "test-release")), \
                        patch.object(hy2_install, "run"), \
                        patch.object(hy2_install, "install_files") as write, redirect_stdout(io.StringIO()):
                    panel_config = hy2_install.install(args)
                self.assertEqual(write.call_args.args[1]["username"], username)
                self.assertEqual(write.call_args.args[1]["initial_client"], "tunkit")
                self.assertEqual(panel_config["username"], username)
                if mode == "alongside-xray":
                    generate.assert_called_once_with(12)
                else:
                    generate.assert_not_called()

    def test_hysteria_panel_accepts_generated_and_legacy_admin_usernames(self):
        for config, login, accepted in (
            ({"username": "RandomUser42"}, "RandomUser42", True),
            ({"username": "RandomUser42"}, "admin", False),
            ({}, "admin", True),
        ):
            with self.subTest(config=config, login=login):
                handler = Mock()
                handler.local_host.return_value = True
                handler.server.settings = dict(config, password="fixture")
                handler.headers = {
                    "Authorization": "Basic " + base64.b64encode(f"{login}:fixture".encode()).decode(),
                }
                self.assertEqual(Handler.admin(handler), accepted)
                if not accepted:
                    self.assertEqual(handler.reply.call_args.kwargs["status"], 401)

    def test_hysteria_seeds_tunkit_only_when_the_client_database_is_missing(self):
        fixture = {"initial_client": "tunkit", "panel_port": 0, "domain": "vpn.example.org", "port": 443}
        with tempfile.TemporaryDirectory() as state:
            path = Path(state)
            with Panel(fixture, path) as dashboard:
                self.assertEqual(set(dashboard.users), {"tunkit"})
                client = dashboard.users["tunkit"]
                profile = urlsplit(client_uri(fixture, "tunkit", client))
                self.assertEqual((profile.username, profile.password), ("tunkit", client["password"]))
                self.assertEqual(parse_qs(profile.query), {"sni": ["vpn.example.org"]})
            with Panel(fixture, path) as dashboard:
                self.assertEqual(dashboard.users, {"tunkit": client})
                dashboard.save({})
            with Panel(fixture, path) as dashboard:
                self.assertEqual(dashboard.users, {})

    def test_combined_install_migrates_ssh_only_after_hysteria_is_ready(self):
        c = config(ssh=49217)
        hy = object()
        for error in (None, RuntimeError("Hysteria HTTPS failed")):
            with self.subTest(error=error):
                steps = Mock()
                steps.hysteria.side_effect = error
                with patch.object(hy2_setup, "preflight", steps.preflight), \
                        patch.object(deploy.hy2_install, "CONFIG", steps.config), \
                        patch.object(deploy, "install", steps.xray), \
                        patch.object(hy2_setup, "setup", steps.hysteria), \
                        patch.object(deploy, "migrate_ssh", steps.ssh), redirect_stdout(io.StringIO()):
                    steps.config.exists.return_value = False
                    if error:
                        with self.assertRaisesRegex(RuntimeError, "Hysteria HTTPS failed"):
                            deploy.install_components(c, [22], False, "both", False, hy)
                    else:
                        deploy.install_components(c, [22], False, "both", False, hy)
                expected = [call.config.exists(), call.preflight(hy), call.xray(c, [22], False),
                            call.config.exists(), call.hysteria(hy)]
                if not error:
                    expected.append(call.ssh(c))
                self.assertEqual(steps.mock_calls, expected)

    def test_hy2_https_waits_for_nginx_reload(self):
        panel = {"domain": "vpn.example.org", "path": "panel123"}
        with patch.object(hy2_setup, "run", side_effect=["404", "401"]) as probe, \
                patch.object(hy2_setup.time, "monotonic", side_effect=[0, 0.25]), \
                patch.object(hy2_setup.time, "sleep"):
            hy2_setup.verify_https(panel)
        self.assertEqual(probe.call_count, 2)
        with patch.object(hy2_setup, "run", return_value="404"), \
                patch.object(hy2_setup.time, "monotonic", side_effect=[0, 5]):
            with self.assertRaisesRegex(RuntimeError, "404"):
                hy2_setup.verify_https(panel)

    def test_manager_menu_keeps_command_numbers(self):
        for language in ("ru", "en"):
            with patch.object(settings, "LANG", language), \
                    patch("builtins.input", side_effect=["-1", "99", "6"]), \
                    redirect_stdout(io.StringIO()) as output:
                self.assertEqual(deploy.manager_menu(), "core")
            self.assertIn("Резервные копии" if language == "ru" else "Backups", output.getvalue())
        with patch("builtins.input", return_value=""), redirect_stdout(io.StringIO()):
            self.assertEqual(deploy.manager_menu(), "exit")

    def test_ssh_command_uses_login_user(self):
        c = config(ssh=49217)
        with patch.dict(s.os.environ, SUDO_USER="alice"), patch.object(s, "run") as run:
            self.assertEqual(deploy.ssh_command(c), "ssh -p 49217 alice@api.example.com")
            run.assert_not_called()
        with patch.dict(s.os.environ, SUDO_USER=""), patch.object(s, "run", return_value="root"):
            self.assertEqual(deploy.ssh_command(c), "ssh -p 49217 root@api.example.com")

    def test_internal_site_port_fallback(self):
        c = config(ssh=8445, port=8444)
        with patch.object(s, "free", side_effect=lambda port: port != 8443), \
                patch.object(s, "run", return_value=""):
            c["site_port"] = s.choose_site_port(c, [22])
        self.assertEqual(c["site_port"], 8446)
        self.assertIn("listen 127.0.0.1:8446", render.nginx(c))
        payload, _ = render.inbound(c, "private", "public")
        self.assertEqual(json.loads(payload["streamSettings"])["realitySettings"]["dest"], "127.0.0.1:8446")
        self.assertEqual(json.loads(payload["streamSettings"])["realitySettings"]["target"], "127.0.0.1:8446")

    def test_existing_ufw_rules(self):
        with patch.object(s.shutil,"which",return_value="/usr/sbin/ufw"), \
                patch.object(s,"run",side_effect=["Status: active", "Status: inactive", "ufw deny 22/tcp",
                                                 "Status: inactive", ""]):
            self.assertTrue(s.existing_ufw())
            self.assertTrue(s.existing_ufw())
            self.assertFalse(s.existing_ufw())

    def test_socket_preflight_is_read_only(self):
        with patch.object(s,"put") as put:
            data = s.socket_override(["0.0.0.0:48222","[::]:48222"],[49217],48222,49217)
            self.assertIn("ListenStream=[::]:49217",data)
            self.assertNotIn("48222",data)
            put.assert_not_called()
        self.assertGreater(s.SOCKET.name,"addresses.conf")

    def test_socket_keeps_address_bindings(self):
        listeners = ["0.0.0.0:2222", "[::]:2222", "127.0.0.1:24242"]
        both = s.socket_override(listeners, [2222, 24242, 31234], 2222, 31234)
        final = s.socket_override(listeners, [24242, 31234], 2222, 31234)
        self.assertIn("ListenStream=0.0.0.0:2222", both)
        self.assertNotIn(":2222", final)
        for line in ("0.0.0.0:31234", "[::]:31234", "127.0.0.1:24242"):
            self.assertIn("ListenStream=" + line, final)
        self.assertNotIn("ListenStream=31234", final)

    def test_service_command_preserves_options(self):
        with patch.object(s, "run", side_effect=["ExecStart=/usr/sbin/sshd -D -p 2222 $SSHD_OPTS", "process"]):
            command = s.service_command()
        self.assertEqual(command, "/usr/sbin/sshd -D $SSHD_OPTS")
        with patch.object(s, "run", side_effect=["", "listenaddress 127.0.0.1:2222"]):
            with self.assertRaises(ValueError):
                s.service_override(command, [31234])

    def test_reject_occupied_ssh_target(self):
        with self.assertRaises(ValueError):
            s.final_ports([23232,24242],23232,24242)

    def test_idle_docker_and_external_fail2ban(self):
        with patch.object(s, "active", side_effect=lambda name: name in ("docker", "fail2ban")), \
                patch.object(s, "run", return_value="") as run:
            s.check_services()
            run.assert_called_once_with("docker", "--host", "unix:///var/run/docker.sock", "ps", "-aq")

    def test_service_errors_include_all_names(self):
        with patch.object(s, "active", side_effect=lambda name: name in ("docker", "firewalld", "xray")), \
                patch.object(s, "run", return_value="abc\ndef"):
            with self.assertRaises(ValueError) as error:
                s.check_services()
            for name in ("Docker", "firewalld.service", "xray.service"):
                self.assertIn(name, str(error.exception))

    def test_unreachable_docker_stops(self):
        with patch.object(s,"active",side_effect=lambda name: name == "docker"), \
                patch.object(s,"run",side_effect=FileNotFoundError):
            with self.assertRaisesRegex(ValueError, "Docker"):
                s.check_services()

    def test_external_fail2ban_is_preserved(self):
        with patch.object(s,"ssh_ports",return_value=[2222]), patch.object(s,"run") as run, \
                patch.object(s,"ping"), patch.object(s,"put") as put:
            s.firewall(config(ssh=22,port=38452), [2222], external_f2b=True)
            run.assert_any_call("ufw", "allow", "2222/tcp")
            self.assertFalse(any("fail2ban" in a.args for a in run.call_args_list))
            put.assert_not_called()

    def test_detect_live_ssh(self):
        listeners = ('LISTEN 0 128 0.0.0.0:2222 0.0.0.0:* users:(("sshd",pid=123,fd=3))\n'
                     'LISTEN 0 128 [::]:2222 [::]:* users:(("sshd",pid=123,fd=4))\n'
                     'LISTEN 0 128 *:80 *:* users:(("nginx",pid=124,fd=4))')
        with patch.dict(s.os.environ, SSH_CONNECTION="192.0.2.1 55555 192.0.2.2 2222"), \
                patch.object(s,"active",return_value=False), patch.object(s,"run",return_value=listeners):
            self.assertEqual(s.ssh_ports(), [2222])
            self.assertEqual(s.source_port([2222, 8888]),2222)

    def test_systemd_ssh_listener(self):
        with patch.dict(s.os.environ, SSH_CONNECTION=""), patch.object(s,"active",return_value=True), \
                patch.object(s,"run",side_effect=["0", "LISTEN 0 128 *:2200 *:* users:((\"systemd\",pid=1,fd=4))",
                                                 "[::]:2200 (Stream)"]):
            self.assertEqual(s.ssh_ports(), [2200])
        with patch.dict(s.os.environ, SSH_CONNECTION=""):
            self.assertEqual(s.source_port([2200]),2200)
            with self.assertRaises(ValueError):
                s.source_port([2200,2223])

    def test_unknown_ssh_stops(self):
        with patch.object(s,"active",return_value=False),patch.object(s,"run",return_value=""):
            with self.assertRaises(ValueError):
                s.ssh_ports()

    def test_custom_ssh_firewall(self):
        with patch.object(s,"ssh_ports",return_value=[2222,2223]),patch.object(s,"run") as run, \
                patch.object(s,"ping"),patch.object(s,"put") as put:
            s.firewall(config(ssh=22,port=38452),[2222,2223])
            rules = [a.args[-1] for a in run.call_args_list if a.args[:2]==("ufw","allow")]
            self.assertIn("2222/tcp",rules)
            self.assertIn("2223/tcp",rules)
            self.assertNotIn("22/tcp",rules)
            self.assertIn("port = 2222,2223",put.call_args.args[1])

    def test_public_interactive_preview(self):
        for language in ("ru", "en"):
            for answers, profile in [
                (["", "api.example.org"], "universal"),
                (["2", "api.example.org", "", "2"] + ["1"] * 6 + ["3"] + ["1"] * 5, "podkop")
            ]:
                with patch("sys.argv", ["install.sh", "--lang", language, "--dry-run"]), \
                        patch("builtins.input", side_effect=answers), patch.object(deploy, "install") as install, \
                        redirect_stdout(io.StringIO()) as out:
                    deploy.main()
                install.assert_not_called()
                self.assertIn("Главное меню" if language == "ru" else "Main menu", out.getvalue())
                self.assertIn("VPN " + profile, out.getvalue())
                if profile == "podkop":
                    self.assertIn("SSH 22", out.getvalue())

    def test_custom_values_and_retries(self):
        answers = ["https://bad", "api.example.org", "2", "1", "2", "panel.example.org",
                   "2", "443", "38452", "2", "bad name", "admin72", "2", "2", "/office72/",
                   "2", "bad-ip", "203.0.113.8", "2", "38452", "49217", "2",
                   "1", "2", "phone1", "2", "-1", "100", "2", "x", "30"]
        with patch("builtins.input", side_effect=answers), patch.object(settings,"free",return_value=True), \
                patch.object(settings,"getpass",side_effect=["short","example-12345","example-12345"]), \
                redirect_stdout(io.StringIO()) as out:
            c = settings.normalize(settings.wizard())
        self.assertNotIn("example-12345",out.getvalue())
        self.assertEqual((c["user"], c["path"], c["port"], c["ssh"]), ("admin72","office72",38452,49217))
        self.assertEqual((c["admin"], c["ping"], c["client"], c["gb"], c["days"]),
                         ("203.0.113.8/32", True, "phone1", 100, 30))

    def test_menu_safety(self):
        with patch("builtins.input", side_effect=["7","4","0","","1"]), redirect_stdout(io.StringIO()):
            self.assertEqual(deploy.start_menu(preview=True), "exit")
            self.assertFalse(deploy.confirm_plan(config()))
            self.assertTrue(deploy.confirm_plan(config()))

    def test_enter_respects_confirmation_default(self):
        with patch("builtins.input", return_value=""):
            self.assertFalse(settings.yes("Начать?", "Start?"))
            self.assertTrue(settings.yes("Продолжить?", "Continue?", True))

    def test_wizard_menus(self):
        for lang in ("ru", "en"):
            for n, profile in enumerate(settings.PROFILES, 1):
                answers = ["api.example.org", "9", "3", "3", "bad", "3.12.0", "2", "6", str(n)] + [""] * 12
                with patch.object(settings, "LANG", lang), patch("builtins.input", side_effect=answers), \
                        redirect_stdout(io.StringIO()) as output:
                    c = settings.wizard()
                self.assertEqual((c["panel"], c["core"], c["profile"]), ("v3.12.0", "latest", profile))
                self.assertIn("Клиент" if lang == "ru" else "A client", output.getvalue())

    def test_wizard_defaults(self):
        for answers in (["", "", ""], ["3", "", "", "", ""]):
            with patch("builtins.input", side_effect=["api.example.org", *answers] + [""] * 11), redirect_stdout(io.StringIO()):
                c = settings.wizard()
            self.assertEqual((c["panel"], c["core"], c["profile"]), ("latest", "bundled", "universal"))

    def test_quick_install_connection_name(self):
        with patch("builtins.input", return_value="vpn.example.org"), redirect_stdout(io.StringIO()):
            c = settings.normalize(settings.wizard(quick=True))
        inbound, link = render.inbound(c, "fixture-private", "fixture-public")
        self.assertEqual(json.loads(inbound["settings"])["clients"][0]["email"], "tunkit")
        self.assertEqual(urlsplit(link).fragment, "tunkit")

    def test_hy2_uses_supplied_domain_for_tls_and_links(self):
        for mode in ("standalone", "alongside-xray"):
            with self.subTest(mode=mode):
                a = hy2_setup.parameters(" H3.Vpn.Example.ORG. ", mode, 8443, "")
                self.assertEqual(a.domain, "h3.vpn.example.org")
                self.assertEqual(a.cert.as_posix(), "/etc/letsencrypt/live/h3.vpn.example.org/fullchain.pem")
                self.assertEqual(a.key.as_posix(), "/etc/letsencrypt/live/h3.vpn.example.org/privkey.pem")
                url = urlsplit(client_uri({"domain": a.domain, "port": a.port},
                                          "phone", {"password": "a@b?c"}))
                self.assertEqual((url.hostname, url.port, url.password),
                                 ("h3.vpn.example.org", 8443, "a%40b%3Fc"))
                self.assertEqual(parse_qs(url.query), {"sni": ["h3.vpn.example.org"]})

    def test_release_menus(self):
        rows = [dict(tag_name=t, draft=False, prerelease=i==0, published_at="2026-01-01")
                for i,t in enumerate(["v3.1.0-beta", "v3.0.0"])]
        for key, answers, expected in [
                ("panel", ["2", "99", "1"], "v3.0.0"),
                ("core", ["4", "0", "3", "0", "5", "1"], "v3.1.0-beta")]:
            with patch.object(versions, "api", return_value=rows), patch("builtins.input", side_effect=answers), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(versions.choose(key, settings.tr), expected)

    def test_preview_finds_config_relative_to_caller(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"caller-only.json"
            path.write_text('{"domain":"vpn.caller.example","ssh":22}')
            with patch.dict(s.os.environ, XAD_CALLER_DIRECTORY=tmp), \
                    patch("sys.argv", ["install", "--dry-run", "--lang", "en", "--config", path.name]), \
                    redirect_stdout(io.StringIO()) as out:
                deploy.main()
            self.assertIn("https://vpn.caller.example", out.getvalue())

    def test_preview(self):
        for language in ("ru", "en"):
            out = io.StringIO()
            c = config(password="hiddenPassword987",path="hiddenPath",user="hiddenLogin")
            with patch("sys.argv",["install","--lang",language,"--dry-run"]), \
                    patch.object(deploy,"start_menu",return_value="quick"), \
                    patch.object(deploy,"wizard",return_value=c),patch.object(deploy,"install") as install, \
                    redirect_stdout(out):
                deploy.main()
                install.assert_not_called()
                self.assertNotIn("hidden",out.getvalue())
                self.assertIn(c["domain"],out.getvalue())

    def test_panel_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ui, target = root/"live", root/"new"
            for path, core in ((ui,"old core"),(target,"new core")):
                path.mkdir()
                (path/"core").write_text(core)
            with patch.multiple(panel,HOME=root,UI=ui,STATE=root/"state.json"), \
                    patch.object(panel,"binary",return_value=ui/"core"), \
                    patch.object(panel,"run",return_value="Xray 26.1.1"), \
                    patch.object(panel,"snapshot"),patch.object(panel,"health"),patch.object(panel,"cli"), \
                    patch.object(versions,"stage",return_value=(target,target/"core")):
                panel.update(config(panel="v3.12.0"),True,False)
                self.assertEqual((ui/"core").read_text(),"old core")
                self.assertEqual(json.loads(panel.STATE.read_text())["core"],"v26.1.1")

    def test_direct_site(self):
        self.assertIn("listen 443 ssl",render.nginx(config(vpn=False)))
        self.assertNotIn("listen 443 ssl",render.nginx(config(vpn=True)))

    def test_ssh_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(s,"HOME",Path(tmp)), \
                patch.dict(s.os.environ,SSH_CONNECTION="192.0.2.1 55555 192.0.2.2 12345"), \
                patch.object(s,"active",return_value=True), \
                patch.object(s,"run",return_value="") as run,patch.object(s,"ssh_apply") as apply:
            (s.HOME/"pending").touch()
            (s.HOME/"original-ssh-ports").write_text("22")
            with patch.object(s,"set_ssh_jail") as jail:
                s.confirm(12345)
                jail.assert_called_once_with([12345])
            apply.assert_called_once_with([12345])
            run.assert_any_call("ufw","--force","delete","allow","22/tcp")
            self.assertFalse((s.HOME/"pending").exists())

    def test_auto(self):
        a,b = config(),config()
        for key in ("user","password","path"):
            self.assertNotEqual(a[key],b[key])
        self.assertNotEqual(a["port"],a["ssh"])
        self.assertEqual(settings.normalize(a),a)

    def test_invalid(self):
        for opts in (dict(domain="localhost"),dict(domain="example.org;"),dict(panel_domain="bad\nx"),
                     dict(port=22),dict(port=True),dict(ssh=8443),dict(ssh=1234,port=1234),
                     dict(core="../../bad"),dict(path="../../test"),dict(admin="all;"),dict(gb=-1),
                     dict(password="short"),dict(panel="bundled"),dict(extra=1)):
            with self.subTest(opts),self.assertRaises(ValueError):
                config(**opts)

    def test_https(self):
        c = config(admin="192.0.2.1",panel_domain="admin.example.com")
        self.assertNotIn("ssl_certificate", render.nginx(c,False))
        site = render.nginx(c)
        for value in ("allow 192.0.2.1/32; deny all;", "127.0.0.1:8443", "/admin.example.com/fullchain.pem",c["path"]):
            self.assertIn(value,site)
        self.assertNotIn(c["password"],site)

    def test_inbound(self):
        c = config(gb=2,days=3, panel_domain="panel.example.org")
        data, link = render.inbound(c,"SECRET","PUBLIC")
        self.assertNotIn("SECRET",link)
        self.assertIn("pbk=PUBLIC",link)
        stream = json.loads(data["streamSettings"])
        self.assertIn("@api.example.com:443", link)
        self.assertIn("fp=firefox", link)
        self.assertEqual((data["shareAddrStrategy"], data["shareAddr"]), ("custom", "api.example.com"))
        self.assertEqual(stream["realitySettings"]["settings"]["fingerprint"], "firefox")
        self.assertEqual(stream["realitySettings"]["dest"], "127.0.0.1:8443")
        self.assertEqual(stream["externalProxy"][0]["dest"], "api.example.com")
        client = json.loads(data["settings"])["clients"][0]
        self.assertEqual(client["totalGB"],2**31)
        self.assertIn(client["id"],link)
        self.assertIn(json.loads(data["streamSettings"])["realitySettings"]["shortIds"][0],link)

    def test_share_address_repair_preserves_other_inbounds(self):
        c = config(panel_domain="panel.example.org")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            link = path/"client.txt"
            link.write_text("vless://test-id@api.example.com:443")
            stream = json.dumps({"security": "reality", "realitySettings": {"dest": "127.0.0.1:8444"}})
            with closing(panel.sqlite3.connect(path/"x-ui.db")) as db, db:
                db.execute("CREATE TABLE inbounds (id INTEGER, port INTEGER, protocol TEXT, remark TEXT, settings TEXT, stream_settings TEXT)")
                for number, client in [(1, "test-id"), (2, "other")]:
                    db.execute("INSERT INTO inbounds VALUES (?, 443, 'vless', 'Xray AutoDeploy', ?, ?)",
                               (number, json.dumps({"clients": [{"id": client}]}), stream))
                db.commit()
                with patch.multiple(panel, DB=path, LINK=link):
                    panel.repair_share_address(c)
                first, second = db.execute("SELECT stream_settings FROM inbounds ORDER BY id").fetchall()
                self.assertEqual(json.loads(first[0])["externalProxy"][0]["dest"], "api.example.com")
                self.assertEqual(json.loads(first[0])["realitySettings"]["dest"], "127.0.0.1:8444")
                self.assertEqual(json.loads(first[0])["realitySettings"]["target"], "127.0.0.1:8444")
                self.assertEqual(second[0], stream)
                db.execute("ALTER TABLE inbounds ADD COLUMN share_addr_strategy TEXT DEFAULT 'node'")
                db.execute("ALTER TABLE inbounds ADD COLUMN share_addr TEXT DEFAULT ''")
                db.execute("UPDATE inbounds SET settings = '{}' WHERE id = 1")
                db.execute("CREATE TABLE clients (id INTEGER, uuid TEXT)")
                db.execute("INSERT INTO clients VALUES (9, 'test-id')")
                db.execute("CREATE TABLE client_inbounds (client_id INTEGER, inbound_id INTEGER)")
                db.execute("INSERT INTO client_inbounds VALUES (9, 1)")
                db.execute("CREATE TABLE hosts (id INTEGER, inbound_id INTEGER, address TEXT, port INTEGER)")
                db.executemany("INSERT INTO hosts VALUES (?, ?, ?, ?)", [
                    (1, 1, "192.0.2.1", 0), (2, 1, "[2001:db8::1]", 8443),
                    (3, 1, "custom.example.org", 8443), (4, 2, "192.0.2.2", 443),
                ])
                db.commit()
                c["domain"] = "vpn.other-example.org"
                with patch.multiple(panel, DB=path, LINK=link):
                    panel.repair_share_address(c)
                self.assertEqual(
                    db.execute("SELECT share_addr_strategy, share_addr FROM inbounds ORDER BY id").fetchall(),
                    [("custom", "vpn.other-example.org"), ("node", "")],
                )
                self.assertEqual(
                    db.execute("SELECT address, port FROM hosts ORDER BY id").fetchall(),
                    [("vpn.other-example.org", 443), ("vpn.other-example.org", 443),
                     ("custom.example.org", 8443), ("192.0.2.2", 443)],
                )

    def test_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root/"test.tar.gz"
            with tarfile.open(archive, "w:gz") as t:
                for n in ("x-ui/x-ui","x-ui/bin/xray-linux-amd64","x-ui/../../oops"):
                    t.addfile(tarfile.TarInfo(n),io.BytesIO())
            with patch.object(versions,"download",return_value=(archive,"v3.0.0")),self.assertRaises(ValueError):
                versions.stage(config(),"amd64",root)
            self.assertFalse((root/"oops").exists())

    @patch.object(s,"active",return_value=False)
    @patch.object(s,"rescue")
    @patch.object(s,"ssh_apply",side_effect=RuntimeError)
    @patch.object(s,"run")
    def test_ssh_rollback(self,run,apply,rescue,active):
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,"HOME",Path(tmp)):
            (s.HOME/"original-ssh-ports").write_text("22")
            with patch.object(s,"set_ssh_jail") as jail, patch.object(s,"ssh_ports",return_value=[22]), \
                    patch.object(s,"service_command",return_value="/usr/sbin/sshd -D"), \
                    patch.object(s,"service_override"),self.assertRaises(RuntimeError):
                s.migrate(31122)
            jail.assert_called_once_with([22,31122])
            apply.assert_called_once_with([22,31122])
            rescue.assert_called_once()
            self.assertTrue(any("--on-active=10m" in c.args for c in run.call_args_list))

    @patch.object(s,"run")
    def test_no_confirmation(self, run):
        with tempfile.TemporaryDirectory() as tmp,patch.object(s,"HOME",Path(tmp)):
            with self.assertRaises(ValueError):
                s.confirm(11111)
            run.assert_not_called()

    def test_copy_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.multiple(panel, HOME=root,UI=root/"ui",DB=root/"db",STATE=root/"state.json",
                                LINK=root/"link",NG=root/"nginx"),patch.object(panel,"run"), \
                    patch.object(panel,"reload_web"),patch.object(panel,"health"):
                panel.UI.mkdir()
                panel.DB.mkdir()
                panel.save(config())
                (panel.UI/"x-ui").write_text("bin")
                db = panel.DB/"x-ui.db"
                db.write_text("before")
                dest = panel.snapshot()
                db.write_text("after")
                panel.restore(dest)
                self.assertEqual(db.read_text(),"before")

    def test_update_failure(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(panel,"HOME",Path(tmp)), \
                patch.object(panel,"run",return_value="Xray 26.1.1"),patch.object(panel,"snapshot",return_value="old"), \
                patch.object(versions,"stage",return_value=("dir","exe")),patch.object(panel.shutil,"copy2"), \
                patch.object(panel,"health",side_effect=RuntimeError),patch.object(panel,"restore") as restore:
            with self.assertRaises(RuntimeError):
                panel.update(config(core="latest"),False,True)
            restore.assert_called_once_with("old")

    def test_languages(self):
        for lang,expected in (("ru","Да"),("en","Yes")):
            with patch.object(settings,"LANG",lang):
                self.assertEqual(settings.tr("Да","Yes"),expected)
