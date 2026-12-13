# Автодеплой GPRS club на VDS

Portal запускает тесты для PR и каждого push в main. Отдельный workflow Deploy VPS
запускается после успешного Portal для push в main этого репозитория. Он не
исполняет код из PR и не устанавливает self-hosted runner на общий VDS.
Сборка образов выполняется на VDS с помощью существующего deploy/vds update.
Устаревший коммит пропускается, если main уже изменился; непроверенный HEAD не
выкатывается. Для повторной попытки запустите повторно Portal для текущего main.

## Однократная настройка

На VDS под пользователем grayhex (существующий рабочий клон /opt/gprs-club):

```sh
cd /opt/gprs-club
git pull --ff-only origin main
umask 077
mkdir -p ~/.ssh
chmod 700 ~/.ssh
ssh-keygen -t ed25519 -N '' -C gprsclub-actions -f ~/.ssh/gprsclub-actions
printf 'restrict,command="/bin/bash /opt/gprs-club/deploy/autodeploy.sh" %s\n' \
  "$(cat ~/.ssh/gprsclub-actions.pub)" >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

Не повторяйте генерацию ключа поверх существующего. В GitHub Settings → Secrets
and variables → Actions → New repository secret добавьте:

- VPS_HOST: публичный IPv4 VDS (не URL, SSH порт 22).
- VPS_SSH_KEY: весь закрытый ключ из ~/.ssh/gprsclub-actions, включая строки BEGIN/END.
- VPS_KNOWN_HOSTS: строка с IPv4 и публичным SSH host key сервера.
  Получите её на VDS: `printf '%s %s\n' 'ВАШ_IP' "$(cat /etc/ssh/ssh_host_ed25519_key.pub)"`.
  Используйте тот же IP, что в VPS_HOST. Не отключайте проверку host key.

Закрытый ключ не отправляйте в чат, не коммитьте и не публикуйте в логах.
После сохранения секрета удалите его временную копию на VDS
(`rm ~/.ssh/gprsclub-actions`); публичный ключ и authorized_keys оставьте.
Ключ ограничен одной командой без PTY/проброса портов. Пользователь grayhex
уже имеет доступ к Docker, поэтому защищайте ветку main и секреты: Docker
предоставляет фактически привилегированный доступ к хосту. При компрометации
удалите соответствующую строку authorized_keys и секрет.

## Что происходит при обновлении

- Блокировка flock исключает два одновременных автодеплоя. Не запускайте ручной
  deploy/vds update или backup одновременно с ним.
- Проверяются чистота отслеживаемых файлов, ветка main и точный SHA после Portal.
- Сохраняются .env, тома и активные Compose-профили; Colabike, Beszel и Nginx
  не меняются.
- Перед пересборкой создаётся архив в ~/gprs-backups/auto. После успешной проверки
  остаются пять последних автоматических архивов. Ручные архивы не удаляются.
- Запускаются healthchecks, tests/vds_http.py и WSP, если gateway включён.
- Последний успешный SHA записывается в ~/.local/state/gprsclub/last-successful-sha.

При ошибке workflow красный; автоматический откат SQLite после миграции не
выполняется. Проверьте deploy/vds ps и deploy/vds logs --tail 50, используйте
инструкцию восстановления в [vds.md](vds.md). Отдельно сохраняйте копии вне VDS.
Проверки не зависят от публичного DNS/HTTPS.
