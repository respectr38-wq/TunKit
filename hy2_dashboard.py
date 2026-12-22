import html
from urllib.parse import quote, urlencode

from hy2_options import FIELDS


CSS = """
:root {
  color-scheme: dark;
  font: 15px/1.5 system-ui, sans-serif;
  color: #eaf3f7;
  background: #0c141b;
  --surface: #121d26;
  --inset: #0e1821;
  --border: #2b3c48;
  --muted: #9dafbc;
  --accent: #73e5d1;
  --blue: #a4beff;
  --danger: #ffc0ba;
}
* { box-sizing: border-box }
[hidden] { display: none !important }
body { margin: 0 }
.wrap { width: min(1200px, calc(100% - 2 * clamp(1rem, 4vw, 3rem))); margin-inline: auto }
.masthead { background: #101b24; border-bottom: 1px solid var(--border) }
.mast-inner, .nav, .brand, .hero, .client-head, .filters, .actions, .copy-row {
  display: flex; align-items: center; gap: .75rem; flex-wrap: wrap
}
.mast-inner { min-height: 65px; justify-content: space-between; gap: .45rem 1.5rem }
.brand { color: #f3fcff; text-decoration: none; font-size: 1.05rem; font-weight: 750 }
.brand-mark { width: 1.05rem; height: 1.05rem; border: 2px solid var(--accent); border-radius: .25rem;
  background: linear-gradient(135deg, transparent 39%, var(--accent) 41%, var(--accent) 57%, transparent 59%); transform: rotate(-12deg) }
.nav a { padding: .65rem .6rem; color: var(--muted); text-decoration: none; font-size: .9rem }
.nav a[aria-current] { color: var(--accent); box-shadow: inset 0 -2px var(--accent) }
.nav a:hover, a:hover { color: #c4fff3 }
main { padding-block: 2.25rem 3.5rem }
h1, h2, p, dl, dd { margin: 0 }
h1 { font-size: clamp(2rem, 4vw, 2.75rem); line-height: 1.16; letter-spacing: -.05em }
h2 { font-size: 1.18rem; letter-spacing: -.02em }
a { color: var(--accent) }
.muted, .hint { color: var(--muted) }
.hint { font-size: .84rem }
.hero { gap: 1rem 2rem; justify-content: space-between; margin-bottom: 1.6rem }
.endpoint { display: flex; gap: .8rem 1.65rem; flex-wrap: wrap; margin-top: .65rem }
.endpoint dt { color: var(--muted); font-size: .77rem }
.endpoint dd { font-family: ui-monospace, monospace; overflow-wrap: anywhere }
.toolbar { display: flex; align-items: center; gap: .6rem; flex-wrap: wrap }
.badge { display: inline-flex; align-items: center; gap: .4rem; width: fit-content; max-width: 100%;
  border: 1px solid #3b505c; border-radius: 2rem; background: #202e38; color: #c9d6df;
  font: 650 .77rem/1.2 system-ui, sans-serif; padding: .35rem .58rem }
.badge::before { content: ''; width: .43rem; height: .43rem; border-radius: 50%; background: currentColor; flex: none }
.badge.online { background: #15362f; border-color: #2c5e51; color: #a0f2df }
.badge.paused, .badge.off { background: #392b31; border-color: #674250; color: var(--danger) }
.metrics { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1.65fr);
  gap: .85rem; margin-bottom: 1.5rem }
.metric, .clients, .settings-block { background: var(--surface); border: 1px solid var(--border); border-radius: .85rem }
.metric { min-width: 0; padding: 1rem 1.1rem }
.metric strong { display: block; font-size: 1.65rem; line-height: 1.2; margin-block: .35rem .25rem;
  font-variant-numeric: tabular-nums; letter-spacing: -.04em }
.metric-title { color: var(--muted); font-size: .84rem; font-weight: 600 }
.traffic-legend { display: flex; gap: .5rem 1.2rem; flex-wrap: wrap; color: var(--muted); font-size: .79rem }
.traffic-legend b { color: #edf7fb; font-weight: 650; font-variant-numeric: tabular-nums }
.down, .up { display: inline-flex; align-items: center; gap: .3rem }
.down::before, .up::before { content: ''; width: .45rem; height: .45rem; border-radius: .13rem; background: var(--accent); flex: none }
.up::before { background: var(--blue) }
.traffic-bar { display: block; appearance: none; width: 100%; height: .4rem; margin: .55rem 0 .7rem;
  border: none; border-radius: 1rem; background: var(--blue) }
.traffic-bar::-webkit-meter-bar { background: var(--blue); border: none; border-radius: 1rem }
.traffic-bar::-webkit-meter-optimum-value { background: var(--accent); border-radius: 1rem }
.traffic-bar::-moz-meter-bar { background: var(--accent); border-radius: 1rem }
.client-head { justify-content: space-between; padding: 1rem 1.15rem }
.client-head form, .filters { display: flex; flex-wrap: wrap; align-items: center; gap: .55rem }
.filters { padding: .7rem 1.15rem; border-top: 1px solid var(--border); background: var(--inset) }
.filters input { width: min(18rem, 100%) }
.filters output { margin-left: auto }
input, select, button, .button { border: 1px solid var(--border); border-radius: .5rem; color: inherit;
  font: inherit; min-height: 2.5rem; padding: .42rem .68rem }
input, select { background: var(--inset); min-width: 0; max-width: 100% }
input::placeholder { color: var(--muted); opacity: 1 }
button, .button { background: #1b2b36; cursor: pointer; white-space: normal; font-size: .86rem; font-weight: 620 }
.button { display: inline-flex; align-items: center; justify-content: center; text-decoration: none }
button:hover:not(:disabled), .button:hover { border-color: var(--accent); color: inherit }
:is(a, button, input, select, summary):focus-visible { outline: 2px solid var(--accent); outline-offset: 3px }
.primary { color: #09241e; background: var(--accent); border-color: var(--accent) }
.primary:hover:not(:disabled) { background: #a6faea }
button:disabled { opacity: .6; cursor: default }
.danger { color: var(--danger) }
table { width: 100%; border-collapse: collapse; text-align: left; font-size: .88rem }
th, td { padding: .85rem 1rem; border-top: 1px solid var(--border); vertical-align: middle }
th:first-child, td:first-child { padding-left: 1.15rem }
th:last-child, td:last-child { padding-right: 1.15rem }
thead th { color: var(--muted); font-size: .76rem; font-weight: 650 }
tbody td { font-variant-numeric: tabular-nums }
.client-name { font-weight: 700; overflow-wrap: anywhere }
.usage { display: grid; gap: .18rem; white-space: nowrap }
.actions { gap: .35rem; justify-content: flex-end }
.actions .button { padding-inline: .62rem }
.popover { position: relative; min-width: 0 }
.popover > summary { list-style: none }
.popover > summary::-webkit-details-marker { display: none }
.popover > summary::after { content: ''; width: .34rem; height: .34rem; border: solid currentColor; border-width: 0 1px 1px 0;
  transform: rotate(45deg); margin: -.17rem 0 0 .45rem }
.popover[open] > summary::after { transform: rotate(225deg); margin-top: .17rem }
.flyout { position: absolute; z-index: 1; right: 0; top: calc(100% + .4rem);
  background: #182733; border: 1px solid #405461; border-radius: .65rem; padding: .75rem;
  box-shadow: 0 .7rem 1.7rem #040a10a6 }
.profile-flyout { width: min(18rem, 83vw); display: grid; gap: .6rem }
.profile-flyout img { display: block; width: min(11rem, 100%); height: auto; margin-inline: auto; border-radius: .55rem;
  background: white; image-rendering: pixelated }
.profile-flyout label { font-size: .8rem; color: var(--muted) }
.copy-row { gap: .4rem; flex-wrap: nowrap }
.copy-row input { flex: 1; width: 100%; font: .78rem ui-monospace, monospace }
.copy-row button { flex: none }
.profile-flyout output { display: block; min-height: 1lh; font-size: .8rem; color: var(--accent) }
.menu-flyout { min-width: 10.5rem; display: grid; gap: .3rem }
.menu-flyout button { text-align: left; width: 100% }
.empty { padding: 2rem 1.15rem; text-align: center; color: var(--muted) }
.caption { margin-top: .8rem }
.feedback { padding: .7rem .85rem; margin-bottom: 1rem; border-left: 3px solid var(--accent);
  background: var(--surface); border-radius: .25rem }
.feedback.error { border-left-color: var(--danger) }
.settings-form { display: grid; gap: .85rem }
.settings-block { padding: 1.05rem 1.1rem; display: grid; gap: .85rem; min-width: 0 }
.settings-grid { display: grid; gap: .85rem; grid-template-columns: repeat(auto-fit, minmax(min(12.5rem, 100%), 1fr)) }
.settings-grid label { display: grid; gap: .35rem; align-content: end; color: var(--muted); font-size: .87rem }
.settings-grid input, .settings-grid select { width: 100% }
.flags { display: grid; gap: .65rem }
.flags label { display: flex; align-items: baseline; gap: .6rem }
.flags input { min-height: unset; accent-color: var(--accent) }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden;
  clip-path: inset(50%); white-space: nowrap; border: 0 }
@media (max-width: 830px) {
  .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)) }
  .metric.traffic { grid-column: 1 / -1 }
  th, td { padding-inline: .6rem }
}
@media (max-width: 630px) {
  main { padding-top: 1.4rem }
  .mast-inner { padding-top: .4rem }
  .nav { gap: .25rem }
  .nav a { padding-inline: .38rem }
  .hero { align-items: flex-start }
  .client-head form { width: 100% }
  .client-head input { flex: 1; min-width: min(8rem, 100%) }
  .filters input { flex: 1; min-width: min(8rem, 100%) }
  .filters output { margin-left: 0 }
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%) }
  tbody, table { display: block }
  tr[data-client] { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .65rem;
    border-top: 1px solid var(--border); padding: .85rem 1.15rem }
  tr[data-client] th, tr[data-client] td { border: none; padding: 0 }
  td[data-label]::before { content: attr(data-label); display: block; font-size: .74rem; color: var(--muted) }
  td[data-label="Статус"] { justify-self: end; align-self: start }
  td[data-label="Статус"]::before { display: none }
  td[data-actions] { grid-column: 1 / -1 }
  .actions { justify-content: flex-start }
  .actions > .popover[open] { flex-basis: 100% }
  .flyout { position: static; box-shadow: none; width: 100%; margin-top: .4rem }
  .empty { display: block }
}
"""

