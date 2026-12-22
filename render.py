import json
import secrets
import time
import uuid
from urllib.parse import urlencode


def nginx(c, tls=True):
    d = c["domain"]
    action = "return 301 https://$host$request_uri;" if tls else "return 404;"
    conf = f"""server {{
    listen 80;
    listen [::]:80;
    server_name {' '.join(dict.fromkeys([d,c['panel_domain']]))};
    location ^~ /.well-known/acme-challenge/ {{ root /var/www/xad; }}
    location / {{ {action} }}
}}
"""
    if not tls:
        return conf
    cert = f"""server_name {d};
    ssl_certificate /etc/letsencrypt/live/{d}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{d}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;"""
    allow = f'allow {c["admin"]}; deny all;' if c["admin"] else ""
    panel_cert = cert.replace(d, c["panel_domain"])
    direct = "" if c["vpn"] else "listen 443 ssl http2; listen [::]:443 ssl http2;"
    return conf + f"""server {{
    {direct}
    listen 127.0.0.1:{c.get('site_port', 8443)} ssl http2;
    {cert}
    root /var/www/xad;
    error_page 404 /404.html;
    include /etc/nginx/tunkit-hy2/*.locations;
    location /api/ {{ default_type application/json; try_files $uri.json =404; }}
    location ~ ^/(docs|quickstart|weather|forecast|locations|status|changelog)$ {{ try_files /index.html =404; }}
    location / {{ try_files $uri $uri/ =404; }}
}}
server {{
    listen {c['port']} ssl;
    listen [::]:{c['port']} ssl;
    {panel_cert}
    {allow}
    access_log off;
    location / {{ return 404; }}
    location /{c['path']}/ {{
        proxy_pass http://127.0.0.1:20530;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }}
}}
"""


def share_address(domain, port=443):
    return [dict(forceTls="same", dest=domain, port=port, remark="")]


def inbound(c, private, public):
    uid, sid, domain = str(uuid.uuid4()), secrets.token_hex(8), c["domain"]
    fingerprint = c.get("fingerprint", "firefox")
    client = dict(id=uid, email=c["client"], enable=True, flow="xtls-rprx-vision",
                  totalGB=c["gb"] * 2**30, subId=secrets.token_hex(8), limitIp=0,
                  expiryTime=int((time.time()+86400*c["days"])*1000) if c["days"] else 0)
    target = f"127.0.0.1:{c.get('site_port', 8443)}"
    reality = dict(show=False, xver=0, target=target, dest=target, serverNames=[domain],
                   privateKey=private, shortIds=[sid],
                   settings=dict(publicKey=public, fingerprint=fingerprint, serverName=domain, spiderX="/"))
    stream = dict(network="tcp", security="reality", realitySettings=reality,
                  tcpSettings=dict(acceptProxyProtocol=False, header=dict(type="none")),
                  externalProxy=share_address(domain))
    payload = dict(enable=True, port=443, listen="", protocol="vless", remark="Xray AutoDeploy",
                   shareAddrStrategy="custom", shareAddr=domain,
                   up=0, down=0, total=0, expiryTime=0, sniffing='{"enabled":false}',
                   settings=json.dumps(dict(clients=[client], decryption="none", fallbacks=[])),
                   streamSettings=json.dumps(stream))
    params = dict(encryption="none", security="reality", type="tcp", flow=client["flow"],
                  sni=domain, fp=fingerprint, pbk=public, sid=sid)
    return payload, f"vless://{uid}@{domain}:443?{urlencode(params)}#{c['client']}"
