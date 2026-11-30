# SOC Lab Web — FastAPI / PostgreSQL / Nginx

Проект для изолированного стенда Kali Purple. Native systemd, Debian 13, без Docker. Сетевые настройки в отдельном этапе. Реальные учётные данные и CA private key не включены.

## 1. Архитектура

- VM-02 `web-server.lab.test` / 10.10.20.10: Nginx HTTPS 443 → Uvicorn 127.0.0.1:8000. Отдельный HTTP listener 8080 обслуживает **только** GET `/lab/probe`, не проксирует его в приложение.
- VM-03 `db-server.lab.test` / 10.10.40.10: PostgreSQL 5432/TLS, таблицы users, sessions.
- VM-04 Kali Purple: Suricata на DMZ, Elastic Agent Standalone, Elasticsearch/Kibana 8.19.26.
- Web/DB подключают собственные агенты по HTTPS, с отдельными API keys и публичным CA Elasticsearch. Не отключать TLS verification.

JWT HS256 содержит случайный `jti` и время окончания. В БД сохраняется SHA-256 всего JWT, идентификатор сессии, пользователь, срок действия и признак отзыва. При успешном входе старая предъявленная сессия отзывается, новая создаётся. Logout отзывает запись. Пароли Argon2id (`pwdlib`). Основные запросы SQLAlchemy параметризованы. Cookie HttpOnly/Secure/SameSite=Strict; POST требует совпадения Origin. Одно имя пользователя чувствительно к регистру, допустимы ASCII буквы, цифры, `_ . -` (1–64 символа).

## 2. DB Server — Debian 13.8 (Trixie)

Целевая конфигурация: `db-server.lab.test`, статический адрес `10.10.40.10`, PostgreSQL 17 из штатного репозитория Debian Trixie. Команды ниже рассчитаны на чистую 64-битную установку Debian 13.8. До назначения статического адреса можно выполнить установку пакетов и подготовить файлы; включать прослушивание `10.10.40.10` и проверять удалённое TLS-подключение следует после настройки интерфейса и маршрутов.

### 2.1. Проверка ОС и установка пакетов

```bash
cat /etc/debian_version
. /etc/os-release
printf 'OS=%s %s (%s)\n' "$NAME" "$VERSION_ID" "$VERSION_CODENAME"
```

Ожидается Debian `13.8`, `VERSION_ID=13`, `VERSION_CODENAME=trixie`. Point release 13.8 не требует отдельного репозитория или закрепления версий: используем штатные репозитории Trixie и актуальные обновления безопасности.

```bash
sudo apt update
sudo apt full-upgrade -y
sudo apt install -y \
  postgresql postgresql-client postgresql-contrib \
  rsyslog auditd \
  ca-certificates openssl curl jq
```

В Debian 13 штатный пакет `postgresql` устанавливает поддерживаемую версию PostgreSQL 17. Проверить версию и имя кластера:

```bash
psql --version
pg_lsclusters
```

Для дальнейших команд ниже предполагается кластер `17/main`. Если `pg_lsclusters` показывает другое имя или версию, замените `17/main` в путях и командах на фактические значения.

```bash
sudo systemctl enable --now postgresql rsyslog auditd
sudo systemctl --no-pager --full status postgresql
```

### 2.2. Создание роли и базы данных приложения

Из корня распакованного проекта передать SQL-файл в доступное postgres место и выполнить его один раз:

```bash
sudo install -o postgres -g postgres -m 0640 \
  sql/01-create-db.sql /tmp/01-create-db.sql
sudo -u postgres psql -v ON_ERROR_STOP=1 -f /tmp/01-create-db.sql
sudo rm -f /tmp/01-create-db.sql
```

Команда `\password lab_app` внутри скрипта запросит пароль интерактивно. Сгенерируйте отдельный случайный пароль, сохраните его в менеджере паролей и используйте тот же пароль в `DATABASE_URL` на Web Server. Для удобного URL-кодирования пароль можно сгенерировать hex-строкой (`openssl rand -hex 24`): символы такой строки безопасны для URL.

Проверить созданную БД и роль:

```bash
sudo -u postgres psql -c '\du lab_app'
sudo -u postgres psql -c '\l lab_db'
```

### 2.3. Конфигурация PostgreSQL 17

Сначала убедиться, что используется ожидаемый кластер и сохранить исходные конфигурации:

