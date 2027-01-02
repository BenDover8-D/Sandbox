# Бот подписки «Глас»

Принимает звёзды Telegram и СБП (через lava.top), сам выдаёт код доступа к приложению `bible-reels`. Код подписан, приложение проверяет его без сервера.

## Запуск

1. Создай **нового** бота в [@BotFather](https://t.me/BotFather), получи токен.
2. На чистом сервере Ubuntu 24.04 от root (токен спросит сам; повторный запуск обновляет бота):

```bash
curl -fsSL https://raw.githubusercontent.com/BenDover8-D/Sandbox/claude/confident-ptolemy-mp4z22/bible-bot/install.sh -o install.sh && OWNER_ID=твой_ID bash install.sh
```

Настройки лежат в `/etc/glas-bot.env`, ключ и заказы в `/var/lib/glas-bot`. Журнал: `journalctl -u glas-bot -n 50`.

3. Вместо шага 2 можно через Docker: `cp .env.example .env`, заполни и запусти:

```bash
docker build -t glas-bot .
docker run -d --name glas-bot --restart unless-stopped --env-file .env -v glas-data:/bot/data glas-bot
```

4. Напиши боту `/pubkey` и вставь ключ в `bible-reels/shop.js` (поле `key`), туда же ссылку на бота (`bot`). Увеличь номер `SHELL` в `bible-reels/sw.js`.

Сделай копию `key.pem` и `orders.db` в надёжном месте: без ключа новые коды не подойдут к приложению. GitHub Actions для постоянной работы бота не годится.

## СБП через lava.top

1. Зарегистрируйся на lava.top, пройди проверку и создай два продукта с **разовой** оплатой: месяц и год, цены в рублях.
2. Создай ключ API в настройках интеграций.
3. Узнай номера предложений (`offers` → `id`):

```bash
curl -H "X-Api-Key: КЛЮЧ" https://gate.lava.top/api/v2/products
```

4. Заполни в `.env` поля `LAVA_API_KEY`, `LAVA_OFFER_MONTH`, `LAVA_OFFER_YEAR`, `RUB_MONTH`, `RUB_YEAR` и перезапусти бота.
5. Купи месяц сам и проверь весь путь, прежде чем пускать людей.

Как идёт оплата: бот создаёт платёж → кнопка ведёт на `bible-reels/pay.html` → оттуда на страницу lava.top → бот каждые 10 секунд спрашивает статус и присылает код. Вебхук и домен не нужны. `pay.html` открывает только ссылки с подписью бота, поэтому без `key` в `shop.js` она не работает.

Бот хранит почту покупателя в `data/orders.db`: её требует lava.top. Это персональные данные, добавь их в политику конфиденциальности.

## Команды

Покупатель: `/start`, `/mycode`, `/email`, `/paysupport`, `/terms`.
Владелец: `/refund 12`, `/reply ID текст`, `/stats`, `/pubkey`.

## Ограничения

- **Риск:** по правилам Telegram (Bot Developer Terms, п. 6.2) цифровые товары в ботах продаются только за звёзды. За кнопку СБП бота могут ограничить. Чтобы её убрать, очисти `LAVA_API_KEY`.
- `/refund` отключает код, но приложение узнаёт об этом, только когда выйдет в интернет. Список раздаёт Caddy с `<IP через дефисы>.sslip.io` (бесплатный адрес с HTTPS). Сменится сервер - поменяй `revoked` в `shop.js`.

Тесты: `python -m unittest`

## Сайт на своём сервере

`install.sh` ставит рядом с ботом Caddy и раздаёт приложение из `/srv/glas/bible-reels` по адресу `https://<IP через дефис>.sslip.io/`. Код обновляется из репозитория раз в 10 минут (`glas-site.timer`). Свой домен: `SITE=example.com bash install.sh` и добавить `APP_URL=https://example.com/` в `/etc/glas-bot.env`. Ссылки бота по умолчанию ведут на GitHub Pages: из РФ сайт на DigitalOcean не загружается (проверено 2 января 2027 года).

## Поддержка проекта

`/donate` (или `t.me/<бот>?start=donate`): любая сумма в звёздах, в ответ код подписки на срок по сумме (по цене месяца, от суммы за год по цене года). Вернуть и отключить код: `/refund <номер>`.

## Код вручную

В боте такой команды нет. Если код нужен спонсору, на сервере от root (365 замени на нужное число дней):

```bash
cd /opt/glas-bot && DATA_DIR=/var/lib/glas-bot runuser -u glas -- venv/bin/python -c "import bot,codes; n,u=bot.Store(bot.DATA/'orders.db').add(None,'gift',0,'',None,days=365); print('Код №',n); print(codes.make(codes.load_key(bot.DATA/'key.pem'),n,u))"
```

Отключить его: `/refund <номер>` в боте.

## Tribute (рубли, СБП)

1. В Tribute создай цифровые товары «Глас: месяц» и «Глас: год»: по словам «месяц», «год», «30 дней» и «365 дней» рядом с «Глас» бот узнаёт срок. Кнопки с ценой появятся в `/start` сами (кроме товаров на проверке и отклонённых).
2. Там же: Настройки → API Keys → создай ключ. На сервере запусти `glas-tribute` и вставь его.
3. Адрес, который покажет команда, впиши в Tribute в поле Webhook URL.

Покупка и пожертвование сразу дают код, возврат в Tribute его отключает. `/refund` для таких заказов только отключает код, деньги возвращаются в Tribute. Анонимный перевод кода не даёт. Ссылка на пожертвование: `TRIBUTE_DONATE`.