JS = """
const rows = [...document.querySelectorAll("[data-client]")];
const filters = document.getElementById("client-filters");
if (filters) {
  const search = document.getElementById("client-search");
  const state = document.getElementById("client-state");
  const count = document.getElementById("filtered-count");
  const empty = document.getElementById("filtered-empty");
  function filterClients() {
    const needle = search.value.trim().toLowerCase();
    let visible = 0;
    for (const row of rows) {
      row.hidden = !row.dataset.client.toLowerCase().includes(needle)
        || (state.value && row.dataset.state !== state.value);
      if (!row.hidden) visible++;
    }
    count.value = "Показано " + visible + " из " + rows.length;
    empty.hidden = visible !== 0;
  }
  filters.hidden = false;
  search.addEventListener("input", filterClients);
  state.addEventListener("change", filterClients);
  filterClients();
}

for (const popover of document.querySelectorAll("[data-popover]")) {
  popover.addEventListener("toggle", () => {
    if (!popover.open) return;
    for (const other of document.querySelectorAll("[data-popover][open]")) {
      if (other !== popover) other.open = false;
    }
  });
  popover.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !popover.open) return;
    popover.open = false;
    popover.querySelector("summary").focus();
  });
}
document.addEventListener("click", async (event) => {
  for (const popover of document.querySelectorAll("[data-popover][open]")) {
    if (!popover.contains(event.target)) popover.open = false;
  }
  const button = event.target.closest("button[data-copy]");
  if (!button) return;
  const input = button.parentElement.querySelector("input");
  const notice = button.closest("details").querySelector("output");
  try {
    await navigator.clipboard.writeText(input.value);
    notice.value = "Ссылка скопирована.";
  } catch {
    input.focus();
    input.select();
    notice.value = "Ссылка выделена. Скопируйте её вручную.";
  }
});
document.addEventListener("submit", (event) => {
  const prompt = event.target.dataset.confirm;
  if (prompt && !window.confirm(prompt)) event.preventDefault();
});
"""

