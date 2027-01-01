# Модель данных

Основные дата-классы, которые передаются между `metakiln` и инструментами второго слоя. Здесь только описания данных: настройки (`ToolConfig`), сами `Tool`, ошибки, прогресс и отмена в этот документ не входят.

Общие соглашения:

- все классы — `frozen=True, slots=True`: данные неизменяемы, изменение — только созданием новой структуры;
- коллекции — кортежи (`tuple`) и `Mapping`, без разделяемых мутабельных списков;
- перечисления — `StrEnum`, чтобы значения можно было сериализовать как строки;
- проверка инвариантов происходит при разборе на границе модуля, а не в каждом дата-классе;
- секреты и чувствительные поля (куки, заголовки, токены, прямые stream URL) в эти модели не попадают; URL кандидата превью в `Thumbnail.url` допустим как публичная ссылка-кандидат для `fetch_thumbnail`, но не должен содержать секретный токен;
- свободные словари `extras`/`details`/`payload` — только необязательные небольшие несекретные сведения в JSON-совместимых типах (примитивы, кортежи/списки, словари со строковыми ключами); ядро не принимает по ним решений и не заменяет ими явные поля модели; сырые ответы источников, произвольные объекты, `bytes`, `Path` и секреты туда не кладут.

```python
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
```

---

## 1. Общие значения и перечисления

```python
class InputKind(StrEnum):
    URL = "url"
    TEXT = "text"
    LOCAL_FILE = "local_file"
    LOCAL_DIR = "local_dir"


class MediaKind(StrEnum):
    """Технический тип медиа в элементе или варианте скачивания."""
    AUDIO = "audio"
    VIDEO = "video"
    AUDIO_VIDEO = "audio_video"
    IMAGE = "image"
    ANIMATED_IMAGE = "animated_image"
    DOCUMENT = "document"
    UNKNOWN = "unknown"


class ContentKind(StrEnum):
    """Смысловой класс контента для правил слияния."""
    MUSIC = "music"
    VIDEO = "video"
    OTHER = "other"
    UNKNOWN = "unknown"


class SourceKind(StrEnum):
    """Форма источника: одиночное медиа, пост или коллекция."""
    SINGLE = "single"
    POST = "post"
    COLLECTION = "collection"


class ResolutionState(StrEnum):
    """Насколько полно разобран элемент."""
    FULL = "full"
    FLAT = "flat"
    UNRESOLVED = "unresolved"


class LiveStatus(StrEnum):
    LIVE = "live"
    UPCOMING = "upcoming"
    WAS_LIVE = "was_live"
    NOT_LIVE = "not_live"
    UNKNOWN = "unknown"


class MediaUse(StrEnum):
    """Пользовательское назначение варианта."""
    AUDIO = "audio"
    VIDEO = "video"
    IMAGE = "image"
    DOCUMENT = "document"


class StreamRole(StrEnum):
    VIDEO = "video"
    AUDIO = "audio"
    IMAGE = "image"
    DOCUMENT = "document"


class ArtworkKind(StrEnum):
    FRONT = "front"
    BACK = "back"
    ARTIST = "artist"
    LOGO = "logo"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class PartialDate:
    """Дата, которая может быть известна не полностью."""
    year: int
    month: int | None = None
    day: int | None = None


@dataclass(frozen=True, slots=True)
class Thumbnail:
    """Кандидат в превью: ссылка и сведения для выбора."""
    url: str
    width: int | None = None
    height: int | None = None
    ext: str | None = None
    mime: str | None = None
    filesize: int | None = None
    preference: int = 0
    source: str | None = None


@dataclass(frozen=True, slots=True)
class Artwork:
    """Изображение обложки/иллюстрации вместе с содержимым."""
    data: bytes
    mime: str
    kind: ArtworkKind = ArtworkKind.FRONT
    description: str | None = None
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True, slots=True)
class Lyrics:
    text: str
    language: str | None = None
    synced: bool = False
```

---

## 2. Канонические метаданные

Единая модель описательных метаданных, не зависящая от формата контейнера. Используется в `merge` как итог и в `write` как то, что нужно записать.

