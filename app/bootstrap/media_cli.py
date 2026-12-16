"""``app media``: commands that join media and orchestration (step 1.8b)."""

import argparse
from collections.abc import Callable
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.accounts.entrypoints.cli import ConsoleIO

PAGE = 500


def running_processing_clips(session: Session) -> set[UUID]:
    """Clips that a running ``media.clip.processing`` flow is working on (dead flows do not count)."""
    from app.modules.orchestration.domain.model import FlowStatus
    from app.modules.orchestration.flows.clip_processing import CLIP_PROCESSING
    from app.modules.orchestration.infrastructure.repository import SqlAlchemyFlowRepository

    repository, clips, offset = SqlAlchemyFlowRepository(session), set(), 0
    while True:
        flows, total = repository.find(status=FlowStatus.RUNNING, flow_type=CLIP_PROCESSING.name, limit=PAGE, offset=offset)
        clips.update(UUID(flow.context["clip_id"]) for flow in flows)
        offset += PAGE
        if offset >= total or not flows:
            return clips


def _resume_processing_command(_args: argparse.Namespace, io: ConsoleIO, session_factory=None) -> int:
    import app.bootstrap.models  # noqa: F401 (registers every model)
    from app.modules.media.application.resume_processing import ResumeProcessing
    from app.modules.videos.infrastructure.clip_processing import SqlAlchemyClipProcessing
    from app.shared.infrastructure.db.session import SessionLocal
    from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
    from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox

    factory: Callable[[], Session] = session_factory or SessionLocal
    with factory() as session:
        resumed = ResumeProcessing(
            SqlAlchemyClipProcessing(session), SqlAlchemyOutbox(session), SqlAlchemyUnitOfWork(session)
        ).execute(running_processing_clips(session))
    print(f"Clips asked for processing again: {len(resumed)}.", file=io.stdout)
    for clip_id in resumed:
        print(f"  {clip_id}", file=io.stdout)
    return 0


def _measure_files_command(_args: argparse.Namespace, io: ConsoleIO, session_factory=None) -> int:
    import app.bootstrap.models  # noqa: F401 (registers every model)
    from app.modules.media.application.measure_files import MeasureClipFiles
    from app.modules.media.wiring import get_video_storage
    from app.modules.videos.infrastructure.clip_processing import SqlAlchemyClipProcessing
    from app.shared.infrastructure.db.session import SessionLocal
    from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork

    factory: Callable[[], Session] = session_factory or SessionLocal
    with factory() as session:
        measured = MeasureClipFiles(
            SqlAlchemyClipProcessing(session), get_video_storage(), SqlAlchemyUnitOfWork(session)
        ).execute()
    print(f"Clips measured: {measured}.", file=io.stdout)
    return 0


def register_commands(subparsers) -> None:
    media = subparsers.add_parser("media", help="Clip processing commands.")
    commands = media.add_subparsers(dest="media_command", metavar="<media-command>", required=True)
    resume = commands.add_parser(
        "resume-processing",
        help="Start the processing flow again for pending or processing clips that no flow handles.",
        description=(
            "Writes media.processing.requested for every pending or processing clip without a running "
            "media.clip.processing flow. Run it once after updating from V1, or for a clip whose flow died."
        ),
    )
    resume.set_defaults(handler=_resume_processing_command)
    measure = commands.add_parser(
        "measure-files",
        help="Measure the disk that the files of every clip take.",
        description=(
            "Saves what the original, the variants and the thumbnail of each clip take, for the backoffice. Run it "
            "once after updating; new clips are measured on their own. It can run with the instance working."
        ),
    )
    measure.set_defaults(handler=_measure_files_command)
