"""Disposable container only. Run real panel and nginx without systemd."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import panel
import render
import settings
import system_ops as s
import versions

if not Path("/.dockerenv").exists() or s.UI.exists() or s.DB.exists():
    sys.exit(2)
c = settings.normalize(dict(domain="api.example.com", panel="v3.12.0", ssh=22, port=33245))
os.environ["CURL_CA_BUNDLE"] = "/etc/letsencrypt/live/api.example.com/fullchain.pem"
with tempfile.TemporaryDirectory() as tmp, patch.object(versions, "api", wraps=versions.api) as api:
    metadata = Path("/release.json")
    if metadata.is_file():
        release = json.loads(metadata.read_text())
        if release["tag_name"] != c["panel"]:
            raise RuntimeError("Unexpected panel version")
        api.return_value = release
    target, _ = versions.stage(c,s.run("dpkg","--print-architecture"),Path(tmp))
    shutil.copytree(target,s.UI)
s.put(s.NG,render.nginx(c))
s.run("nginx","-t")
subprocess.run(["nginx"],check=True)
processes = []


def service(*args, **kwargs):
    if args[0] != "systemctl":
        return s.run(*args,**kwargs)
    if "enable" in args:
        processes.append(subprocess.Popen([s.UI/"x-ui"],cwd=s.UI,stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL))
    return ""


try:
    with patch.object(panel,"run",service), patch.object(panel,"active",return_value=True):
        panel.start(c)
    for port, route in [(443,"api/v1/weather"),(443,"docs"),(c["port"],c["path"]+"/")]:
        s.run("curl","-fsS","--max-time",10,"--noproxy","*","--resolve",
              f"api.example.com:{port}:127.0.0.1",f"https://api.example.com:{port}/{route}")
    if not panel.LINK.read_text().startswith("vless://"):
        raise RuntimeError("Missing connection URI")
    print("HTTPS / 3x-ui / REALITY fallback OK")
finally:
    for proc in processes:
        proc.terminate()
        proc.wait(timeout=10)
