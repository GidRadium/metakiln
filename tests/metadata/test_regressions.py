"""Regression tests for metadata round-trip and write-policy edge cases."""

# mutagen's dynamic tag APIs are only partially typed.
# pyright: standard

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from mutagen.flac import FLAC

from metakiln.metadata import (
    Artwork,
    ArtworkCollection,
    ArtworkKind,
    Lyrics,
    MediaFile,
    MetadataWriteError,
    PartialDate,
    UnsupportedFieldError,
    UnsupportedPolicy,
    VideoMetadata,
    WritePolicy,
)


@pytest.mark.parametrize("name", ["sample.flac", "sample.ogg", "sample.opus"])
def test_vorbis_producer_roundtrip(tmp_path: Path, media_dir: Path, name: str) -> None:
    target = tmp_path / name
    shutil.copy2(media_dir / name, target)
    media = MediaFile.open(target)
    media.producer = ["Producer A", "Producer B"]
    media.lyrics = Lyrics(text="Lyrics")

    media.save()

    updated = MediaFile.open(target)
    assert updated.producer == ["Producer A", "Producer B"]
    assert updated.lyrics is not None
    assert updated.lyrics.text == "Lyrics"


def test_mp4_multivalue_and_video_fields_roundtrip(
    tmp_path: Path, media_dir: Path
) -> None:
    target = tmp_path / "copy.mp4"
    shutil.copy2(media_dir / "sample.mp4", target)
    media = MediaFile.open(target)
    assert media.audio is not None
    assert media.video is not None
    media.composer = ["Composer A", "Composer B"]
    media.conductor = ["Conductor A", "Conductor B"]
    media.lyricist = ["Lyricist A", "Lyricist B"]
    media.producer = ["Producer A", "Producer B"]
    media.audio.album = "Album"
    media.audio.key = "Am"
    media.video.director = ["Director A", "Director B"]
    media.video.writer = ["Writer A", "Writer B"]
    media.video.rating = "PG"
    media.video.location = "Studio"

    media.save()

    updated = MediaFile.open(target)
    assert updated.composer == ["Composer A", "Composer B"]
    assert updated.conductor == ["Conductor A", "Conductor B"]
    assert updated.lyricist == ["Lyricist A", "Lyricist B"]
    assert updated.producer == ["Producer A", "Producer B"]
    assert updated.audio is not None
    assert updated.audio.key == "Am"
    assert updated.video is not None
    assert updated.video.director == ["Director A", "Director B"]
    assert updated.video.writer == ["Writer A", "Writer B"]
    assert updated.video.rating == "PG"
    assert updated.video.location == "Studio"


def test_ape_multivalue_replaygain_and_artwork_roundtrip(
    tmp_path: Path, media_dir: Path
) -> None:
    target = tmp_path / "copy.wv"
    shutil.copy2(media_dir / "sample.wv", target)
    media = MediaFile.open(target)
    media.title_sort = "Title Sort"
    media.artist_sort = "Artist Sort"
    media.artists = ["Artist A", "Artist B"]
    media.composer = ["Composer A", "Composer B"]
    media.conductor = ["Conductor A", "Conductor B"]
    media.lyricist = ["Lyricist A", "Lyricist B"]
    media.producer = ["Producer A", "Producer B"]
    media.grouping = "Grouping"
    media.mood = "Mood"
    media.original_date = PartialDate(2010)
    media.release_date = PartialDate(2023, 4)
    media.extra["custom_note"] = ["one", "two"]
    assert media.audio is not None
    media.audio.album_sort = "Album Sort"
    media.audio.album_artist_sort = "Album Artist Sort"
    media.audio.rating = 3
    media.audio.compilation = True
    media.audio.replaygain = {
        "track_gain": -3.5,
        "album_gain": -2.5,
        "track_peak": 0.9,
        "album_peak": 0.8,
    }
    media.artwork.add(
        Artwork(data=b"jpegdata", mime="image/jpeg", kind=ArtworkKind.FRONT)
    )
    media.artwork.add(Artwork(data=b"pngdata", mime="image/png", kind=ArtworkKind.BACK))

    media.save(policy=WritePolicy(write_extra=True))

    updated = MediaFile.open(target)
    assert updated.title_sort == "Title Sort"
    assert updated.artist_sort == "Artist Sort"
    assert updated.artists == ["Artist A", "Artist B"]
    assert updated.composer == ["Composer A", "Composer B"]
    assert updated.conductor == ["Conductor A", "Conductor B"]
    assert updated.lyricist == ["Lyricist A", "Lyricist B"]
    assert updated.producer == ["Producer A", "Producer B"]
    assert updated.grouping == "Grouping"
    assert updated.mood == "Mood"
    assert updated.original_date == PartialDate(2010)
    assert updated.release_date == PartialDate(2023, 4)
    assert updated.extra["custom_note"] == ["one", "two"]
    assert updated.audio is not None
    assert updated.audio.album_sort == "Album Sort"
    assert updated.audio.album_artist_sort == "Album Artist Sort"
    assert updated.audio.rating == 3
    assert updated.audio.compilation is True
    assert updated.audio.replaygain == {
        "track_gain": -3.5,
        "album_gain": -2.5,
        "track_peak": 0.9,
        "album_peak": 0.8,
    }
    artworks = updated.artwork.to_list()
    assert len(artworks) == 2
    assert {(item.kind, item.mime, item.data) for item in artworks} == {
        (ArtworkKind.FRONT, "image/jpeg", b"jpegdata"),
        (ArtworkKind.BACK, "image/png", b"pngdata"),
    }


