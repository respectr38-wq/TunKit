import hashlib
import json
import re
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

REPOS = {"panel": "MHSanaei/3x-ui", "core": "XTLS/Xray-core"}


def tag(value):
    if not re.fullmatch(r"v?\d+(?:\.\d+){1,3}(?:[-.][A-Za-z0-9.-]+)?", value):
        raise ValueError("Invalid version / Ошибка версии")
    return "v" + value.removeprefix("v")


def api(component, suffix):
    url = f"https://api.github.com/repos/{REPOS[component]}/releases{suffix}"
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def choose(component, tr):
    default = "latest" if component == "panel" else "bundled"
    page = 1
    while True:
        answer = input(component + tr(" • тег, latest, ? список, + включая pre-release",
                                      " • tag, latest, ? list, + include pre-releases")
                       + f" [{default}] > ").strip() or default
        if answer in ("latest", default):
            return answer
        if answer not in ("?", "+"):
            return tag(answer)
        while True:
            items = api(component, f"?per_page=12&page={page}")
            rows = [r for r in items if answer == "+" or not r["prerelease"]]
            for i, row in enumerate(rows, 1):
                print(i, row["tag_name"], row["published_at"][:10], row["html_url"])
            n = input(tr("Номер, Enter дальше, 0 назад > ", "Number, Enter next, 0 back > "))
            if n.isdigit() and 1 <= int(n) <= len(rows):
                return tag(rows[int(n)-1]["tag_name"])
            if n or len(items) < 12:
                page = 1
                break
            page += 1


def download(component, version, name, directory):
    release = api(component, "/latest" if version == "latest" else "/tags/" + tag(version))
    asset = next((a for a in release["assets"] if a["name"] == name), None)
    if not asset or not (asset.get("digest") or "").startswith("sha256:"):
        raise ValueError(f"{name}: no verified asset / нет файла с SHA-256")
    path = directory / name
    with urllib.request.urlopen(asset["browser_download_url"], timeout=90) as r, path.open("wb") as out:
        shutil.copyfileobj(r, out)
    if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != asset["digest"]:
        raise ValueError("SHA-256 mismatch / Ошибка SHA-256")
    return path, tag(release["tag_name"])


def stage(c, arch, directory, current=None):
    target = directory / "x-ui"
    if current:
        shutil.copytree(current, target)
    else:
        archive, c["panel"] = download("panel", c["panel"], f"x-ui-linux-{arch}.tar.gz", directory)
        with tarfile.open(archive) as tar:
            for m in tar:
                parts = Path(m.name).parts
                if not parts or parts[0] != "x-ui" or ".." in parts or not (m.isfile() or m.isdir()):
                    raise ValueError("Unsafe archive / Небезопасный архив")
                if m.isfile():
                    dst = directory / m.name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(m) as src, dst.open("wb") as out:
                        shutil.copyfileobj(src, out)
                    dst.chmod(m.mode & 0o755)
    binary = target / "bin" / ("xray-linux-" + arch)
    if c["core"] != "bundled":
        platform = {"amd64": "64", "arm64": "arm64-v8a"}[arch]
        archive, c["core"] = download("core", c["core"], f"Xray-linux-{platform}.zip", directory)
        with zipfile.ZipFile(archive) as z:
            binary.write_bytes(z.read("xray"))
    binary.chmod(0o755)
    (target / "x-ui").chmod(0o755)
    return target, binary
