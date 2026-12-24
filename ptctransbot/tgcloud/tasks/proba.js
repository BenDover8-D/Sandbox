// Проверка площадки: какие возможности есть, доступен ли Яндекс, хватает ли мощности.
// Запуск без загрузки бота: npx tgcloud run tasks/proba. Личных данных не касается.
import { fetch } from 'sdk';

async function reach(url, body) {
  const t = Date.now();
  try {
    const res = await fetch(url, { method: 'POST', body: fetch.body.json(body) });
    const text = await res.text();
    return `ответ ${res.status} за ${Date.now() - t} мс, ${text.length} знаков`;
  } catch (e) {
    return `ошибка за ${Date.now() - t} мс: ${String(e.message ?? e).slice(0, 200)}`;
  }
}

export default async function (input) {
  const names = ['TextDecoder', 'TextEncoder', 'atob', 'btoa', 'DecompressionStream', 'CompressionStream', 'crypto', 'WebAssembly', 'Intl', 'structuredClone'];
  console.log('есть:', names.filter((n) => typeof globalThis[n] !== 'undefined').join(', '));
  console.log('нет:', names.filter((n) => typeof globalThis[n] === 'undefined').join(', '));

  if (input?.cpuMs) {
    const stop = Date.now() + input.cpuMs;
    let n = 0;
    while (Date.now() < stop) for (let i = 0; i < 1e5; i++) n += i % 7;
    console.log(`счёт ${input.cpuMs} мс: выдержал`, n > 0);
  }
  if (input?.memMb) {
    const parts = [];
    for (let i = 0; i < input.memMb; i++) parts.push(new Uint8Array(1024 * 1024).fill(1));
    console.log(`память ${parts.length} МБ: выдержал`);
  }
  if (input?.net) {
    // Без ключа Яндекс должен ответить отказом 401: это и значит, что связь есть.
    console.log('Яндекс, ИИ:', await reach('https://ai.api.cloud.yandex.net/v1/chat/completions', {}));
    console.log('Яндекс, сканы:', await reach('https://ai.api.cloud.yandex.net/ocr/v1/recognizeText', {}));
    console.log('большая отправка 5 МБ:', await reach('https://ai.api.cloud.yandex.net/ocr/v1/recognizeText', { content: 'A'.repeat(5e6) }));
  }
  // Долгое ожидание ответа: ИИ думает до минуты, а то и больше.
  for (let i = 1; i <= (input?.waits ?? 0); i++) {
    const t = Date.now();
    const res = await fetch('https://httpbin.org/delay/10');
    console.log(`ожидание ${i}: ответ ${res.status} за ${Date.now() - t} мс`);
  }
  return 'готово';
}
