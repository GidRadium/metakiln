# Загрузчик `ytdlp` — универсальный fallback через `yt-dlp`

Документ описывает загрузчик `ytdlp` (имя без дефиса, чтобы удовлетворять `NAME` в `ToolConfig`). Это универсальный адаптер `yt-dlp`: он принимает любой `http(s)`-URL и отдаёт нормализованные модели `acquire`. Загрузчики `youtube` и `yandex_music` наследуют его техническую часть (опции, извлечение, маппер, построение вариантов, скачивание), но переопределяют политику источника.

Общий контракт интерфейса, профиля, ошибок, прогресса и безопасности — в `LOADERS_COMMON.md`. Здесь — только специфика `yt-dlp` и универсального загрузчика.

---

## 1. Назначение и границы

`YtDlpLoader` — загрузчик второго уровня дерева `acquire`, наследник `Tool[YtDlpConfig]`.

- **Что делает:** пробует извлечь данные через `yt-dlp`, нормализует `info_dict` в `SourceInfo`/`MediaItem`/`DownloadVariant`, строит рекомендации, скачивает выбранный элемент/вариант, отдаёт превью, переводит ошибки `yt-dlp` в типизированные ошибки `acquire`.
- **Чего не делает:** не содержит политик конкретных сайтов, не выбирает элемент/вариант, не скачивает несколько элементов за вызов, не пишет теги/обложки/итоговые имена, не ищет по тексту (поиск — позже), не ходит в сеть из `supports_url` и `doctor` без `check_network=True`.

`ytdlp` — fallback: по умолчанию в `AcquireConfig.loader_order` он должен стоять **после** сайтовых загрузчиков. Сайтовые загрузчики (`youtube`, `yandex_music`) являются наследниками `YtDlpLoader` как Python-класса, но в дереве инструментов/конфигов остаются отдельными детьми `acquire`.

---

## 2. Зависимости и окружение

| Компонент | Зачем | Обязательность |
|---|---|---|
| `yt-dlp` | извлечение и скачивание | обязателен для загрузчиков `ytdlp`/`youtube`; ленивый импорт |
| `ffmpeg` | склейка video+audio, ремукс/извлечение аудио | обязателен для вариантов с `requires_ffmpeg` |
| `ffprobe` | проверка технической целостности/длительности | обязателен там, где загрузчик её делает (Яндекс.Музыка) |
| `yt-dlp-ejs` + `deno` | выполнение JS-челленджей YouTube | для полноценного YouTube (см. `LOADER_YOUTUBE.md`) |
| `yt-dlp-yandex-music` | API Яндекс.Музыки | для `yandex_music` (см. `LOADER_YANDEX_MUSIC.md`) |
| `curl_cffi` | `impersonate` | опционально |

Рекомендация по упаковке: не тащить тяжёлые зависимости в базовые зависимости `metakiln` — вынести в extras (например, `metakiln[ytdlp]`, `metakiln[youtube]`, `metakiln[yandex-music]`) и импортировать `yt_dlp` лениво. При отсутствии зависимости загрузчик отдаёт `DependencyMissing` с кодом (`ytdlp_missing`, `deno_missing`, `plugin_missing`, ...).

`yt-dlp` активно меняется; версию стоит фиксировать нижней границей в зависимостях и обновлять осознанно. В `doctor` выводится установленная версия.

---

## 3. Конфигурация `YtDlpConfig`

`NAME = "ytdlp"`. Поля — общий профиль из `LOADERS_COMMON.md` §3 (наследуется `YouTubeConfig`/`YandexMusicConfig`):

```python
@dataclass
class YtDlpConfig(ToolConfig):
    NAME = "ytdlp"

    enabled: bool = True
    cookies_file: Path | None = field(default=None, metadata={"inherit": True})
    proxy: tuple[str, ...] = field(default=(), metadata={"inherit": True})
    timeout: float = field(default=20.0, metadata={"inherit": True})
    retries: int = field(default=2, metadata={"inherit": True})
    subtitle_mode: SubtitleMode = field(default=SubtitleMode.ALL, metadata={"inherit": True})
    subtitle_languages: tuple[str, ...] = field(default=(), metadata={"inherit": True})
    include_auto_subtitles: bool = field(default=True, metadata={"inherit": True})
    user_agent: str | None = None
    impersonate: str | None = None
```