```bash
sudo cp -a /etc/postgresql/17/main/postgresql.conf \
  /etc/postgresql/17/main/postgresql.conf.before-lab
sudo cp -a /etc/postgresql/17/main/pg_hba.conf \
  /etc/postgresql/17/main/pg_hba.conf.before-lab
```

Подготовить каталог дополнительных настроек (активный конфиг установим после назначения IP и копирования TLS-сертификатов):

```bash
sudo install -d -o postgres -g postgres -m 0750 \
  /etc/postgresql/17/main/conf.d
# Не устанавливайте 99-lab.conf до назначения 10.10.40.10
# и установки TLS-файлов: PostgreSQL не сможет запуститься,
# если listen_addresses или ssl_cert_file указывают на отсутствующий ресурс.
```

Проверить, подключается ли `conf.d` из основного `postgresql.conf`:

```bash
sudo grep -nE "^[[:space:]]*include_dir[[:space:]]*=[[:space:]]*'conf.d'" \
  /etc/postgresql/17/main/postgresql.conf
```

Если команда ничего не вывела, добавить директиву:

```bash
printf "\\ninclude_dir = 'conf.d'\\n" | \
  sudo tee -a /etc/postgresql/17/main/postgresql.conf
```

Файл `deploy/postgresql-lab.conf` задаёт `listen_addresses = 'localhost,10.10.40.10'`, TLS и журналирование. Не устанавливайте его в `conf.d` и не перезапускайте PostgreSQL до назначения `10.10.40.10` интерфейсу DB Server и установки сертификатов: иначе служба может не запуститься после перезагрузки, если адрес или TLS-файлы ещё отсутствуют.

### 2.4. Настройка pg_hba.conf

Файл `deploy/pg_hba-lab.conf` содержит разрешение для `lab_app` с Web Server по TLS и завершающие запреты для остальных удалённых подключений. Не заменяйте им весь штатный `pg_hba.conf`: локальные правила `peer` нужны для администрирования через Unix socket.

Установить отдельный файл правил:

```bash
sudo install -o root -g postgres -m 0640 \
  deploy/pg_hba-lab.conf \
  /etc/postgresql/17/main/pg_hba-lab.conf
```

Добавить include в конец штатного файла (один раз):

```bash
sudo grep -qF "include '/etc/postgresql/17/main/pg_hba-lab.conf'" \
  /etc/postgresql/17/main/pg_hba.conf || \
  printf "\\ninclude '/etc/postgresql/17/main/pg_hba-lab.conf'\\n" | \
  sudo tee -a /etc/postgresql/17/main/pg_hba.conf
```

Проверить порядок правил:

```bash
sudo grep -nE '^[[:space:]]*(local|host|hostssl|hostnossl|include)' \
  /etc/postgresql/17/main/pg_hba.conf
sudo cat /etc/postgresql/17/main/pg_hba-lab.conf
```

Убедиться, что до include нет более широкого правила, разрешающего удалённый доступ к `lab_db`. Включённые правила `pg_hba.conf` обрабатываются сверху вниз: первое совпавшее правило определяет результат.

### 2.5. Установка TLS-сертификата PostgreSQL

Сертификат `db-server.crt` должен быть подписан нашим Lab CA и содержать:

- DNS SAN: `db-server.lab.test` (желательно также `db-server`);
- IP SAN: `10.10.40.10`;
- закрытый ключ `db-server.key`.

Закрытый ключ Lab CA на DB Server не копировать. На DB Server передать только серверный сертификат и соответствующий ему закрытый ключ. После безопасной передачи файлов выполнить (замените `/path/to/` на фактический путь временного размещения файлов):

```bash
sudo install -d -o postgres -g postgres -m 0750 /etc/postgresql/certs
sudo install -o postgres -g postgres -m 0644 \
  /path/to/db-server.crt /etc/postgresql/certs/db-server.crt
sudo install -o postgres -g postgres -m 0600 \
  /path/to/db-server.key /etc/postgresql/certs/db-server.key
sudo -u postgres test -r /etc/postgresql/certs/db-server.crt
sudo -u postgres test -r /etc/postgresql/certs/db-server.key
```

`deploy/postgresql-lab.conf` уже указывает эти пути. Сертификат должен соответствовать имени `db-server.lab.test`, которое Web Server будет использовать в `DATABASE_URL` с `sslmode=verify-full`.

### 2.6. Запуск и проверка PostgreSQL