```python
@dataclass(frozen=True, slots=True)
class AudioMetadata:
    album: str | None = None
    album_artists: tuple[str, ...] = ()
    album_sort: str | None = None
    track_number: int | None = None
    track_total: int | None = None
    disc_number: int | None = None
    disc_total: int | None = None
    compilation: bool | None = None
    label: str | None = None
    isrc: str | None = None
    bpm: int | None = None
    key: str | None = None
    rating: int | None = None
    replaygain: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class VideoMetadata:
    show: str | None = None
    season: int | None = None
    episode: int | None = None
    episode_id: str | None = None
    network: str | None = None
    director: tuple[str, ...] = ()
    writer: tuple[str, ...] = ()
    synopsis: str | None = None
    keywords: tuple[str, ...] = ()
    location: str | None = None


@dataclass(frozen=True, slots=True)
class MediaMetadata:
    """Полный набор описательных метаданных."""
    title: str | None = None
    title_sort: str | None = None
    artists: tuple[str, ...] = ()
    artist_sort: str | None = None
    date: PartialDate | None = None
    original_date: PartialDate | None = None
    release_date: PartialDate | None = None
    genre: tuple[str, ...] = ()
    comment: str | None = None
    composer: tuple[str, ...] = ()
    conductor: tuple[str, ...] = ()
    producer: tuple[str, ...] = ()
    copyright: str | None = None
    language: str | None = None
    mood: str | None = None
    work: str | None = None
    subtitle: str | None = None
    lyrics: Lyrics | None = None
    artwork: tuple[Artwork, ...] = ()
    audio: AudioMetadata | None = None
    video: VideoMetadata | None = None
    ids: Mapping[str, str] = field(default_factory=dict)
    extra: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
```

---

## 3. `search`

```python
@dataclass(frozen=True, slots=True)
class SearchQuery:
    """Параметры одного поискового запроса."""
    text: str
    source: str | None = None          # разовое сужение на источник
    media_kind: MediaKind | None = None


@dataclass(frozen=True, slots=True)
class SearchCandidate:
    source: str
    url: str
    title: str
    id: str | None = None
    creator: str | None = None
    duration: float | None = None
    published_at: PartialDate | None = None
    thumbnails: tuple[Thumbnail, ...] = ()
    score: float = 0.0
    reason: str | None = None          # почему кандидат здесь
    extras: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchResult:
    query: SearchQuery
    candidates: tuple[SearchCandidate, ...] = ()
    warnings: tuple[str, ...] = ()
```

---

## 4. `acquire`

### 4.1. Источник и его описание

```python
@dataclass(frozen=True, slots=True)
class ThumbnailAsset:
    """Содержимое превью, полученное через acquire."""
    data: bytes
    mime: str
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True, slots=True)
class StreamInfo:
    """Один поток внутри варианта скачивания."""
    role: StreamRole
    format_id: str | None = None
    codec: str | None = None
    ext: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    bitrate_kbps: float | None = None
    sample_rate: int | None = None
    channels: int | None = None
    language: str | None = None
    dynamic_range: str | None = None
    filesize: int | None = None
    filesize_approx: int | None = None
    protocol: str | None = None
    drm: bool = False


@dataclass(frozen=True, slots=True)
class Recommendations:
    """Идентификаторы вариантов, которые источник считает лучшими."""
    audio: str | None = None
    video: str | None = None
    image: str | None = None
    document: str | None = None


@dataclass(frozen=True, slots=True)
class DownloadVariant:
    """Один выходной файл, который можно получить из элемента."""
    id: str
    label: str
    kind: MediaKind
    container: str | None = None
    streams: tuple[StreamInfo, ...] = ()
    selector: str | None = None
    filesize: int | None = None
    filesize_approx: int | None = None
    requires_merge: bool = False
    requires_ffmpeg: bool = False
    downloadable: bool = True
    unavailable_reason: str | None = None


@dataclass(frozen=True, slots=True)
class SubtitleTrack:
    language: str
    ext: str | None = None
    name: str | None = None
    mime: str | None = None
    is_automatic: bool = False


@dataclass(frozen=True, slots=True)
class MediaItem:
    """Один элемент источника: трек, видео, запись плейлиста и т.п."""
    id: str
    title: str
    kind: MediaKind = MediaKind.UNKNOWN
    creator: str | None = None
    artists: tuple[str, ...] = ()
    album: str | None = None
    album_artists: tuple[str, ...] = ()
    duration: float | None = None
    release_date: PartialDate | None = None
    live_status: LiveStatus = LiveStatus.UNKNOWN
    page_url: str | None = None
    suggested_stem: str | None = None
    thumbnails: tuple[Thumbnail, ...] = ()
    subtitles: tuple[SubtitleTrack, ...] = ()
    variants: tuple[DownloadVariant, ...] = ()
    recommendations: Recommendations = field(default_factory=Recommendations)
    resolution: ResolutionState = ResolutionState.FULL
    position: int | None = None
    group_id: str | None = None
    warnings: tuple[str, ...] = ()
    extras: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SourceInfo:
    """Результат разведки ссылки."""
    source: str
    url: str
    kind: SourceKind
    items: tuple[MediaItem, ...] = ()
    id: str | None = None
    title: str | None = None
    creator: str | None = None
    publisher: str | None = None
    description: str | None = None
    thumbnails: tuple[Thumbnail, ...] = ()
    warnings: tuple[str, ...] = ()
```