Пример `acquire/ytdlp/ytdlp.toml`:

```toml
enabled = true
# cookies_file = "~/.config/metakiln/cookies/ytdlp.txt"
# proxy = ["http://proxy:8080"]
timeout = 20.0
retries = 2
# impersonate = "chrome"
```

Правила валидации: `timeout > 0`, `retries >= 0`; пустые строки в заданных строковых полях — ошибка; при `subtitle_mode = "languages"` список `subtitle_languages` непустой. Заголовки/`extractor_args` в v1 не поддерживаются (`ToolConfig` не умеет `Mapping`), см. `LOADERS_COMMON.md` §11.

---

## 4. Поддержка URL и выбор загрузчика

- `supports_url(url)` — истинна для любого абсолютного `http`/`https`-URL с непустым хостом. Никаких сетевых запросов и попыток подобрать экстрактор.
- Окончательное «умею ли» определяет `inspect`: если ни один экстрактор `yt-dlp` не подошёл, ошибка `UnsupportedUrl` с кодом `unsupported_url`.
- Из-за всеядности `ytdlp` обязан стоять последним в списке по умолчанию. Пользователь может явно поставить его раньше через `loader_order`, отдавая себе отчёт, что он перехватит сайтовые URL.
- Внутри загрузчика нет автоматического «попробовать другой загрузчик»: выбор делает `acquire` первым подходящим по списку.

---

## 5. Разведка (`inspect`)

### 5.1. Вызов `yt-dlp`

`YoutubeDL` создаётся на один вызов `inspect`/`download` и закрывается после. Базовые опции:

```python
{
    "quiet": True, "no_warnings": True, "noprogress": True,
    "ignoreerrors": False,                 # для одиночного элемента
    "cachedir": False,                     # никакого постоянного кэша yt-dlp
    "remote_components": [],
    "socket_timeout": profile.timeout,
    "retries": profile.retries,
    "fragment_retries": profile.retries,
    "extractor_retries": profile.retries,
    "logger": logger_adapter(...),  # диагностика для администратора, не для пользователя
    # cookies/proxy/user_agent/impersonate — из профиля
    # js_runtimes={"deno": {"path": ...}} — если deno доступен
}
```

- Cookies: только `cookiefile` по `cookies_file` (путь как есть; `yt-dlp` может обновлять файл). Браузерных cookies в v1 нет.
- Прокси: из упорядоченного `proxy`; при нескольких — перебор по порядку при retryable-сетевых ошибках (первый рабочий фиксируется на вызов).
- `impersonate` преобразуется в `ImpersonateTarget`; при отсутствии `curl_cffi` — предупреждение/ошибка зависимости (см. `doctor`).
- `noplaylist = True` во всех режимах: для чисто плейлистного URL это не мешает `yt-dlp` развернуть коллекцию, а неоднозначный `watch?v=...&list=...` трактуется как одиночное видео (чтобы получить список, нужен playlist-URL). Тип источника не зависит от `mode`.
- `extract_flat="in_playlist"` для `mode=FLAT`; `False` для `mode=FULL`.
- `playlist_items=f"1:{limit}"`, если `limit` задан (лимит коллекции приходит от `acquire`; загрузчик не изобретает свой второй лимит).
- Для коллекций при `mode=FULL` используется терпимость к ошибкам отдельных элементов (`ignoreerrors="in_playlist"` или эквивалент), чтобы недоступный элемент не ронял весь `inspect`; такие элементы становятся `UNRESOLVED` с предупреждением, если их удалось идентифицировать, иначе добавляется предупреждение уровня источника.
- После `extract_info(url, download=False)` вызывается `sanitize_info`, затем данные сразу мапятся в модели. Сырой `info_dict` никуда не сохраняется и не попадает в `extras`.

### 5.2. Режимы `FLAT`/`FULL`

