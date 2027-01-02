// Всё хранится только на устройстве, регистрации нет.
const KEY = 'glas.v1';
const blank = { likes: {}, saved: [], read: {}, plans: {}, last: null, zoom: 1, pro: null, revoked: null, daily: null, swiped: false, trial: false };
let s;
try { s = { ...blank, ...JSON.parse(localStorage.getItem(KEY)) }; } catch { s = { ...blank }; }

export const state = s;
export function save() {
  try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* приватный режим: живём без сохранения */ }
}
export const isSaved = k => s.saved.some(x => x.k === k);
/** Закладка: k = "книга:глава:стих[-стих]" */
export function toggleSaved(k, text) {
  const had = isSaved(k);
  if (had) s.saved = s.saved.filter(x => x.k !== k);
  else s.saved.unshift({ k, text });
  save();
  return !had;
}
