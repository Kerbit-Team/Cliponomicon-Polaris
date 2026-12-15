import json
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from app.modules.media.domain.ports import VideoTranscoder
from app.modules.media.domain.thumbnails import MAX_THUMBNAIL_WIDTH, ThumbnailError, frame_instant
from app.modules.media.domain.media import (
    OriginalMissingError,
    OriginalUnreadableError,
    VideoProcessingResult,
    VideoVariantCreate,
    VideoVariantType,
)
from app.modules.videos.public import VideoAspectRatio
from config.settings import settings


@dataclass(frozen=True)
class _SourceMetadata:
    path: Path
    width: int
    height: int
    video_codec: str
    duration_seconds: float
    source_created_at: datetime | None


@dataclass(frozen=True)
class _OutputGeometry:
    width: int
    height: int
    aspect_ratio: VideoAspectRatio


class FfmpegVideoTranscoder(VideoTranscoder):
    def __init__(
        self,
        root_path: str | None = None,
        timeout_seconds: Callable[[], float] | None = None,
        default_thumbnail_at: Callable[[], float] | None = None,
    ) -> None:
        self.root_path = Path(root_path or settings.video_storage_path)
        # Read before each FFmpeg run («Procesado» settings); None: no limit.
        self.timeout_seconds = timeout_seconds
        # The instant of the processing's thumbnail («Miniaturas» settings); None: the first frame.
        self.default_thumbnail_at = default_thumbnail_at

    def transcode(self, video_id: UUID) -> VideoProcessingResult:
        source = self._probe_source(video_id)
        original_geometry = self._target_geometry(source.width, source.height)
        low_geometry = self._low_geometry(original_geometry)
        variants_dir = self.root_path / "variants" / str(video_id)
        thumbnails_dir = self.root_path / "thumbnails" / str(video_id)
        tmp_dir = self.root_path / "processing_tmp" / str(video_id)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        variants_dir.mkdir(parents=True, exist_ok=True)
        thumbnails_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir.mkdir(parents=True, exist_ok=True)

        original_h264_path = variants_dir / "original_h264.mp4"
        h264_path = variants_dir / "low_h264.mp4"
        thumbnail_path = thumbnails_dir / "thumbnail.jpg"
        tmp_original_h264_path = tmp_dir / "original_h264.mp4"
        tmp_h264_path = tmp_dir / "low_h264.mp4"
        tmp_thumbnail_path = tmp_dir / "thumbnail.jpg"

        try:
            if self._is_av1(source):
                self._run_ffmpeg(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        str(source.path),
                        "-vf",
                        self._scale_pad_filter(original_geometry),
                        "-c:v",
                        "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "20",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                        "-movflags",
                        "+faststart",
                        str(tmp_original_h264_path),
                    ]
                )
            self._run_ffmpeg(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(source.path),
                    "-vf",
                    self._scale_pad_filter(low_geometry),
                    "-c:v",
                    "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                    "-movflags",
                    "+faststart",
                    str(tmp_h264_path),
                ]
            )
            default_at = self.default_thumbnail_at() if self.default_thumbnail_at is not None else 0.0
            self._frame(source, low_geometry, default_at, tmp_thumbnail_path)
            if tmp_original_h264_path.exists():
                tmp_original_h264_path.replace(original_h264_path)
            tmp_h264_path.replace(h264_path)
            tmp_thumbnail_path.replace(thumbnail_path)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        variants = []
        if original_h264_path.exists():
            variants.append(
                self._variant(
                    video_id=video_id,
                    variant_type=VideoVariantType.ORIGINAL_H264,
                    codec="h264",
                    path=original_h264_path,
                    geometry=original_geometry,
                )
            )
        variants.append(
            self._variant(
                video_id=video_id,
                variant_type=VideoVariantType.LOW_H264,
                codec="h264",
                path=h264_path,
                geometry=low_geometry,
            )
        )

        return VideoProcessingResult(
            width=original_geometry.width,
            height=original_geometry.height,
            aspect_ratio=original_geometry.aspect_ratio,
            duration_seconds=source.duration_seconds,
            source_created_at=source.source_created_at,
            thumbnail_path=self._relative_path(thumbnail_path),
            variants=variants,
        )

    def extract_thumbnail(self, video_id: UUID, at_seconds: float, output: Path) -> None:
        source = self._probe_source(video_id)
        self._frame(source, self._low_geometry(self._target_geometry(source.width, source.height)), at_seconds, output)

    def normalize_image(self, source: Path, output: Path) -> None:
        """Decode the image and write it again as JPEG.

        Why it exists:
            An uploaded file is not trusted (decision 36): writing a new JPEG from
            the decoded pixels drops EXIF, GPS and anything hidden in the file.
            ffprobe first checks it is one still image, so a video or a script
            renamed as an image is refused instead of having a frame taken.

        Raises:
            ThumbnailError: it is not a JPEG, PNG or WebP image that FFmpeg can read.
        """
        try:
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name",
                 "-of", "json", str(source)],
                capture_output=True, check=True, text=True, timeout=30,
            )
            streams = json.loads(probe.stdout).get("streams") or []
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            streams = []
        if not streams or streams[0].get("codec_name") not in {"mjpeg", "png", "webp"}:
            raise ThumbnailError("La imagen no se puede leer.")
        try:
            self._run_ffmpeg(
                [
                    "ffmpeg", "-y", "-i", str(source), "-map_metadata", "-1", "-frames:v", "1",
                    "-vf", f"scale='min({MAX_THUMBNAIL_WIDTH},iw)':-2", "-q:v", "3", str(output),
                ]
            )
        except subprocess.CalledProcessError as error:
            raise ThumbnailError("La imagen no se puede leer.") from error

    def _frame(self, source: "_SourceMetadata", geometry: "_OutputGeometry", at_seconds: float, output: Path) -> None:
        """One frame at ``at_seconds``, kept inside the clip (B-128: a clip of 1 s has no frame at second 1)."""
        instant = frame_instant(at_seconds, source.duration_seconds)
        self._run_ffmpeg(
            [
                "ffmpeg", "-y", "-i", str(source.path), "-ss", f"{instant:.3f}", "-frames:v", "1",
                "-vf", self._scale_pad_filter(geometry), str(output),
            ]
        )
        if not output.exists():
            raise ThumbnailError("No hay ningún fotograma en ese instante.")

    def _probe_source(self, video_id: UUID) -> _SourceMetadata:
        original_dir = self.root_path / "originals" / str(video_id)
        candidates = sorted(original_dir.glob("original.*"))
        if not candidates:
            raise OriginalMissingError(f"Original video not found for {video_id}")

        path = candidates[0]
        try:
            return self._read_source(path)
        except (subprocess.CalledProcessError, ValueError, KeyError, IndexError, TypeError) as error:
            # A timeout of ffprobe is not here: it may be a slow disk, so it is retried.
            raise OriginalUnreadableError(f"ffprobe cannot read the original of {video_id}: {error}") from error

    def _read_source(self, path: Path) -> _SourceMetadata:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                (
                    "stream=codec_name,width,height:stream_tags=creation_time:"
                    "format=duration:format_tags=creation_time"
                ),
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            check=True,
            text=True,
            timeout=15,
        )
        metadata = json.loads(result.stdout)
        stream = metadata["streams"][0]

        return _SourceMetadata(
            path=path,
            width=int(stream["width"]),
            video_codec=str(stream.get("codec_name") or "").lower(),
            height=int(stream["height"]),
            duration_seconds=float(metadata["format"]["duration"]),
            source_created_at=self._source_created_at(metadata),
        )

    def _is_av1(self, source: _SourceMetadata) -> bool:
        return source.video_codec == "av1"

    def _source_created_at(self, metadata: dict) -> datetime | None:
        return self._first_metadata_datetime(
            metadata,
            ("creation_time", "date"),
        )

    def _first_metadata_datetime(
        self,
        metadata: dict,
        tag_names: tuple[str, ...],
    ) -> datetime | None:
        candidates = [
            *[
                metadata.get("format", {}).get("tags", {}).get(tag_name)
                for tag_name in tag_names
            ],
            *[
                stream.get("tags", {}).get(tag_name)
                for stream in metadata.get("streams", [])
                for tag_name in tag_names
            ],
        ]
        for value in candidates:
            if not value:
                continue
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                continue

        return None

    def _target_geometry(self, width: int, height: int) -> _OutputGeometry:
        source_ratio = width / height
        ratios = {
            VideoAspectRatio.RATIO_4_3: 4 / 3,
            VideoAspectRatio.RATIO_16_9: 16 / 9,
            VideoAspectRatio.RATIO_21_9: 21 / 9,
        }
        aspect_ratio, target_ratio = min(
            ratios.items(),
            key=lambda item: abs(source_ratio - item[1]),
        )

        if source_ratio > target_ratio:
            output_width = self._even(width)
            output_height = self._even(round(output_width / target_ratio))
        else:
            output_height = self._even(height)
            output_width = self._even(round(output_height * target_ratio))

        return _OutputGeometry(output_width, output_height, aspect_ratio)

    def _low_geometry(self, geometry: _OutputGeometry) -> _OutputGeometry:
        if geometry.height <= 720:
            return geometry

        ratio = geometry.width / geometry.height
        height = 720
        width = self._even(round(height * ratio))

        return _OutputGeometry(width, height, geometry.aspect_ratio)

    def _scale_pad_filter(self, geometry: _OutputGeometry) -> str:
        return (
            f"scale={geometry.width}:{geometry.height}:"
            "force_original_aspect_ratio=decrease,"
            f"pad={geometry.width}:{geometry.height}:(ow-iw)/2:(oh-ih)/2"
        )

    def _variant(
        self,
        *,
        video_id: UUID,
        variant_type: VideoVariantType,
        codec: str,
        path: Path,
        geometry: _OutputGeometry,
    ) -> VideoVariantCreate:
        return VideoVariantCreate(
            variant_type=variant_type,
            codec=codec,
            container="mp4",
            width=geometry.width,
            height=geometry.height,
            bitrate_kbps=None,
            size_bytes=path.stat().st_size,
            path=self._relative_path(path),
        )

    def _relative_path(self, path: Path) -> str:
        return path.relative_to(self.root_path).as_posix()

    def _run_ffmpeg(self, command: list[str]) -> None:
        """Run one FFmpeg step; past the «Procesado» time limit it is killed (``TimeoutExpired``, a temporary failure)."""
        timeout = self.timeout_seconds() if self.timeout_seconds is not None else None
        subprocess.run(command, capture_output=True, check=True, text=True, timeout=timeout)

    def _even(self, value: int) -> int:
        return max(2, value if value % 2 == 0 else value + 1)