- **`FLAT`**: быстрый список коллекции; элементы с `resolution=FLAT`, `variants=()`, заполнены `id`, `title`, `page_url`, `position`, доступные `creator`/`duration`/`thumbnails`. Для одиночного видео `yt-dlp` может отдать и форматы — это допустимо (не хуже запрошенного).
- **`FULL`**: у каждого элемента должны быть `variants` и `recommendations` (или элемент помечен `UNRESOLVED`/`FLAT` с причиной). Если `yt-dlp` в полном ответе коллекции не отдал форматы элемента, загрузчик разворачивает элемент по его `page_url` последовательно, с учётом `limit`, прогресса и отмены; ошибка элемента фиксируется в `item.warnings`, остальные продолжаются.
- Коллекция без доступных элементов: `AuthRequired`-подобная ошибка при признаках приватности/авторизации, иначе `SourceError(code="unavailable")` или `parse_error`; пустой `SourceInfo(kind=COLLECTION, items=())` без ошибки — только если источник реально пуст (что редкости; тогда с предупреждением).

### 5.3. Отображение `info_dict`

Маппинг `YtDlpMapper` — общий для всех наследников; сайтовые загрузчики могут дополнять/исправлять результат.

**Тип источника (`_type`):**

| `_type` | `SourceInfo.kind` | Примечание |
|---|---|---|
| `video` | `SINGLE` | один элемент |
| `playlist` | `COLLECTION` | элементы с `position` |
| `multi_video` | `COLLECTION` | в v1 трактуем как коллекцию; полноценные `POST` — отдельная задача для сайтовых загрузчиков |
| `url` / `url_transparent` | — | должен быть развёрнут экстрактором; одиночный `url` у такого элемента не считается прямым медиа; неразвёрнутый флат-элемент остаётся `UNRESOLVED`/`FLAT` с `page_url` |

**`SourceInfo`:**

- `id`, `title`, `creator` (`uploader`/`channel`/`creator`), `publisher` (только если источник явно его отдаёт; не путать с uploader), `description`, `thumbnails`, `warnings`.
- `url` — канонический URL (`webpage_url`/исходный, нормализованный); `source == "ytdlp"` (у наследников — их имя).

**`MediaItem`:**

- `id` из `id`/`display_id`; `title` — `track` или `title` (с очисткой дубля исполнителя, если сайт дал `Artist - Track` и отдельного `artist`); `creator` — `creator`/`uploader`/`channel`; `artists` — `artists`/`artist`, fallback `creator`; `album`, `album_artists`, `track_number`/`disc_number` — только если есть в модели или в `extras`.
- `duration` (сек), `release_date` из `release_date`/`upload_date`/`timestamp` → `PartialDate` (неполные даты допустимы); `live_status` из `live_status`/`is_live`.
- `page_url` — `webpage_url` или `url`; для плоских элементов коллекций — каноническая страница элемента.
- `suggested_stem` — предпочтительно `"{creator} - {title}"`, если creator и title не дублируют друг друга, иначе `title`, иначе `id`. Это только staging-подсказка.
- `thumbnails` — нормализованные кандидаты из `thumbnails`/`thumbnail` (с заполненными `width`/`height`/`ext`/`mime`/`filesize`/`preference`/`source`); без сетевых проверок.
- `subtitles` — из `subtitles` и `automatic_captions`: `language`, `name`, `ext`, `mime`, `is_automatic`; без URL в модели.
- `resolution`: `FLAT` для флат-элементов; `FULL` при наличии вариантов; `UNRESOLVED` если элемент не удалось разобрать.
- `extras`: только небольшие несекретные поля (например, `extractor_key`, `availability`, `uploader_id`, `view_count`, `tags` при необходимости). Транспортные поля (`cookies`, `http_headers`, `manifest_url`, `fragments`, `requested_formats`), подписанные URL и `_`-поля `yt-dlp` не попадают.

---

## 6. Варианты и рекомендации

### 6.1. Построение вариантов

Исходные `formats` (или сам элемент, если это direct-медиа с `url` и `_type` не `url`/`url_transparent`) делятся на:

- **video-only** (есть видео, нет аудио);
- **audio-only** (есть аудио, нет видео; учитывать форматы без явных `acodec`, но с признаком audio в `format_id`/`format_note`);
- **progressive** (видео+аудио в одном файле).

Далее:

