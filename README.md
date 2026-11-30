# SOC Lab Web — FastAPI / PostgreSQL / Nginx

Проект для изолированного стенда Kali Purple. Native systemd, Debian 13, без Docker. Сетевые настройки в отдельном этапе. Реальные учётные данные и CA private key не включены.

## 1. Архитектура

- VM-02 `web-server.lab.test` / 10.10.20.10: Nginx HTTPS 443 → Uvicorn 127.0.0.1:8000. Отдельный HTTP listener 8080 обслуживает **только** GET `/lab/probe`, не проксирует его в приложение.
- VM-03 `db-server.lab.test` / 10.10.40.10: PostgreSQL 5432/TLS, таблицы users, sessions.
- VM-04 Kali Purple: Suricata на DMZ, Elastic Agent Standalone, Elasticsearch/Kibana 8.19.26.
- Web/DB подключают собственные агенты по HTTPS, с отдельными API keys и публичным CA Elasticsearch. Не отключать TLS verification.

JWT HS256 содержит случайный `jti` и время окончания. В БД сохраняется SHA-256 всего JWT, идентификатор сессии, пользователь, срок действия и признак отзыва. При успешном входе старая предъявленная сессия отзывается, новая создаётся. Logout отзывает запись. Пароли Argon2id (`pwdlib`). Основные запросы SQLAlchemy параметризованы. Cookie HttpOnly/Secure/SameSite=Strict; POST требует совпадения Origin. Одно имя пользователя чувствительно к регистру, допустимы ASCII буквы, цифры, `_ . -` (1–64 символа).

## 2. DB Server (выполнить после назначения статического IP)

```bash
sudo apt update
sudo apt install postgresql postgresql-client rsyslog auditd
sudo systemctl enable --now postgresql rsyslog auditd
pg_lsclusters
```

Скопировать `sql/01-create-db.sql`, выполнить один раз `sudo -u postgres psql -f /path/01-create-db.sql` (интерактивные пароли; файл должен быть доступен postgres). Не использовать реальные персональные данные. Изменить `postgresql.conf`/`conf.d` по `deploy/postgresql-lab.conf`; версию и имя кластера брать из `pg_lsclusters`. Перед изменениями сделать резервную копию. Сохранить локальную peer-аутентификацию для администрирования, а `deploy/pg_hba-lab.conf` разместить **до** широких host-правил; убрать конфликтующие разрешения. При включении тренировочного модуля добавить его hostssl запись. Проверить каталог журналов (`postgres` может писать в `/var/log/postgresql`), затем перезапустить соответствующий кластер. Проверить формат логов относительно установленной версии интеграции PostgreSQL. Не включать log_statement=all в обычном режиме. Ошибки SQL могут содержать SQL-текст, поэтому только синтетические данные; параметры скрыты настройками конфигурации.

TLS: выпустить `db-server.crt` и `db-server.key` с DNS SAN `db-server.lab.test`, IP SAN 10.10.40.10 из имеющегося Lab CA. Установить в `/etc/postgresql/certs/` с владельцем postgres:postgres, ключ 0600, сертификат 0644, каталог 0750. Публичный Lab CA передать Web Server. Закрытый CA не переносить. Подключения приложения используют `sslmode=verify-full`.

## 3. Web Server

До сетевого этапа установить пакеты и подготовить файлы через NAT; не запускать намеренно уязвимый режим и слушатели с адресом DMZ, которого ещё нет. После подключения сетей проверить `/etc/hosts` или DNS: на Web `db-server.lab.test` → 10.10.40.10, на Kali Attacker `web-server.lab.test` → 10.10.20.10. Для локального браузера или Windows также использовать правильное разрешение имени. Временный NAT отключать перед экспериментами.

```bash
sudo apt update
sudo apt install -y python3 python3-venv nginx git curl rsyslog auditd unzip
sudo systemctl enable --now rsyslog auditd
sudo useradd --system --home-dir /opt/lab-app --shell /usr/sbin/nologin labapp
sudo install -d -m 0755 /opt/lab-app
# В распакованном каталоге проекта:
sudo cp -r app pyproject.toml /opt/lab-app/
sudo python3 -m venv /opt/lab-app/.venv
sudo /opt/lab-app/.venv/bin/pip install -r requirements.txt
```