После назначения статического адреса `10.10.40.10` и установки сертификатов установить активную конфигурацию, затем перезапустить кластер:

```bash
ip -br address
sudo install -o root -g postgres -m 0640 \
  deploy/postgresql-lab.conf \
  /etc/postgresql/17/main/conf.d/99-lab.conf
sudo pg_ctlcluster 17 main restart
pg_lsclusters
sudo -u postgres psql -c 'SHOW server_version;'
sudo -u postgres psql -c 'SHOW listen_addresses;'
sudo -u postgres psql -c 'SHOW ssl;'
sudo ss -lntp | grep ':5432'
```

Ожидается PostgreSQL 17, `ssl=on` и прослушивание `localhost` вместе с `10.10.40.10:5432`. Если кластер не запускается, смотреть журнал:

```bash
sudo journalctl -u postgresql@17-main -n 100 --no-pager
sudo tail -n 100 /var/log/postgresql/postgresql-17-main.log
```

Удалённую проверку `sslmode=verify-full` выполнить с Web Server после настройки DNS или `/etc/hosts`, установки публичного Lab CA и разрешения соединения ACL:

```bash
psql "host=db-server.lab.test port=5432 dbname=lab_db user=lab_app sslmode=verify-full sslrootcert=/etc/lab-app/certs/lab-ca.crt"
```

Пароль будет запрошен интерактивно. Не использовать `sslmode=disable`, `sslmode=require` или `-k` как замену проверке имени и CA.

### 2.7. Журналирование PostgreSQL

Файл `deploy/postgresql-lab.conf` включает подключения/отключения, DDL, ошибки SQL и медленные запросы (от 1000 мс). Не включать `log_statement = 'all'` в обычном режиме: это может записывать чувствительные значения. Ошибки SQL могут включать текст запроса; использовать только синтетические данные.

Проверить активные параметры:

```bash
sudo -u postgres psql -c "SELECT name, setting, source FROM pg_settings WHERE name IN ('logging_collector','log_connections','log_disconnections','log_statement','log_min_duration_statement','log_parameter_max_length','log_parameter_max_length_on_error');"
sudo ls -lah /var/log/postgresql/
```

Проверить, что `rsyslog` и `auditd` запускаются автоматически:

```bash
systemctl is-enabled postgresql rsyslog auditd
systemctl is-active postgresql rsyslog auditd
```

---

## 3. Web Server — Debian 13.8 (Trixie)

Целевая конфигурация: `web-server.lab.test`, статический адрес `10.10.20.10`. Nginx принимает HTTPS на 443 и отдельный контрольный HTTP listener на 8080. Uvicorn доступен только на `127.0.0.1:8000`. PostgreSQL находится на `db-server.lab.test:5432` и доступен только по TLS.

Пакеты можно установить через временный NAT. Не включайте Nginx listener на `10.10.20.10` и не запускайте учебный уязвимый модуль до настройки изолированных сетевых сегментов и ACL.

### 3.1. Проверка Debian и установка системных пакетов

```bash
cat /etc/debian_version
. /etc/os-release
printf 'OS=%s %s (%s)\n' "$NAME" "$VERSION_ID" "$VERSION_CODENAME"
python3 --version
```

Для Debian 13 Trixie штатный `python3` — Python 3.13. Используем его и отдельное виртуальное окружение приложения. Не устанавливать Python-зависимости в системный интерпретатор через `sudo pip`: Debian применяет защиту externally-managed environment (PEP 668).

```bash
sudo apt update
sudo apt full-upgrade -y
sudo apt install -y \\
  python3 python3-venv python3-dev \\
  build-essential libpq-dev \\
  nginx git curl rsyslog auditd \\
  openssl ca-certificates unzip jq
sudo systemctl enable --now rsyslog auditd
```

Проверить версии и наличие venv:

```bash
python3 --version
python3 -m venv --help >/dev/null && echo 'venv: OK'
nginx -v
```

### 3.2. Создание системного пользователя и установка приложения

Выполнять из корня распакованного архива `kali-lab-web` (в нём должны быть каталоги `app`, `deploy`, `sql` и файл `requirements.txt`):

```bash
id labapp >/dev/null 2>&1 || \
  sudo useradd --system --home-dir /opt/lab-app \
    --shell /usr/sbin/nologin labapp
sudo install -d -o labapp -g labapp -m 0750 /opt/lab-app
sudo cp -a app requirements.txt /opt/lab-app/
sudo chown -R labapp:labapp /opt/lab-app
```

