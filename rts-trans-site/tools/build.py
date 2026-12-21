#!/usr/bin/env python3
"""Собирает из site/index.html отдельные страницы для поисковиков в папку dist/.

    python3 tools/build.py            черновик: страницы закрыты от индексации
    python3 tools/build.py --launch   для запуска: открыто для поисковиков, без строки «Черновик»
    python3 tools/build.py --base /Sandbox --out docs
    python3 tools/build.py --relative --index --out preview
                                      относительные ссылки: открывается из любой папки и с любого адреса
                                      для показа из подпапки, например на GitHub Pages
    --index                           ссылки на страницы ведут прямо на index.html (для хостингов без
                                      индексных файлов, например raw.githack.com)

Каждая страница <div data-view> становится своим файлом по адресу из data-path,
со своими title, description, canonical и разметкой schema.org. Заодно пишутся
sitemap.xml, robots.txt, 404.html и переадресации со старого сайта
(.htaccess для Apache, redirects-nginx.conf, redirects.csv для WordPress).
Только стандартная библиотека Python 3.
"""
import html, json, re, shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC, OUT = ROOT / 'site', ROOT / 'dist'
SITE = 'https://ptc-trans.ru'
LAUNCH = '--launch' in sys.argv


def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


# Подпапка, из которой открывается сайт (для GitHub Pages: /имя-репозитория), и папка сборки
BASE = arg('--base', '').rstrip('/')
OUT = Path(arg('--out', OUT)).resolve()


INDEX = '--index' in sys.argv


def busted(page):
    # Метка версии у стилей и скрипта, чтобы браузеры и CDN не показывали старые файлы
    import hashlib
    for f in ('site.css', 'site.js'):
        v = hashlib.sha1((SRC / f).read_bytes()).hexdigest()[:8]
        name, ext = f.split('.')
        page = page.replace(f'"/{f}"', f'"/{name}.{v}.{ext}"')
    return page


RELATIVE = '--relative' in sys.argv


def based(page, depth=0):
    page = busted(page)
    if INDEX:
        page = re.sub(r'href="(/(?:[^"#]*/)?)"', r'href="\1index.html"', page)
    if RELATIVE:
        # Относительные ссылки: сайт открывается из любой папки и по любому адресу
        return re.sub(r'(href|src|srcset)="/(?!/)', rf'\1="{"../" * depth or "./"}', page)
    return re.sub(r'(href|src|srcset)="/(?!/)', rf'\1="{BASE}/', page) if BASE else page
COMPANY = SITE + '/#company'

# Переадресации 301 со старого сайта (WordPress). Слева путь без начального /, регулярное выражение.
REDIRECTS = [
    (r'^uslugi/?$', '/kontejnery/'),
    (r'^uslugi/logistika/?$', '/kontejnery/'),
    (r'^uslugi/ekspedirovanie/?$', '/kontejnery/'),
    (r'^uslugi/operirovanie/?$', '/kontejnery/'),
    (r'^rukovodstvo/?$', '/o-kompanii/'),
    (r'^kuratory-napravlenij/?$', '/o-kompanii/'),
    (r'^person/.*$', '/o-kompanii/'),
    (r'^sertifikaty/?$', '/o-kompanii/'),
    (r'^portfolio/?.*$', '/proekty/'),
    (r'^vakansii/?$', '/kontakty/'),
    (r'^novosti-2/?$', '/politika/'),
    (r'^novosti-3/?$', '/novosti/'),
    (r'^2026/06/05/rts-trans-zapustil-regulyarnyj-kontejnernyj-servis-dlya-pao-sollers-po-marshrutu-kitaj-rossiya/?$', '/novosti/kontejnernyj-servis-sollers/'),
    (r'^2025/03/19/logisticheskie-kompanii-rossii-podpisali-soglashenie-o-sotrudnichestve/?$', '/novosti/soglashenie-sibur/'),
    (r'^2024/09/05/ptc-cargo-rasshiryaet-prisutstvie-na-rynkah-azii-i-okeanii/?$', '/novosti/ptc-cargo-sklady-v-azii/'),
    (r'^2024/08/29/multimodalnye-perevozki-novyj-marshrut-iz-kitaya-v-gruziyu/?$', '/novosti/marshrut-kitaj-gruziya/'),
    (r'^2024/08/27/180-tysyach-kontejnerov-planiruetsya-peregruzit-v-etom-godu-na-dostyk-transterminal/?$', '/novosti/dostyk-transterminal-180-tysyach/'),
    (r'^2024/06/26/ptc-holding-nashel-novyh-partnerov-v-kitae/?$', '/novosti/memorandum-jiangsu/'),
    (r'^2024/06/25/ptc-holding-govorit-na-kitajskom-i-zavoyovyvaet-rynok-vostochnoj-azii/?$', '/novosti/memorandum-jiangsu/'),
    (r'^2024/05/21/ptc-freight-agency-stal-kontragentom-cosco-v-czentralnoj-azii/?$', '/novosti/ptc-freight-agency-cosco/'),
    (r'^2024/04/08/testovaya-novost/?$', '/novosti/kompaniya-v-turcii/'),
    # Остальные записи (социальные новости и «СМИ о нас»), рубрики, метки и авторы
    (r'^\d{4}/\d{2}/\d{2}/.*$', '/novosti/'),
    (r'^(category|tag|author)/.*$', '/novosti/'),
    (r'^wp-sitemap.*\.xml$', '/sitemap.xml'),
]