Проект использует Poetry (`poetry install` в каталоге разработки; package-mode=false). Для системной установки используется venv и requirements.txt из распакованного архива. Файл pyproject описывает зависимости, а исходники запускаются из WorkingDirectory; не требуется устанавливать пакет приложения. После успешной установки сохраните `pip freeze`/poetry.lock для повторяемости (в архиве нет lock-файла).

Создание конфигурации:

```bash
sudo install -d -m 0750 -o root -g labapp /etc/lab-app
sudo install -d -m 0750 -o root -g labapp /etc/lab-app/certs
sudo install -m 0644 /path/to/lab-ca.crt /etc/lab-app/certs/lab-ca.crt
sudo install -m 0640 -o root -g labapp deploy/lab-app.env.example /etc/lab-app/lab-app.env
openssl rand -hex 32
sudoedit /etc/lab-app/lab-app.env
```

Вписать случайный JWT_SECRET и URL-encoded пароль БД. Для `DATABASE_URL` проще выбрать случайный пароль из безопасных URL-символов (например openssl rand -hex 24). `APP_ORIGIN` должен быть точно равен адресу браузера (без конечного `/`), иначе POST получит 403. Секреты не публиковать. Команды управления запускаются из `/opt/lab-app` с тем же env:

```bash
cd /opt/lab-app
sudo -u labapp /bin/bash -c 'set -a; source /etc/lab-app/lab-app.env; set +a; .venv/bin/python -m app.manage init-db'
sudo -u labapp /bin/bash -c 'set -a; source /etc/lab-app/lab-app.env; set +a; .venv/bin/python -m app.manage create-user lab_user'
```

Установить `deploy/lab-app.service` в `/etc/systemd/system/lab-app.service`, `deploy/logrotate-lab-app` в `/etc/logrotate.d/lab-app`, затем `sudo systemctl daemon-reload && sudo systemctl enable --now lab-app`. Проверка `curl http://127.0.0.1:8000/healthz`. При недоступной БД ответ 503. Проверить `sudo journalctl -u lab-app -n 30 --no-pager` и `sudo tail /var/log/lab-app/auth.json` (файл создаётся при старте). Не запускать несколько workers: лимитер 20/60s хранится в памяти процесса и сбрасывается при перезапуске.

Nginx: выпустить `web-server.crt` и `web-server.key` с DNS SAN `web-server.lab.test`, IP SAN 10.10.20.10, подписать Lab CA. Поместить в `/etc/nginx/certs` (ключ root 0600, cert 0644). Установить `deploy/lab-nginx.conf` в `/etc/nginx/conf.d/lab-nginx.conf`; отключить стандартный сайт `/etc/nginx/sites-enabled/default`, если это штатная ссылка. После назначения 10.10.20.10:

```bash
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx
sudo ss -lntp
```

Nginx должен слушать только DMZ 443 и 8080, Uvicorn — только localhost:8000. Nginx генерирует request ID, перезаписывает IP и Forwarded, Uvicorn не интерпретирует proxy headers. JSON access лог `/var/log/nginx/lab-access.json` содержит trace.id; Nginx-лог для стандартной интеграции сохраняет combined-подобный формат, без query string и Referer. В error log Nginx некоторые ошибки могут содержать URI: не передавать секреты в URL. `lab.run_id` — только метка, не механизм авторизации. На 8080 запрещены Cookie/Authorization, не использовать браузерную сессию для probe: cookies не изолированы по порту, но Secure cookie не отправляется по обычному HTTP (кроме особых localhost-случаев).

## 4. Опциональный учебный модуль

По требованиям есть противоречие: основная авторизация параметризована, но нужны намеренные уязвимости. Реализованы отдельные упражнения: `/training/search` (SQLi) и `/training/notes/{note_id}` (IDOR). По умолчанию не зарегистрированы. Используют только отдельную PostgreSQL БД с синтетическими объектами, отдельную SELECT-only роль, ограничение времени запросов; не имеют доступа к таблицам пользователей/сессий в `lab_db`. Это не полноценная песочница против действий злоумышленника: изоляция сети и PostgreSQL обязательна. Не ослаблять JWT и основной логин для DET-01/02. Перед включением убедиться в отключении NAT, отсутствии внешнего доступа и ACL. Выполнить `sql/02-training-db.sql` как postgres, разрешить только TLS с Web IP, заполнить TRAINING_DATABASE_URL и поставить LAB_VULNERABILITIES=1, перезапустить приложение. Модуль отображается в профиле. Не нужен для T-01–T-08. Никаких настоящих данных.

