from __future__ import annotations

import copy
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import ClassVar, override

import pytest

from metakiln.tools.tool_config import (
    UNSET,
    ConfigFileError,
    ConfigNotLoaded,
    ConfigParseError,
    ConfigPathError,
    ConfigReadOnly,
    ConfigValueError,
    ToolConfig,
)


class Mode(StrEnum):
    FAST = "fast"
    SLOW = "slow"


@dataclass
class YouTubeConfig(ToolConfig):
    NAME: ClassVar[str] = "youtube"

    cookies_file: Path | None = field(default=None, metadata={"inherit": True})
    proxy: tuple[str, ...] = field(default=(), metadata={"inherit": True})
    user_agent: str | None = None
    timeout: float = field(default=20.0, metadata={"inherit": True})
    retries: int = field(default=3, metadata={"inherit": True})
    mode: Mode = Mode.FAST

    @override
    def validate_self(self) -> None:
        if self.retries < 0:
            raise ConfigValueError("retries must be >= 0")


@dataclass
class YtDlpConfig(ToolConfig):
    NAME: ClassVar[str] = "ytdlp"

    cookies_file: Path | None = field(default=None, metadata={"inherit": True})
    proxy: tuple[str, ...] = field(default=(), metadata={"inherit": True})
    user_agent: str | None = None


@dataclass
class AcquireConfig(ToolConfig):
    NAME: ClassVar[str] = "acquire"

    staging_dir: Path = Path("/tmp/metakiln-staging")
    proxy: tuple[str, ...] = field(default=(), metadata={"inherit": True})
    youtube: YouTubeConfig = field(default_factory=YouTubeConfig)
    ytdlp: YtDlpConfig = field(default_factory=YtDlpConfig)


@dataclass
class SearchConfig(ToolConfig):
    NAME: ClassVar[str] = "search"

    limit: int = 10
    proxy: tuple[str, ...] = field(default=(), metadata={"inherit": True})
    enabled: bool = True


@dataclass
class AnalyzeConfig(ToolConfig):
    NAME: ClassVar[str] = "analyze"

    enabled: bool = True


@dataclass
class MetaKilnConfig(ToolConfig):
    NAME: ClassVar[str] = "metakiln"

    proxy: tuple[str, ...] = field(default=(), metadata={"inherit": True})
    cookies_file: Path | None = field(default=None, metadata={"inherit": True})
    timeout: float = field(default=20.0, metadata={"inherit": True})
    search: SearchConfig = field(default_factory=SearchConfig)
    acquire: AcquireConfig = field(default_factory=AcquireConfig)
    analyze: AnalyzeConfig = field(default_factory=AnalyzeConfig)


