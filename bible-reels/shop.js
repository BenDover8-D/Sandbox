// Настройки продажи. Пока key пустой, в приложении работает тестовый доступ.
// Здесь только открытые данные: токенам и закрытому ключу тут не место.
export const SHOP = {
  key: 'BKnT5BfWVcPv2txfTjMHZ6Y5C2aP8W34MrEFNHoehyZp6bSYhKsq-2lU2Mcs1Qxm92IdMLJK0GNZtpZ-hah3b9M',   // открытый ключ, бот покажет его владельцу по команде /pubkey
  bot: 'https://t.me/glasbible_bot',   // ссылка на бота, например https://t.me/glas_bible_bot
  revoked: 'https://68-183-71-1.sslip.io/revoked.txt',  // список отключённых кодов с сервера бота, подписан тем же ключом
  card: '',  // отдельная страница оплаты рублями, если нужна. СБП через бота работает и без неё
};
