from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.modules.media.domain.media import VideoVariantType
from app.modules.videos.public import VideoAspectRatio
from app.modules.media.infrastructure.video_transcoder import FfmpegVideoTranscoder, _SourceMetadata


@pytest.mark.unit
@pytest.mark.parametrize(
    ("width", "height", "expected_width", "expected_height", "expected_ratio"),
    [
        (1920, 1080, 1920, 1080, VideoAspectRatio.RATIO_16_9),
        (1080, 1920, 2560, 1920, VideoAspectRatio.RATIO_4_3),
        (1000, 1000, 1334, 1000, VideoAspectRatio.RATIO_4_3),
        (3440, 1440, 3440, 1474, VideoAspectRatio.RATIO_21_9),
    ],
)
def test_transcoder_adapts_to_nearest_valid_ratio_without_cropping(
    width: int,
    height: int,
    expected_width: int,
    expected_height: int,
    expected_ratio: VideoAspectRatio,
) -> None:
    transcoder = FfmpegVideoTranscoder(root_path="/tmp/videos")

    geometry = transcoder._target_geometry(width, height)

    assert geometry.width == expected_width
    assert geometry.height == expected_height
    assert geometry.aspect_ratio == expected_ratio


@pytest.mark.unit
def test_transcoder_scale_filter_uses_padding_instead_of_crop() -> None:
    transcoder = FfmpegVideoTranscoder(root_path="/tmp/videos")
    geometry = transcoder._target_geometry(1080, 1920)

    scale_filter = transcoder._scale_pad_filter(geometry)

    assert "force_original_aspect_ratio=decrease" in scale_filter
    assert "pad=2560:1920:(ow-iw)/2:(oh-ih)/2" in scale_filter


@pytest.mark.unit
def test_transcoder_generates_only_low_h264_variant(tmp_path, monkeypatch) -> None:
    video_id = uuid4()
    source_path = tmp_path / "originals" / str(video_id) / "original.mp4"
    commands: list[list[str]] = []
    transcoder = FfmpegVideoTranscoder(root_path=str(tmp_path))

    def fake_probe_source(_video_id):
        return _SourceMetadata(
            path=source_path,
            width=1920,
            height=1080,
            video_codec="h264",
            duration_seconds=60.0,
            source_created_at=None,
        )

    def fake_run_ffmpeg(command: list[str]) -> None:
        commands.append(command)
        output_path = Path(command[-1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"output")

    monkeypatch.setattr(transcoder, "_probe_source", fake_probe_source)
    monkeypatch.setattr(transcoder, "_run_ffmpeg", fake_run_ffmpeg)

    result = transcoder.transcode(video_id)

    assert [variant.variant_type for variant in result.variants] == [
        VideoVariantType.LOW_H264,
    ]
    assert [variant.codec for variant in result.variants] == ["h264"]
    assert len(commands) == 2
    assert all("libaom-av1" not in command for command in commands)
    assert all("yuv420p" in command for command in commands[:1])


@pytest.mark.unit
def test_transcoder_generates_original_h264_variant_for_av1_source(tmp_path, monkeypatch) -> None:
    video_id = uuid4()
    source_path = tmp_path / "originals" / str(video_id) / "original.mp4"
    commands: list[list[str]] = []
    transcoder = FfmpegVideoTranscoder(root_path=str(tmp_path))

    def fake_probe_source(_video_id):
        return _SourceMetadata(
            path=source_path,
            width=1920,
            height=1080,
            video_codec="av1",
            duration_seconds=60.0,
            source_created_at=None,
        )

    def fake_run_ffmpeg(command: list[str]) -> None:
        commands.append(command)
        output_path = Path(command[-1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"output")

    monkeypatch.setattr(transcoder, "_probe_source", fake_probe_source)
    monkeypatch.setattr(transcoder, "_run_ffmpeg", fake_run_ffmpeg)

    result = transcoder.transcode(video_id)

    assert [variant.variant_type for variant in result.variants] == [
        VideoVariantType.ORIGINAL_H264,
        VideoVariantType.LOW_H264,
    ]
    assert [variant.codec for variant in result.variants] == ["h264", "h264"]
    assert [Path(variant.path).name for variant in result.variants] == [
        "original_h264.mp4",
        "low_h264.mp4",
    ]
    assert len(commands) == 3
    assert commands[0][-1].endswith("original_h264.mp4")
    assert commands[1][-1].endswith("low_h264.mp4")
    assert commands[0][commands[0].index("-pix_fmt") + 1] == "yuv420p"
    assert commands[1][commands[1].index("-pix_fmt") + 1] == "yuv420p"


@pytest.mark.unit
def test_transcoder_reads_source_creation_time_from_format_metadata() -> None:
    transcoder = FfmpegVideoTranscoder(root_path="/tmp/videos")

    source_created_at = transcoder._source_created_at(
        {
            "format": {
                "tags": {
                    "creation_time": "2026-07-07T18:22:10.000000Z",
                },
            },
            "streams": [],
        }
    )

    assert source_created_at == datetime(
        2026,
        7,
        7,
        18,
        22,
        10,
        tzinfo=timezone.utc,
    )



@pytest.mark.unit
@pytest.mark.parametrize(("duration", "default_at", "expected"), [(1.0, 0.0, "0.000"), (1.0, 5.0, "0.900"), (60.0, 2.5, "2.500")])
def test_the_processing_thumbnail_uses_the_default_instant_inside_the_clip(
    tmp_path, monkeypatch, duration, default_at, expected
) -> None:
    # B-128: it was second 1, fixed, and a clip of 1 s or less failed for lack of a frame there.
    video_id = uuid4()
    commands: list[list[str]] = []
    transcoder = FfmpegVideoTranscoder(root_path=str(tmp_path), default_thumbnail_at=lambda: default_at)
    monkeypatch.setattr(
        transcoder,
        "_probe_source",
        lambda _id: _SourceMetadata(
            path=tmp_path / "original.mp4", width=1920, height=1080, video_codec="h264",
            duration_seconds=duration, source_created_at=None,
        ),
    )

    def fake_run_ffmpeg(command: list[str]) -> None:
        commands.append(command)
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"output")

    monkeypatch.setattr(transcoder, "_run_ffmpeg", fake_run_ffmpeg)

    transcoder.transcode(video_id)

    thumbnail = next(command for command in commands if command[-1].endswith("thumbnail.jpg"))
    assert thumbnail[thumbnail.index("-ss") + 1] == expected


def _ffmpeg(*args: str) -> None:
    import subprocess

    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True, capture_output=True)


