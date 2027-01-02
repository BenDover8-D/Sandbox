// Единственное место, которое знает про доступ.
// Код доступа подписан ботом (bible-bot/codes.py), здесь подпись проверяется
// открытым ключом, поэтому всё работает без сервера и без интернета.
// Ограничения: кодом можно поделиться, а выданный код нельзя отозвать до конца срока.
import { state, save } from './store.js';
import { SHOP } from './shop.js';

export const PLANS = [
  { id: 'year', price: 1490, name: 'Год', hint: 'около 124 ₽ в месяц', days: 365 },
  { id: 'month', price: 199, name: 'Месяц', hint: 'без автопродления', days: 30 },
];
export const TEST = !SHOP.key;
export const active = () => !!state.pro && !!state.pro.test === TEST && state.pro.until > Date.now();

const bytes = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
async function signed(sig, body) {
  const key = await crypto.subtle.importKey('raw', bytes(SHOP.key), { name: 'ECDSA', namedCurve: 'P-256' }, false, ['verify']);
  return crypto.subtle.verify({ name: 'ECDSA', hash: 'SHA-256' }, key, sig, body);
}
/** Ссылка на оплату из бота: { u: адрес, p: цена, n: срок, b: бот } или null, если подпись чужая. */
export async function openLink(token) {
  try {
    const raw = bytes(token), body = raw.slice(64), text = new TextDecoder().decode(body);
    if (!text.startsWith('pay:') || !await signed(raw.slice(0, 64), body)) return null;
    const order = JSON.parse(text.slice(4));
    return order.u.startsWith('https://') ? order : null;
  } catch { return null; }
}
/** Возвращает срок действия в мс или null, если код поддельный. */
async function check(code) {
  try {
    const raw = bytes(code); if (raw.length !== 71 || raw[0] !== 1) return null;
    return await signed(raw.slice(7), raw.slice(0, 7)) ? ((raw[5] << 8 | raw[6]) + 1) * 864e5 : null;
  } catch { return null; }
}
/** При запуске перепроверяем сохранённый код: дату в хранилище легко поправить руками. */
export async function init() {
  if (TEST || !state.pro) return;
  const until = state.pro.code ? await check(state.pro.code) : null;
  state.pro = until ? { code: state.pro.code, until } : null;
  save();
}
/** ok | bad | old */
export async function redeem(text) {
  // Можно вставить и код, и ссылку, и код с переносами строк.
  const code = text.replace(/\s/g, '').split('/').pop();
  const until = TEST ? null : await check(code);
  if (!until) return 'bad';
  if (until <= Date.now()) return 'old';
  if (!active() || until > state.pro.until) { state.pro = { code, until }; save(); }
  return 'ok';
}
export function startTest(planId) {
  if (!TEST) return;
  state.pro = { until: Date.now() + PLANS.find(p => p.id === planId).days * 864e5, test: true };
  save();
}
export function cancel() { state.pro = null; save(); }