1. Каждый video-only поток паруется с подходящим audio-only: приоритет тому же контейнеру (`mp4` ↔ `m4a`, `webm` ↔ `webm`/`opus`), оригинальному языку, максимальному `abr`; без экзотических кодеков, если есть альтернативы. Результат — вариант `AUDIO_VIDEO`, `selector = "{video_format_id}+{audio_format_id}"`, `requires_merge=True`, `requires_ffmpeg=True`, `filesize` — сумма/оценка суммы.
2. Progressive потоки → варианты `AUDIO_VIDEO` с `selector = format_id`, `requires_merge=False`.
3. Video-only без пары → `VIDEO` (беззвучное видео), `downloadable=True`, если поток доступен.
4. Audio-only → `AUDIO` для каждого осмысленно различающегося формата (язык/контейнер/кодек/битрейт), `filesize` из формата. Транскодирование в mp3 не предлагается.
5. Если нативных audio-only форматов нет, но есть пригодный видео/прогрессивный поток, добавляется fallback-вариант `AUDIO` (`requires_ffmpeg=True`, внутренний `selector` с пометкой извлечения аудио): загрузчик скачает видео, извлечёт аудио-дорожку ffmpeg'ом в подходящий контейнер и удалит исходный видеофайл. Это явный вариант, видимый в `variants`.
6. `formats` пустые у `UNRESOLVED`/`FLAT` элемента — вариантов нет.
7. Мусорные служебные форматы (storyboard, `mhtml`, форматы без потоков) пропускаются.

Поля `StreamInfo` заполняются из формата: `role`, `format_id`, `codec` (нормализованный), `ext`, `width`/`height`/`fps`, `bitrate_kbps` (tbr/abr), `sample_rate`/`channels`, `language`, `dynamic_range`, `filesize`/`filesize_approx`, `protocol`, `drm`. URL потоков не сохраняется.

Недоступность варианта (`downloadable=False` + `unavailable_reason`):

- `has_drm is True` (или явный DRM-признак) — DRM;
- `availability` в `private`/`premium_only`/`subscriber_only`/`members_only` без соответствующей авторизации;
- live/upcoming (см. ниже);
- нет ни `url`, ни `fragments` у формата.

`availability="public"` и прочие обычные статусы — доступен. `live_status`: `UPCOMING` и текущий `LIVE` в v1 — недоступны для скачивания (`downloadable=False`, причина `live`/`upcoming`); `WAS_LIVE` (и `POST_LIVE` из yt-dlp, сводимый к `WAS_LIVE`) скачивается как обычное видео/аудио.

**ID и сортировка:** детерминированные читаемые id (`1080p-mp4`, `480p-webm`, `audio-m4a-128`, `audio-opus-160`, `audio-mp3-320`, `video-720p-mp4`), при коллизиях — числовой суффикс. Порядок: видео-варианты по убыванию качества, затем аудио (по качеству). Библиотека показывает **все осмысленно различающиеся варианты** (разные форматы/контейнеры/кодеки/битрейты/разрешения/языки), не схлопывая их по качеству: бот/UI сам решает, показывать только рекомендованный или давать выбор. Отбрасываются только точные дубликаты (тот же фактический селектор/потоки) и служебный мусор; HLS/DASH-варианты, различающиеся протоколом/качеством, сохраняются, если представляют отдельный вариант.

### 6.2. Рекомендации по умолчанию

`recommend(item)` для универсального загрузчика:

- **video:** максимальное качество (высота, FPS, HDR), при равенстве — `mp4`, затем порядок кодеков `h264 → h265 → vp9 → av1`, предпочтение AAC-аудио и оригинальному языку дорожки, затем битрейт; только среди `downloadable`.
- **audio:** предпочтение `m4a`/AAC с максимальным битрейтом; если такого нет — лучший оригинальный audio-only без транскодирования; только среди `downloadable`.
- **image/document:** первый доступный вариант соответствующего вида (если загрузчик их отдаёт).
- Если варианта для сценария нет — соответствующее поле `None`. Рекомендованный id всегда существует у элемента.

Сайтовые загрузчики могут переопределить `recommend` (см. YouTube и Яндекс.Музыку).

---

## 7. Скачивание

Для выбранного `LoaderDownloadTask` (`item`, `variant`, `target_dir`, `output_stem`):

