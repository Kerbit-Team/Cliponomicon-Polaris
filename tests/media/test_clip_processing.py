"""ProcessVideo's failure rules, the FFmpeg time limit and the Discord step (B-089)."""

import subprocess
from uuid import uuid4

import pytest

from app.modules.media.application.notify_clip_ready import NotifyClipReadyHandler
from app.modules.media.application.process_clip import ProcessClipHandler
from app.modules.media.application.process_video import ProcessVideo
from app.modules.media.domain.media import (
    OriginalMissingError,
    OriginalUnreadableError,
    VideoProcessingStatus,
)
from app.modules.media.infrastructure.discord_webhook import DiscordWebhookError, DiscordWebhookResult
from app.modules.media.infrastructure.video_transcoder import FfmpegVideoTranscoder
from app.modules.media.public import ProcessClip
from app.shared.domain.jobs import PermanentJobError
from tests.factories import make_video
from app.modules.access.public import ANONYMOUS, AccessRule, Action, Effect, Scope
from tests.fakes import open_access, FakeMediaProcessingRepository, FakeUnitOfWork, FakeVideoRepository, FakeVideoTranscoder


def _process(status=VideoProcessingStatus.PENDING, error=None):
    video = make_video(processing_status=status)
    media = FakeMediaProcessingRepository(FakeVideoRepository([video]))
    transcoder = FakeVideoTranscoder(error=error)
    return video, media, transcoder, ProcessVideo(media, transcoder, FakeUnitOfWork())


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
    video, media, _, process = _process(error=error)

    with pytest.raises(type(error)):
        process.execute(video.id, raise_on_error=True, job_id="job-1", last_attempt=last_attempt)

    assert media.get_by_id(video.id).processing_status == status
    [recorded] = media.processing_errors[video.id]
    assert (recorded.error_type, recorded.job_id) == (type(error).__name__, "job-1")


@pytest.mark.unit
def test_a_repeated_order_leaves_a_ready_clip_alone() -> None:
    video, media, transcoder, process = _process(status=VideoProcessingStatus.READY)

    process.execute(video.id, raise_on_error=True)

    assert transcoder.transcoded == []
    assert media.get_by_id(video.id).processing_status == VideoProcessingStatus.READY


@pytest.mark.unit
def test_the_handler_turns_an_unreadable_original_into_a_permanent_job_error() -> None:
    from contextlib import nullcontext

    video, media, _, process = _process(error=OriginalUnreadableError("corrupt"))
    handler = ProcessClipHandler(lambda: nullcontext(process))

    with pytest.raises(PermanentJobError, match="corrupt"):
        handler.execute(ProcessClip(clip_id=video.id, attempt=1, last_attempt=False))

    assert media.get_by_id(video.id).processing_status == VideoProcessingStatus.FAILED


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


class Notifier:
    def __init__(self, result=None, error=None) -> None:
        self.result, self.error, self.calls = result or DiscordWebhookResult(sent=True), error, []

    def notify_video_ready(self, video):
        self.calls.append(video.id)
        if self.error:
            raise self.error
        return self.result


@pytest.mark.unit
def test_the_discord_step_skips_a_deleted_clip_and_lets_a_failure_be_retried() -> None:
    video = make_video(processing_status=VideoProcessingStatus.READY)
    media = FakeMediaProcessingRepository(FakeVideoRepository([video]))

    assert NotifyClipReadyHandler(media, check_access=open_access(), notifier=Notifier()).execute(uuid4()) is False
    assert NotifyClipReadyHandler(media, check_access=open_access(), notifier=Notifier(DiscordWebhookResult(sent=False, reason="disabled"))).execute(video.id) is False
    assert NotifyClipReadyHandler(media, check_access=open_access(), notifier=Notifier()).execute(video.id) is True
    with pytest.raises(DiscordWebhookError):
        NotifyClipReadyHandler(media, check_access=open_access(), notifier=Notifier(error=DiscordWebhookError("HTTP 500"))).execute(video.id)


@pytest.mark.unit
@pytest.mark.parametrize("action", [Action.VIEW, Action.EMBED])
def test_the_discord_step_skips_a_clip_anonymous_visitors_may_not_embed(action) -> None:
    # The ACL replaces is_registered_only here (decision 43): without «view», no «embed» either.
    video = make_video(processing_status=VideoProcessingStatus.READY)
    media, notifier = FakeMediaProcessingRepository(FakeVideoRepository([video])), Notifier()
    access = open_access(AccessRule(ANONYMOUS, Effect.BLOCK, action, Scope.clip(video.id)))

    assert NotifyClipReadyHandler(media, notifier, access).execute(video.id) is False
    assert notifier.calls == []
