# Настройка сети лабораторного стенда Kali Purple

Платформа: Windows 11, Oracle VirtualBox 7.2.22, Kali Linux, Kali Purple, Debian 13.8 (Web Server и DB Server). Инструкция по воспроизведению уже настроенной топологии. Команды выполнять на указанной ВМ; сетевые изменения лучше выполнять из консоли VirtualBox, а не через SSH.

## 1. Топология и адресация

| Сегмент | Режим VirtualBox | Подсеть |
|---|---|---|
| LAB-RED | Internal Network | 10.10.10.0/24 |
| LAB-DMZ | Internal Network | 10.10.20.0/24 |
| LAB-DATA | Internal Network | 10.10.40.0/24 |
| MGMT-BRIDGE | Bridged Adapter | 192.168.0.0/24 |

```text
Kali Linux (10.10.10.10)
        | LAB-RED
        | eth0: 10.10.10.1
    Kali Purple
        | eth2: 10.10.20.1       | eth3: 10.10.40.1
        | LAB-DMZ                | LAB-DATA
 Web Server (10.10.20.10)    DB Server (10.10.40.10)

Все четыре ВМ дополнительно подключены мостом к физической LAN.
Шлюз LAN: 192.168.0.1. Интернет — через мост, не через Kali Purple.
```

| ВМ | Adapter 1 | Adapter 2 | Adapter 3 | Adapter 4 |
|---|---|---|---|---|
| Kali Purple | Internal LAB-RED | Bridged | Internal LAB-DMZ | Internal LAB-DATA |
| Kali Linux | Bridged | Internal LAB-RED | — | — |
| Web Server | Bridged | Internal LAB-DMZ | — | — |
| DB Server | Bridged | Internal LAB-DATA | — | — |

| ВМ | Интерфейс | IPv4 | Метод |
|---|---|---|---|
| Kali Purple | eth0 | 10.10.10.1/24 | static |
| Kali Purple | eth1 | 192.168.0.204/24 | DHCP |
| Kali Purple | eth2 | 10.10.20.1/24 | static |
| Kali Purple | eth3 | 10.10.40.1/24 | static |
| Kali Linux | eth0 | 192.168.0.233/24 | DHCP |
| Kali Linux | eth1 | 10.10.10.10/24 | static |
| Web Server | enp0s3 | 192.168.0.108/24 | DHCP |
| Web Server | enp0s8 | 10.10.20.10/24 | static |
| DB Server | enp0s3 | 192.168.0.210/24 | DHCP |
| DB Server | enp0s8 | 10.10.40.10/24 | static |

Адреса моста — наблюдавшиеся DHCP-адреса, а не гарантированные статические назначения. Для внутренних интерфейсов default gateway не задаётся. Firewall, NAT и Host-only не настраиваются в текущей работе. Мост и IP forwarding означают, что стенд НЕ полностью изолирован: перед включением учебных уязвимостей убрать внешнюю связность и проверить изоляцию.

## 2. VirtualBox на Windows

Выключить ВМ. В Settings → Network настроить адаптеры по таблице выше. Для Bridged выбрать физический интерфейс хоста, для Internal Network — точное имя сегмента. Cable Connected — включено. Неиспользуемые адаптеры отключить.

Эквивалент через PowerShell (имена ВМ и физического интерфейса подставить из вывода команд):

```powershell
$VBox = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
& $VBox list vms
& $VBox list bridgedifs
$Bridge = 'ИМЯ_ФИЗИЧЕСКОГО_ИНТЕРФЕЙСА'
$Purple = 'ИМЯ_ВМ_KALI_PURPLE'
$Kali = 'ИМЯ_ВМ_KALI_LINUX'
$Web = 'ИМЯ_ВМ_WEB_SERVER'
$DB = 'ИМЯ_ВМ_DB_SERVER'

& $VBox modifyvm $Purple --nic1 intnet --intnet1 LAB-RED --cableconnected1 on --nic2 bridged --bridgeadapter2 $Bridge --cableconnected2 on --nic3 intnet --intnet3 LAB-DMZ --cableconnected3 on --nic4 intnet --intnet4 LAB-DATA --cableconnected4 on
& $VBox modifyvm $Kali --nic1 bridged --bridgeadapter1 $Bridge --cableconnected1 on --nic2 intnet --intnet2 LAB-RED --cableconnected2 on --nic3 none --nic4 none
& $VBox modifyvm $Web --nic1 bridged --bridgeadapter1 $Bridge --cableconnected1 on --nic2 intnet --intnet2 LAB-DMZ --cableconnected2 on --nic3 none --nic4 none
& $VBox modifyvm $DB --nic1 bridged --bridgeadapter1 $Bridge --cableconnected1 on --nic2 intnet --intnet2 LAB-DATA --cableconnected2 on --nic3 none --nic4 none
& $VBox showvminfo $Purple
```

