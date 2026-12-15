# Личные скиллы для Codex

| Скилл | Для чего |
| --- | --- |
| [Монтаж в DaVinci Resolve](skills/davinci-resolve-edit/SKILL.md) | Согласование сценария и формата, монтаж из оригиналов, цвет, Fairlight и Fusion. [Как скилл запоминает проверенные приёмы и предпочтения](skills/davinci-resolve-edit/references/learning.md) |
| [Монтаж в CapCut](skills/capcut-edit/SKILL.md) | Проверка редактора и MCP, монтаж из оригиналов, редактируемый цвет, сведение голоса с музыкой и проверка результата в CapCut. [Примеры монтажных приёмов через MCP](skills/capcut-edit/references/montage-mcp.md) |
| [Оформление видео на YouTube](skills/youtube-metadata/SKILL.md) | Названия, описания, теги и обложки для выпусков и Shorts, проверка таймкодов и [выбор правок по аналитике](skills/youtube-metadata/references/analytics.md). |

Чтобы подключить скилл из клона, создай ссылку на его папку в каталоге скиллов Codex. На macOS и Linux выполни команды из корня репозитория. В `skill_name` укажи `davinci-resolve-edit`, `capcut-edit` или `youtube-metadata`.

```sh
skill_name="youtube-metadata"
skill_dir="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$skill_dir"
ln -s "$PWD/skills/$skill_name" "$skill_dir/$skill_name"
```

Команда рассчитана на первую установку. Ссылка подхватит дальнейшие изменения из этого клона.

Скиллы работают по отдельности. Если установлены оба, `youtube-metadata` может читать из локальной памяти `davinci-resolve-edit` предпочтения с префиксом `youtube-`. Открывать Resolve для этого не нужно. Данные канала в репозиторий не попадают.

Примеры запросов после установки

- «Используй $davinci-resolve-edit. Помоги собрать фильм из съёмок за неделю. Давай сначала согласуем сценарий».
- «Используй $youtube-metadata. Подготовь по расшифровке выпуска названия, описание с главами, теги и обложку».
- «Используй $capcut-edit. Выровняй цвет двух камер в моём проекте и сохрани громкость диалогов».