def test_asf_multivalue_replaygain_and_release_date_roundtrip(
    tmp_path: Path, media_dir: Path
) -> None:
    target = tmp_path / "copy.wma"
    shutil.copy2(media_dir / "sample.wma", target)
    media = MediaFile.open(target)
    media.title_sort = "Title Sort"
    media.artist_sort = "Artist Sort"
    media.artists = ["Artist A", "Artist B"]
    media.composer = ["Composer A", "Composer B"]
    media.conductor = ["Conductor A", "Conductor B"]
    media.lyricist = ["Lyricist A", "Lyricist B"]
    media.producer = ["Producer A", "Producer B"]
    media.grouping = "Grouping"
    media.release_date = PartialDate(2023, 4)
    media.extra["Custom_Note"] = ["one", "two"]
    assert media.audio is not None
    media.audio.album_sort = "Album Sort"
    media.audio.album_artist_sort = "Album Artist Sort"
    media.audio.key = "Am"
    media.audio.movement_name = "Movement"
    media.audio.movement_number = 1
    media.audio.movement_total = 4
    media.audio.rating = 3
    media.audio.compilation = True
    media.audio.replaygain = {
        "track_gain": -3.5,
        "album_gain": -2.5,
        "track_peak": 0.9,
        "album_peak": 0.8,
    }
    media.artwork.add(Artwork(data=b"jpegdata", mime="image/jpeg"))
    media.artwork.add(Artwork(data=b"pngdata", mime="image/png"))

    media.save(policy=WritePolicy(write_extra=True))

    updated = MediaFile.open(target)
    assert updated.title_sort == "Title Sort"
    assert updated.artist_sort == "Artist Sort"
    assert updated.artists == ["Artist A", "Artist B"]
    assert updated.composer == ["Composer A", "Composer B"]
    assert updated.conductor == ["Conductor A", "Conductor B"]
    assert updated.lyricist == ["Lyricist A", "Lyricist B"]
    assert updated.producer == ["Producer A", "Producer B"]
    assert updated.grouping == "Grouping"
    assert updated.release_date == PartialDate(2023, 4)
    assert updated.extra["Custom_Note"] == ["one", "two"]
    assert updated.audio is not None
    assert updated.audio.album_sort == "Album Sort"
    assert updated.audio.album_artist_sort == "Album Artist Sort"
    assert updated.audio.key == "Am"
    assert updated.audio.movement_name == "Movement"
    assert (updated.audio.movement_number, updated.audio.movement_total) == (1, 4)
    assert updated.audio.rating == 3
    assert updated.audio.compilation is True
    assert updated.audio.replaygain == {
        "track_gain": -3.5,
        "album_gain": -2.5,
        "track_peak": 0.9,
        "album_peak": 0.8,
    }
    assert len(updated.artwork) == 2


def test_asf_video_roundtrip(tmp_path: Path, media_dir: Path) -> None:
    target = tmp_path / "copy.wmv"
    shutil.copy2(media_dir / "sample.wmv", target)
    media = MediaFile.open(target)
    assert media.video is not None
    media.video.show = "Show"
    media.video.season = 2
    media.video.episode = 3
    media.video.episode_id = "S02E03"
    media.video.network = "Network"
    media.video.director = ["Director A", "Director B"]
    media.video.writer = ["Writer A", "Writer B"]
    media.video.synopsis = "Synopsis"
    media.video.rating = "PG"
    media.video.keywords = ["one", "two"]
    media.video.location = "Location"

    media.save()

    updated = MediaFile.open(target)
    assert updated.video is not None
    assert updated.video.show == "Show"
    assert (updated.video.season, updated.video.episode) == (2, 3)
    assert updated.video.episode_id == "S02E03"
    assert updated.video.network == "Network"
    assert updated.video.director == ["Director A", "Director B"]
    assert updated.video.writer == ["Writer A", "Writer B"]
    assert updated.video.synopsis == "Synopsis"
    assert updated.video.rating == "PG"
    assert updated.video.keywords == ["one", "two"]
    assert updated.video.location == "Location"