1. Проверить зависимости: `ffmpeg` при `requires_merge`/`requires_ffmpeg`; `ffprobe` при необходимости валидации; при отсутствии — `DependencyMissing` до сети.
2. Проверить профиль (cookies, если нужен, права файла) и `variant.downloadable`.
3. Создать `YoutubeDL` с базовыми опциями + опции скачивания:
   - `format = variant.selector`;
   - `noplaylist = True`;
   - `paths = {"home": str(target_dir), "temp": str(target_dir / "tmp")}`;
   - `outtmpl = {"default": f"{output_stem}.%(ext)s"}`;
   - `skip_download = False`;
   - `writethumbnail = False`, `writeinfojson = False` — превью и info-сайдкары не задача `acquire`;
   - `overwrites` не нужен (каталог элемента пуст); `continuedl` — по усмотрению, временные файлы не должны оставаться;
   - субтитры: `writesubtitles` / `writeautomaticsub` / `subtitleslangs` по эффективным полям своего конфига (`subtitle_mode`/`subtitle_languages`/`include_auto_subtitles`, унаследованным от `AcquireConfig`): `all` — все ручные дорожки + автоматические только исходного языка при `include_auto_subtitles=True` (без авто-переводов на все языки), `languages` — из списка языков, `none` — выключено; `subtitlesformat = "best"`;
   - `merge_output_format` — целевой контейнер варианта, если `requires_merge` (ffmpeg склеит сразу в него);
   - постпроцессоры — **никаких** метаданных/обложек/встраивания субтитров; только необходимое объединение или извлечение аудио для fallback-варианта `AUDIO` (видеофайл после извлечения удаляется);
   - `progress_hooks` / `postprocessor_hooks` → события `ProgressEvent`, проверка `CancelToken`.
4. URL для скачивания: `item.page_url or source_info.url`. `yt-dlp` заново извлечёт свежие подписанные ссылки; если селектор больше не матчится — `variant_unavailable`.
5. Собрать реальные результаты из `info`/каталога `target_dir`, не доверять шаблону имени: основной медиафайл и сайдкары субтитров (`<stem>.<lang>.<ext>`). Игнорировать `tmp/`, `.part`, `.ytdl` и прочие временные файлы.
6. Проверить: файл существует, не пуст, расширение/тип согласуются с вариантом; для видео/аудио — при необходимости базовая проверка целостности. Содержимое тегов не читается и не пишется.
7. Вернуть `LoaderDownloadOutput(path, sidecars, warnings)`.
8. При ошибке/отмене убрать временные/частичные файлы в `target_dir`; отмена — `AcquireCancelled`, ошибка — типизированная `AcquireError`.

Для нескольких `selections` `acquire` вызывает загрузчик по одному элементу; загрузчик не обязан поддерживать пакетное скачивание.

---

## 8. Превью

`fetch_thumbnail(source_info, thumbnail, max_bytes, ctx)`:

- скачивает изображение через сетевой слой `yt-dlp` с профилем источника (cookies/proxy/user_agent), чтобы защищённые CDN тоже работали;
- читает не больше `max_bytes + 1`, проверяет сигнатуру JPEG/PNG/WebP/GIF и MIME, не пишет файл;
- возвращает `ThumbnailAsset(data, mime, width, height)` (размеры — из `Thumbnail`, если известны);
- при пустом ответе/превышении лимита/404 — типизированная ошибка; вызывающий может попробовать следующего кандидата;
- не кэширует на диск; допустим ограниченный in-memory кэш внутри инструмента (не обязателен в v1).

---

## 9. Ошибки `yt-dlp` → ошибки `acquire`

Маппинг делается в адаптере (`yt_dlp_errors`): по классам исключений (`DownloadError`, `ExtractorError`, `UnsupportedError`, `GeoRestrictedError`, `PostProcessingError`, `DownloadCancelled`) и, где нужно, по полям/тексту для определения причины. Текст используется для классификации и сообщения, но не как протокол управления.

Основные соответствия:

| Причина | Класс / код |
|---|---|
| неизвестный/неподдерживаемый URL | `UnsupportedUrl`, `unsupported_url` |
| требуется логин/cookies/bot-check/401/403/private/members-only/age | `SourceError`, `auth_required` |
| недоступно в регионе/geo | `SourceError`, `geo_blocked` |
| 429/too many requests | `SourceError`, `rate_limited` (`retryable=True`) |
| DRM/has_drm | `SourceError`, `drm_protected` |
| удалено/недоступно/404 | `SourceError`, `unavailable` |
| нет форматов/selected format unavailable | `SourceError`, `no_formats` / `variant_unavailable` |
| ошибка постобработки ffmpeg | `SourceError`, `postprocess_failed` |
| прочие сбои скачивания | `SourceError`, `download_failed` (`retryable` по ситуации) |
| нет зависимости | `DependencyMissing` с конкретным кодом |
| отмена | `AcquireCancelled` |

