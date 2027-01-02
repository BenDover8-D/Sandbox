import { scene, ink } from './scenes.js';
import { state, save, isSaved, toggleSaved } from './store.js';
import * as pay from './pay.js';
import { SHOP } from './shop.js';
import { faithsHtml } from './faiths.js';

// Есть только в приложении из магазина: голос, «Поделиться», уведомления (mobile/native.js).
const native = window.glasNative;

const $ = s => document.querySelector(s);
const esc = t => String(t).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const PS = 19;
const KATHISMAS = [[1, 8], [9, 16], [17, 23], [24, 31], [32, 36], [37, 45], [46, 54], [55, 63], [64, 69], [70, 76], [77, 84], [85, 90], [91, 100], [101, 104], [105, 108], [109, 117], [118, 118], [119, 133], [134, 142], [143, 150]];

const ICONS = {
  feed: '<rect x="6" y="3" width="12" height="18" rx="3"/><path d="M10 9l4 3-4 3z"/>',
  book: '<path d="M12 6q-4-3-9-2v14q5-1 9 2 4-3 9-2V4q-5-1-9 2zv14"/>',
  psalm: '<path d="M6 20Q3 9 9 4h1q0 5 2 7 2-2 2-7h1q6 5 3 16zM10 12v8M14 12v8"/>',
  me: '<path d="M6 3h12v18l-6-5-6 5z"/>',
  heart: '<path d="M12 20S3 14.500 3 8.500A4.500 4.500 0 0 1 12 7a4.500 4.500 0 0 1 9 1.500C21 14.500 12 20 12 20z"/>',
  save: '<path d="M6 3h12v18l-6-5-6 5z"/>',
  play: '<path d="M4 9v6h4l5 4V5L8 9zM16.500 9q2 3 0 6M19 6.500q4 5.500 0 11"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  share: '<path d="M12 15V3M8 7l4-4 4 4M5 12v8h14v-8"/>',
  back: '<path d="M15 5l-7 7 7 7"/>', next: '<path d="M9 5l7 7-7 7"/>', x: '<path d="M6 6l12 12M18 6L6 18"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  check: '<path d="M5 12l5 5 9-10"/>',
};
const icon = (n, fillable = '') => `<svg class="i ${fillable}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n]}</svg>`;

/* ---------- Данные ---------- */
const cache = {};
const load = path => cache[path] ??= fetch(path).then(r => {
  if (!r.ok) throw new Error(r.status);
  return r.json();
}).catch(e => { delete cache[path]; throw e; });
const book = n => load(`data/b/${n}.json`);
let index, feed;
const info = n => index.books.find(b => b.n === n);
const num = (b, c) => (c > (info(b).o ?? 999) ? `отдел ${c - 50}` : `${c}`); // у Еноха после 59-й главы счёт по отделам
const plain = t => t.replace(/[[\]]/g, '');
const range = (v, e) => (e > v ? `${v}–${e}` : `${v}`);
const title = (b, c) => (b === PS ? `Псалом ${c}` : `${info(b).t}, ${num(b, c)}`);
const refName = (b, c, v, e = v) => (b === PS ? `Псалом ${c}:${range(v, e)}` : `${info(b).t} ${num(b, c)}:${range(v, e)}`);
const key = (b, c, v, e = v) => `${b}:${c}:${v}${e > v ? '-' + e : ''}`;
const parseKey = k => { const [b, c, v] = k.split(':'); const [a, e = a] = v.split('-'); return [+b, +c, +a, +e]; };
const readUrl = (b, c, v, e = v) => `#/read/${b}/${c}${v ? '/' + v + (e > v ? '-' + e : '') : ''}`;

/* ---------- Мелочи интерфейса ---------- */
let toastTimer;
function toast(t, ms = 2200) {
  const el = $('#toast');
  el.textContent = t; el.classList.add('on');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove('on'), ms);
}
const sheet = $('#sheet');
function openSheet(html) { sheet.innerHTML = html; sheet.scrollTop = 0; if (!sheet.open) sheet.showModal(); }
sheet.addEventListener('click', e => { if (e.target === sheet || e.target.closest('a,[data-close]')) sheet.close(); });

async function share(text, name, hash) {
  const url = location.href.split('#')[0] + hash, body = `${text}\n${name}`;
  try {
    if (native) await native.share(body);
    else if (navigator.share) await navigator.share({ text: body, url });
    else { await navigator.clipboard.writeText(`${body}\n${url}`); toast('Скопировано'); }
  } catch (e) { if (e.name !== 'AbortError') toast('Не получилось поделиться'); }
}