def write_file(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def test_load_defaults_without_files(tmp_path: Path) -> None:
    config = MetaKilnConfig.load_from_dir(tmp_path)

    assert config.path == "metakiln"
    assert config.source_path == tmp_path / "metakiln" / "metakiln.toml"
    assert config.proxy == ()
    assert config.cookies_file is None
    assert config.timeout == 20.0
    assert config.acquire.path == "metakiln.acquire"
    assert config.acquire.staging_dir == Path("/tmp/metakiln-staging")
    assert config.acquire.youtube.path == "metakiln.acquire.youtube"
    assert config.acquire.youtube.source_path == (
        tmp_path / "metakiln" / "acquire" / "youtube" / "youtube.toml"
    )
    assert config.warnings == []
    assert not (tmp_path / "metakiln").exists()


def test_standalone_loading_and_public_path(tmp_path: Path) -> None:
    write_file(
        tmp_path / "youtube" / "youtube.toml",
        'proxy = ["http://p1:8080", "http://p2:8080"]\ntimeout = 15\nmode = "slow"\n',
    )

    config = YouTubeConfig.load_from_dir(tmp_path)

    assert config.path == "youtube"
    assert config.source_path == tmp_path / "youtube" / "youtube.toml"
    assert config.proxy == ("http://p1:8080", "http://p2:8080")
    assert config.timeout == 15.0
    assert config.mode is Mode.SLOW


def test_unknown_keys_are_warnings_aggregated(tmp_path: Path) -> None:
    write_file(tmp_path / "metakiln" / "metakiln.toml", "unknown_root = 1\n")
    write_file(
        tmp_path / "metakiln" / "acquire" / "youtube" / "youtube.toml",
        "unknown_leaf = true\n",
    )

    config = MetaKilnConfig.load_from_dir(tmp_path)

    warning_paths = {warning.path for warning in config.warnings}
    assert "metakiln.unknown_root" in warning_paths
    assert "metakiln.acquire.youtube.unknown_leaf" in warning_paths
    assert config.acquire.youtube.warnings[0].path == (
        "metakiln.acquire.youtube.unknown_leaf"
    )


def test_broken_toml_raises_parse_error(tmp_path: Path) -> None:
    bad_file = tmp_path / "metakiln" / "metakiln.toml"
    write_file(bad_file, "proxy = [\n")

    with pytest.raises(ConfigParseError) as exc_info:
        _ = MetaKilnConfig.load_from_dir(tmp_path)

    assert exc_info.value.source == bad_file
    assert exc_info.value.path == "metakiln"


def test_wrong_type_raises_value_error_with_path_and_file(tmp_path: Path) -> None:
    file = tmp_path / "metakiln" / "search" / "search.toml"
    write_file(file, 'limit = "ten"\n')

    with pytest.raises(ConfigValueError) as exc_info:
        _ = MetaKilnConfig.load_from_dir(tmp_path)

    assert exc_info.value.path == "metakiln.search.limit"
    assert exc_info.value.source == file


def test_config_file_as_directory_raises_file_error(tmp_path: Path) -> None:
    (tmp_path / "metakiln" / "metakiln.toml").mkdir(parents=True)

    with pytest.raises(ConfigFileError):
        _ = MetaKilnConfig.load_from_dir(tmp_path)


def test_validate_self_gets_path_and_source(tmp_path: Path) -> None:
    youtube_file = tmp_path / "metakiln" / "acquire" / "youtube" / "youtube.toml"
    write_file(youtube_file, "retries = -1\n")

    with pytest.raises(ConfigValueError) as exc_info:
        _ = MetaKilnConfig.load_from_dir(tmp_path)

    assert exc_info.value.path == "metakiln.acquire.youtube"
    assert exc_info.value.source == youtube_file


def test_save_field_writes_only_target_file_and_preserves_unknown_and_comments(
    tmp_path: Path,
) -> None:
    root_file = tmp_path / "metakiln" / "metakiln.toml"
    search_file = tmp_path / "metakiln" / "search" / "search.toml"
    youtube_file = tmp_path / "metakiln" / "acquire" / "youtube" / "youtube.toml"
    write_file(
        root_file,
        '# root comment\nproxy = ["http://global:8080"]\nunknown_keep = 1\n',
    )
    write_file(search_file, "limit = 5\n")
    write_file(youtube_file, "# youtube comment\nunknown_leaf = 2\n")

    config = MetaKilnConfig.load_from_dir(tmp_path)
    root_before = root_file.read_text(encoding="utf-8")
    search_before = search_file.read_text(encoding="utf-8")

    config.save_field("metakiln.acquire.youtube.proxy", ["http://leaf:8080"])

    assert root_file.read_text(encoding="utf-8") == root_before
    assert search_file.read_text(encoding="utf-8") == search_before
    youtube_text = youtube_file.read_text(encoding="utf-8")
    assert "# youtube comment" in youtube_text
    assert "unknown_leaf = 2" in youtube_text
    assert "http://leaf:8080" in youtube_text

    reloaded = MetaKilnConfig.load_from_dir(tmp_path)
    assert reloaded.acquire.youtube.proxy == ("http://leaf:8080",)


def test_save_field_creates_missing_file_and_dirs(tmp_path: Path) -> None:
    config = MetaKilnConfig.load_from_dir(tmp_path)

    config.save_field("metakiln.search.limit", 5)

    search_file = tmp_path / "metakiln" / "search" / "search.toml"
    assert search_file.is_file()
    assert "limit = 5" in search_file.read_text(encoding="utf-8")
    assert not (tmp_path / "metakiln" / "metakiln.toml").exists()
    assert not (tmp_path / "metakiln" / "acquire").exists()


def test_save_field_plain_default_removes_key(tmp_path: Path) -> None:
    search_file = tmp_path / "metakiln" / "search" / "search.toml"
    write_file(search_file, "# comment\nlimit = 5\n")

    config = MetaKilnConfig.load_from_dir(tmp_path)
    config.save_field("metakiln.search.limit", 10)

    text = search_file.read_text(encoding="utf-8")
    assert "# comment" in text
    assert "limit" not in text
    assert MetaKilnConfig.load_from_dir(tmp_path).search.limit == 10


def test_save_field_errors_and_atomicity(tmp_path: Path) -> None:
    manual = YouTubeConfig()
    with pytest.raises(ConfigNotLoaded):
        manual.save_field("youtube.timeout", 10.0)

    config = MetaKilnConfig.load_from_dir(tmp_path)
    with pytest.raises(ConfigPathError):
        config.save_field("metakiln.unknown.field", 1)
    with pytest.raises(ConfigPathError):
        config.save_field("metakiln.acquire", 1)
    with pytest.raises(ConfigPathError):
        config.save_field("other.search.limit", 1)
    with pytest.raises(ConfigValueError):
        config.save_field("metakiln.search.limit", "bad")
    with pytest.raises(ConfigValueError):
        config.save_field("metakiln.acquire.youtube.retries", -1)
    assert config.search.limit == 10
    assert config.acquire.youtube.retries == 3


def test_relative_path_resolution_and_save(tmp_path: Path) -> None:
    youtube_file = tmp_path / "metakiln" / "acquire" / "youtube" / "youtube.toml"
    write_file(youtube_file, 'cookies_file = "cookies.txt"\n')

    config = MetaKilnConfig.load_from_dir(tmp_path)
    expected = (youtube_file.parent / "cookies.txt").resolve()
    assert config.acquire.youtube.cookies_file == expected

    config.save_field("metakiln.acquire.youtube.cookies_file", "sub/cookies.txt")
    expected_new = (youtube_file.parent / "sub" / "cookies.txt").resolve()
    assert config.acquire.youtube.cookies_file == expected_new
    reloaded = MetaKilnConfig.load_from_dir(tmp_path)
    assert reloaded.acquire.youtube.cookies_file == expected_new


def test_save_to_dir_for_manual_config(tmp_path: Path) -> None:
    config = YouTubeConfig(proxy=("http://manual:8080",), timeout=12.0)
    assert config.source_path is None
    with pytest.raises(ConfigNotLoaded):
        config.save()

    target = tmp_path / "config"
    write_file(
        target / "youtube" / "youtube.toml",
        "unknown_keep = 5\n",
    )
    config.save_to_dir(target)

    youtube_file = target / "youtube" / "youtube.toml"
    assert youtube_file.is_file()
    text = youtube_file.read_text(encoding="utf-8")
    assert "unknown_keep = 5" in text
    assert "proxy" in text
    assert "timeout" in text
    assert config.source_path == youtube_file
    reloaded = YouTubeConfig.load_from_dir(target)
    assert reloaded.proxy == ("http://manual:8080",)
    assert reloaded.timeout == 12.0


def test_replace_file_is_atomic_and_does_not_touch_toml(tmp_path: Path) -> None:
    youtube_file = tmp_path / "metakiln" / "acquire" / "youtube" / "youtube.toml"
    write_file(youtube_file, 'cookies_file = "cookies.txt"\n')
    config = MetaKilnConfig.load_from_dir(tmp_path)
    toml_before = youtube_file.read_text(encoding="utf-8")

    config.replace_file("metakiln.acquire.youtube.cookies_file", b"cookie-data")

    cookie_file = youtube_file.parent / "cookies.txt"
    assert cookie_file.read_bytes() == b"cookie-data"
    assert youtube_file.read_text(encoding="utf-8") == toml_before

    with pytest.raises(ConfigValueError):
        config.replace_file("metakiln.acquire.youtube.proxy", b"x")


def test_replace_file_none_value_fails(tmp_path: Path) -> None:
    config = MetaKilnConfig.load_from_dir(tmp_path)
    with pytest.raises(ConfigValueError):
        config.replace_file("metakiln.acquire.youtube.cookies_file", b"x")


def test_clone_and_deepcopy_are_independent(tmp_path: Path) -> None:
    config = MetaKilnConfig.load_from_dir(tmp_path)
    clone = config.clone()
    assert clone is not config
    assert clone.search is not config.search
    clone.search.limit = 99
    assert config.search.limit == 10

    deep = copy.deepcopy(config)
    assert deep.search is not config.search
    assert copy.deepcopy(UNSET) is UNSET


def test_with_overrides_is_read_only_and_detached(tmp_path: Path) -> None:
    youtube_file = tmp_path / "metakiln" / "acquire" / "youtube" / "youtube.toml"
    write_file(youtube_file, "")
    config = MetaKilnConfig.load_from_dir(tmp_path)

    call_config = config.with_overrides(
        {
            "metakiln.search.limit": 3,
            "metakiln.acquire.youtube.proxy": ["http://call:8080"],
        }
    )

    assert call_config.search.limit == 3
    assert call_config.acquire.youtube.proxy == ("http://call:8080",)
    assert config.search.limit == 10
    assert config.acquire.youtube.proxy == ()
    assert youtube_file.read_text(encoding="utf-8") == ""
    assert call_config.source_path is None
    assert call_config.acquire.youtube.source_path is None
    assert all(node.source_path is None for _p, node in call_config.walk())

    with pytest.raises(ConfigReadOnly):
        call_config.save_field("metakiln.search.limit", 4)
    with pytest.raises(ConfigReadOnly):
        call_config.save()
    with pytest.raises(ConfigReadOnly):
        call_config.save_to_dir(tmp_path / "other")
    with pytest.raises(ConfigReadOnly):
        call_config.replace_file("metakiln.acquire.youtube.cookies_file", b"x")
    with pytest.raises(ConfigReadOnly):
        call_config.clone().save()

    # The original loaded config remains writable.
    config.save_field("metakiln.search.limit", 7)
    assert MetaKilnConfig.load_from_dir(tmp_path).search.limit == 7


def test_with_overrides_none_and_unset_semantics(tmp_path: Path) -> None:
    write_file(
        tmp_path / "metakiln" / "metakiln.toml",
        'proxy = ["http://global:8080"]\n',
    )
    write_file(
        tmp_path / "metakiln" / "acquire" / "acquire.toml",
        'proxy = ["http://acquire:8080"]\n',
    )
    write_file(
        tmp_path / "metakiln" / "acquire" / "youtube" / "youtube.toml",
        'proxy = ["http://youtube:8080"]\n',
    )
    config = MetaKilnConfig.load_from_dir(tmp_path)

    reset = config.with_overrides(
        {
            "metakiln.search.limit": None,
            "metakiln.acquire.youtube.proxy": UNSET,
            "metakiln.acquire.youtube.cookies_file": None,
        }
    )
    assert reset.search.limit == 10
    assert reset.acquire.youtube.proxy == ("http://acquire:8080",)
    assert reset.acquire.youtube.cookies_file is None

    # Invalid override does not mutate the original.
    with pytest.raises(ConfigValueError):
        _ = config.with_overrides({"metakiln.search.limit": "bad"})
    with pytest.raises(ConfigPathError):
        _ = config.with_overrides({"metakiln.search.unknown": 1})
    assert config.search.limit == 10


def test_inheritance_global_branch_leaf_and_explicit_none(tmp_path: Path) -> None:
    root_dir = tmp_path / "metakiln"
    write_file(
        root_dir / "metakiln.toml",
        'proxy = ["http://global1:8080", "http://global2:8080"]\ncookies_file = "root-cookies.txt"\ntimeout = 42.5\n',
    )
    write_file(
        root_dir / "search" / "search.toml",
        "limit = 4\n",
    )
    write_file(
        root_dir / "acquire" / "acquire.toml",
        'proxy = ["http://download:8080"]\n',
    )
    write_file(
        root_dir / "acquire" / "youtube" / "youtube.toml",
        'proxy = ["http://leaf:8080"]\n',
    )
    write_file(
        root_dir / "acquire" / "ytdlp" / "ytdlp.toml",
        'proxy = []\ncookies_file = ""\n',
    )

    config = MetaKilnConfig.load_from_dir(tmp_path)

    assert config.proxy == ("http://global1:8080", "http://global2:8080")
    # search has no local proxy -> inherits root global list
    assert config.search.proxy == ("http://global1:8080", "http://global2:8080")
    # acquire replaces the whole list
    assert config.acquire.proxy == ("http://download:8080",)
    # youtube replaces the whole list, no concatenation
    assert config.acquire.youtube.proxy == ("http://leaf:8080",)
    # ytdlp explicitly disables proxy with []
    assert config.acquire.ytdlp.proxy == ()

    # timeout passes through acquire (which does not declare it) to youtube
    assert config.acquire.youtube.timeout == 42.5

    root_cookies = (root_dir / "root-cookies.txt").resolve()
    assert config.acquire.youtube.cookies_file == root_cookies
    # explicit empty string blocks inherited cookies file
    assert config.acquire.ytdlp.cookies_file is None


def test_inheritance_save_field_updates_descendants_without_touching_files(
    tmp_path: Path,
) -> None:
    root_dir = tmp_path / "metakiln"
    youtube_file = root_dir / "acquire" / "youtube" / "youtube.toml"
    acquire_file = root_dir / "acquire" / "acquire.toml"
    root_file = root_dir / "metakiln.toml"
    write_file(root_file, "")
    write_file(acquire_file, "")
    write_file(youtube_file, "")

    config = MetaKilnConfig.load_from_dir(tmp_path)
    config.save_field("metakiln.proxy", ["http://global:8080"])

    assert config.proxy == ("http://global:8080",)
    assert config.search.proxy == ("http://global:8080",)
    assert config.acquire.youtube.proxy == ("http://global:8080",)
    assert acquire_file.read_text(encoding="utf-8") == ""
    assert youtube_file.read_text(encoding="utf-8") == ""

    config.save_field("metakiln.acquire.proxy", ["http://download:8080"])
    assert config.acquire.youtube.proxy == ("http://download:8080",)
    assert config.search.proxy == ("http://global:8080",)
    assert youtube_file.read_text(encoding="utf-8") == ""

    config.save_field("metakiln.acquire.youtube.proxy", UNSET)
    assert config.acquire.youtube.proxy == ("http://download:8080",)
    assert "proxy" in acquire_file.read_text(encoding="utf-8")

    config.save_field("metakiln.acquire.youtube.timeout", 20.0)
    assert config.acquire.youtube.timeout == 20.0
    assert "timeout" in youtube_file.read_text(encoding="utf-8")
    reloaded = MetaKilnConfig.load_from_dir(tmp_path)
    assert reloaded.acquire.youtube.timeout == 20.0


def test_inherited_empty_list_is_written_even_if_fallback_default(
    tmp_path: Path,
) -> None:
    root_dir = tmp_path / "metakiln"
    root_file = root_dir / "metakiln.toml"
    youtube_file = root_dir / "acquire" / "youtube" / "youtube.toml"
    write_file(root_file, 'proxy = ["http://global:8080"]\n')
    write_file(youtube_file, "")

    config = MetaKilnConfig.load_from_dir(tmp_path)
    config.save_field("metakiln.acquire.youtube.proxy", [])

    assert config.acquire.youtube.proxy == ()
    text = youtube_file.read_text(encoding="utf-8")
    assert "proxy" in text
    assert "[]" in text
    assert MetaKilnConfig.load_from_dir(tmp_path).acquire.youtube.proxy == ()


def test_inherited_proxy_string_is_rejected(tmp_path: Path) -> None:
    write_file(
        tmp_path / "metakiln" / "metakiln.toml",
        'proxy = "http://single:8080"\n',
    )
    with pytest.raises(ConfigValueError) as exc_info:
        _ = MetaKilnConfig.load_from_dir(tmp_path)
    assert exc_info.value.path == "metakiln.proxy"
    assert exc_info.value.source == tmp_path / "metakiln" / "metakiln.toml"


def test_save_field_inherited_sequence_none_rejected(tmp_path: Path) -> None:
    config = MetaKilnConfig.load_from_dir(tmp_path)
    with pytest.raises(ConfigValueError):
        config.save_field("metakiln.acquire.youtube.proxy", None)


def test_walk_order_and_paths(tmp_path: Path) -> None:
    config = MetaKilnConfig.load_from_dir(tmp_path)
    paths = [path for path, _node in config.walk()]
    assert paths == [
        "metakiln",
        "metakiln.search",
        "metakiln.acquire",
        "metakiln.acquire.youtube",
        "metakiln.acquire.ytdlp",
        "metakiln.analyze",
    ]


def test_invalid_child_name_mismatch(tmp_path: Path) -> None:
    @dataclass
    class BrokenChild(ToolConfig):
        NAME: ClassVar[str] = "broken"

    @dataclass
    class BrokenRoot(ToolConfig):
        NAME: ClassVar[str] = "broken_root"

        child: BrokenChild = field(default_factory=BrokenChild)

    # The field is named "child", but the child's NAME is "broken".
    write_file(tmp_path / "broken_root" / "broken_root.toml", "")
    with pytest.raises(ConfigValueError):
        _ = BrokenRoot.load_from_dir(tmp_path)


def test_invalid_inherit_declaration_raises_type_error() -> None:
    with pytest.raises(TypeError):

        @dataclass
        class BadConfig(ToolConfig):
            NAME: ClassVar[str] = "bad"

            values: list[int] = field(
                default_factory=list,
                metadata={"inherit": True},
            )

        _ = BadConfig()