def _with_exif(jpeg: bytes) -> bytes:
    """A JPEG with an APP1 Exif segment carrying a GPS-like marker, right after its SOI."""
    payload = b"Exif\x00\x00" + b"MM\x00*\x00\x00\x00\x08" + b"GPSSECRET" * 4
    segment = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    return jpeg[:2] + segment + jpeg[2:]


@pytest.mark.integration
def test_real_ffmpeg_takes_a_frame_with_decimals_from_a_one_second_clip(tmp_path) -> None:
    import shutil

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    video_id = uuid4()
    original = tmp_path / "originals" / str(video_id) / "original.mp4"
    original.parent.mkdir(parents=True)
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=1", "-pix_fmt", "yuv420p", str(original))
    transcoder = FfmpegVideoTranscoder(root_path=str(tmp_path))

    result = transcoder.transcode(video_id)  # B-128: the default instant, 0 s, exists in a 1 s clip
    output = tmp_path / "frame.jpg"
    transcoder.extract_thumbnail(video_id, 0.48, output)
    transcoder.extract_thumbnail(video_id, 1.0, tmp_path / "end.jpg")  # its very end: kept inside

    assert (tmp_path / result.thumbnail_path).stat().st_size > 0
    assert output.read_bytes()[:3] == b"\xff\xd8\xff" and (tmp_path / "end.jpg").exists()


@pytest.mark.integration
def test_real_ffmpeg_normalizes_an_image_without_its_metadata(tmp_path) -> None:
    import json
    import shutil
    import subprocess

    from app.modules.media.domain.thumbnails import ThumbnailError

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    plain = tmp_path / "plain.jpg"
    _ffmpeg("-f", "lavfi", "-i", "color=c=red:size=2000x1000", "-frames:v", "1", str(plain))
    upload = tmp_path / "upload"
    upload.write_bytes(_with_exif(plain.read_bytes()))
    assert b"GPSSECRET" in upload.read_bytes()
    output = tmp_path / "normalized.jpg"
    transcoder = FfmpegVideoTranscoder(root_path=str(tmp_path))

    transcoder.normalize_image(upload, output)

    data = output.read_bytes()
    assert b"GPSSECRET" not in data and b"Exif" not in data
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height,codec_name", "-of", "json", str(output)],
        check=True, capture_output=True, text=True,
    )
    stream = json.loads(probe.stdout)["streams"][0]
    assert (stream["codec_name"], stream["width"], stream["height"]) == ("mjpeg", 1280, 640)

    video = tmp_path / "video.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=1", "-pix_fmt", "yuv420p", str(video))
    for not_an_image in (video, tmp_path / "missing"):
        with pytest.raises(ThumbnailError):
            transcoder.normalize_image(not_an_image, tmp_path / "x.jpg")
