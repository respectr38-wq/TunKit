# Проверка на чистом VPS / Fresh VPS verification

Записывайте ОС, архитектуру, теги обоих релизов и результат. Уберите секреты из отчётов. Record OS, architecture, both release tags and outcomes without secrets.

- [ ] Снимок VPS и консоль провайдера / Snapshot and recovery console.
- [ ] Проверить A и AAAA, TCP 80 и 443 / Check DNS and provider ports.
- [ ] Установить с отдельным портом SSH, дождаться возврата на 22 / Install and test the five-minute timeout.
- [ ] Повторить смену и подтвердить вход из второго сеанса / Retry and confirm from the second session.
- [ ] Проверить вход после перезагрузки и закрытый 22 / Reboot and confirm SSH works and 22 is closed.
- [ ] Проверить HTTPS с другого устройства / Check external HTTPS with curl -fsS https://HOST/api/v1/health.
- [ ] Проверить панель с разрешённого и другого IP / Check access from allowed and denied IPs.
- [ ] Проверить UFW, Fail2ban, ping IPv4 и IPv6 / Check both IP families and fail2ban-client status sshd.
- [ ] Проверить продление / Run certbot renew --dry-run.
- [ ] Импортировать QR и проверить трафик Podkop / Import the link and verify router traffic.
- [ ] Заменить ядро, проверить версии и восстановить копию / Change core, verify versions and restore a backup.
- [ ] Разрешить 22 у провайдера и проверить удаление / Allow 22 at provider and test uninstall.