`hint` — практическое действие: обновить cookies, проверить прокси, обновить `yt-dlp`, установить ffmpeg/плагин. Публичные сообщения/подсказки формируются без секретов и подписанных URL (не подстановкой сырого текста исключения); сырые детали остаются в диагностическом логе приложения.

---

## 10. `doctor`

Офлайн (`check_network=False`):

- `yt-dlp` импортируется, версия не ниже минимальной;
- `ffmpeg`/`ffprobe` доступны (для `ytdlp`: FAIL/WARN — ffmpeg нужен для merge-вариантов; отсутствие фиксируется понятным кодом);
- `deno`/`yt-dlp-ejs` — для универсального загрузчика это предупреждение (не все сайты требуют JS), для YouTube — FAIL (см. свой документ);
- cookie-профиль: файл существует/читаем/права (браузерные cookies в v1 не поддерживаются);
- `impersonate`: при заданном значении проверить доступность `curl_cffi`, иначе FAIL/WARN;
- прокси: синтаксис URL/списка, без вывода учётных данных;
- `cachedir=False` и прочие фиксированные опции — не настройки, проверять нечего.

`check_network=True`: лёгкая проверка связности (например, запрос к известному URL через настроенный прокси) без обязательного извлечения реального медиа; результат не должен содержать секреты. По умолчанию сеть не используется.

---

## 11. Тестирование

- **Маппер:** фикстуры `info_dict` (generic-сайты, Vimeo/Bandcamp-подобные, playlist, `multi_video`, direct audio/video, flat/url_transparent, пустые форматы), проверка всех полей, `page_url`, `resolution`, `extras`, отсутствия transport-полей и секретов.
- **Варианты:** pairing video+audio (контейнер/язык/битрейт), progressive, все различающиеся audio-only варианты (разные битрейты/кодеки), fallback `AUDIO`-извлечение при отсутствии аудио-форматов, video-only без аудио, DRM/private/unavailable, storyboard-мусор, детерминированные id и сортировка, суммы `filesize`.
- **Рекомендации:** video/audio приоритеты, fallback без transcoding, отсутствие вариантов.
- **Опции `YoutubeDL`:** захват опций через фейковый `YoutubeDL`/monkeypatch: cookies passthrough, proxy, timeout/retries, js_runtimes, `noplaylist=True`, `extract_flat`, `playlist_items`, запрет metadata/thumbnail postprocessors, `paths`/`outtmpl`.
- **Скачивание:** фейковый backend/локальный файл: сбор реального пути, сайдкары субтитров, удаление временных файлов и исходного видео при извлечении аудио, ошибка постобработки, отмена из progress hook, отсутствие записи вне `target_dir`, отсутствие изменения тегов файла.
- **Ошибки:** таблица маппинга на исключения/тексты, `retryable`, `hint`; публичные сообщения не содержат секретов/подписанных URL; сырые детали не попадают в публичные поля.
- **Превью:** фейковый HTTP-ответ (валидный/невалидный MIME, превышение `max_bytes`, 404), проверка отсутствия записи на диск.
- **Конфиг:** наследование `proxy/timeout/retries/cookies_file` и полей субтитров, `validate_self`, `with_overrides`, `save_field`.
- **Doctor:** офлайн-проверки без сети и без создания файлов; `check_network` пробрасывается; выключенный загрузчик — SKIP.

---

## 12. Открытые вопросы

1. **Заголовки/`extractor_args`** — не поддерживаются `ToolConfig` v1; если понадобятся для отдельных сайтов, решить расширение `ToolConfig` (Mapping) или типизированные поля.
2. **Точный набор extras** (tags/categories/счётчики) — оставить минимальным; спорные поля лучше не тащить, пока их никто не использует.
3. **Сложные постпроцессоры** (remux в выбранный контейнер, конвертация субтитров в lrc, произвольный транскод) — в v1 не обещаются; fallback-извлечение аудио при отсутствии аудио-форматов поддерживается. Если понадобится больше — оформить как отдельный вариант/настройку, а не скрытую магию.
4. **Несколько прокси** — уточнить политику перебора (по каждой сетевой ошибке или один раз на вызов) при реализации; конфиг уже хранит упорядоченный кортеж.