CLI-блок — дополнительный вариант воспроизведения настроек, не ранее проверенный вывод команд. При необходимости проверить синтаксис локальной версией `VBoxManage modifyvm --help`.

## 3. Kali Purple — центральный маршрутизатор

```bash
ip -br addr
nmcli device status
nmcli -f NAME,DEVICE,AUTOCONNECT connection show
sudo systemctl enable --now NetworkManager
```

Для чистой установки создать профили (если уже существуют, использовать `nmcli connection modify`, не создавать дубликаты). Отключить автоподключение конфликтующих старых профилей командой `sudo nmcli connection modify "ИМЯ_СТАРОГО_ПРОФИЛЯ" connection.autoconnect no`.

```bash
sudo nmcli connection add type ethernet ifname eth1 con-name MGMT-BRIDGE \
    ipv4.method auto ipv4.never-default no ipv6.method auto connection.autoconnect yes
sudo nmcli connection add type ethernet ifname eth0 con-name LAB-RED \
    ipv4.method manual ipv4.addresses 10.10.10.1/24 \
    ipv4.never-default yes ipv6.method disabled connection.autoconnect yes
sudo nmcli connection add type ethernet ifname eth2 con-name LAB-DMZ \
    ipv4.method manual ipv4.addresses 10.10.20.1/24 \
    ipv4.never-default yes ipv6.method disabled connection.autoconnect yes
sudo nmcli connection add type ethernet ifname eth3 con-name LAB-DATA \
    ipv4.method manual ipv4.addresses 10.10.40.1/24 \
    ipv4.never-default yes ipv6.method disabled connection.autoconnect yes

sudo nmcli connection up MGMT-BRIDGE
sudo nmcli connection up LAB-RED
sudo nmcli connection up LAB-DMZ
sudo nmcli connection up LAB-DATA
```

Постоянно включить IPv4 forwarding:

```bash
printf 'net.ipv4.ip_forward=1\n' | sudo tee /etc/sysctl.d/99-lab-router.conf
sudo sysctl --system
sysctl net.ipv4.ip_forward
ip -br addr
ip route
```

Ожидаемые маршруты (без дополнительных полей ядра):

```text
default via 192.168.0.1 dev eth1
10.10.10.0/24 dev eth0
10.10.20.0/24 dev eth2
10.10.40.0/24 dev eth3
192.168.0.0/24 dev eth1
```

## 4. Kali Linux — LAB-RED

```bash
nmcli device status
nmcli -f NAME,DEVICE,AUTOCONNECT connection show
```

В текущем стенде `Wired connection 1` соответствует eth0, `Wired connection 2` — eth1. Если имена отличаются, использовать фактические профили.

```bash
sudo nmcli connection modify 'Wired connection 1' \
    ipv4.method auto ipv4.never-default no connection.autoconnect yes
sudo nmcli connection modify 'Wired connection 2' \
    ipv4.method manual ipv4.addresses 10.10.10.10/24 \
    ipv4.gateway '' ipv4.never-default yes ipv6.method disabled \
    connection.autoconnect yes \
    ipv4.routes '10.10.20.0/24 10.10.10.1,10.10.40.0/24 10.10.10.1'
sudo nmcli connection up 'Wired connection 1'
sudo nmcli connection up 'Wired connection 2'
ip -br addr
ip route
```

Маршруты сохранены в профиле NetworkManager. Если профиля eth1 нет, сначала создать: `sudo nmcli connection add type ethernet ifname eth1 con-name 'Wired connection 2'`.

## 5. Web Server — LAB-DMZ (Debian, ifupdown)

```bash
ip -br addr
systemctl is-active networking
sudo cp -a /etc/network/interfaces /etc/network/interfaces.bak
sudo nano /etc/network/interfaces
```

Итоговое содержимое для двух интерфейсов (не дублировать секции в interfaces.d):

```ini
source /etc/network/interfaces.d/*

auto lo
iface lo inet loopback

allow-hotplug enp0s3
iface enp0s3 inet dhcp

auto enp0s8
iface enp0s8 inet static
    address 10.10.20.10
    netmask 255.255.255.0
    up ip route replace 10.10.10.0/24 via 10.10.20.1 dev enp0s8
    up ip route replace 10.10.40.0/24 via 10.10.20.1 dev enp0s8
```