Создать venv от имени `labapp` и установить зависимости проекта:

```bash
sudo -u labapp python3 -m venv /opt/lab-app/.venv
sudo -u labapp /opt/lab-app/.venv/bin/python -m pip install --upgrade pip
sudo -u labapp /opt/lab-app/.venv/bin/python -m pip install \
  -r /opt/lab-app/requirements.txt
```

`requirements.txt` — production-зависимости. Poetry нужен для локальной разработки и запуска тестов; на Web Server Poetry устанавливать не требуется. Не копировать виртуальное окружение с Windows или другой Linux-машины: создать его непосредственно на Debian Trixie.

Проверить импорт и синтаксис:

```bash
sudo -u labapp /opt/lab-app/.venv/bin/python -m compileall -q /opt/lab-app/app
sudo -u labapp /opt/lab-app/.venv/bin/python -c \
  'import fastapi, sqlalchemy, psycopg, jwt; print("Python dependencies: OK")'
```

### 3.3. Конфигурация приложения и секретов

Создать каталог конфигурации и установить публичный Lab CA. Закрытый ключ CA на Web Server не переносить:

```bash
sudo install -d -o root -g labapp -m 0750 /etc/lab-app
sudo install -d -o root -g labapp -m 0750 /etc/lab-app/certs
sudo install -o root -g labapp -m 0644 \
  /path/to/lab-ca.crt /etc/lab-app/certs/lab-ca.crt
sudo install -o root -g labapp -m 0640 \
  deploy/lab-app.env.example /etc/lab-app/lab-app.env
```

Сгенерировать секреты (каждая команда выводит новое значение; не публиковать его и не помещать в Git):

```bash
openssl rand -hex 32   # JWT_SECRET, минимум 32 символа
openssl rand -hex 24   # пароль lab_app; hex безопасен для URL
```

Отредактировать EnvironmentFile:

```bash
sudoedit /etc/lab-app/lab-app.env
```

Указать:

- `DATABASE_URL` с паролем роли `lab_app`, адресом `db-server.lab.test` и параметрами `sslmode=verify-full&sslrootcert=/etc/lab-app/certs/lab-ca.crt`;
- `JWT_SECRET` — случайную hex-строку из первой команды;
- `APP_ORIGIN` — точный origin браузера, например `https://web-server.lab.test`, без завершающего `/`;
- `APP_LOG_PATH=/var/log/lab-app/auth.json`;
- `LAB_VULNERABILITIES=0`.

`deploy/lab-app.env.example` предназначен для systemd `EnvironmentFile`, а не для автоматической загрузки через `python-dotenv`. systemd передаёт переменные приложению при запуске службы. Для разовых команд ниже мы явно загружаем этот файл через Bash.

### 3.4. Проверка DNS/hosts и доступности DB

После настройки сетей обеспечить разрешение имён на Web Server. Временно, если DNS ещё не настроен, добавить записи в `/etc/hosts`:

```text
10.10.40.10 db-server.lab.test db-server
10.10.20.10 web-server.lab.test web-server
```

Проверить разрешение и маршрут:

```bash
getent hosts db-server.lab.test
ip route get 10.10.40.10
```

До настройки межсетевых правил не пытаться обходить отсутствие маршрута через NAT. Проверку PostgreSQL выполнять только после того, как DB Server слушает `10.10.40.10:5432` и разрешает TLS-подключение с `10.10.20.10`.

### 3.5. Инициализация схемы и создание тестового пользователя

Из-за того, что приложение использует `sslmode=verify-full`, к этому моменту должны быть готовы DNS/hosts, PostgreSQL TLS и CA-сертификат. Команды выполняются из каталога приложения, загружая тот же EnvironmentFile, который использует systemd:

```bash
cd /opt/lab-app
sudo -u labapp /bin/bash -c \
  'set -a; . /etc/lab-app/lab-app.env; set +a; cd /opt/lab-app; .venv/bin/python -m app.manage init-db'
sudo -u labapp /bin/bash -c \
  'set -a; . /etc/lab-app/lab-app.env; set +a; cd /opt/lab-app; .venv/bin/python -m app.manage create-user lab_user'
```

Вторая команда интерактивно запросит пароль тестовой учётной записи дважды. Использовать только синтетическую учётную запись и пароль.

### 3.6. Установка systemd unit и logrotate