/* ---------- Озвучка голосом устройства ---------- */
const speech = window.speechSynthesis;
speech?.getVoices(); // список голосов грузится не сразу, просим заранее
const player = new Audio(); // один на всё приложение: iPhone разрешает звук элементу, который включили нажатием
player.preload = 'none';
let run = 0, speaking = null, utter = null, watch;
function hush() {
  run++; clearTimeout(watch); utter = null;
  player.pause(); player.onended = player.onerror = player.ontimeupdate = null;
  if (native && speaking) native.hush();
  // cancel() вхолостую глушит следующий speak() на части телефонов.
  if (speech && (speech.speaking || speech.pending)) speech.cancel();
  if (speaking) { speaking.setAttribute('aria-pressed', 'false'); speaking.querySelector('svg').innerHTML = ICONS.play; speaking = null; }
}
function noSound(why) {
  hush();
  const ios = /iPhone|iPad|Macintosh/.test(navigator.userAgent);
  openSheet(`<h2>Голос не включился</h2><p>${ios
    ? 'Снимите беззвучный режим и прибавьте громкость. Русский голос можно загрузить в Настройках: Универсальный доступ → Устный контент → Голоса → Русский.'
    : 'Прибавьте громкость мультимедиа. Затем найдите в настройках телефона «Синтез речи», выберите Google или другой движок и загрузите русский язык.'}</p>
    ${native ? '' : `<p>Если приложение открыто внутри Telegram или другой программы, откройте ссылку в ${ios ? 'Safari' : 'Chrome'}.</p>`}<p class="note">Код причины: ${esc(why)}</p><button class="btn" data-close>Понятно</button>`);
}
async function sayNative(btn, parts, onPart) {
  speaking = btn; btn.setAttribute('aria-pressed', 'true'); btn.querySelector('svg').innerHTML = ICONS.stop;
  const my = run;
  try {
    if (!await native.hasRussian()) throw new Error('нет русского голоса');
    for (let i = 0; i < parts.length && my === run; i++) { onPart?.(i); await native.speak(plain(parts[i])); }
    if (my === run) hush();
  } catch (e) { if (my === run) noSound(e.message || 'ошибка голоса'); }
}
/** Узнать о беззвучном режиме сайт не может: iPhone этого не сообщает. Поэтому напоминаем при первом прослушивании. */
let auto = false; // человек включил звук в ленте: следующие карточки читаются сами
let hinted = false;
function quietHint() {
  if (hinted) return;
  hinted = true;
  toast(/iPhone|iPad|Macintosh/.test(navigator.userAgent) ? 'Не слышно? Выключите беззвучный режим и прибавьте громкость' : 'Не слышно? Прибавьте громкость мультимедиа', 6000);
}
let voiced = {}; // псалом -> начало каждого стиха в записи
const voicedReady = native ? null : fetch('audio/marks.json').then(r => r.json()).then(m => { voiced = m.p; }).catch(() => {});
/** Сколько псалмов уже записано: для предупреждений, чтобы число не расходилось с файлами. */
const voicedText = () => { const n = Object.keys(voiced).length; return n ? `Голосом автора озвучены ${n} из 151 псалма, остальные пока читает голос телефона.` : 'Голосом автора озвучены пока не все псалмы, остальные читает голос телефона.'; };
async function trialNotice() {
  await voicedReady;
  if (state.trial || SHOP.store || sheet.open || location.hash.startsWith('#/code')) return;
  openSheet(`<h2>Это пробная версия</h2><p>Приложение ещё дорабатывается, возможны ошибки. ${voicedText()} Новые записи будут появляться постепенно.</p>
    <button class="btn" data-close>Понятно</button>`);
  sheet.addEventListener('close', () => { state.trial = true; save(); }, { once: true });
}
/** Готовая запись: слышна и в беззвучном режиме, голос в телефоне не нужен. Не загрузилась - читает телефон. */
function playFile(btn, file, parts, onPart, byScroll) {
  speaking = btn; btn.setAttribute('aria-pressed', 'true'); btn.querySelector('svg').innerHTML = ICONS.stop;
  const my = run;
  let part = -1;
  const marks = onPart && voiced[file.slice(2)];
  const failed = () => {
    if (my !== run) return;
    hush();
    // Голос телефона iPhone запускает только по нажатию, поэтому при пролистывании честно говорим, что записи нет.
    if (byScroll) { auto = false; toast('Запись не загрузилась. Проверьте интернет', 4000); } else { toast('Запись не загрузилась, читает голос телефона', 4000); say(btn, parts, onPart); }
  };
  player.onended = () => { if (my === run) hush(); };
  player.onerror = failed;
  player.ontimeupdate = () => {
    clearTimeout(watch);
    if (my !== run || !marks) return;
    const now = marks.findLastIndex(t => t <= player.currentTime + 0.05);
    if (now >= 0 && now !== part) { part = now; onPart(now); }
  };
  watch = setTimeout(failed, 15000);
  quietHint();
  player.src = `audio/${file}.mp3`;
  player.play().catch(e => { if (e.name !== 'AbortError') failed(); });
}
function say(btn, parts, onPart, file, byScroll) {
  const same = speaking === btn, busy = !!speech && (speech.speaking || speech.pending);
  hush();
  if (same) return;
  if (native) return sayNative(btn, parts, onPart);
  if (file) return playFile(btn, file, parts, onPart, byScroll);
  if (!speech || !window.SpeechSynthesisUtterance) return noSound('нет поддержки в браузере');
  const voices = speech.getVoices(), voice = voices.find(v => /^ru/i.test(v.lang));
  if (voices.length && !voice) return noSound('нет русского голоса');
  // iPhone: играть, даже если включён беззвучный режим (где браузер это умеет).
  try { if (navigator.audioSession) navigator.audioSession.type = 'playback'; } catch { /* не критично */ }
  speaking = btn; btn.setAttribute('aria-pressed', 'true'); btn.querySelector('svg').innerHTML = ICONS.stop;
  const my = run;
  // Короткими кусками: длинные тексты браузеры обрывают.
  const next = i => {
    if (my !== run) return;
    if (i >= parts.length) return hush();
    onPart?.(i);
    const u = utter = new SpeechSynthesisUtterance(plain(parts[i])); // ссылка в utter: иначе её съест сборщик мусора
    u.lang = voice?.lang.replace('_', '-') || 'ru-RU'; u.rate = 0.9; if (voice) u.voice = voice;
    u.onstart = () => { if (my === run) clearTimeout(watch); };
    u.onend = () => next(i + 1);
    u.onerror = e => { if (my === run) noSound(e.error || 'ошибка голоса'); };
    clearTimeout(watch); watch = setTimeout(() => { if (my === run) noSound('телефон не ответил'); }, 5000);
    speech.speak(u);
    if (speech.paused) speech.resume();
  };
  // Первый запуск строго внутри нажатия (требование iPhone); после остановки даём паузу.
  if (busy) setTimeout(next, 150, 0); else next(0);
}