Применить из консоли VirtualBox (может временно прервать сеть):

```bash
sudo ifdown enp0s8 && sudo ifup enp0s8
# Если интерфейс ещё не был поднят, выполнить sudo ifup enp0s8 отдельно.
ip -br addr
ip route
```

Если интерфейс уже имеет нужный IP, маршруты можно применить без его отключения:

```bash
sudo ip route replace 10.10.10.0/24 via 10.10.20.1 dev enp0s8
sudo ip route replace 10.10.40.0/24 via 10.10.20.1 dev enp0s8
```

## 6. DB Server — LAB-DATA (Debian, ifupdown)

```bash
ip -br addr
systemctl is-active networking
sudo cp -a /etc/network/interfaces /etc/network/interfaces.bak
sudo nano /etc/network/interfaces
```

```ini
source /etc/network/interfaces.d/*

auto lo
iface lo inet loopback

allow-hotplug enp0s3
iface enp0s3 inet dhcp

auto enp0s8
iface enp0s8 inet static
    address 10.10.40.10
    netmask 255.255.255.0
    up ip route replace 10.10.10.0/24 via 10.10.40.1 dev enp0s8
    up ip route replace 10.10.20.0/24 via 10.10.40.1 dev enp0s8
```

```bash
sudo ifdown enp0s8 && sudo ifup enp0s8
# Если интерфейс ещё не поднят, выполнить sudo ifup enp0s8 отдельно.
ip -br addr
ip route
```

Для немедленного применения маршрутов при уже настроенном IP:

```bash
sudo ip route replace 10.10.10.0/24 via 10.10.40.1 dev enp0s8
sudo ip route replace 10.10.20.0/24 via 10.10.40.1 dev enp0s8
```

## 7. Локальное разрешение имён (/etc/hosts)

На Web Server выполнить `sudo nano /etc/hosts` и добавить/обновить записи:

```text
10.10.40.10 db-server.lab.test db-server
10.10.20.1 kali-purple
```

На DB Server:

```text
10.10.40.1 kali-purple
10.10.20.10 web-server.lab.test web-server
```

На Kali Linux при необходимости:

```text
10.10.20.10 web-server.lab.test web-server
10.10.40.10 db-server.lab.test db-server
10.10.10.1 kali-purple
```

Не удалять localhost и существующие записи собственного hostname без необходимости. Не дублировать имена с разными IP. Проверять `getent ahostsv4 kali-purple` и `getent ahostsv4 web-server.lab.test` на тех машинах, где соответствующая запись внесена.

Запись `kali-purple` на Web/DB нужна для будущих Elastic Agent: действующий сертификат Elasticsearch содержит DNS SAN `kali-purple`, но не новые лабораторные IP. Это запланированная настройка, её выполнение пока не подтверждено. Публичный CA Elasticsearch (`/etc/elasticsearch/certs/http_ca.crt`) отличается от Lab CA.

## 8. Проверки связности и маршрутов

На каждой ВМ:

```bash
ip -br addr
ip route
ping -c 4 192.168.0.1
ping -c 4 1.1.1.1
getent ahostsv4 deb.debian.org
```

На Kali Purple:

```bash
sysctl net.ipv4.ip_forward
ping -I eth0 -c 4 10.10.10.10
ping -I eth2 -c 4 10.10.20.10
ping -I eth3 -c 4 10.10.40.10
```

На Kali Linux:

```bash
ping -c 4 10.10.10.1
ping -c 4 10.10.20.10
ping -c 4 10.10.40.10
ip route get 10.10.20.10
ip route get 10.10.40.10
```

На Web Server:

```bash
ping -c 4 10.10.20.1
ping -c 4 10.10.10.10
ping -c 4 10.10.40.10
ip route get 10.10.40.10
nc -nvz 10.10.40.10 5432
nc -nvz 10.10.20.1 9200
```

На DB Server:

```bash
ping -c 4 10.10.40.1
ping -c 4 10.10.10.10
ping -c 4 10.10.20.10
ip route get 10.10.20.10
nc -nvz 10.10.40.1 9200
```

Межсегментные маршруты должны идти через соответствующий внутренний IP Kali Purple, а не через мост. TCP-проверки работают при запущенных соответствующих сервисах; открытый порт сам по себе не подтверждает TLS.

## 9. Проверка сервисов и сетевых привязок