def esc(s):
    return html.escape(s, quote=True)


def views(src):
    """Возвращает [(атрибуты, html страницы)] по всем <div data-view>, с учётом вложенных div."""
    out, pos = [], 0
    while (start := src.find('<div data-view=', pos)) != -1:
        depth, i = 0, start
        for m in re.compile(r'<div\b|</div>').finditer(src, start):
            depth += 1 if m.group() == '<div' else -1
            if depth == 0:
                i = m.end()
                break
        block = src[start:i]
        tag = block[:block.index('>') + 1]
        attrs = dict(re.findall(r'(data-[\w-]+)="([^"]*)"', tag))
        out.append((attrs, block))
        pos = i
    return out


def main():
    src = (SRC / 'index.html').read_text(encoding='utf-8')
    pages = views(src)
    paths = {a['data-view']: a['data-path'] for a, _ in pages}

    head = src[:src.index('</head>')]
    org = re.search(r'<script type="application/ld\+json">\s*(\{.*?"Organization".*?\})\s*</script>', head, re.S).group(1)
    site_ld = re.search(r'<script type="application/ld\+json">\s*(\{.*?"WebSite".*?\})\s*</script>', head, re.S).group(1)
    body_top = src[src.index('<body>') + 6:src.index('<main id="main">')]
    ask = src[src.index('<!-- Заявка'):src.index('</main>')]
    footer = src[src.index('<footer>'):src.index('</footer>') + 9]

    def links(s):
        s = re.sub(r'href="#(\w[\w-]*)"', lambda m: f'href="{paths[m.group(1)]}"' if m.group(1) in paths else m.group(0), s)
        s = re.sub(r'(src|href|srcset)="(img|fonts)/', r'\1="/\2/', s)
        return s

    if LAUNCH:
        body_top = re.sub(r'<div class="draft">.*?</div></div>\n?', '', body_top, flags=re.S)

    # Папку не удаляем, а перезаписываем: старые файлы, которых больше нет в site/, удалить вручную
    OUT.mkdir(exist_ok=True)
    for d in ('img', 'fonts'):
        shutil.copytree(SRC / d, OUT / d, dirs_exist_ok=True)
    import hashlib
    for f in ('site.css', 'site.js'):
        shutil.copy(SRC / f, OUT / f)
        # копия с меткой версии в имени: CDN и браузеры не покажут старый файл
        name, ext = f.split('.')
        shutil.copy(SRC / f, OUT / f'{name}.{hashlib.sha1((SRC / f).read_bytes()).hexdigest()[:8]}.{ext}')

    names = {a['data-view']: re.search(r'<h1[^>]*>(.*?)</h1>', b).group(1) for a, b in pages}
    news_path = paths['novosti']
    urls = []

    for attrs, block in pages:
        view, path = attrs['data-view'], attrs['data-path']
        title, desc = attrs['data-title'], attrs['data-desc']
        url = SITE + path
        is_post = attrs.get('data-nav') == 'novosti'
        lds = []
        if view == 'glavnaya':
            lds += [org, site_ld]
        else:
            crumbs = [('Главная', SITE + '/')]
            if attrs.get('data-nav'):
                nav = attrs['data-nav']
                crumbs.append((html.unescape(names[nav]), SITE + paths[nav]))
            crumbs.append((html.unescape(names[view]), url))
            lds.append(json.dumps({'@context': 'https://schema.org', '@type': 'BreadcrumbList', 'itemListElement': [
                {'@type': 'ListItem', 'position': i + 1, 'name': n, 'item': u} for i, (n, u) in enumerate(crumbs)]}, ensure_ascii=False))
        if view == 'kontakty':
            lds.append(org)
        if is_post:
            date = re.search(r'<time datetime="([\d-]+)"', block).group(1)
            img = re.search(r'<img src="(img/[^"]+)"', block)
            lds.append(json.dumps({'@context': 'https://schema.org', '@type': 'NewsArticle', 'headline': html.unescape(names[view]),
                                   'description': html.unescape(desc), 'datePublished': date, 'inLanguage': 'ru', 'mainEntityOfPage': url,
                                   'image': SITE + '/' + (img.group(1) if img else 'img/logo.png'),
                                   'author': {'@id': COMPANY}, 'publisher': {'@id': COMPANY}}, ensure_ascii=False))
        image = re.search(r'<img src="(img/[^"]+\.webp)"', block)
        og_img = SITE + '/' + (image.group(1) if image else 'img/car-containers.webp')
        robots = '' if LAUNCH else '<meta name="robots" content="noindex, nofollow">\n'
        page_head = f'''<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>{title}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="{desc}">
{robots}<link rel="canonical" href="{url}">
<meta name="theme-color" content="#1e2023">
<meta property="og:type" content="{'article' if is_post else 'website'}">
<meta property="og:locale" content="ru_RU">
<meta property="og:site_name" content="РТС-Транс">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{og_img}">
<link rel="icon" href="/img/favicon.png">
<link rel="preload" href="/fonts/sofia-xc-cyrillic.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/site.css">
''' + ''.join(f'<script type="application/ld+json">\n{ld}\n</script>\n' for ld in lds) + '</head>\n<body>'
        section = paths[attrs.get('data-nav', view)]
        top = links(body_top)
        top = top.replace(f'<a href="{section}">', f'<a href="{section}" aria-current="page">', 1) if view != 'glavnaya' else top
        main_html = links(block).replace(' hidden ', ' ', 1)
        page = page_head + top + '<main id="main">\n\n' + main_html + '\n\n' + links(ask) + '</main>\n\n' + links(footer) + '\n\n<script src="/site.js"></script>\n</body>\n</html>\n'
        assert page.count('<h1') == 1, view
        target = OUT / path.strip('/') / 'index.html' if path != '/' else OUT / 'index.html'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(based(page, len(path.strip('/').split('/')) if path != '/' else 0), encoding='utf-8')
        if view != 'politika':
            urls.append((url, re.search(r'<time datetime="([\d-]+)"', block).group(1) if is_post else None))

    # 404: та же шапка, ссылки на разделы
    nf = (OUT / 'index.html').read_text(encoding='utf-8')
    nf_main = '''<div data-view="404">
  <section class="dark page plain"><div class="in"><div class="txt"><h1 tabindex="-1">Такой страницы нет</h1></div></div></section>
  <section class="band"><div class="in two"><p class="lead">Возможно, адрес остался со старого сайта. Начните с главной или позвоните: <a href="tel:+74993911737">+7 499 391-17-37</a>.</p><p><a class="btn ink" href="/">На главную</a></p></div></section>
</div>'''
    nf = re.sub(r'<title>.*?</title>', '<title>Страница не найдена | РТС-Транс</title>', nf)
    nf = re.sub(r'<link rel="canonical"[^>]*>\n', '', nf)
    nf = re.sub(r'<script type="application/ld\+json">.*?</script>\n', '', nf, flags=re.S)
    if LAUNCH:
        nf = nf.replace('<link rel="icon"', '<meta name="robots" content="noindex">\n<link rel="icon"', 1)
    nf = nf[:nf.index('<main id="main">') + 16] + '\n\n' + nf_main + '\n\n' + nf[nf.index('<!-- Заявка'):]
    (OUT / '404.html').write_text(based(nf), encoding='utf-8')
    (OUT / '.nojekyll').write_text('', encoding='utf-8')

    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sm += [f'  <url><loc>{u}</loc>' + (f'<lastmod>{d}</lastmod>' if d else '') + '</url>' for u, d in urls]
    (OUT / 'sitemap.xml').write_text('\n'.join(sm + ['</urlset>', '']), encoding='utf-8')
    (OUT / 'robots.txt').write_text(
        f'User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n' if LAUNCH else 'User-agent: *\nDisallow: /\n', encoding='utf-8')

    # Переадресации: Apache (.htaccess), nginx, CSV для плагина Redirection в WordPress
    ht = ['# Переадресации для Apache. Собрано tools/build.py', 'ErrorDocument 404 /404.html', 'RewriteEngine On',
          'RewriteCond %{HTTP_HOST} ^www\\.ptc-trans\\.ru$ [NC]', 'RewriteRule ^(.*)$ https://ptc-trans.ru/$1 [R=301,L]',
          'RewriteCond %{HTTPS} off', 'RewriteRule ^(.*)$ https://ptc-trans.ru/$1 [R=301,L]']
    ht += [f'RewriteRule {a} {b} [R=301,L]' for a, b in REDIRECTS]
    (OUT / '.htaccess').write_text('\n'.join(ht) + '\n', encoding='utf-8')
    ng = ['# Переадресации для nginx: вставить внутрь server { } для ptc-trans.ru. Собрано tools/build.py',
          '# www.ptc-trans.ru и http:// переадресовать на https://ptc-trans.ru отдельным server { return 301 https://ptc-trans.ru$request_uri; }',
          'error_page 404 /404.html;']
    ng += [f'rewrite "^/{a[1:]}" {b} permanent;' for a, b in REDIRECTS]
    (OUT / 'redirects-nginx.conf').write_text('\n'.join(ng) + '\n', encoding='utf-8')
    csv = ['source,target,regex'] + [f'"/{a[1:]}",{b},1' for a, b in REDIRECTS]
    (OUT / 'redirects.csv').write_text('\n'.join(csv) + '\n', encoding='utf-8')

    print(f'{"Запуск" if LAUNCH else "Черновик"}: {len(pages)} страниц, {len(urls)} адресов в sitemap.xml, {len(REDIRECTS)} правил переадресации -> {OUT}')


if __name__ == '__main__':
    main()
