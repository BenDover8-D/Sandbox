// Собирает www из веб-приложения: вся Библия внутри, без продажи через Telegram и кодов.
// Правила магазинов: цифровую подписку внутри приложения продают только через оплату самого магазина.
import { build } from 'esbuild';
import { cp, readFile, rm, writeFile } from 'node:fs/promises';

const SRC = '../bible-reels', OUT = 'www';
await rm(OUT, { recursive: true, force: true });
for (const f of ['index.html', 'privacy.html', 'app.css', 'app.js', 'scenes.js', 'store.js', 'pay.js', 'faiths.js', 'fonts', 'icons', 'data'])
  await cp(`${SRC}/${f}`, `${OUT}/${f}`, { recursive: true });
await writeFile(`${OUT}/shop.js`, "export const SHOP = { store: true, key: '', bot: '', revoked: '', card: '' };\n");
const html = await readFile(`${OUT}/index.html`, 'utf8'), tag = '<script type="module" src="app.js"></script>';
if (!html.includes(tag)) throw new Error('index.html: не найден app.js');
await writeFile(`${OUT}/index.html`, html.replace(tag, `<script src="native.js"></script>\n${tag}`).replace(/<link rel="manifest".*\n/, ''));
await build({ entryPoints: ['native.js'], bundle: true, minify: true, format: 'iife', target: 'es2020', outfile: `${OUT}/native.js` });
// Про сайт и покупки в Telegram в магазинной версии не говорим: там этого нет.
const privacy = await readFile(`${OUT}/privacy.html`, 'utf8');
await writeFile(`${OUT}/privacy.html`, privacy.replace(/<!-- web -->[^]*<!-- \/web -->\n/, '')
  .replace('Чтобы удалить данные бота или задать вопрос, напишите', 'С вопросами пишите').replace(' команду /paysupport', ' в Telegram'));