| Сервис | Адрес | Примечание |
|---|---|---|
| Nginx HTTPS | 10.10.20.10:443 | Основной адрес |
| Nginx HTTPS | 192.168.0.108:443 | Временный мост |
| Nginx IDS probe | 10.10.20.10:8080 | Только контрольный HTTP-запрос |
| Uvicorn | 127.0.0.1:8000 | Только локально на Web Server |
| PostgreSQL | 10.10.40.10:5432 | TLS, доступ приложения |
| Elasticsearch | *:9200 | Сейчас все интерфейсы; необходимо учитывать доступ из LAN |
| Kibana | 192.168.0.204:5601 | Мост, DHCP |

На Web Server:

```bash
sudo ss -lntp | grep -E ':(443|8000|8080)\b'
curl -i http://127.0.0.1:8000/healthz
sudo curl --cacert /etc/lab-app/certs/ca.crt https://10.10.20.10/healthz
sudo curl --cacert /etc/lab-app/certs/ca.crt https://192.168.0.108/healthz
sudo -u labapp -H psql 'host=db-server.lab.test port=5432 dbname=lab_db user=lab_app sslmode=verify-full sslrootcert=/etc/lab-app/certs/ca.crt' -W
```

На Kali Linux (после передачи публичного Lab CA в ~/lab-ca.crt):

```bash
curl --cacert ~/lab-ca.crt https://10.10.20.10/healthz
curl -i -H 'X-Lab-Test: course-ids-check' http://10.10.20.10:8080/lab/probe
```

На Windows:

```powershell
Test-NetConnection 192.168.0.108 -Port 443
curl.exe --ssl-revoke-best-effort https://192.168.0.108/healthz
```

Последняя команда предполагает ранее установленный публичный Lab CA и учитывает отсутствие инфраструктуры отзыва. Не отключать проверку сертификатов глобально. Windows не имеет прямого маршрута к внутренним сетям по данной схеме; специально не добавляем его.

## 10. Автозапуск Nginx после перезагрузки — проверенное исправление

На Web Server Nginx ранее падал с `bind() to 192.168.0.108:443 failed (99: Cannot assign requested address)`, потому что DHCP ещё не назначил адрес. Исправление проверено после перезагрузки: третья попытка запуска завершилась успешно.

```bash
sudo systemctl enable ifupdown-wait-online.service
sudo mkdir -p /etc/systemd/system/nginx.service.d
sudo tee /etc/systemd/system/nginx.service.d/override.conf >/dev/null <<'CONF'
[Unit]
Wants=network-online.target
After=network-online.target

[Service]
Restart=on-failure
RestartSec=5s
CONF
sudo systemctl daemon-reload
sudo systemctl reset-failed nginx
sudo systemctl enable nginx lab-app
sudo nginx -t && sudo systemctl restart nginx
sudo systemctl show nginx -p Restart -p RestartUSec -p DropInPaths
```

`ifupdown-wait-online` в данном случае не дождался конкретного DHCP-адреса; сработали автоматические повторные запуски. Если DHCP изменит адрес, это исправление не поможет: потребуется актуализировать привязку Nginx, SAN сертификата и APP_ORIGIN либо зарезервировать адрес в DHCP. При удалении мостового доступа убрать соответствующую директиву `listen` и Origin, проверить конфигурацию и перезагрузить Nginx.

## 11. Проверка после перезагрузки всех ВМ

На каждой ВМ:

```bash
ip -br addr
ip route
timedatectl
```

На Debian:

```bash
systemctl is-active networking
```

На Kali Linux / Kali Purple:

```bash
nmcli device status
nmcli -f NAME,AUTOCONNECT,DEVICE connection show
```

На Kali Purple:

```bash
sysctl net.ipv4.ip_forward
systemctl is-active elasticsearch kibana
sudo ss -lntp | grep -E ':(9200|5601)\b'
```

На Web Server:

```bash
systemctl is-active nginx lab-app
sudo journalctl -b -u nginx --no-pager
sudo ss -lntp | grep -E ':(443|8000|8080)\b'
```

На DB Server:

```bash
sudo pg_lsclusters
sudo ss -lntp | grep ':5432'
```

Повторить межсегментные проверки из раздела 8. Все ВМ ранее переведены в UTC, NTP активирован и синхронизация подтверждена.

## 12. Границы инструкции

Сетевые адреса, маршрутизация и автоматическое восстановление Nginx подтверждены в ходе настройки. Команды для повторного развёртывания объединены из предыдущего Configure_network.md и последующих проверок; добавлены полные итоговые конфигурации и диагностические команды. Настройка Elastic Agent, выпуск сертификатов и конфигурация приложений целиком в этот файл не входят. Firewall не настраивается. Перед включением учебных уязвимостей необходимо отключить мостовые подключения и проверить отсутствие доступа к внешним сетям, включая маршрутизацию через Kali Purple.
