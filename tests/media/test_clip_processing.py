"""ProcessVideo's failure rules and the FFmpeg time limit (B-089)."""

import subprocess
from uuid import uuid4

import pytest

from app.modules.media.application.process_clip import ProcessClipHandler
from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.domain.media import OriginalMissingError, OriginalUnreadableError
from app.modules.videos.public import VideoProcessingStatus
from app.modules.media.infrastructure.video_transcoder import FfmpegVideoTranscoder
from app.modules.media.public import ProcessClip
from app.shared.domain.jobs import PermanentJobError
from tests.factories import make_video
from tests.fakes import (
    FakeClipProcessing,
    FakeProcessingRecords,
    FakeUnitOfWork,
    FakeVideoRepository,
    FakeVideoStorage,
    FakeVideoTranscoder,
)


def _process(status=VideoProcessingStatus.PENDING, error=None):
    video = make_video(processing_status=status)
    videos = FakeVideoRepository([video])
    transcoder = FakeVideoTranscoder(error=error)
    return video, videos, transcoder, ProcessVideo(
        FakeClipProcessing(videos), FakeProcessingRecords(videos), transcoder, FakeVideoStorage(), FakeUnitOfWork()
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("error", "last_attempt", "status"),
    [
        (RuntimeError("ffmpeg crashed"), False, VideoProcessingStatus.PENDING),
        (subprocess.TimeoutExpired("ffmpeg", 900), False, VideoProcessingStatus.PENDING),
        (RuntimeError("ffmpeg crashed"), True, VideoProcessingStatus.FAILED),
        (OriginalUnreadableError("corrupt"), False, VideoProcessingStatus.FAILED),
        (OriginalMissingError("gone"), False, VideoProcessingStatus.FAILED),
    ],
)
def test_a_failure_is_recorded_and_only_the_last_or_a_permanent_one_marks_the_clip_failed(
    error, last_attempt, status
) -> None:
    video, videos, _, process = _process(error=error)

    with pytest.raises(type(error)):
        process.execute(video.id, raise_on_error=True, job_id="job-1", last_attempt=last_attempt)

    assert videos.get_by_id(video.id).processing_status == status
    [recorded] = videos.processing_errors[video.id]
    assert (recorded.error_type, recorded.job_id) == (type(error).__name__, "job-1")


@pytest.mark.unit
def test_a_repeated_order_leaves_a_ready_clip_alone() -> None:
    video, videos, transcoder, process = _process(status=VideoProcessingStatus.READY)

    process.execute(video.id, raise_on_error=True)

    assert transcoder.transcoded == []
    assert videos.get_by_id(video.id).processing_status == VideoProcessingStatus.READY


@pytest.mark.unit
@pytest.mark.parametrize("error", [None, RuntimeError("ffmpeg crashed")])
def test_a_clip_deleted_while_ffmpeg_works_leaves_nothing_written(error) -> None:
    video, videos, transcoder, process = _process(error=error)
    transcode = transcoder.transcode

    def deleted_meanwhile(video_id):
        videos.delete(video_id)
        return transcode(video_id)

    transcoder.transcode = deleted_meanwhile

    assert process.execute(video.id) is None
    assert process.execute(video.id) is None  # and a repeated order finds no clip
    assert (videos.variants, videos.processing_errors, transcoder.transcoded) == ({}, {}, [video.id])


@pytest.mark.unit
def test_the_handler_turns_an_unreadable_original_into_a_permanent_job_error() -> None:
    from contextlib import nullcontext

    video, videos, _, process = _process(error=OriginalUnreadableError("corrupt"))
    handler = ProcessClipHandler(lambda: nullcontext(process))

    with pytest.raises(PermanentJobError, match="corrupt"):
        handler.execute(ProcessClip(clip_id=video.id, attempt=1, last_attempt=False))

    assert videos.get_by_id(video.id).processing_status == VideoProcessingStatus.FAILED


@pytest.mark.unit
def test_the_transcoder_tells_a_missing_or_unreadable_original(tmp_path, monkeypatch) -> None:
    transcoder = FfmpegVideoTranscoder(root_path=str(tmp_path))
    clip = uuid4()
    with pytest.raises(OriginalMissingError):
        transcoder.transcode(clip)

    (tmp_path / "originals" / str(clip)).mkdir(parents=True)
    (tmp_path / "originals" / str(clip) / "original.mp4").write_bytes(b"not a video")

    def ffprobe_fails(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "ffprobe", stderr="Invalid data found")

    monkeypatch.setattr(subprocess, "run", ffprobe_fails)
    with pytest.raises(OriginalUnreadableError):
        transcoder.transcode(clip)

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout='{"streams": []}'))
    with pytest.raises(OriginalUnreadableError):  # no video stream
        transcoder.transcode(clip)


@pytest.mark.unit
def test_each_ffmpeg_run_gets_the_current_time_limit(monkeypatch) -> None:
    limits, seen = iter([120, 300]), []
    transcoder = FfmpegVideoTranscoder(root_path="/tmp", timeout_seconds=lambda: next(limits))
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: seen.append(kwargs["timeout"]))

    transcoder._run_ffmpeg(["ffmpeg"])
    transcoder._run_ffmpeg(["ffmpeg"])

    assert seen == [120, 300]
