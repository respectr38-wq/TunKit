import html
from urllib.parse import quote, urlencode

from hy2_options import FIELDS


CSS = """
:root {
  color-scheme: dark;
  font: 16px/1.5 system-ui, sans-serif;
  color: #e7eefb;
  background: #0e1520;
  --surface: #172230;
  --border: #344458;
  --muted: #a9b9cd;
  --accent: #8be1dc;
  --danger: #ffc0bb;
}
* { box-sizing: border-box }
body { margin: 0 }
main { margin: auto; max-width: 76rem; padding: 2rem clamp(1rem, 4vw, 3rem) 4rem }
header, .section-head, .client-status { display: flex; align-items: center; gap: .75rem; flex-wrap: wrap }
header, .section-head { justify-content: space-between }
header { margin-bottom: 1.5rem }
h1, h2, p { margin: 0 }
h1 { font-size: clamp(1.7rem, 4vw, 2.4rem); letter-spacing: -.035em }
h2 { font-size: 1.25rem }
.muted { color: var(--muted) }
.metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(9rem, 1fr)); gap: .75rem; margin-bottom: 1.25rem }
.metric, .clients { background: var(--surface); border: 1px solid var(--border); border-radius: .85rem }
.metric { padding: .85rem 1rem }
.metric p { color: var(--muted); font-size: .85rem }
.metric strong { display: block; font-size: 1.5rem; font-variant-numeric: tabular-nums }
.badge { border-radius: 2rem; background: #24413e; color: #a6f2e7; padding: .3rem .65rem; font-size: .81rem }
.badge.off { background: #413538; color: var(--danger) }
.section-head { padding: 1rem }
.add, .link, .actions { display: flex; flex-wrap: wrap; align-items: center; gap: .45rem }
button, input { border: 1px solid var(--border); border-radius: .45rem; color: inherit; font: inherit; min-height: 2.45rem; padding: .35rem .65rem }
input { background: #101925; min-width: 0; max-width: 100% }
button { background: #263648; cursor: pointer }
button:hover { border-color: var(--accent) }
button:focus-visible, input:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px }
.primary { color: #102725; background: var(--accent); border-color: var(--accent); font-weight: 650 }
.danger { color: var(--danger) }
.table { overflow-x: auto }
table { width: 100%; border-collapse: collapse; text-align: left; font-size: .9rem }
th, td { padding: .85rem 1rem; border-top: 1px solid var(--border) }
thead th { color: var(--muted); font-size: .8rem; font-weight: 600 }
td { font-variant-numeric: tabular-nums }
.link input { width: min(12rem, 100%); font-family: ui-monospace, monospace }
.actions { min-width: 15rem }
.actions button, .link button { font-size: .8rem }
.empty { padding: 1.65rem 1rem }
.caption { margin-top: .75rem; font-size: .85rem }
.feedback { padding: .65rem 1rem; margin: 0 0 1rem; border-left: 3px solid var(--accent); background: var(--surface) }
a { color: var(--accent) }
.toolbar { display: flex; align-items: center; gap: .75rem; flex-wrap: wrap }
.qr summary { cursor: pointer; color: var(--accent) }
.qr img { display: block; width: min(15rem, 100%); height: auto; margin: .5rem 0 }
.settings-form { padding: 1.15rem; display: grid; gap: 1rem }
.settings-grid { display: grid; gap: 1rem; grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr)) }
.settings-grid label { display: grid; gap: .3rem }
.settings-grid input, select { background: #101925; color: inherit; border: 1px solid var(--border); padding: .55rem; border-radius: .45rem }
.flags { display: grid; gap: .4rem }
.flags label { display: flex; align-items: center; gap: .6rem }
.flags input { min-height: unset }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; border: 0 }
@media (max-width: 720px) {
  thead { display: none }
  table, tbody, tr, td, tbody th { display: block }
  tr { border-top: 1px solid var(--border); padding-block: .45rem }
  th, td { border: 0; padding-block: .35rem }
  td[data-label] { display: flex; gap: .5rem; align-items: baseline; flex-wrap: wrap }
  td[data-label]::before { content: attr(data-label); color: var(--muted) }
  .actions { min-width: 0 }
}
"""