/* ---------- Лента ---------- */
const reel = $('#reel');
let topic = null, queue = [], shown = [];
function refill() {
  const pool = feed.cards.filter(c => topic === null || c.topic === topic);
  // Темы, которые человек отмечает сердцем, чаще попадают наверх.
  const weight = c => Math.random() ** (1 / (1 + Math.min(4, likesOf(c.topic)) * 0.5));
  queue = pool.map(c => [weight(c), c]).sort((a, b) => b[0] - a[0]).map(x => x[1]);
  if (queue.length > 1 && queue[0] === shown.at(-1)) queue.push(queue.shift());
}
const cardKey = c => key(c.b, c.c, c.v, c.e);
const likesOf = t => feed.cards.reduce((n, c) => n + (c.topic === t && state.likes[cardKey(c)] ? 1 : 0), 0);
const fontSize = n => (n < 90 ? 37 : n < 150 ? 32 : n < 215 ? 27.5 : n < 285 ? 24 : 21.5);

function cardHtml(c, i) {
  const k = cardKey(c), n = c.text.length;
  const act = (a, label, ic, on, fill) => `<button data-a="${a}" ${on === undefined ? '' : `aria-pressed="${!!on}"`}>${icon(ic, fill)}${label}</button>`;
  return `<article class="card" data-i="${i}" style="--c:${ink(c.scene)};--fs:min(${fontSize(n)}px,${(fontSize(n) / 6.7).toFixed(2)}dvh)">${scene(c.scene)}
    <blockquote class="verse"><p>${esc(c.text)}</p>${i === 0 && !state.swiped && n < 285 ? '<div class="hint" aria-hidden="true">Листайте дальше ↑</div>' : ''}</blockquote>
    <div class="foot"><div class="ref"><b>${esc(refName(c.b, c.c, c.v, c.e))}</b><span>${esc(feed.topics[c.topic])}</span>
      <a href="${readUrl(c.b, c.c, c.v, c.e)}">${c.b === PS ? 'Весь псалом' : 'Вся глава'}</a><button data-a="note">О стихе</button></div>
      <div class="rail">${act('like', 'Нравится', 'heart', state.likes[k], 'fillable')}${act('save', 'Сохранить', 'save', isSaved(k), 'fillable')}${act('say', 'Слушать', 'play', false)}${act('share', 'Отправить', 'share')}</div></div>
  </article>`;
}
function more(n = 5) {
  let html = '';
  while (n--) { if (!queue.length) refill(); const c = queue.shift(); html += cardHtml(c, shown.length); shown.push(c); }
  reel.insertAdjacentHTML('beforeend', html);
}
let lastPos = 0, autoTimer;
function sayCard(btn, c, byScroll) {
  say(btn, [c.text, refName(c.b, c.c, c.v, c.e).replace(/[:–]/g, ' ')], null, `c/${c.b}-${c.c}-${c.v}`, byScroll);
}
/** Ждём, пока лента остановится, чтобы при быстром пролистывании не читать каждую карточку. */
function sayNext() {
  clearTimeout(autoTimer);
  if (auto) autoTimer = setTimeout(() => {
    const el = reel.querySelector(`.card[data-i="${lastPos}"] [data-a=say]`);
    if (auto && el && !speaking && !$('#feed').hidden && !document.hidden) sayCard(el, shown[lastPos], true);
  }, 350);
}
function resetFeed() { hush(); shown = []; refill(); reel.innerHTML = ''; more(); reel.scrollTop = 0; lastPos = 0; sayNext(); }
function drawTopics() {
  $('#topics').innerHTML = [['Все', null], ...feed.topics.map((t, i) => [t, i])]
    .map(([t, i]) => `<button data-t="${i}" aria-pressed="${topic === i}">${esc(t)}</button>`).join('');
}
$('#topics').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b) return;
  topic = b.dataset.t === 'null' ? null : +b.dataset.t;
  for (const x of b.parentNode.children) x.setAttribute('aria-pressed', x === b);
  b.scrollIntoView({ inline: 'center', block: 'nearest' });
  resetFeed();
});
reel.addEventListener('scroll', () => {
  const h = reel.clientHeight; if (!h) return;
  if (reel.scrollTop + h * 3 > reel.scrollHeight) more();
  const pos = Math.round(reel.scrollTop / h);
  if (pos !== lastPos) { lastPos = pos; hush(); sayNext(); if (!state.swiped) { state.swiped = true; save(); } }
}, { passive: true });
reel.addEventListener('keydown', e => {
  const d = { ArrowDown: 1, PageDown: 1, ArrowUp: -1, PageUp: -1 }[e.key];
  if (d) { e.preventDefault(); reel.scrollTo({ top: (Math.round(reel.scrollTop / reel.clientHeight) + d) * reel.clientHeight, behavior: 'smooth' }); }
});
reel.addEventListener('click', e => {
  const btn = e.target.closest('[data-a]'); if (!btn) return;
  const c = shown[btn.closest('.card').dataset.i], k = cardKey(c), name = refName(c.b, c.c, c.v, c.e);
  const press = on => btn.setAttribute('aria-pressed', on);
  switch (btn.dataset.a) {
    case 'like':
      if (state.likes[k]) delete state.likes[k]; else { state.likes[k] = 1; toast(`Больше карточек на тему «${feed.topics[c.topic]}»`); }
      save(); press(!!state.likes[k]); break;
    case 'save': { const on = toggleSaved(k, c.text); press(on); toast(on ? 'Сохранено' : 'Убрано из сохранённого'); break; }
    case 'say': clearTimeout(autoTimer); auto = speaking !== btn; sayCard(btn, c); break;
    case 'share': share(c.text, name, readUrl(c.b, c.c, c.v, c.e)); break;
    case 'note':
      openSheet(`<h2>${esc(name)}</h2><p>${esc(c.note)}</p>
        ${c.more ? `<a class="btn alt" href="${readUrl(...c.more)}">Связанное место: ${esc(refName(...c.more))}</a>` : ''}
        <p class="note">Это короткая справка редакции, а не церковное толкование.</p><button class="btn" data-close>Понятно</button>`);
  }
});

