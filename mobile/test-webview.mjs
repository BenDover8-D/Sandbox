// Проверка внутри настоящего WebView через протокол отладки, без лишних зависимостей.
const [tab] = (await (await fetch('http://127.0.0.1:9222/json')).json()).filter(t => t.type === 'page');
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
let id = 0;
const run = expression => new Promise((ok, no) => {
  const my = ++id;
  const on = e => { const m = JSON.parse(e.data); if (m.id !== my) return; ws.removeEventListener('message', on); m.result?.exceptionDetails ? no(new Error(JSON.stringify(m.result.exceptionDetails))) : ok(m.result.result.value); };
  ws.addEventListener('message', on);
  ws.send(JSON.stringify({ id: my, method: 'Runtime.evaluate', params: { expression: `(async()=>{const wait=ms=>new Promise(r=>setTimeout(r,ms));${expression}})()`, awaitPromise: true, returnByValue: true } }));
});
let bad = 0;
const ok = (name, v) => { console.log(v ? 'ok  ' : 'FAIL', name); if (!v) bad++; };
ok('лента', await run("return document.querySelectorAll('.card').length > 0"));
ok('Еноха в магазинной версии нет', await run("location.hash='#/read/78/60'; await wait(800); return !document.querySelector('#page').innerText.includes('отдел 10') && !document.querySelector('#page').innerText.includes('Апокрифы')"));
const me = await run("location.hash='#/me'; await wait(500); return document.querySelector('#page').innerText");
ok('нет продажи в обход магазина', !/подписк|telegram|код/i.test(me));
ok('есть стих дня', me.includes('Стих дня'));
ok('уведомления включаются', await run("document.querySelector('#daily button').click(); await wait(3000); return !!JSON.parse(localStorage.getItem('glas.v1')).daily && !document.querySelector('#sheet').open"));
ok('уведомления поставлены', await run("return (await Capacitor.Plugins.LocalNotifications.getPending()).notifications.length === 30"));
console.log('русский голос:', await run("try { return await glasNative.hasRussian() } catch (e) { return String(e) }"));
console.log('отступы:', await run("return getComputedStyle(document.documentElement).getPropertyValue('--top') + ' / ' + navigator.userAgent.match(/Chrome\\/\\d+/)[0]"));
ws.close();
process.exit(bad ? 1 : 0);
