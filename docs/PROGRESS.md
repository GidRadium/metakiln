# Progress

Краткая сводка для продолжения работы в новых чатах. Детали — в остальных документах `docs/` и в коде; здесь только состояние и направление.

## О проекте

MetaKiln (переписывание TrackForge, старая версия лежит в `.temp/trackforge`, в git не входит) — Python-библиотека-инструмент для поиска/скачивания медиа, сбора и проверки метаданных, выбора лучшего набора и записи в файлы.

Ключевые принципы: не сервер (нет БД, пользователей, прав, истории), встраивается в CLI/боты/GUI; дерево инструментов `metakiln → search, acquire, analyze, merge, write`; настройки — в `ToolConfig`, разовые данные/выборы — параметры вызовов; нижний инструмент не знает о верхнем.

## Что уже сделано

1. **Документация (согласована):**
   - `VISION.md` — идея, конвейер, ограничения;
   - `MODULES.md` — ответственность, входы/выходы и настройки `metakiln` и пяти инструментов второго слоя;
   - `DATA_MODEL.md` — Python-дата-классы доменных данных (пока только описание, не реализованы);
   - `TOOL.md` — детальный контракт `ToolConfig` и `Tool`, включая наследование полей, override’ы, TOML, ошибки и `doctor`.
   - `README_DEV.md` — ручной файл идей, менять его нельзя.

2. **Каркас проекта:**
   - `pyproject.toml` (uv, hatchling, Python 3.14, `tomlkit`), `pyrightconfig.json`, `uv.lock`;
   - структура `src/metakiln/`: `domain/`, `metadata/` (листовая библиотека форматов), `tools/` (`tool.py`, `tool_config.py`, `tools/metakiln/` с вложенными `search`, `acquire`, `analyze`, `merge`, `write`), `cli/`;
   - `tools/metakiln/` и второй слой пока содержат только заглушки `config.py`/`tool.py`.

3. **Реализованы базовые классы:**
   - `src/metakiln/tools/tool_config.py`: загрузка/сохранение TOML, атомарная запись через `tomlkit`, наследование `inherit=True` (`UNSET` / значение / `""`|`[]` как явное «ничего»), `save_field`, `replace_file`, `clone`, read-only `with_overrides` (`ConfigReadOnly`), валидация, `walk`.
   - `src/metakiln/tools/tool.py`: `Tool`, `DoctorStatus`/`DoctorResult`, ошибки, рекурсивный `doctor`, `close`, контекстный менеджер.
   - 36 тестов (`tests/test_tool_config.py`, `tests/test_tool.py`), всё зелёное; `ruff`, `basedpyright`, `taplo` — чисто.

4. **Перенесён слой `metadata` из TrackForge:**
   - `src/metakiln/metadata/`: нормализованная модель (`MediaMetadata`, `AudioMetadata`, `VideoMetadata`, `Artwork`, `PartialDate`, `Lyrics`), определение контейнеров по magic bytes (`formats.py`), нормализация значений, `Capabilities`/`WritePolicy`/`WriteReport`, `MediaFile` как фасад чтения/записи, `probe_streams` через ffprobe, пакетное сканирование (`batch.py`);
   - бэкенды: `mutagen` (чтение/запись аудиоконтейнеров) и `ffmpeg` (Matroska/AVI/FLV/MPEG-TS/PS и обложки);
   - добавлена зависимость `mutagen>=1.47`; ошибки переименованы под MetaKiln (`MetaKilnError` — базовый класс);
   - 184 теста (`tests/metadata/`, без CLI-теста старого проекта), всего 220 тестов — всё зелёное; `ruff`, `basedpyright` — чисто.
   - после аудита исправлены round-trip мультизначений и полей в MP4/APE/ASF/Vorbis/ffmpeg, коллизия audio/video rating, `remove_missing`, очистка legacy-алиасов тегов и репорт `skipped`/`coerced`.

## Текущее состояние

База и листовая библиотека `metadata` готовы. Доменные датаклассы из `DATA_MODEL.md` и реальные инструменты ещё не реализованы.

## Следующее направление

- Реализовать доменные датаклассы (`domain/`); при необходимости связать их с нормализованной моделью `metadata`.
- Реализовать конкретные `MetaKilnConfig` и конфиги пяти инструментов (`search`, `acquire`, `analyze`, `merge`, `write`).
- Далее — реализовывать инструменты второго слоя и третий слой (провайдеры/загрузчики/анализаторы/писатели), начиная с `acquire`.
- Отложенные вопросы из `MODULES.md` (объём v1, формат ранжирования в `merge`, формат результата для встраивания, локальные файлы, LLM-арбитраж, агрегированный ответ `search`) решать по мере подхода к соответствующим модулям.

## Важные договорённости

- Итоговые решения по `Tool`/`ToolConfig` — в `docs/TOOL.md` §9 (приняты): `tomlkit`, нормализация `Path` от каталога конфига, запись только не-default, read-only `with_overrides`, `check_network`, строгое совпадение имён детей, сохранение неизвестных ключей.
- `with_overrides` предназначен для per-user/на запрос использования поверх общего серверного конфига; право на постоянную запись остаётся у исходного загруженного конфига и решается кодом бота/сервиса.
- Рабочая ветка — `dev`; старый проект в `.temp/` игнорируется git.
