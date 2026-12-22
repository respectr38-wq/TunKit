import hashlib
import json
import re
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

REPOS = {"panel": "MHSanaei/3x-ui", "core": "XTLS/Xray-core",
         "hy2": "HyNetworks/hysteria"}


def tag(value):
    if not re.fullmatch(r"v?\d+(?:\.\d+){1,3}(?:[-.][A-Za-z0-9.-]+)?", value):
        raise ValueError("Invalid version / Ошибка версии")
    return "v" + value.removeprefix("v")


def api(component, suffix):
    url = f"https://api.github.com/repos/{REPOS[component]}/releases{suffix}"
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.load(r)


def menu(tr, title, options, default="1"):
    print("\n" + title)
    for n, label in enumerate(options, 1):
        print(f"  {n}. {label}")
    while True:
        prompt = tr("Введите номер", "Enter a number")
        if default:
            prompt += tr(f" или нажмите Enter для выбора {default}", f" or press Enter for {default}")
        n = input(prompt + " > ").strip() or default
        if n in map(str, range(1, len(options)+1)):
            return int(n)
        print(tr("Допустимые номера", "Valid numbers"), f"1–{len(options)}")


def browse(component, tr, preview):
    page = 1
    while True:
        try:
            items = api(component, f"?per_page=12&page={page}")
        except OSError:
            print(tr("GitHub недоступен. Попробуйте позже или введите версию вручную.",
                     "Cannot reach GitHub. Try again later or enter a version manually."))
            return
        rows = [r for r in items if not r["draft"] and (preview or not r["prerelease"])]
        print("\n" + "─" * 52)
        print(tr("Релизы GitHub", "GitHub releases"), REPOS[component])
        print(tr("Страница", "Page"), page)
        print("─" * 52)
        choices = {"0": None}
        for i, row in enumerate(rows, 1):
            label = tr("предварительная", "pre-release") if row["prerelease"] else tr("стабильная", "stable")
            print(f"  {i}. {row['tag_name']}  {row['published_at'][:10]}  {label}")
            choices[str(i)] = row["tag_name"]
        if not rows:
            print(tr("На этой странице нет подходящих версий.", "No matching versions on this page."))
        for step, label in [(1, tr("Дальше", "Next page")), (-1, tr("Назад", "Previous page"))]:
            if (step == 1 and len(items) == 12) or (step == -1 and page > 1):
                print(f"  {len(choices)}. {label}")
                choices[str(len(choices))] = step
        print(tr("  0. К выбору версии", "  0. Back to version menu"))
        while True:
            n = input(tr("Введите номер > ", "Enter a number > ")).strip()
            if n not in choices:
                print(tr("Выберите номер из списка.", "Choose a listed number."))
                continue
            value = choices[n]
            if isinstance(value, int):
                page += value
                break
            if value is None:
                return
            try:
                return tag(value)
            except ValueError:
                print(tr("Неподдерживаемый формат версии.", "Unsupported version format."))


def choose(component, tr):
    panel = component == "panel"
    title = (tr("Панель 3x-ui — веб-интерфейс для управления VPN", "3x-ui panel — manage your VPN in a browser")
             if panel else tr("Ядро Xray — программа, которая обрабатывает VPN-подключения",
                              "Xray core — the software that handles VPN connections"))
    options = [
        ("latest", tr("Последняя стабильная версия", "Latest stable release")),
        ("stable", tr("Выбрать стабильную версию из списка GitHub", "Choose a stable release from GitHub")),
        ("manual", tr("Ввести известный номер версии вручную", "Enter a specific version manually")),
        ("preview", tr("Показать также предварительные версии для тестирования",
                       "Include pre-releases for testing")),
    ]
    if not panel:
        options.insert(0, ("bundled", tr("Ядро из комплекта панели — если не уверены, выберите этот вариант",
                                         "Use the core included with the panel if unsure")))
    while True:
        action = options[menu(tr, title, [label for _, label in options])-1][0]
        if action in ("latest", "bundled"):
            return action
        if action == "manual":
            example = "v3.12.0" if panel else "v25.3.6"
            while True:
                value = input(tr(f"Версия, например {example} (0 — назад) > ",
                                 f"Version, e.g. {example} (0 to go back) > ")).strip()
                if value == "0":
                    break
                try:
                    return tag(value)
                except ValueError:
                    print(tr("Проверьте формат номера версии.", "Check the version format."))
        else:
            result = browse(component, tr, action == "preview")
            if result:
                return result


def download(component, version, name, directory):
    prefix = "app/" if component == "hy2" else ""
    release = api(component, "/latest" if version == "latest" else "/tags/" + prefix + tag(version))
    asset = next((a for a in release["assets"] if a["name"] == name), None)
    if not asset or not (asset.get("digest") or "").startswith("sha256:"):
        raise ValueError(f"{name}: no verified asset / нет файла с SHA-256")
    path = directory / name
    with urllib.request.urlopen(asset["browser_download_url"], timeout=90) as r, path.open("wb") as out:
        shutil.copyfileobj(r, out)
    if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != asset["digest"]:
        raise ValueError("SHA-256 mismatch / Ошибка SHA-256")
    return path, tag(release["tag_name"].removeprefix(prefix))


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
