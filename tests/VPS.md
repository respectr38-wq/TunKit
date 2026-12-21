# Проверка на чистом VPS / Fresh VPS verification

Записывайте ОС, архитектуру, теги обоих релизов и результат. Уберите секреты из отчётов. Record OS, architecture, both release tags and outcomes without secrets.

- [ ] Снимок VPS и консоль провайдера / Snapshot and recovery console.
- [ ] Проверить A и AAAA, TCP 80 и 443 / Check DNS and provider ports.
- [ ] Проверить автоматический возврат на исходный нестандартный порт SSH через десять минут / Test ten-minute rollback to the original custom SSH port.
- [ ] Повторить смену и подтвердить вход из второго сеанса / Retry and confirm from the second session.
- [ ] Проверить вход после перезагрузки и закрытие старого порта / Reboot and check that the old port is closed and the new port works.
- [ ] Проверить HTTPS с другого устройства / Check external HTTPS with curl -fsS https://HOST/api/v1/health.
- [ ] Проверить панель с разрешённого и другого IP / Check access from allowed and denied IPs.
- [ ] Проверить UFW, Fail2ban, ping IPv4 и IPv6 / Check both IP families and fail2ban-client status sshd.
- [ ] Проверить продление / Run certbot renew --dry-run.
- [ ] Импортировать QR и проверить трафик Podkop / Import the link and verify router traffic.
- [ ] Заменить ядро, проверить версии и восстановить копию / Change core, verify versions and restore a backup.
- [ ] Разрешить исходный порт у провайдера и проверить удаление / Allow the original port at the provider and test uninstall.