## 5. Elastic Agent

На Web Server и DB Server установить Elastic Agent 8.19.26 Standalone по уже отработанному сценарию. Политики `web-server-policy` (System, Nginx, Custom Logs Filestream), `db-server-policy` (System, PostgreSQL Logs; метрики опционально с отдельным мониторинговым пользователем). Для обеих политик namespace `lab` там, где это предусмотрено. Включить интеграции и их assets через Kibana перед экспортом. Не копировать готовый установленный агент с Kali Purple: идентификатор и ключ должны быть уникальны. Публичный Elasticsearch CA и ключи API индивидуальны (CA общий, API keys разные). В output использовать `https://kali-purple.lab.test:9200` после проверки SAN и маршрутизации, либо DNS-имя, соответствующее сертификату, с `verification_mode: full`. `localhost` удалённым агентам не подходит. Адрес назначения может быть DMZ/DATA адресом Kali Purple для каждого сегмента или MGMT при наличии маршрутов и ACL; DNS должен резолвиться в выбранный доступный адрес. Порт 9200 не открывать RED. Никаких Fleet Server/Docker.

Web: `/var/log/lab-app/auth.json` → `logs-labapp.auth-lab`, Nginx стандартный access/error → `logs-nginx.*-lab`, System → `logs-system.*`. Дополнительно JSON access log можно отправлять отдельным custom dataset `labapp.nginx` (поле timestamp обработать как UTC timestamp в pipeline; trace.id сохранится), probe log отдельно. На DB указывать реальные PostgreSQL пути. См. `detection/elastic-rules.md` и `ecs-mapping.json`.

## 6. Испытания

Выполнять в изолированном стенде с тестовой учётной записью. На Kali Attacker установить публичный Lab CA, затем проверить HTTPS без `-k`. Для curl POST добавить `-H 'Origin: https://web-server.lab.test'`; для маркировки `-H 'X-Lab-Run-Id: T-03'`. Пароль вводить через браузер, не сохранять в историю команд. Между сценариями дожидаться завершения соответствующего окна (DET-01 60 секунд, DET-02 5 минут; при необходимости отдельная пара IP/пользователь). В Discover искать `event.action`, `event.outcome`, `source.ip`, `user.name`, `lab.run_id`; идентификатор опыта не входит в условия детекта. Время систем должно быть синхронизировано.

| Тест | Действие | Ожидание |
|---|---|---|
| T-01 | Вход с правильным паролем, профиль, выход, повторный профиль | 200/200/200/401; success и logout; сессия отозвана |
| T-02 | 4 неправильных входа за 60 с, изолированное окно | 4 события failure, нет DET-01 |
| T-03 | 5 неправильных входов за 60 с, один IP/имя | 5 событий failure, DET-01 |
| T-04 | 5 неправильных и правильный вход в пределах 5 мин для той же пары | DET-02; DET-01 возможен |
| T-05 | `curl -H 'X-Lab-Test: course-ids-check' http://10.10.20.10:8080/lab/probe` | 200, SID 1000003, DET-03 в SIEM |
| T-06 | `curl http://10.10.20.10:8080/lab/probe` | 200, нет целевого SID/DET-03 |
| T-07 | В изолированной сети с разрешённым тестовым маршрутом сформировать 21+ начальных SYN за 60 с к Web с одного IP | SID 1000004, DET-04; ниже порога нет целевого alert |
| T-08 | С Kali Attacker проверить доступ к PostgreSQL и Kibana | соединения запрещены ACL; проверка счётчиков nftables |
| Extra | 21-й валидный POST за 60 с | 429 и access_denied/rate_limit, не user_login/failure |
| Extra | Остановить PostgreSQL на тестовый период, отправить корректно сформированный вход | 503 и service_error/unknown, не user_login/failure; затем восстановить БД |

Локально в разработке: `poetry install && poetry run pytest -q` (тесты HTTP на SQLite, не заменяют PostgreSQL/TLS). Сначала запускать `python -m compileall app tests`, затем тесты, `nginx -t`, `suricata -T`. Действительные результаты фиксировать скриншотами и исходными событиями; не считать ожидаемые результаты выполненными до испытаний.
