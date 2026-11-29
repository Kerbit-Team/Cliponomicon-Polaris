"""Use cases wired to the test database the way the app wires them."""

from app.modules.access.application.rules import CheckAccess, ManageRules
from app.modules.access.infrastructure.repository import SqlAlchemyAccessRuleRepository
from app.modules.access.wiring import get_user_directory
from app.modules.videos.application.upload_video import UploadVideo
from app.modules.videos.infrastructure.repository import SqlAlchemyVideoRepository
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from tests.fakes import FakeVideoStorage


def sql_upload_video(session, storage=None) -> UploadVideo:
    unit_of_work = SqlAlchemyUnitOfWork(session)
    rules = ManageRules(
        SqlAlchemyAccessRuleRepository(session), unit_of_work, SqlAlchemyAuditLog(session), utc_now, get_user_directory(session)
    )
    return UploadVideo(SqlAlchemyVideoRepository(session), storage or FakeVideoStorage(), unit_of_work, rules)


def sql_check_access(session) -> CheckAccess:
    return CheckAccess(SqlAlchemyAccessRuleRepository(session))