NOTICES = {
    "add": "Клиент добавлен.",
    "pause": "Доступ приостановлен.",
    "resume": "Доступ восстановлен.",
    "rotate": "Ссылка обновлена. Передайте клиенту новый профиль.",
    "delete": "Клиент удалён.",
}


def byte_size(amount):
    for unit in ("Б", "КиБ", "МиБ", "ГиБ", "ТиБ"):
        if amount < 1024 or unit == "ТиБ":
            return f"{amount:.1f} {unit}" if unit != "Б" else f"{amount} Б"
        amount /= 1024


def client_uri(settings, name, client):
    domain = settings["domain"]
    auth = quote(f"{name}:{client['password']}", safe=":")
    return f"hysteria2://{auth}@{domain}:{settings['port']}/?{urlencode({'sni': domain})}#{quote(name)}"


def page(title, base, content, settings=False):
    clients_current = "" if settings else ' aria-current="page"'
    settings_current = ' aria-current="page"' if settings else ""
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>Hysteria 2 · {title}</title><link rel="stylesheet" href="{base}panel.css">
      <script src="{base}panel.js" defer></script></head><body>
      <header class="masthead"><div class="wrap mast-inner">
      <a class="brand" href="{base}"><span class="brand-mark" aria-hidden="true"></span>TunKit</a>
      <nav class="nav" aria-label="Разделы панели">
      <a href="{base}"{clients_current}>Клиенты</a>
      <a href="{base}settings"{settings_current}>Настройки сервера</a></nav></div></header>
      <main class="wrap">{content}</main></body></html>"""


def endpoint(settings):
    return f"""<dl class="endpoint"><div><dt>Домен и SNI</dt><dd>{settings['domain']}</dd></div>
      <div><dt>Транспорт</dt><dd>QUIC · {settings['port']}/UDP</dd></div></dl>"""


def feedback(text, error=False):
    return f'<p class="feedback {"error" if error else ""}" role="status">{text}</p>' if text else ""


def state_of(client, count, available):
    if not client.get("enabled", True):
        return "paused", "Приостановлен"
    if not available:
        return "unknown", "Статус неизвестен"
    if count:
        return "online", "В сети"
    return "offline", "Не в сети"


def client_row(settings, name, client, count, counters, available, csrf, base):
    state, status = state_of(client, count, available)
    if state == "paused":
        profile = ""
        access_action = ("resume", "Возобновить", "")
    else:
        link = html.escape(client_uri(settings, name, client))
        profile = f"""<details class="popover" data-popover>
          <summary class="button" aria-label="Ссылка и QR для {name}">Ссылка и QR</summary>
          <div class="flyout profile-flyout">
            <img src="{base}qr/{name}" loading="lazy" alt="QR подключения для {name}">
            <label for="profile-{name}">Ссылка для импорта</label>
            <div class="copy-row"><input id="profile-{name}" readonly value="{link}">
            <button type="button" data-copy aria-label="Копировать ссылку для {name}">Копировать</button></div>
            <output role="status"></output>
          </div></details>"""
        access_action = ("pause", "Приостановить", "")
    actions = (
        access_action,
        ("rotate", "Обновить ссылку", "Заменить ссылку клиента? Прежняя ссылка перестанет работать."),
        ("delete", "Удалить", "Удалить клиента?"),
    )
    buttons = "".join(
        f'<form method="post" action="{base}{action}" data-confirm="{confirm}">'
        f'<input name="csrf" type="hidden" value="{csrf}"><input name="name" type="hidden" value="{name}">'
        f'<button class="{"danger" if action == "delete" else ""}" '
        f'aria-label="{label} · {name}">{label}</button></form>'
        for action, label, confirm in actions
    )
    tx, rx = counters
    usage = (f'<div class="usage"><span class="down"><span class="sr-only">Скачано</span>{byte_size(rx)}</span>'
             f'<span class="up"><span class="sr-only">Отправлено</span>{byte_size(tx)}</span></div>'
             if available else "—")
    return f"""<tr data-client="{name}" data-state="{state}">
      <th scope="row" class="client-name">{name}</th>
      <td data-label="Статус"><span class="badge {state}">{status}</span></td>
      <td data-label="Устройств">{count if available else '—'}</td>
      <td data-label="Трафик">{usage}</td>
      <td data-actions><div class="actions">{profile}
        <details class="popover" data-popover>
        <summary class="button" aria-label="Управление клиентом {name}">Управление</summary>
        <div class="flyout menu-flyout">{buttons}</div></details>
      </div></td></tr>"""


def traffic_metric(download, upload, available):
    if not available:
        return '<article class="metric traffic"><p class="metric-title">Трафик с запуска</p><strong>—</strong><p class="hint">Статистика недоступна</p></article>'
    total = download + upload
    share = 100 * download / total if total else 0
    meter = (f'<meter class="traffic-bar" min="0" max="100" value="{share:.2f}" '
             'aria-label="Доля скачанного трафика в процентах"></meter>') if total else ""
    return f"""<article class="metric traffic"><p class="metric-title">Трафик с запуска</p>
      <strong>{byte_size(total)}</strong>{meter}<div class="traffic-legend">
      <span class="down">Скачано <b>{byte_size(download)}</b></span>
      <span class="up">Отправлено <b>{byte_size(upload)}</b></span></div></article>"""


def dashboard(settings, clients, online, traffic, available, csrf, base, notice):
    records = []
    devices = connected = download = upload = enabled = 0
    for name, client in sorted(clients.items(), key=lambda row: row[0].casefold()):
        ident = client["id"]
        count = online.get(ident, 0)
        tx, rx = traffic.get(ident, (0, 0))
        active = client.get("enabled", True)
        enabled += active
        devices += count
        connected += bool(count and active)
        download += rx
        upload += tx
        records.append(client_row(settings, name, client, count, (tx, rx), available, csrf, base))
    count = len(clients)
    status_text = "Служба отвечает" if available else "Служба недоступна"
    filtered = '<tr id="filtered-empty" hidden><td class="empty" colspan="5">Клиенты по этому запросу не найдены.</td></tr>'
    if not records:
        records = ['<tr><td class="empty" colspan="5">Клиентов пока нет. Добавьте клиента, чтобы получить ссылку и QR.</td></tr>']
    filters = ""
    if count:
        filters = """<div class="filters" id="client-filters" hidden>
          <label for="client-search" class="sr-only">Поиск по имени</label>
          <input type="search" id="client-search" placeholder="Поиск по имени">
          <label for="client-state" class="sr-only">Фильтр по статусу</label>
          <select id="client-state"><option value="">Все статусы</option>
          <option value="online">В сети</option><option value="offline">Не в сети</option>
          <option value="paused">Приостановлены</option><option value="unknown">Статус неизвестен</option></select>
          <output class="hint" id="filtered-count" role="status"></output></div>"""
    content = rf"""<div class="hero"><div><h1>Hysteria 2</h1>{endpoint(settings)}</div>
      <div class="toolbar"><span class="badge {'online' if available else 'off'}">{status_text}</span>
      <a class="button" href="{base}">Обновить данные</a></div></div>
      <section class="metrics" aria-label="Статистика">
        <article class="metric"><p class="metric-title">Клиенты</p><strong>{count}</strong>
        <p class="hint">Доступ разрешён · {enabled}<br>На паузе · {count - enabled}</p></article>
        <article class="metric"><p class="metric-title">Устройства онлайн</p><strong>{devices if available else '—'}</strong>
        <p class="hint">{f'Клиенты в сети · {connected}' if available else 'Статистика недоступна'}</p></article>
        {traffic_metric(download, upload, available)}
      </section>
      {feedback(NOTICES.get(notice, ''))}<section class="clients"><div class="client-head"><h2>Подключения</h2>
      <form method="post" action="{base}add">
        <input name="csrf" type="hidden" value="{csrf}">
        <input name="name" aria-label="Имя клиента" placeholder="Имя нового клиента" required maxlength="32"
          pattern="[A-Za-z0-9_\-]+" title="Латинские буквы, цифры, дефис или подчёркивание">
        <button class="primary">Добавить клиента</button>
      </form></div>{filters}<table>
      <thead><tr><th scope="col">Клиент</th><th scope="col">Статус</th><th scope="col">Устройств</th>
      <th scope="col">Скачано / отправлено</th><th scope="col"><span class="sr-only">Действия</span></th></tr></thead>
      <tbody>{''.join(records)}{filtered}</tbody></table></section>
      <p class="caption hint">Счётчики относятся к текущим клиентам и сбрасываются при перезапуске Hysteria 2.</p>"""
    return page("Клиенты", base, content)


def number_field(key, label, options):
    _, least, most = FIELDS[key]
    return (f'<label>{label}<input name="{key}" type="number" min="{least}" max="{most}" '
            f'value="{options[key]}" required></label>')


def switch(key, label, options):
    checked = "checked" if options[key] else ""
    return f'<label><input type="checkbox" name="{key}" value="1" {checked}>{label}</label>'


def settings_page(settings, options, status, csrf, base):
    choices = "".join(
        f'<option value="{value}" {"selected" if options["congestion"] == value else ""}>{value.upper()}</option>'
        for value in ("bbr", "reno")
    )
    notice = {"pending": "Настройки применяются. Обновите страницу через несколько секунд.",
              "applied": "Настройки применены.",
              "error": "Hysteria 2 не приняла параметры. Восстановлены предыдущие настройки.",
              "failed": "Не удалось восстановить службу. Проверьте журнал Hysteria 2."}.get(status, "")
    content = f"""<div class="hero"><div><h1>Настройки Hysteria 2</h1>{endpoint(settings)}</div>
      <a class="button" href="{base}settings">Обновить состояние</a></div>
      {feedback(notice, status in ('error', 'failed'))}
      <form class="settings-form" method="post" action="{base}settings">
      <input type="hidden" name="csrf" value="{csrf}">
      <section class="settings-block"><h2>Скорость и перегрузка</h2>
      <div class="settings-grid"><label>Управление перегрузкой<select name="congestion">{choices}</select></label>
      {number_field("up", "Отправка клиента, Мбит/с", options)}
      {number_field("down", "Скачивание клиентом, Мбит/с", options)}</div>
      <p class="hint">Ноль снимает серверный лимит скорости в выбранном направлении.</p>
      <div class="flags">
      {switch("ignore_client_bandwidth", "Игнорировать лимиты скорости из профилей клиентов", options)}
      {switch("speed_test", "Разрешить встроенный speed test", options)}</div></section>
      <section class="settings-block"><h2>Транспорт UDP и QUIC</h2>
      <div class="settings-grid">
      {number_field("udp_idle", "Тайм-аут UDP, с", options)}
      {number_field("quic_idle", "Тайм-аут QUIC, с", options)}
      {number_field("streams", "Входящих QUIC-потоков на соединение", options)}</div>
      <div class="flags">
      {switch("udp", "Передавать UDP-трафик клиентов", options)}
      {switch("disable_pmtu", "Отключить определение MTU пути", options)}</div></section>
      <div class="toolbar"><button class="primary" {"disabled" if status == "pending" else ""}>Применить настройки</button>
      <p class="hint">Применение настроек кратко переподключает клиентов.</p></div>
      </form>"""
    return page("Настройки", base, content, settings=True)
