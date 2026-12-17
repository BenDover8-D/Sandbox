{
  const $ = id => document.getElementById(id);
  const views = [...document.querySelectorAll('[data-view]')];
  const links = [...document.querySelectorAll('#menu a')];
  const menu = $('menu'), burger = $('burger'), form = $('form'), done = $('done');

  const setMenu = open => {
    menu.classList.toggle('open', open);
    burger.setAttribute('aria-expanded', String(open));
    burger.textContent = open ? 'Закрыть' : 'Меню';
  };
  const closeMenu = () => setMenu(false);
  burger.addEventListener('click', () => setMenu(!menu.classList.contains('open')));
  addEventListener('keydown', e => {
    if (e.key === 'Escape' && menu.classList.contains('open')) { closeMenu(); burger.focus(); }
  });

  /* Страницы сайта внутри одного файла: адрес вида #kontejnery открывает свою страницу */
  /* На собранном сайте (папка dist) у каждой страницы свой файл: остаётся одна страница */
  const single = views.length === 1;
  if (single && views[0].dataset.dir) $('f-' + views[0].dataset.dir).checked = true;
  let first = true;
  const show = () => {
    const id = location.hash.slice(1);
    closeMenu();
    if (id === 'zayavka') {
      if (first) requestAnimationFrame(() => $('zayavka').scrollIntoView());
      first = false;
      return;
    }
    if (id === 'main') { first = false; return; }
    const view = views.find(v => v.dataset.view === id) || views[0];
    views.forEach(v => { v.hidden = v !== view; });
    const section = '#' + (view.dataset.nav || view.dataset.view);
    links.forEach(a => a.getAttribute('href') === section ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
    if (view.dataset.dir) $('f-' + view.dataset.dir).checked = true;
    document.title = view.dataset.title;
    if (!first) {
      scrollTo(0, 0);
      view.querySelector('h1').focus({ preventScroll: true });
    }
    first = false;
  };
  if (single) {
    menu.addEventListener('click', e => { if (e.target.closest('a')) closeMenu(); });
  } else {
    addEventListener('hashchange', show);
    /* Повторное нажатие на ссылку открытой страницы возвращает наверх */
    addEventListener('click', e => {
      const a = e.target.closest?.('a[href^="#"]');
      if (a && a.getAttribute('href') === location.hash) show();
    });
    show();
  }

  /* Заявка */
  const fail = (field, text) => {
    const box = field.closest('.agree') ? field.closest('.agree').parentElement : field.parentElement;
    box.querySelector('.err')?.remove();
    if (!text) { field.removeAttribute('aria-invalid'); field.removeAttribute('aria-describedby'); return true; }
    const note = document.createElement('span');
    note.className = 'err'; note.id = field.id + '-err'; note.textContent = text;
    box.append(note);
    field.setAttribute('aria-invalid', 'true'); field.setAttribute('aria-describedby', note.id);
    return false;
  };
  const check = () => {
    const name = $('f-name'), phone = $('f-phone'), mail = $('f-mail'), agree = $('f-agree');
    const digits = phone.value.replace(/\D/g, '').length, m = mail.value.trim();
    const ok = [
      fail(name, name.value.trim() ? '' : 'Напишите, как к вам обращаться'),
      fail(phone, !phone.value.trim() && !m ? 'Укажите телефон или почту' : phone.value.trim() && digits < 10 ? 'Проверьте номер: в нём не хватает цифр' : ''),
      fail(mail, m && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(m) ? 'Проверьте адрес: нужен вид name@company.ru' : ''),
      fail(agree, agree.checked ? '' : 'Без согласия мы не можем принять заявку')
    ];
    return ok.every(Boolean);
  };
  form.addEventListener('submit', e => {
    e.preventDefault();
    done.hidden = true;
    if (!check()) { form.querySelector('[aria-invalid]').focus(); return; }
    done.textContent = 'Форма заполнена верно. Это черновик сайта, поэтому заявка никуда не отправлена. На рабочем сайте она придёт на info@ptc-trans.ru.';
    done.hidden = false;
    done.scrollIntoView({ block: 'nearest' });
  });
  form.addEventListener('input', e => {
    done.hidden = true;
    if (e.target.hasAttribute('aria-invalid')) check();
  });

  /* Реквизиты */
  $('copy')?.addEventListener('click', async e => {
    const text = [...$('req').children].map(r => r.children[0].textContent + ': ' + r.children[1].textContent).join('\n');
    const b = e.currentTarget, label = 'Скопировать реквизиты';
    try { await navigator.clipboard.writeText(text); b.textContent = 'Реквизиты скопированы'; }
    catch {
      const r = document.createRange(); r.selectNodeContents($('req'));
      const s = getSelection(); s.removeAllRanges(); s.addRange(r);
      b.textContent = 'Выделили, скопируйте вручную';
    }
    setTimeout(() => { b.textContent = label; }, 2500);
  });
}
