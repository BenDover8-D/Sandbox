// Сколько живёт фоновая задача из очереди. step: start (поставить), run (сама задача), read (прочитать итог).
import { fetch, kv, tasks } from 'sdk';

export default async function (input, ctx) {
  if (input.step === 'start') {
    await kv.delete('proba:' + input.id);
    return tasks.enqueue('proba2', { ...input, step: 'run' });
  }
  if (input.step === 'read') return console.log(input.id, JSON.stringify(await kv.get('proba:' + input.id, { consistent: true })));
  const from = Date.now();
  const save = (text) => kv.set('proba:' + input.id, text, { ttl: 3600 });
  if (input.cpu) {
    let n = 0;
    for (let i = 1; i <= 60; i++) {
      for (let k = 0; k < 2e7; k++) n += k % 7;
      await save(`счёт: ${i} порций, ${n > 0}`);
    }
    return;
  }
  if (input.bytes) {
    try {
      const res = await fetch('https://httpbin.org/post', { method: 'POST', body: new Uint8Array(input.bytes) });
      await save(`отправка ${input.bytes}: ответ ${res.status} за ${Date.now() - from} мс`);
    } catch (e) {
      await save(`отправка ${input.bytes}: ${String(e.message ?? e).slice(0, 150)}`);
    }
    return;
  }
  await save('начал');
  for (let i = 1; i <= 18; i++) {
    await fetch('https://httpbin.org/delay/5');
    await save(`прожил ${Date.now() - from} мс`);
  }
}