def test_mkv_audio_and_video_ratings_are_distinct(
    tmp_path: Path, media_dir: Path
) -> None:
    target = tmp_path / "copy.mkv"
    shutil.copy2(media_dir / "sample.mkv", target)
    media = MediaFile.open(target)
    assert media.audio is not None
    assert media.video is not None
    media.audio.rating = 3
    media.video.rating = "PG"

    media.save()

    updated = MediaFile.open(target)
    assert updated.audio is not None
    assert updated.video is not None
    assert updated.audio.rating == 3
    assert updated.video.rating == "PG"


def test_ffmpeg_extra_coercion_is_reported(tmp_path: Path, media_dir: Path) -> None:
    target = tmp_path / "copy.mkv"
    shutil.copy2(media_dir / "sample.mkv", target)
    media = MediaFile.open(target)
    media.extra["Custom_Note"] = ["one", "two"]

    report = media.save(policy=WritePolicy(write_extra=True))

    assert ("extra.Custom_Note", "joined multiple values with '; '") in report.coerced
    updated = MediaFile.open(target)
    assert updated.extra["custom_note"] == ["one; two"]


@pytest.mark.parametrize(
    "name",
    ["sample.mp3", "sample.flac", "sample.m4a", "sample.wv", "sample.wma"],
)
def test_remove_missing_clears_fields(
    tmp_path: Path, media_dir: Path, name: str
) -> None:
    target = tmp_path / name
    shutil.copy2(media_dir / name, target)
    media = MediaFile.open(target)
    media.title = "Title"
    media.artists = ["Artist A", "Artist B"]
    media.mood = "Mood"
    media.original_date = PartialDate(2010)
    media.release_date = PartialDate(2023, 4)
    media.comment = "Comment"
    media.lyrics = Lyrics(text="Lyrics")
    media.producer = ["Producer"]
    media.conductor = ["Conductor"]
    media.lyricist = ["Lyricist"]
    media.genre = ["Rock"]
    media.artwork.add(Artwork(data=b"jpegdata", mime="image/jpeg"))
    assert media.audio is not None
    media.audio.album = "Album"
    media.audio.album_sort = "Album Sort"
    media.audio.album_artist_sort = "Album Artist Sort"
    media.audio.track_number = 3
    media.audio.track_total = 12
    media.audio.disc_number = 1
    media.audio.disc_total = 2
    media.audio.compilation = True
    media.audio.label = "Label"
    media.audio.isrc = "ISRC123"
    media.audio.bpm = 120
    media.audio.key = "Am"
    media.audio.movement_name = "Movement"
    media.audio.movement_number = 1
    media.audio.movement_total = 4
    media.audio.rating = 3
    media.audio.replaygain = {"track_gain": -3.5}

    media.save()

    media = MediaFile.open(target)
    media.title = None
    media.artist = None
    media.artists = []
    media.mood = None
    media.original_date = None
    media.release_date = None
    media.comment = None
    media.lyrics = None
    media.producer = []
    media.conductor = []
    media.lyricist = []
    media.genre = []
    media.artwork = ArtworkCollection()
    assert media.audio is not None
    media.audio.album = None
    media.audio.album_sort = None
    media.audio.album_artist_sort = None
    media.audio.track_number = None
    media.audio.track_total = None
    media.audio.disc_number = None
    media.audio.disc_total = None
    media.audio.compilation = None
    media.audio.label = None
    media.audio.isrc = None
    media.audio.bpm = None
    media.audio.key = None
    media.audio.movement_name = None
    media.audio.movement_number = None
    media.audio.movement_total = None
    media.audio.rating = None
    media.audio.replaygain.clear()

    media.save(policy=WritePolicy(remove_missing=True))

    updated = MediaFile.open(target)
    assert updated.title is None
    assert updated.artists == []
    assert updated.mood is None
    assert updated.original_date is None
    assert updated.release_date is None
    assert updated.comment is None
    assert updated.lyrics is None
    assert updated.producer == []
    assert updated.conductor == []
    assert updated.lyricist == []
    assert updated.genre == []
    assert len(updated.artwork) == 0
    assert updated.audio is not None
    assert updated.audio.album is None
    assert updated.audio.album_sort is None
    assert updated.audio.album_artist_sort is None
    assert updated.audio.track_number is None
    assert updated.audio.track_total is None
    assert updated.audio.disc_number is None
    assert updated.audio.disc_total is None
    assert updated.audio.compilation is None
    assert updated.audio.label is None
    assert updated.audio.isrc is None
    assert updated.audio.bpm is None
    assert updated.audio.key is None
    assert updated.audio.movement_name is None
    assert updated.audio.movement_number is None
    assert updated.audio.movement_total is None
    assert updated.audio.rating is None
    assert updated.audio.replaygain == {}