### 4.2. Параметры скачивания

```python
class InspectMode(StrEnum):
    FLAT = "flat"
    FULL = "full"


@dataclass(frozen=True, slots=True)
class InspectRequest:
    url: str
    mode: InspectMode = InspectMode.FULL


@dataclass(frozen=True, slots=True)
class VariantById:
    """Выбран конкретный вариант скачивания."""
    variant_id: str


@dataclass(frozen=True, slots=True)
class VariantForUse:
    """Выбран вариант по назначению (аудио, видео и т.п.)."""
    use: MediaUse


type VariantChoice = VariantById | VariantForUse


@dataclass(frozen=True, slots=True)
class ItemSelection:
    item_id: str
    variant: VariantChoice


@dataclass(frozen=True, slots=True)
class DownloadRequest:
    url: str
    selections: tuple[ItemSelection, ...]
    # Снимок результата inspect: если передан, download не выполняет
    # полную повторную разведку источника (загрузчик всё равно получает
    # свежие данные для скачивания конкретного элемента/варианта).
    # request.url при этом должен совпадать с source_info.url (канонический URL).
    source_info: SourceInfo | None = None
```

### 4.3. Результат скачивания

```python
@dataclass(frozen=True, slots=True)
class AcquiredFile:
    path: Path
    item_id: str
    variant_id: str
    sidecars: tuple[Path, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DownloadFailure:
    item_id: str
    message: str
    retryable: bool = False
    variant_id: str | None = None
    code: str = "download_failed"
    hint: str | None = None


@dataclass(frozen=True, slots=True)
class DownloadResult:
    source_info: SourceInfo
    files: tuple[AcquiredFile, ...] = ()
    failures: tuple[DownloadFailure, ...] = ()
    warnings: tuple[str, ...] = ()
```

---

## 5. `analyze`

Кандидат — это одно наблюдение о поле метаданных. Он ещё не выбран и не записан, у него есть происхождение и уверенность.

```python
@dataclass(frozen=True, slots=True)
class Claim[T]:
    """Кандидат значения метаданных.

    ``field`` — путь поля в ``MediaMetadata``: ``"title"``, ``"artists"``,
    ``"audio.album"``, ``"video.season"``, ``"artwork"``, ``"lyrics"`` и т.п.
    ``source`` — откуда пришло наблюдение: анализатор или внешний источник.
    """
    field: str
    value: T
    source: str
    confidence: float | None = None
    evidence: str | None = None
    details: Mapping[str, object] = field(default_factory=dict)


class AnalyzerStatus(StrEnum):
    OK = "ok"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class Artifact:
    """Производный результат анализа, не являющийся полем метаданных."""
    kind: str                          # "acoustic_features", "vocal_features", ...
    source: str
    mime: str | None = None
    data: bytes | None = None
    payload: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AnalyzerReport:
    analyzer: str
    status: AnalyzerStatus
    message: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AnalyzeRequest:
    path: Path
    source_info: SourceInfo | None = None
    item_id: str | None = None
    existing: MediaMetadata | None = None
    context_url: str | None = None
    context_query: str | None = None
    only_analyzers: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class AnalysisResult:
    path: Path
    claims: tuple[Claim[object], ...] = ()
    artifacts: tuple[Artifact, ...] = ()
    analyzers: tuple[AnalyzerReport, ...] = ()
    warnings: tuple[str, ...] = ()
```