/* ---------- Страницы ---------- */
const page = $('#page');
/** Апокрифы открыты только по подписке. В магазинной версии подписки нет, поэтому там нет и их. */
const closed = b => b.k === 2 && (SHOP.store || !pay.active());
function sellBook(b) {
  if (SHOP.store) return pages.bible();
  pages.pro(); toast(`${b.t} открывается по подписке`, 4000);
}
const proTag = () => (pay.active() ? '' : `<span class="end">${icon('lock')}</span>`);

const pages = {
  bible() {
    const last = state.last;
    const list = q => {
      const row = b => `<li><a href="#/bible/${b.n}"><span>${esc(b.t)}</span>${closed(b) ? proTag() : `<span class="end">${b.c}</span>`}</a></li>`;
      const ok = b => (b.t + ' ' + b.a).toLowerCase().includes(q);
      const part = (t, bs) => (bs.length ? `<h2>${t}</h2><ul class="rows">${bs.map(row).join('')}</ul>` : '');
      const of = f => index.books.filter(b => f(b) && ok(b));
      return part('Новый Завет', of(b => !b.k && b.n > 39)) + part('Ветхий Завет', of(b => b.n < 40)) + part('Неканонические книги', of(b => b.k === 1)) + part('Апокрифы', of(b => b.k === 2 && !SHOP.store))
        || '<p class="empty">Такой книги нет. Попробуйте «Ин 3:16» или «Псалом 50».</p>';
    };
    page.innerHTML = `<h1>Библия</h1><p class="sub">Синодальный перевод, 77 книг</p>
      <form class="field"><input id="q" type="search" placeholder="Книга или стих: Ин 3:16" aria-label="Книга или стих" autocomplete="off" enterkeyhint="go"></form>
      ${last ? `<a class="btn alt" href="${readUrl(last[0], last[1])}">Продолжить: ${esc(title(...last))}</a>` : ''}
      <ul class="rows"><li><a href="#/faiths"><span>Чем христианство отличается от иудаизма и ислама<small>Коротко, со ссылками на первоисточники</small></span></a></li></ul><div id="list">${list('')}</div>`;
    $('#q').oninput = e => { $('#list').innerHTML = list(e.target.value.trim().toLowerCase().replace(/\s*\d+([:., -].*)?$/, '')); };
    page.querySelector('form').onsubmit = e => {
      e.preventDefault();
      const to = findRef($('#q').value);
      if (to) location.hash = to; else toast('Не нашёл такое место');
    };
  },

  book(n) {
    const b = info(n); if (!b) return pages.bible();
    if (n === PS) return pages.psalms();
    if (closed(b)) return sellBook(b);
    page.innerHTML = `${bar('#/bible')}<h1>${esc(b.t)}</h1><p class="sub">${KIND[b.k] ?? 'Выберите главу'}</p><div class="grid">${Array.from({ length: b.c }, (_, i) =>
      `<a href="${readUrl(n, i + 1)}" class="${state.read[`${n}:${i + 1}`] ? 'done' : ''}" ${i >= (b.o ?? 999) ? `aria-label="${num(n, i + 1)}"` : ''}>${i >= (b.o ?? 999) ? `отд. ${i - 49}` : i + 1}</a>`).join('')}</div>`;
  },

  async read(b, c, hit) {
    const meta = info(b); if (!meta || !(c >= 1 && c <= meta.c)) return pages.bible();
    if (closed(meta)) return sellBook(meta);
    const token = route.id, chapter = (await book(b))[c - 1];
    if (token !== route.id) return;
    const [from, to = from] = (hit || '').split('-').map(Number);
    state.last = [b, c]; save();
    const done = () => !!state.read[`${b}:${c}`];
    page.style.setProperty('--zoom', state.zoom);
    page.innerHTML = `${bar(b === PS ? '#/psalms' : `#/bible/${b}`, `<button data-z="-1" aria-label="Мельче">А−</button><button data-z="1" aria-label="Крупнее">А+</button>
        ${b === PS && !SHOP.store ? `<button id="say" aria-label="Слушать" aria-pressed="false">${icon('play')}</button>` : ''}`)}
      <h1>${esc(title(b, c))}</h1><div class="text">${chapter.map((t, i) => {
        const v = i + 1;
        return `<button data-v="${v}" class="${isSaved(key(b, c, v)) ? 'saved' : ''} ${v >= from && v <= to ? 'hit' : ''}"><sup>${v}</sup>${esc(t)}</button>`;
      }).join('')}</div>
      <button class="btn ${done() ? 'alt' : ''}" id="done"></button>
      <div class="pair" style="margin-top:10px">${c > 1 ? `<a class="btn alt" href="${readUrl(b, c - 1)}">Назад</a>` : ''}${c < meta.c ? `<a class="btn alt" href="${readUrl(b, c + 1)}">Дальше</a>` : ''}</div>
      <p class="note">${KIND[meta.k] ?? (b === PS && c === 151 ? 'Псалом вне числа: его нет в еврейской Библии, он переведён с греческого.' : 'В квадратных скобках слова, которых нет в еврейском тексте или которые добавлены переводчиками для ясности.')}</p>`;
    const doneBtn = $('#done');
    const paint = () => { doneBtn.textContent = done() ? 'Прочитано' : 'Отметить прочитанным'; doneBtn.classList.toggle('alt', done()); };
    paint();
    doneBtn.onclick = () => { const k = `${b}:${c}`; if (done()) delete state.read[k]; else state.read[k] = 1; save(); paint(); };
    page.querySelectorAll('[data-z]').forEach(z => z.onclick = () => {
      state.zoom = Math.min(1.6, Math.max(.8, +(state.zoom + z.dataset.z * .1).toFixed(1))); save(); page.style.setProperty('--zoom', state.zoom);
    });
    const verses = [...page.querySelectorAll('[data-v]')];
    if ($('#say')) $('#say').onclick = e => {
      if (!pay.active()) return needPro('Озвучка псалмов целиком');
      say(e.currentTarget, chapter, i => { verses.forEach((x, j) => x.classList.toggle('hit', i === j)); verses[i].scrollIntoView({ block: 'center', behavior: 'smooth' }); }, voiced[c] && `p/${c}`);
    };
    page.querySelector('.text').onclick = e => {
      const el = e.target.closest('[data-v]'); if (!el || String(getSelection())) return;
      const v = +el.dataset.v, k = key(b, c, v), text = plain(chapter[v - 1]), name = refName(b, c, v);
      openSheet(`<h2>${esc(name)}</h2><p>${esc(text)}</p><button class="btn" id="sv">${isSaved(k) ? 'Убрать из сохранённого' : 'Сохранить'}</button><button class="btn alt" id="sh">Поделиться</button>`);
      $('#sv').onclick = () => { el.classList.toggle('saved', toggleSaved(k, text)); sheet.close(); };
      $('#sh').onclick = () => { sheet.close(); share(text, name, readUrl(b, c, v)); };
    };
    if (from) page.querySelector(`[data-v="${from}"]`)?.scrollIntoView({ block: 'center' });
  },

  psalms() {
    page.innerHTML = `<h1>Псалтирь</h1><p class="sub">150 псалмов в православной нумерации и 151-й, вне числа</p>
      ${SHOP.store ? '' : `<p class="note"><span class="tag">Пробная версия.</span> ${voicedText()} Озвученные отмечены значком динамика.</p>`}
      <h2>Подборки</h2><ul class="rows">${feed.sets.map((s, i) => SHOP.store && !s.free ? '' : `<li><a href="#/set/${i}"><span>${esc(s.t)}<small>${esc(s.d)}</small></span>${s.free ? '' : proTag()}</a></li>`).join('')}</ul>
      ${KATHISMAS.map(([a, z], i) => `<h2>Кафизма ${i + 1}</h2><ul class="rows">${psalmRows(Array.from({ length: z - a + 1 }, (_, j) => a + j))}</ul>`).join('')}
      <h2>Вне числа</h2><ul class="rows">${psalmRows([151])}</ul>`;
  },

  faiths() {
    page.innerHTML = `${bar('#/bible')}${faithsHtml(readUrl)}<button class="btn alt" id="sh">Поделиться</button>`;
    $('#sh').onclick = () => share('Чем христианство отличается от иудаизма и ислама', 'Глас', '#/faiths');
  },

  install() {
    const url = location.href.split('#')[0];
    page.innerHTML = `${bar('#/me')}<h1>На рабочий стол</h1><p class="sub">Иконка откроет приложение сразу на весь экран, и читать можно без интернета.</p>
      <h2>iPhone</h2><ol class="steps"><li>Откройте приложение в Safari. Если вы зашли из Telegram, скопируйте ссылку кнопкой ниже и вставьте её в Safari.</li>
      <li>Нажмите «Поделиться», это квадрат со стрелкой вверх. Если его не видно, нажмите «•••».</li><li>Прокрутите список и выберите «На экран „Домой“».</li><li>Нажмите «Добавить».</li></ol>
      <h2>Android</h2><ol class="steps"><li>Откройте приложение в Chrome.</li><li>Нажмите ⋮ справа вверху.</li><li>Выберите «Добавить на главный экран» или «Установить приложение».</li><li>Подтвердите.</li></ol>
      <button class="btn" id="cp">Скопировать ссылку</button>
      <h2>Если есть код подписки</h2><p class="sub">Сначала добавьте иконку, откройте приложение с неё и вставьте код там. На iPhone подписка и закладки из Safari на иконку не переносятся.</p>`;
    $('#cp').onclick = async () => { try { await navigator.clipboard.writeText(url); toast('Ссылка скопирована'); } catch { toast(url); } };
  },

  set(i) {
    const s = feed.sets[i]; if (!s) return pages.psalms();
    if (!s.free && !pay.active()) return SHOP.store ? pages.psalms() : pages.pro();
    page.innerHTML = `${bar('#/psalms')}<h1>${esc(s.t)}</h1><p class="sub">${esc(s.d)}</p><ul class="rows">${psalmRows(s.p)}</ul>`;
  },

  me() {
    const pro = pay.active();
    const plan = (id, t, d, n, free) => {
      const day = state.plans[id]?.done ?? 0;
      return `<li><a href="#/plan/${id}"><span>${t}<small>${day ? `Пройдено ${day} из ${n}` : d}</small></span>${free ? '' : proTag()}</a></li>`;
    };
    page.innerHTML = `<h1>Моё</h1><p class="sub">Хранится только на этом устройстве</p>
      ${SHOP.store ? '' : `<a class="btn ${pro ? 'alt' : ''}" href="#/pro">${pro ? `Подписка до ${new Date(state.pro.until).toLocaleDateString('ru-RU')}` : 'Что даёт подписка'}</a>`}
      ${native ? `<h2>Стих дня</h2><p class="sub">${state.daily ? `Уведомление каждый день в ${state.daily}` : 'Один стих в день уведомлением'}</p>
      <form class="field" id="daily"><input type="time" id="at" value="${state.daily ?? '08:00'}" aria-label="Время уведомления" required><button class="btn" style="width:auto;min-height:48px">${state.daily ? 'Изменить' : 'Включить'}</button></form>
      ${state.daily ? '<button class="btn alt" id="nodaily">Выключить</button>' : ''}` : ''}
      ${native || SHOP.store || matchMedia('(display-mode: standalone)').matches || navigator.standalone ? '' : '<ul class="rows"><li><a href="#/install"><span>Как добавить на рабочий стол<small>iPhone и Android</small></span></a></li></ul>'}
      <h2>Планы чтения</h2><ul class="rows">${Object.entries(PLANS).filter(([, p]) => p.free || !SHOP.store).map(([id, p]) => plan(id, p.t, p.d, p.steps.length, p.free)).join('')}</ul>
      ${native ? '' : `<h2>Без интернета</h2><p class="sub">Псалтирь и лента уже на устройстве. Открытые книги сохраняются сами.</p>
      <button class="btn alt" id="dl">${pro ? '' : icon('lock')}Скачать всю Библию</button>`}
      <h2>Сохранённое</h2>${state.saved.length ? `<ul class="rows">${state.saved.map(x => {
        const r = parseKey(x.k);
        return `<li><a href="${readUrl(...r)}"><span>${esc(x.text.length > 120 ? x.text.slice(0, 120) + '…' : x.text)}<small>${esc(refName(...r))}</small></span></a><button class="x" data-del="${esc(x.k)}" aria-label="Убрать">${icon('x')}</button></li>`;
      }).join('')}</ul>` : '<p class="empty">Здесь появятся стихи, которые вы сохраните в ленте или при чтении.</p>'}
      ${native ? '' : '<p class="note">Озвучка: голос автора приложения, синтез ElevenLabs</p>'}
      <p class="note"><a href="privacy.html">Политика конфиденциальности</a></p>`;
    page.onclick = e => { const d = e.target.closest('[data-del]'); if (d) { toggleSaved(d.dataset.del); pages.me(); } };
    if (native) {
      const set = async at => {
        try {
          if (!await native.daily(at, at ? dailyVerses() : [])) return openSheet('<h2>Уведомления запрещены</h2><p>Разрешите их для приложения в настройках телефона и попробуйте снова.</p><button class="btn" data-close>Понятно</button>');
          state.daily = at; save(); pages.me(); toast(at ? `Стих дня в ${at}` : 'Стих дня выключен');
        } catch (x) { console.error(x); toast('Не получилось настроить уведомления'); }
      };
      $('#daily').onsubmit = e => { e.preventDefault(); set($('#at').value); };
      if ($('#nodaily')) $('#nodaily').onclick = () => set(null);
    }
    if ($('#dl')) $('#dl').onclick = async e => {
      if (!pro) return needPro('Вся Библия без интернета');
      const btn = e.currentTarget; btn.disabled = true;
      try {
        let n = 0;
        for (const b of index.books) {
          // Не держим 6 МБ в памяти: сервис-воркер сам кладёт ответ в кэш.
          const r = await fetch(`data/b/${b.n}.json`); if (!r.ok) throw 0; await r.arrayBuffer();
          btn.textContent = `Скачано ${++n} из ${index.books.length}`;
        }
        btn.textContent = navigator.serviceWorker?.controller ? 'Вся Библия на устройстве' : 'Перезапустите приложение и скачайте ещё раз';
      } catch { btn.disabled = false; btn.textContent = 'Связь прервалась. Повторить'; }
    };
  },

  plan(id) {
    const p = PLANS[id]; if (!p) return pages.me();
    if (!p.free && !pay.active()) return SHOP.store ? pages.me() : pages.pro();
    const at = state.plans[id]?.done ?? 0, step = p.steps[at];
    page.innerHTML = `${bar('#/me')}<h1>${p.t}</h1><p class="sub">${p.d}</p><progress max="${p.steps.length}" value="${at}" aria-label="Пройдено"></progress>
      ${step ? `<h2>День ${at + 1}</h2><ul class="rows">${step.map(([b, c]) => `<li><a href="${readUrl(b, c)}"><span>${esc(title(b, c))}</span><span class="end">${state.read[`${b}:${c}`] ? icon('check') : ''}</span></a></li>`).join('')}</ul>
        <button class="btn" id="ok" style="margin-top:18px">День прочитан</button>` : '<h2>План пройден</h2>'}
      ${at ? '<button class="btn alt" id="undo" style="margin-top:10px">Вернуться на день назад</button>' : ''}`;
    const go = d => { state.plans[id] = { done: at + d }; save(); pages.plan(id); };
    if ($('#ok')) $('#ok').onclick = () => go(1);
    if ($('#undo')) $('#undo').onclick = () => go(-1);
  },

  pro() {
    if (SHOP.store) return pages.me();
    const on = pay.active();
    page.innerHTML = `<div class="hero">${scene('sea', '0 372 400 246')}<button class="back" id="bk" aria-label="Назад">${icon('back')}</button><h1>${on ? 'Подписка активна' : 'Псалтирь всегда с вами'}</h1></div>
      <p>Вся Библия, лента и каждый псалом бесплатны и без рекламы. Подписка добавляет удобства и поддерживает проект.</p>
      <p class="note"><span class="tag">Пробная версия.</span> Приложение ещё дорабатывается, озвучены пока не все псалмы.</p>
      <ul class="rows">${[['Псалмы вслух', voicedText()], ['Книга Еноха', 'Древний апокриф, который цитирует апостол Иуда'], ['Подборки псалмов', 'Когда тревожно, перед сном, в благодарность'], ['Псалтирь по кафизмам', 'План чтения на 20 дней'], ['Вся Библия без интернета', 'Скачать одной кнопкой']]
        .map(([t, d]) => `<li><span class="go">${icon('check')}<span>${t}<small>${d}</small></span></span></li>`).join('')}</ul>
      ${on ? `<p>Действует до ${new Date(state.pro.until).toLocaleDateString('ru-RU')}.</p>` : ''}
      ${pay.TEST ? (on ? '<button class="btn alt" id="off">Отключить тестовую подписку</button>' : `<fieldset class="plans"><legend class="note">Выберите срок</legend>${pay.PLANS.map((p, i) =>
        `<label><input type="radio" name="plan" value="${p.id}" ${i ? '' : 'checked'}>${p.name}<b>${p.price.toLocaleString('ru-RU')} ₽</b><small>${p.hint}</small></label>`).join('')}</fieldset>
        <button class="btn" id="buy">Включить тестовый доступ</button><p class="note"><span class="tag">Тестовый режим.</span> Деньги не списываются.</p>`)
        : `<h2>${on ? 'Продлить' : 'Оформить'}</h2><p class="sub">На месяц или на год. Сама не продлевается.</p>
        ${SHOP.card ? `<a class="btn" style="margin-bottom:10px" target="_blank" rel="noopener" href="${esc(SHOP.card)}">Оплатить картой или СБП</a>` : ''}
        ${SHOP.bot ? `<a class="btn ${SHOP.card ? 'alt' : ''}" target="_blank" rel="noopener" href="${esc(SHOP.bot)}">Купить в Telegram</a>` : ''}
        <h2>У меня есть код</h2><form class="field" id="redeem"><input id="code" placeholder="Вставьте код" aria-label="Код доступа" autocomplete="off" autocapitalize="off" spellcheck="false" required><button class="btn" style="width:auto;min-height:48px">Открыть</button></form>
        ${SHOP.bot ? `<h2>Просто помочь</h2><p class="sub">От 5 ⭐ открывается доступ к полной версии. Чем больше сумма, тем дольше он действует.</p><a class="btn alt" target="_blank" rel="noopener" href="${esc(SHOP.bot)}?start=donate">Поддержать проект</a>` : ''}`}`;
    $('#bk').onclick = goBack;
    if ($('#buy')) $('#buy').onclick = async () => { pay.startTest(page.querySelector('[name=plan]:checked').value); toast('Тестовый доступ включён'); route(); };
    if ($('#off')) $('#off').onclick = async () => { pay.cancel(); route(); };
    if ($('#redeem')) $('#redeem').onsubmit = e => { e.preventDefault(); redeem($('#code').value); };
  },
};