JS = """
document.addEventListener("submit", (event) => {
  const prompt = event.target.dataset.confirm;
  if (prompt && !window.confirm(prompt)) event.preventDefault();
});
document.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-copy]");
  if (!button) return;
  const input = button.parentElement.querySelector("input");
  const notice = document.getElementById("copy-status");
  try {
    await navigator.clipboard.writeText(input.value);
    notice.textContent = "Ссылка скопирована";
  } catch {
    input.focus();
    input.select();
    notice.textContent = "Ссылка выделена. Скопируйте её вручную.";
  }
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
    for unit in ("Б", "КиБ", "МиБ", "ГиБ"):
        if amount < 1024 or unit == "ГиБ":
            return f"{amount:.1f} {unit}" if unit != "Б" else f"{amount} Б"
        amount /= 1024


def client_uri(settings, name, client):
    domain = settings["domain"]
    auth = quote(f"{name}:{client['password']}", safe=":")
    return f"hysteria2://{auth}@{domain}:{settings['port']}/?{urlencode({'sni': domain})}#{quote(name)}"


def dashboard(settings, clients, online, traffic, available, csrf, base, notice):
    records = []
    devices = incoming = outgoing = 0
    for name, client in sorted(clients.items()):
        ident = client["id"]
        count = online.get(ident, 0)
        tx, rx = traffic.get(ident, (0, 0))
        devices += count
        outgoing += tx
        incoming += rx
        enabled = client.get("enabled", True)
        status = "Активен" if enabled else "Приостановлен"
        name_field = f'<input name="name" type="hidden" value="{name}">'
        csrf_field = f'<input name="csrf" type="hidden" value="{csrf}">'
        actions = [
            ("pause", "Приостановить", "") if enabled else ("resume", "Возобновить", ""),
            ("rotate", "Обновить ссылку", "Заменить ссылку клиента? Прежняя ссылка перестанет работать."),
            ("delete", "Удалить", "Удалить клиента?"),
        ]
        buttons = "".join(
            f'<form method="post" action="{base}{action}" data-confirm="{confirm}">'
            f'{csrf_field}{name_field}<button class="{"danger" if action == "delete" else ""}" '
            f'aria-label="{label} · {name}">{label}</button></form>'
            for action, label, confirm in actions
        )
        link = html.escape(client_uri(settings, name, client))
        connection = (f'<div class="link"><input aria-label="Ссылка для {name}" readonly value="{link}">'
                      f'<button type="button" aria-label="Копировать ссылку для {name}" data-copy>Копировать</button></div>'
                      f'<details class="qr"><summary>QR</summary><img src="{base}qr/{name}" loading="lazy" alt="QR подключения для {name}"></details>'
                      if enabled else '<span class="muted">Доступ приостановлен</span>')
        records.append(f"""<tr><th scope="row"><div class="client-status">{name}
          <span class="badge {'' if enabled else 'off'}">{status}</span></div></th>
          <td data-label="Устройств">{count if available else '—'}</td>
          <td data-label="Скачано / отправлено">{f'{byte_size(rx)} / {byte_size(tx)}' if available else '—'}</td>
          <td>{connection}</td><td><div class="actions">{buttons}</div></td></tr>""")
    metrics = (
        ("Клиенты", len(clients)), ("Устройства онлайн", devices if available else "—"),
        ("Скачано", byte_size(incoming) if available else "—"),
        ("Отправлено", byte_size(outgoing) if available else "—"),
    )
    cards = "".join(f'<div class="metric"><p>{label}</p><strong>{value}</strong></div>' for label, value in metrics)
    if not records:
        records = ['<tr><td class="empty muted" colspan="5">Клиентов пока нет. Добавьте клиента, чтобы получить ссылку.</td></tr>']
    status_text = "Служба отвечает" if available else "Служба недоступна"
    feedback = f'<p class="feedback" role="status">{NOTICES[notice]}</p>' if notice in NOTICES else ""
    return rf"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>Hysteria 2 · Клиенты</title><link rel="stylesheet" href="{base}panel.css">
      <script src="{base}panel.js" defer></script></head><body><main>
      <header><div><h1>Hysteria 2</h1><p class="muted">{settings['domain']} · UDP {settings['port']}</p></div>
      <div class="toolbar"><a href="{base}settings">Настройки сервера</a>
      <span class="badge {'' if available else 'off'}">{status_text}</span></div></header>
      <section class="metrics" aria-label="Статистика сервера">{cards}</section>
      {feedback}<section class="clients"><div class="section-head"><h2>Клиенты</h2>
      <form class="add" method="post" action="{base}add">
        <input name="csrf" type="hidden" value="{csrf}">
        <input name="name" aria-label="Имя клиента" placeholder="Имя клиента" required maxlength="32"
          pattern="[A-Za-z0-9_-]+" title="Латинские буквы, цифры, дефис или подчёркивание">
        <button class="primary">Добавить клиента</button>
      </form></div><div class="table"><table><thead><tr>
      <th>Клиент</th><th>Устройств</th><th>Скачано / отправлено</th><th>Ссылка подключения</th><th>Действия</th>
      </tr></thead><tbody>{''.join(records)}</tbody></table></div></section>
      <p class="caption muted">Трафик текущих клиентов с момента запуска Hysteria 2.</p>
      <p id="copy-status" class="caption" role="status"></p></main></body></html>"""