```bash
sudo install -o root -g root -m 0644 \
  deploy/lab-app.service /etc/systemd/system/lab-app.service
sudo install -o root -g root -m 0644 \
  deploy/logrotate-lab-app /etc/logrotate.d/lab-app
sudo systemctl daemon-reload
```

Не запускать приложение до готовности PostgreSQL и DNS. После проверки соединения:

```bash
sudo systemctl enable --now lab-app
sudo systemctl --no-pager --full status lab-app
sudo journalctl -u lab-app -n 50 --no-pager
sudo tail -n 20 /var/log/lab-app/auth.json
```

Локальная проверка FastAPI:

```bash
curl -i http://127.0.0.1:8000/healthz
sudo ss -lntp | grep ':8000'
```

Ожидается, что Uvicorn слушает только `127.0.0.1:8000`. При недоступной БД `/healthz` возвращает HTTP 503. Не запускать несколько Uvicorn workers: текущий rate limiter хранится в памяти одного процесса.

### 3.7. TLS-сертификат и конфигурация Nginx

Сертификат `web-server.crt` должен быть подписан Lab CA и содержать DNS SAN `web-server.lab.test` (желательно `web-server`) и IP SAN `10.10.20.10`. Закрытый ключ переносить только на Web Server.

```bash
sudo install -d -o root -g root -m 0755 /etc/nginx/certs
sudo install -o root -g root -m 0644 \
  /path/to/web-server.crt /etc/nginx/certs/web-server.crt
sudo install -o root -g root -m 0600 \
  /path/to/web-server.key /etc/nginx/certs/web-server.key
sudo install -o root -g root -m 0644 \
  deploy/lab-nginx.conf /etc/nginx/conf.d/lab-nginx.conf
```

Конфигурация `deploy/lab-nginx.conf` привязывает listener к `10.10.20.10:443` и `10.10.20.10:8080`. До назначения статического адреса не запускать Nginx с этой конфигурацией. Отключить стандартный сайт Debian, если он включён:

```bash
if [ -L /etc/nginx/sites-enabled/default ]; then
  sudo unlink /etc/nginx/sites-enabled/default
fi
```

После назначения адреса `10.10.20.10` проверить и запустить:

```bash
ip -br address
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx
sudo ss -lntp | grep -E ':(443|8080)'
```

Ожидаем Nginx на DMZ-адресе `10.10.20.10:443` и `10.10.20.10:8080`, а Uvicorn только на `127.0.0.1:8000`. Контрольный listener 8080 обслуживает только GET `/lab/probe` и не проксирует запрос в FastAPI.

Проверить HTTPS с Web Server после установки CA в клиентский trust store либо явно указав CA:

```bash
curl --cacert /path/to/lab-ca.crt \
  --resolve web-server.lab.test:443:10.10.20.10 \
  https://web-server.lab.test/healthz
```

Проверить контрольную точку:

```bash
curl -i -H 'X-Lab-Test: course-ids-check' \
  http://10.10.20.10:8080/lab/probe
```

### 3.8. Журналы и службы Web Server

Основные журналы:

- FastAPI: `/var/log/lab-app/auth.json`;
- Nginx access: `/var/log/nginx/access.log`;
- Nginx JSON access: `/var/log/nginx/lab-access.json`;
- Nginx probe: `/var/log/nginx/lab-probe.json`;
- Nginx error: `/var/log/nginx/error.log`.

Проверить автозапуск:

```bash
systemctl is-enabled nginx lab-app rsyslog auditd
systemctl is-active nginx lab-app rsyslog auditd
```

После изменения приложения:

```bash
sudo systemctl restart lab-app
sudo journalctl -u lab-app -n 50 --no-pager
```

Не включать учебные уязвимости (`LAB_VULNERABILITIES=1`) до отключения временного NAT, настройки изолированных сегментов и ACL. Не использовать реальные учётные данные.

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

Локально в разработке: `poetry install && poetry run pytest -q` (тесты HTTP на SQLite, не заменяют PostgreSQL/TLS). На Debian 13 Trixie production-запуск выполняется через `/opt/lab-app/.venv`; системный Python 3.13 не изменять и не устанавливать в него пакеты через `sudo pip`. Сначала запускать `python -m compileall app tests`, затем тесты, `nginx -t`, `suricata -T`. Действительные результаты фиксировать скриншотами и исходными событиями; не считать ожидаемые результаты выполненными до испытаний.