const KIND = {
  1: 'Неканоническая книга. Она входит в православную Библию и полезна для чтения, но в канон Писания не включена.',
  2: 'Апокриф. Этой книги нет в православной Библии, её признаёт только Эфиопская церковь (и отделившаяся от неё Эритрейская). Перевод Александра Смирнова, 1888 год.',
};
/** Стихи для уведомлений на 30 дней вперёд. При каждом запуске список обновляется. */
const dailyVerses = () => feed.cards.map(c => [Math.random(), c]).sort((a, b) => a[0] - b[0]).slice(0, 30)
  .map(([, c]) => ({ title: refName(c.b, c.c, c.v, c.e), body: plain(c.text), hash: readUrl(c.b, c.c, c.v, c.e) }));
const PLANS = {
  gospel: { t: 'Четыре Евангелия', d: 'По главе в день, 89 дней', free: true, steps: [40, 41, 42, 43].flatMap((b, i) => Array.from({ length: [28, 16, 24, 21][i] }, (_, c) => [[b, c + 1]])) },
  psalter: { t: 'Псалтирь по кафизмам', d: 'По кафизме в день, 20 дней', steps: KATHISMAS.map(([a, z]) => Array.from({ length: z - a + 1 }, (_, j) => [PS, a + j])) },
};
const psalmRows = list => list.map(p => `<li><a href="${readUrl(PS, p)}"><span class="num">${p}</span><span>${esc(index.psalms[p - 1])}</span>${voiced[p] ? `<span class="end" role="img" aria-label="Озвучен">${icon('play')}</span>` : ''}</a></li>`).join('');
const bar = (up, extra = '') => `<div class="bar"><a href="${up}" aria-label="Назад">${icon('back')}</a><span class="grow"></span>${extra}</div>`;
function needPro(what) {
  openSheet(`<h2>${what}</h2><p>Это часть подписки. Сам текст всегда открыт бесплатно.</p><a class="btn" href="#/pro">Посмотреть подписку</a><button class="btn alt" data-close>Не сейчас</button>`);
}
async function redeem(code) {
  const res = await pay.redeem(code);
  if (res === 'ok') {
    if (location.hash !== '#/pro') { history.replaceState(null, '', '#/pro'); }
    await route(); return toast('Подписка открыта');
  }
  openSheet(`<h2>${{ old: 'Срок кода закончился', off: 'Код отключён' }[res] ?? 'Код не подошёл'}</h2><p>${{ old: 'Оформите подписку снова, придёт новый код.', off: 'Оплата по нему возвращена. Если это ошибка, напишите боту: /paysupport' }[res] ?? 'Скопируйте код из сообщения бота целиком и вставьте ещё раз.'}</p><button class="btn" data-close>Понятно</button>`);
}
function findRef(q) {
  const m = q.trim().toLowerCase().replace(/ё/g, 'е').replace(/^(\d)-[яе]\s/, '$1 ').match(/^(\d?\s*[а-я][а-я .-]*?)\.?\s*(\d+)?(?:\s*[:.,]\s*(\d+)(?:\s*[-–]\s*(\d+))?)?$/);
  if (!m) return null;
  const norm = t => t.toLowerCase().replace(/ё/g, 'е').replace(/-[яе](?=\s)/, '').replace(/[\s.-]/g, '');
  const n = norm(m[1]), also = { псалом: 19, псалмы: 19, пс: 19, матфея: 40, марка: 41, луки: 42, иоанна: 43, мат: 40, иоан: 43, иоанн: 43 };
  const b = info(also[n]) ?? index.books.find(x => norm(x.a) === n || norm(x.t) === n) ?? (n.length > 2 ? index.books.find(x => norm(x.t).startsWith(n)) : null);
  if (!b) return null;
  if (!m[2]) return `#/bible/${b.n}`;
  return +m[2] >= 1 && +m[2] <= b.c ? readUrl(b.n, +m[2], +m[3] || 0, +m[4] || +m[3] || 0) : null;
}