def settings_page(settings, options, status, csrf, base):
    labels = {"up": "Отправка клиента, Мбит/с", "down": "Скачивание клиентом, Мбит/с",
              "udp_idle": "Тайм-аут UDP, с", "quic_idle": "Тайм-аут QUIC, с",
              "streams": "Входящих QUIC-потоков на соединение"}
    fields = "".join(
        f'<label>{labels[key]}<input name="{key}" type="number" min="{least}" max="{most}" '
        f'value="{options[key]}" required></label>'
        for key, (_, least, most) in FIELDS.items()
    )
    labels = {"udp": "Передавать UDP-трафик клиентов", "speed_test": "Разрешить встроенный speed test",
              "ignore_client_bandwidth": "Игнорировать лимиты скорости из профилей клиентов",
              "disable_pmtu": "Отключить определение MTU пути"}
    flags = "".join(
        f'<label><input type="checkbox" name="{key}" value="1" '
        f'{"checked" if options[key] else ""}>{text}</label>'
        for key, text in labels.items()
    )
    congestion = "".join(
        f'<option value="{value}" {"selected" if options["congestion"] == value else ""}>{value.upper()}</option>'
        for value in ("bbr", "reno")
    )
    notice = {"pending": "Настройки применяются. Обновите страницу через несколько секунд.",
              "applied": "Настройки применены.",
              "error": "Hysteria 2 не приняла параметры. Восстановлены предыдущие настройки.",
              "failed": "Не удалось восстановить службу. Проверьте журнал Hysteria 2."}.get(status, "")
    feedback = f'<p class="feedback" role="status">{notice}</p>' if notice else ""
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>Hysteria 2 · Настройки</title><link rel="stylesheet" href="{base}panel.css"></head>
      <body><main><header><div><h1>Настройки Hysteria 2</h1>
      <p class="muted">{settings['domain']} · UDP {settings['port']}</p></div>
      <a href="{base}">К клиентам</a></header>{feedback}
      <form class="clients settings-form" method="post" action="{base}settings">
      <input type="hidden" name="csrf" value="{csrf}">
      <div class="settings-grid"><label>Управление перегрузкой<select name="congestion">{congestion}</select></label>
      {fields}</div><div class="flags">{flags}</div>
      <p class="muted">Ноль снимает серверный лимит скорости. Применение настроек кратко переподключает клиентов.</p>
      <div><button class="primary" {"disabled" if status == "pending" else ""}>Применить настройки</button></div>
      </form></main></body></html>"""
