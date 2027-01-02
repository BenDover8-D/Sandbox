# Бот подписки «Глас»

Принимает звёзды Telegram и сразу выдаёт код доступа к приложению `bible-reels`. Код подписан, приложение проверяет его без сервера.

## Запуск

1. Создай **нового** бота в [@BotFather](https://t.me/BotFather), получи токен.
2. `cp .env.example .env` и заполни. Токен никому не показывай и не отправляй в репозиторий.
3. На сервере с Docker:

```bash
docker build -t glas-bot .
docker run -d --name glas-bot --restart unless-stopped --env-file .env -v glas-data:/bot/data glas-bot
```

4. Напиши боту `/pubkey` и вставь ключ в `bible-reels/shop.js` (поле `key`), туда же ссылку на бота (`bot`). Увеличь номер `SHELL` в `bible-reels/sw.js`.

Сделай копию `data/key.pem` и `data/orders.db` в надёжном месте: без ключа новые коды не подойдут к приложению. GitHub Actions для постоянной работы бота не годится.

## Команды

Покупатель: `/start`, `/mycode`, `/paysupport`, `/terms`.
Владелец: `/code month` или `/code year` (код для оплаты рублями), `/refund 12`, `/stats`, `/pubkey`.

## Ограничения

- Внутри бота цифровые товары можно продавать только за звёзды (Bot Developer Terms, п. 6.2). Рублёвая оплата вынесена на страницу подписки приложения: поле `card` в `shop.js`.
- Выданный код нельзя отозвать до конца срока, даже после возврата звёзд.

Тесты: `python -m unittest`