def test_mp4_multiple_artwork_kind_is_coerced(tmp_path: Path, media_dir: Path) -> None:
    target = tmp_path / "copy.m4a"
    shutil.copy2(media_dir / "sample.m4a", target)
    media = MediaFile.open(target)
    media.artwork = ArtworkCollection()
    media.artwork.add(
        Artwork(data=b"jpegdata", mime="image/jpeg", kind=ArtworkKind.FRONT)
    )
    media.artwork.add(Artwork(data=b"pngdata", mime="image/png", kind=ArtworkKind.BACK))

    report = media.save()

    assert (
        "artwork",
        "MP4 covr stores only image data and MIME type",
    ) in report.coerced
    updated = MediaFile.open(target)
    artworks = updated.artwork.to_list()
    assert len(artworks) == 2
    assert {item.mime for item in artworks} == {"image/jpeg", "image/png"}
    assert all(item.kind is ArtworkKind.FRONT for item in artworks)


def test_video_fields_skipped_on_audio_container(
    tmp_path: Path, media_dir: Path
) -> None:
    target = tmp_path / "copy.mp3"
    shutil.copy2(media_dir / "sample.mp3", target)
    media = MediaFile.open(target)
    media.title = "Changed"
    media.video = VideoMetadata(show="Show")

    report = media.save()

    assert ("video.show", "container does not support video metadata") in report.skipped
    assert "video.show" not in report.written
    assert MediaFile.open(target).title == "Changed"

    media = MediaFile.open(target)
    media.title = "Should Not Be Written"
    media.video = VideoMetadata(show="Show")
    with pytest.raises(UnsupportedFieldError):
        media.save(policy=WritePolicy(on_unsupported=UnsupportedPolicy.ERROR))
    assert MediaFile.open(target).title == "Changed"


def test_vorbis_legacy_aliases_are_removed(tmp_path: Path, media_dir: Path) -> None:
    target = tmp_path / "copy.flac"
    shutil.copy2(media_dir / "sample.flac", target)
    tags = FLAC(target)
    tags["UNSYNCEDLYRICS"] = "old lyrics"
    tags["TOTALTRACKS"] = "99"
    tags["YEAR"] = "1999"
    tags["COVERART"] = "stale"
    tags["COVERARTMIME"] = "image/jpeg"
    tags.save()

    media = MediaFile.open(target)
    media.date = PartialDate(2024)
    media.lyrics = Lyrics(text="new lyrics")
    assert media.audio is not None
    media.audio.track_total = 5
    media.artwork = ArtworkCollection()
    media.artwork.add(Artwork(data=b"jpegdata", mime="image/jpeg"))

    media.save(policy=WritePolicy(remove_missing=True))

    updated_tags = FLAC(target)
    assert "UNSYNCEDLYRICS" not in updated_tags
    assert "TOTALTRACKS" not in updated_tags
    assert "YEAR" not in updated_tags
    assert "COVERART" not in updated_tags
    assert "COVERARTMIME" not in updated_tags
    updated = MediaFile.open(target)
    assert updated.date == PartialDate(2024)
    assert updated.lyrics is not None
    assert updated.lyrics.text == "new lyrics"
    assert updated.audio is not None
    assert updated.audio.track_total == 5
    assert len(updated.artwork) == 1


def test_missing_file_save_is_metadata_write_error(
    tmp_path: Path, media_dir: Path
) -> None:
    target = tmp_path / "gone.mp3"
    shutil.copy2(media_dir / "sample.mp3", target)
    media = MediaFile.open(target)
    target.unlink()

    with pytest.raises(MetadataWriteError):
        media.save()
