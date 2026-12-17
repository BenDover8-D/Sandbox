# Песочница

- `rts-trans-site/`: исходники черновика нового сайта РТС-Транс. Описание в `rts-trans-site/CLAUDE.md`, открытые вопросы в `rts-trans-site/docs/sostoyanie.md`.
- `docs/`: собранный черновик для показа через GitHub Pages (закрыт от поисковиков). Пересобрать: `python3 rts-trans-site/tools/build.py --base /Sandbox --out docs`.
- `preview/`: тот же черновик для просмотра без настроек: https://raw.githack.com/BenDover8-D/Sandbox/claude/project-thread-lop9vm/preview/index.html. Пересобрать: `python3 rts-trans-site/tools/build.py --base /BenDover8-D/Sandbox/claude/project-thread-lop9vm/preview --out preview --index`.
- `claude-installer/`: скрипты установки Claude.
