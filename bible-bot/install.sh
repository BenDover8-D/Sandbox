#!/bin/bash
# Установка и обновление бота на чистый сервер Ubuntu 24.04, без Docker. Запускать от root:
#   curl -fsSL <адрес этого файла> -o install.sh && OWNER_ID=<твой ID> bash install.sh
# Повторный запуск обновляет код, настройки и ключ не трогает.
set -euo pipefail
SRC=${SRC:-https://raw.githubusercontent.com/BenDover8-D/Sandbox/claude/confident-ptolemy-mp4z22/bible-bot}
APP=/opt/glas-bot DATA=/var/lib/glas-bot PUB=/var/lib/glas-public WWW=/srv/glas ENV=/etc/glas-bot.env
REPO=${REPO:-https://github.com/BenDover8-D/Sandbox.git} BRANCH=${BRANCH:-claude/confident-ptolemy-mp4z22}
say() { printf '\n== %s\n' "$*"; }
[ "$(id -u)" = 0 ] || { echo "Запусти от root"; exit 1; }

if [ ! -s "$ENV" ]; then
  [[ "${OWNER_ID:-}" =~ ^[0-9]+$ ]] || { echo "Не указан OWNER_ID"; exit 1; }
  while :; do
    printf 'Вставь НОВЫЙ токен бота и нажми Enter (на экране он не появится): '
    IFS= read -rs TOKEN </dev/tty; echo
    # Убираем служебные метки, которые терминал добавляет вокруг вставки
    TOKEN=$(printf %s "$TOKEN" | sed 's/\x1b\[20[01]~//g' | tr -cd 'A-Za-z0-9_:-')
    if ! [[ "$TOKEN" =~ ^[0-9]{8,}:[A-Za-z0-9_-]{35}$ ]]; then
      echo "Токен не целиком: получено символов ${#TOKEN}, нужно около 46. Сначала идут 8-10 цифр, потом двоеточие."
      continue
    fi
    # Адрес с токеном передаём через stdin, чтобы его не было в списке процессов
    if printf 'url = "https://api.telegram.org/bot%s/getMe"\n' "$TOKEN" | curl -fsS -m 20 -K - >/dev/null 2>&1; then break; fi
    echo "Telegram не принял токен. Проверь, что это новый токен, и вставь ещё раз."
  done
  (umask 077; printf 'BOT_TOKEN=%s\nOWNER_ID=%s\nSUPPORT=%s\nDATA_DIR=%s\n' "$TOKEN" "$OWNER_ID" "${SUPPORT:-}" "$DATA" >"$ENV")
  unset TOKEN; echo "Токен принят."
fi

if [ "$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)" -lt 1100 ] && [ -z "$(swapon --show --noheadings)" ]; then
  say "Добавляю файл подкачки"
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >>/etc/fstab
fi

say "Ставлю Python (пара минут)"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
apt-get -o DPkg::Lock::Timeout=600 -qq update
apt-get -o DPkg::Lock::Timeout=600 -qq -y install python3-venv ca-certificates curl git >/dev/null

say "Скачиваю бота"
id glas >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin glas
install -d -m 755 "$APP"; install -d -m 700 -o glas -g glas "$DATA"; install -d -m 755 -o glas -g glas "$PUB"
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
for f in bot.py codes.py lava.py tribute.py requirements.txt; do curl -fsSL --retry 3 "$SRC/$f" -o "$TMP/$f"; done
install -m 644 "$TMP"/* "$APP/"
[ -x "$APP/venv/bin/pip" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --no-cache-dir --disable-pip-version-check -r "$APP/requirements.txt"

say "Запускаю"
cat >/etc/systemd/system/glas-bot.service <<UNIT
[Unit]
Description=Glas bot
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
User=glas
WorkingDirectory=$APP
EnvironmentFile=$ENV
Environment=PUBLIC_DIR=$PUB PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ExecStart=$APP/venv/bin/python bot.py
Restart=always
RestartSec=10
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=$DATA $PUB

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable -q glas-bot
systemctl restart glas-bot
sleep 8
if systemctl is-active -q glas-bot && [ -s "$DATA/key.pem" ]; then
  # Веб-сервер раздаёт приложение и список отключённых кодов. Бот работает и без него.
  IP=$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')
  SITE=${SITE:-${IP//./-}.sslip.io}
  say "Настраиваю сайт: https://$SITE/"
  if apt-get -o DPkg::Lock::Timeout=600 -qq -y install caddy >/dev/null; then
    # Приложение берётся из репозитория и само обновляется раз в 10 минут
    install -d -m 755 -o glas -g glas "$WWW"
    cat >/usr/local/bin/glas-site-update <<UPDATE
#!/bin/bash
set -euo pipefail
cd $WWW
[ -d .git ] || { git init -q; git remote add origin $REPO; git sparse-checkout set bible-reels; }
git fetch -q --depth 1 origin $BRANCH
git reset -q --hard FETCH_HEAD
UPDATE
    chmod 755 /usr/local/bin/glas-site-update
    # Команда glas-tribute: вписать ключ Tribute и проверить, что всё подключилось
    { printf '#!/bin/bash\nENV=%q HOOK=%q\n' "$ENV" "https://$SITE/tribute"; cat <<'TRIBUTE'
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Запусти от root"; exit 1; }
while :; do
  printf 'Вставь API-ключ Tribute и нажми Enter (на экране он не появится): '
  IFS= read -rs KEY </dev/tty; echo
  KEY=$(printf %s "$KEY" | sed 's/\x1b\[20[01]~//g' | tr -cd 'A-Za-z0-9_.:-')
  [ -n "$KEY" ] || { echo "Пусто, попробуй ещё раз. Выйти: Ctrl+C"; continue; }
  CODE=$(printf 'header = "Api-Key: %s"\n' "$KEY" | curl -sS -m 20 -o /dev/null -w '%{http_code}' -K - 'https://tribute.tg/api/v1/products?size=1' || true)
  [ "$CODE" = 200 ] && break
  [ "$CODE" = 401 ] && echo "Tribute не принял ключ. Скопируй его ещё раз целиком." || { echo "Tribute ответил: $CODE. Попробуй позже или пришли скриншот."; exit 1; }
done
TMP=$(mktemp "$ENV.XXXXXX"); chmod 600 "$TMP"
{ grep -v '^TRIBUTE_API_KEY=' "$ENV" || true; printf 'TRIBUTE_API_KEY=%s\n' "$KEY"; } >"$TMP"
mv "$TMP" "$ENV"; unset KEY
systemctl restart glas-bot
for _ in $(seq 10); do sleep 2; [ "$(curl -s -m 5 "$HOOK" || true)" = ok ] && OK=1 && break; done
[ "${OK:-}" = 1 ] && printf '\nГОТОВО. Впиши в Tribute в поле Webhook URL:\n%s\n' "$HOOK" || echo "ВНИМАНИЕ: ключ сохранён, но адрес $HOOK не отвечает. Пришли скриншот."
TRIBUTE
    } >/usr/local/bin/glas-tribute
    chmod 755 /usr/local/bin/glas-tribute
    printf '[Unit]\nDescription=Glas site update\n[Service]\nType=oneshot\nUser=glas\nExecStart=/usr/local/bin/glas-site-update\n' >/etc/systemd/system/glas-site.service
    printf '[Unit]\nDescription=Glas site update timer\n[Timer]\nOnBootSec=2min\nOnUnitActiveSec=10min\n[Install]\nWantedBy=timers.target\n' >/etc/systemd/system/glas-site.timer
    runuser -u glas -- /usr/local/bin/glas-site-update || echo "Не удалось скачать приложение, таймер попробует снова."
    cat >/etc/caddy/Caddyfile <<CADDY
$SITE {
	encode gzip
	handle /revoked.txt {
		root * $PUB
		header Access-Control-Allow-Origin *
		header Cache-Control no-store
		file_server
	}
	handle /tribute* {
		reverse_proxy 127.0.0.1:8081
	}
	handle /tools/* {
		respond 404
	}
	handle {
		root * $WWW/bible-reels
		header Cache-Control no-cache
		file_server
	}
}
CADDY
    systemctl daemon-reload
    systemctl enable -q --now glas-site.timer
    systemctl enable -q caddy; systemctl restart caddy || true
    for _ in $(seq 15); do curl -fsS -m 5 "https://$SITE/revoked.txt" >/dev/null 2>&1 && curl -fsS -m 5 "https://$SITE/app.js" >/dev/null 2>&1 && OFF=1 && break; sleep 4; done
  fi
  # В РФ соединения с зарубежными серверами зависают после ~16 КБ, приложение с этого адреса там
  # не загружается. Поэтому ссылки бота ведут на основной адрес, а прежнюю настройку убираем.
  if grep -q '^APP_URL=.*sslip\.io' "$ENV"; then sed -i '/^APP_URL=.*sslip\.io/d' "$ENV"; systemctl restart glas-bot; fi
  [ "${OFF:-}" = 1 ] && echo "Сайт открыт: https://$SITE/  Отключение кодов работает." || echo "ВНИМАНИЕ: бот работает, а сайт и отключение кодов нет. Пришли скриншот."
  say "ГОТОВО: бот работает. Отправь ему в Telegram /start и /pubkey"
else
  say "Бот не запустился. Пришли эти строки:"
  journalctl -u glas-bot -n 20 --no-pager | sed -E 's/[0-9]{6,}:[A-Za-z0-9_-]{30,}/<токен>/g'
  exit 1
fi
