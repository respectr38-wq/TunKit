# Xray AutoDeploy · preview

[Русский](README.md) · [VPS test checklist](tests/VPS.md)

## One-command installation

Paste this command into an SSH terminal on a fresh test VPS with a disk snapshot and provider console access.

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/respectr38-wq/xray-autodeploy/main/bootstrap.sh) --lang en
```

Requires Bash, curl and CA certificates. No GitHub login is needed. The bootstrap uses sudo when run as a regular user. Append only `--dry-run` to explore the menus without installing. Using `--config` skips the menus and reads a JSON file.

### Main menu

- **1 or Enter** — quick install. Enter your domain. The wizard selects the bundled core, universal profile and random SSH and panel ports.
- **2** — guided install. To select panel and core separately, enter your domain and choose **3** at the version prompt. Continue through client, panel, SSH, ping and VPN limits.
- **4** checks local ports before installation. **0** exits.
- After installation you can manage services (3), run diagnostics (4), back up (5), restore (6) or uninstall (7).

Review the summary and allow the listed ports at your provider. Press **1** to start installation. Enter cancels. If an older wizard is already open, restart it before starting the installation.

Install 3x-ui, Xray-core, VLESS REALITY Vision, Nginx, Certbot, UFW and Fail2ban with an interactive wizard or JSON. The panel binds to 127.0.0.1:20530 behind an HTTPS reverse proxy. REALITY forwards ordinary HTTPS requests on 443 to the local Nexora API demo on 8443. Without VPN, Nginx listens on 443 directly.

**Use a disposable VPS with a provider console and disk snapshot.** Full Linux deployment is unverified. Targets include Ubuntu 22.04, 24.04, 26.04 LTS and Debian 12 and 13 on amd64 and arm64. Requires systemd, Python 3.10+, apt, running OpenSSH, two free GiB and direct public IPv4. Avoid hosts with other services, custom nftables or UFW rules. SSH can disconnect during migration. An idle Docker daemon may stay running. Any containers, including stopped ones, block setup before UFW changes.

An existing Fail2ban installation allows SSH migration from port 22. During confirmation, both ports are listed in `/etc/fail2ban/jail.d/zz-xad-ssh.local`. After confirmation only the new port remains. Rollback and uninstall remove the override and restore the previous `sshd` jail state. Provider files stay intact. Keeping the original port leaves an active Fail2ban configuration untouched.

## Setup

Installation checks live OpenSSH and ssh.socket listeners. Custom SSH ports, multiple listeners and nonstandard port configurations are preserved even when JSON requests a change. In this case there is no need to open 22 or confirm a migration. The confirmation instructions below only apply when moving from 22. Dry runs skip live SSH detection.

1. Point an unproxied A record at the VPS public IPv4. Use AAAA only with working IPv6. Repeat for an optional separate panel domain.
2. Allow TCP ports 80, 443, current SSH ports, the new SSH port (if changing) and the panel port at your provider. The wizard shows the ports before confirmation. Restrict admin ports to your IP where possible.
3. Copy the project to a directory writable only by the administrator. Enter the directory. Install missing prerequisites with `sudo apt update && sudo apt install python3 ca-certificates`.
4. Preview the sample and launch the wizard. Use your own domain. Random values change on each run.

```bash
bash install.sh --lang en --dry-run --config config.example.json
sudo bash install.sh --lang en
```

Press Enter for defaults. Blank credentials and paths are generated. Port 0 selects a random port. SSH 22 keeps the original port. The optional admin setting accepts an IP or CIDR. By default any address can reach the panel. Enable 2FA in 3x-ui after signing in.

**Keep the original SSH session open and do not reboot.** Connect in a second window within five minutes. Replace PORT, USER and HOST.

```bash
ssh -p PORT USER@HOST
sudo --preserve-env=SSH_CONNECTION xray-manager confirm
```

As root run `xray-manager confirm`. Confirmation closes 22. On timeout a transient systemd timer attempts to restore port 22. It does not survive reboots. If necessary use the provider console, open 22 at the provider and run `sudo xray-manager rescue`. Retry with `sudo xray-manager ssh`.

## Versions and automation

Press **Enter** for the latest stable panel with its bundled core and the universal client profile. To choose versions separately, select **3**.

| Number | 3x-ui panel | Xray core | Client |
|---|---|---|---|
| 1 | Latest stable | Bundled with panel | Universal |
| 2 | Stable list | Latest stable | Podkop / OpenWrt |
| 3 | Manual entry | Stable list | sing-box |
| 4 | Include pre-releases | Manual entry | Xray |
| 5 | — | Include pre-releases | Multiple types |

Enter **0** in a release list or during manual entry to go back. Downloads require SHA-256 metadata from [3x-ui](https://github.com/MHSanaei/3x-ui/releases) and [Xray-core](https://github.com/XTLS/Xray-core/releases). Earlier releases may lack digests or required CLI options -getListen and -getApiToken. Automatic provisioning needs a compatible inbound API. The manager only updates on request. Changes made directly in the web UI are outside its control.

Profiles universal, podkop, sing-box, xray and mixed currently provide guidance for the same TCP Vision configuration. No combinations have been certified. Test Podkop with the actual router and sing-box build.

```bash
cp config.example.json server.local.json
chmod 600 server.local.json
nano server.local.json
sudo bash install.sh --lang en --config server.local.json --yes
```

Using --yes accepts [Let's Encrypt terms](https://letsencrypt.org/repository/) and server changes. Registration uses no email. SSH confirmation remains separate. Set ssh to 22 for fully unattended deployment. Use only the example fields. Passwords must be 12–72 bytes. Use ASCII letters, numbers, underscores and hyphens for the path, username and client. Zero gb or days means unlimited.

## Manager

Run `sudo xray-manager --lang en` or append a command.

| Command | Action |
|---|---|
| status, logs, restart | Diagnostics, journal or restart |
| show | Reveal saved password, client link and QR |
| versions, panel, core, both | Check releases, update or downgrade |
| backup, restore | Local snapshot with brief downtime or restore by number |
| password, path, access | Change credentials, path, panel port, domain or allowed network |
| ping, renew | Toggle ping responses or renew eligible certificates |
| uninstall | Restore original SSH settings, disable UFW and remove project files after backup |

Stage log at /var/log/xray-autodeploy.log. Secrets and backups under /var/lib/xad include state.json and client.txt. The panel CLI receives passwords as process arguments. Use a single-admin machine. Never publish configs, logs or archives. Saved credentials may become stale after direct panel edits. Backups cover panel files, core, database, configuration and URI. Restore preserves current network settings. Keep a separate VPS snapshot and monitor free disk space.

Failed setup attempts to remove managed files. Packages, certificates and renewals, logs and private /var/lib/xad-archive-* directories may remain. Uninstall restores original UFW files. Avoid manual firewall changes. Interrupted setup cannot resume automatically. Recover from the VPS snapshot after power failure.

## Checks

```bash
python3 -m unittest -v
bash -n install.sh
node --check site/app.js
docker run --rm -v "$PWD:/src:ro" -w /src ubuntu:24.04 bash tests/integration.sh
```

Docker is only needed for the isolated integration test. GitHub Actions runs unit tests on push and pull requests. Start Disposable Linux smoke test manually to exercise the real components using a temporary certificate without live DNS, SSH or UFW changes.