---

## 6. `merge`

```python
@dataclass(frozen=True, slots=True)
class MergeHints:
    """Разовые пожелания пользователя по конкретному файлу."""
    title: str | None = None
    fields: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MergeInput:
    source_info: SourceInfo | None = None
    item_id: str | None = None
    existing: MediaMetadata | None = None
    analysis: AnalysisResult | None = None
    hints: MergeHints | None = None
    files: tuple[Path, ...] = ()


@dataclass(frozen=True, slots=True)
class FieldDecision:
    """Что выбрано для поля и что осталось в альтернативах."""
    field: str
    chosen: Claim[object] | None = None
    alternatives: tuple[Claim[object], ...] = ()
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class MergeResult:
    metadata: MediaMetadata
    title: str
    content_kind: ContentKind = ContentKind.UNKNOWN
    decisions: tuple[FieldDecision, ...] = ()
    files: tuple[Path, ...] = ()
    warnings: tuple[str, ...] = ()
```

---

## 7. `write`

```python
@dataclass(frozen=True, slots=True)
class WriteRequest:
    path: Path
    metadata: MediaMetadata
    title: str


class WriteStatus(StrEnum):
    WRITTEN = "written"
    SKIPPED = "skipped"
    TRUNCATED = "truncated"
    CONVERTED = "converted"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class FieldWriteOutcome:
    field: str
    status: WriteStatus
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class WrittenSidecar:
    path: Path
    kind: str
    mime: str | None = None


@dataclass(frozen=True, slots=True)
class WriteResult:
    source_path: Path
    final_path: Path
    sidecars: tuple[WrittenSidecar, ...] = ()
    fields: tuple[FieldWriteOutcome, ...] = ()
    warnings: tuple[str, ...] = ()
```

---

## 8. Корневой `metakiln`

```python
@dataclass(frozen=True, slots=True)
class UserInput:
    raw: str
    kind: InputKind
    url: str | None = None
    query: str | None = None
    paths: tuple[Path, ...] = ()


@dataclass(frozen=True, slots=True)
class MetaKilnResult:
    """Результат высокоуровневого сценария."""
    input: UserInput
    search: SearchResult | None = None
    selected: SearchCandidate | None = None
    source: SourceInfo | None = None
    download: DownloadResult | None = None
    analysis: AnalysisResult | None = None
    merge: MergeResult | None = None
    writes: tuple[WriteResult, ...] = ()
    warnings: tuple[str, ...] = ()
```

---

## 9. Поток данных между модулями

```text
UserInput
  ├─(TEXT)→ SearchResult → выбор SearchCandidate
  ├─(URL)──────────────────────────────────────┐
  └─(LOCAL_FILE/DIR)───────────────────────┐   │
                                           │   ▼
                                           │  SourceInfo ← inspect(url)
                                           │   │
                                           │   ▼
                                           │  DownloadResult ──► файлы + item/variant
                                           │   │
                                           ▼   ▼
                                     AnalysisResult
                                           │
                                           ▼
                    SourceInfo / existing / AnalysisResult / MergeHints
                                           │
                                           ▼
                                      MergeResult
                                           │
                                           ▼
                        WriteRequest → WriteResult
```

- `SearchCandidate` после выбора превращается в ссылку для `acquire`.
- `SourceInfo` и `DownloadResult` передают `merge` сведения источника и файлы.
- `SourceInfo` из `inspect` может быть передан в `DownloadRequest.source_info`, чтобы `download` не разведывал источник повторно; идентификаторы элементов/вариантов при этом берутся из этого снимка.
- `AnalysisResult` содержит только кандидатов и производные материалы; выбор делает `merge`.
- `MergeResult` — единственный источник итоговых метаданных и логического названия для `write`.
- Для коллекции итоговый поток повторяется по выбранным элементам; общие источники и ошибки остаются в `SourceInfo` и результатах шагов.