/* ---------- Навигация ---------- */
const TABS = [['', 'Лента', 'feed'], ['bible', 'Библия', 'book'], ['psalms', 'Псалмы', 'psalm'], ['me', 'Моё', 'me']];
let visits = 0;
const goBack = () => { if (visits > 1) history.back(); else location.hash = '#/me'; };
async function route() {
  route.id = (route.id || 0) + 1;
  const id = route.id, [name = '', ...a] = location.hash.replace(/^#\/?/, '').split('/');
  hush(); if (sheet.open) sheet.close();
  $('#toast').classList.remove('on');
  const isFeed = !name;
  if (!isFeed) auto = false;
  const tab = name === 'read' ? (+a[0] === PS ? 'psalms' : 'bible') : { set: 'psalms', plan: 'me', pro: 'me', code: 'me', install: 'me', faiths: 'bible' }[name] ?? name;
  $('#tabs').innerHTML = TABS.map(([h, t, i]) => `<a href="#/${h}" ${h === tab ? 'aria-current="page"' : ''}>${icon(i)}${t}</a>`).join('');
  const at = lastPos;
  $('#feed').hidden = !isFeed; page.hidden = isFeed; page.onclick = null;
  if (isFeed) {
    reel.scrollTop = at * reel.clientHeight;
    // Закладку могли снять в другом разделе.
    reel.querySelectorAll('.card').forEach(el => el.querySelector('[data-a=save]').setAttribute('aria-pressed', isSaved(cardKey(shown[el.dataset.i]))));
    return;
  }
  page.scrollTop = 0;
  try {
    if (name === 'read') await pages.read(+a[0], +a[1], a[2]);
    else if (name === 'bible' && a[0]) pages.book(+a[0]);
    else if (name === 'set') pages.set(+a[0]);
    else if (name === 'plan') pages.plan(a[0]);
    else if (name === 'faiths') pages.faiths();
    else if (name === 'install') pages.install();
    else if (name === 'code' && !SHOP.store) { pages.pro(); await redeem(a[0] || ''); }
    else (['psalms', 'me', 'pro'].includes(name) ? pages[name] : pages.bible)();
  } catch (e) {
    if (id !== route.id) return;
    console.error(e);
    page.innerHTML = `${bar('#/bible')}<h1>Не удалось открыть</h1><p>Этой книги ещё нет на устройстве. Подключитесь к интернету и попробуйте снова.</p><button class="btn" id="again">Повторить</button>`;
    $('#again').onclick = route;
  }
}
addEventListener('hashchange', () => { visits++; route(); });
addEventListener('resize', () => { if (!$('#feed').hidden) reel.scrollTop = lastPos * reel.clientHeight; });
document.addEventListener('visibilitychange', () => { if (document.hidden) hush(); else if (!native) syncPro(); });
let synced = 0;
async function syncPro() {
  if (Date.now() - synced < 6e4) return;
  synced = Date.now();
  if (await pay.sync()) { await route(); toast('Подписка отключена: оплата возвращена'); }
}

async function boot() {
  try { [index, feed] = await Promise.all([load('data/index.json'), load('data/feed.json')]); } catch (e) {
    console.error(e);
    page.hidden = false; $('#feed').hidden = true;
    page.innerHTML = '<h1>Нет связи</h1><p>Для первого запуска нужен интернет.</p><button class="btn" id="again">Повторить</button>';
    $('#again').onclick = boot; return;
  }
  await pay.init();
  visits = 1;
  drawTopics(); resetFeed(); await route();
  if (native) {
    native.ready({ open: h => { location.hash = h; }, back: () => (sheet.open ? (sheet.close(), true) : false) });
    if (state.daily) native.daily(state.daily, dailyVerses()).catch(console.error);
  } else syncPro();
  trialNotice();
}
boot();
if (!native && 'serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(console.error);
