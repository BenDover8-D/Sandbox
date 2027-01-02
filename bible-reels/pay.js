// Единственное место, которое знает про доступ.
// Код доступа подписан ботом (bible-bot/codes.py), здесь подпись проверяется
// открытым ключом, поэтому всё работает без сервера и без интернета.
// Отключённые коды (возврат оплаты) бот выкладывает подписанным списком, приложение
// скачивает его целиком и ничего о себе не сообщает. Без интернета действует последний список.
// Ограничение: кодом можно поделиться.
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
async function open(token, kind) {
  try {
    const raw = bytes(token.trim()), body = raw.slice(64), text = new TextDecoder().decode(body);
    return text.startsWith(kind + ':') && await signed(raw.slice(0, 64), body) ? JSON.parse(text.slice(4)) : null;
  } catch { return null; }
}
/** Ссылка на оплату из бота: { u: адрес, p: цена, n: срок, b: бот } или null, если подпись чужая. */
export async function openLink(token) {
  const order = await open(token, 'pay');
  return order?.u?.startsWith('https://') ? order : null;
}
const serial = code => new DataView(bytes(code).buffer).getUint32(1);
const isOff = code => !!state.revoked?.ids.includes(serial(code));
/** Обновляет список отключённых кодов. true, если доступ только что закрылся. */
export async function sync() {
  if (TEST || !SHOP.revoked) return false;
  try {
    const r = await fetch(SHOP.revoked, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
    const list = r.ok && await open(await r.text(), 'rev');
    if (list && list.t >= (state.revoked?.t ?? 0)) { state.revoked = list; save(); }
  } catch { /* нет связи: остаётся прежний список */ }
  if (!state.pro?.code || !isOff(state.pro.code)) return false;
  state.pro = null; save();
  return true;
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
  const until = state.pro.code && await check(state.pro.code);
  state.pro = until && !isOff(state.pro.code) ? { code: state.pro.code, until } : null;
  save();
}
/** ok | bad | old | off */
export async function redeem(text) {
  // Можно вставить и код, и ссылку, и код с переносами строк.
  const code = text.replace(/\s/g, '').split('/').pop();
  const until = TEST ? null : await check(code);
  if (!until) return 'bad';
  if (until <= Date.now()) return 'old';
  await sync();
  if (isOff(code)) return 'off';
  if (!active() || until > state.pro.until) { state.pro = { code, until }; save(); }
  return 'ok';
}
export function startTest(planId) {
  if (!TEST) return;
  state.pro = { until: Date.now() + PLANS.find(p => p.id === planId).days * 864e5, test: true };
  save();
}
export function cancel() { state.pro = null; save(); }
