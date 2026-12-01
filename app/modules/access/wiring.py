"""Builds the access use cases; other modules' wiring and app.bootstrap may import it."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.access.application.rules import CheckAccess, DeleteClipRules, ManageRules
from app.modules.access.domain.jobs import DeleteClipRules as DeleteClipRulesOrder, MergeUserAccess, PurgeLinks
from app.modules.access.application.merge_user import MergeAccessOfUser, RuleConflictsOfMerge
from app.modules.access.application.console import RulesConsole
from app.modules.access.domain.ports import AccessDecisionCache, AccessRuleRepository, RuleTargets, UserDirectory
from app.modules.access.infrastructure.decision_cache import RedisAccessDecisionCache
from app.modules.access.domain.rules import ScopeType
from app.modules.access.infrastructure.repository import SqlAlchemyAccessRuleRepository
from app.modules.access.infrastructure.link_repository import SqlAlchemyTemporaryLinkRepository
from app.modules.access.application.links import LinkGrant, LinkLimits, LinksConsole, ManageLinks, OpenLinks, PurgeOldLinks
from app.modules.access.domain.ports import TemporaryLinkRepository
from app.shared.domain.audit import AuditLog
from app.shared.domain.jobs import JobRoute
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.infrastructure.audit import SqlAlchemyAuditLog
from app.shared.infrastructure.db.session import SessionLocal, get_db
from app.shared.infrastructure.db.types import utc_now
from app.shared.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork
from app.shared.infrastructure.redis_client import get_redis
from app.shared.domain.messaging import Outbox
from app.shared.infrastructure.messaging.outbox import SqlAlchemyOutbox
from app.shared.wiring import get_audit_log, get_outbox, get_unit_of_work
from app.modules.settings.public import Field, SettingsSection, read_settings


class AccessSettings(SettingsSection):
    """Durations of the temporary links (B-069, decision 28).

    Here and not in ``public.py``: other modules' ``domain`` imports that file,
    and must not pull in the settings module (which uses SQLAlchemy).
    """

    section_key = "access"
    section_title = "Acceso"

    link_default_days: int = Field(
        7, ge=1, le=365, title="Por defecto (días)",
        description="Duración de un enlace que se crea sin ella. Si supera el máximo, se usa el máximo.",
    )
    link_max_days: int = Field(
        30, ge=1, le=365, title="Duración máxima (días)",
        description="De un enlace temporal: ninguno dura más.",
    )
    link_retention_days: int = Field(
        30, ge=1, le=365, title="Retención (días)",
        description="Días que se guardan los enlaces caducados o revocados; después se borran.",
    )


def get_access_rule_repository(db: Session = Depends(get_db)) -> AccessRuleRepository:
    return SqlAlchemyAccessRuleRepository(db)


class _AccountsUserDirectory(UserDirectory):
    """``UserDirectory`` over the accounts repository (wiring may use any module)."""

    def __init__(self, users) -> None:
        self.users = users

    def exists(self, user_id) -> bool:
        return self.users.get_by_id(user_id) is not None


def get_user_directory(db: Session = Depends(get_db)) -> UserDirectory:
    from app.modules.accounts.wiring import get_user_repository

    return _AccountsUserDirectory(get_user_repository(db))


class _RuleTargets(RuleTargets):
    """``RuleTargets`` over the repositories of accounts, catalog and videos, on one session."""

    def __init__(self, session: Session) -> None:
        from app.modules.accounts.wiring import get_user_repository
        from app.modules.catalog.wiring import get_video_category_repository, get_video_tag_repository
        from app.modules.videos.wiring import get_video_repository

        self.users = get_user_repository(session)
        self.categories = get_video_category_repository(session)
        self.tags = get_video_tag_repository(session)
        self.videos = get_video_repository(session)

    def user_id(self, username):
        user = self.users.get_by_username(username)
        return user.id if user is not None else None

    def username(self, user_id):
        user = self.users.get_by_id(user_id)
        return user.username if user is not None else None

    def scope_id(self, scope_type, name):
        wanted = name.strip().lower()
        found = self.categories.search(name=name) if scope_type == ScopeType.CATEGORY else self.tags.search(name=name)
        return next((item.id for item in found if item.name.lower() == wanted), None)

    def scope_name(self, scope):
        if scope.type == ScopeType.CLIP:
            video = self.videos.get_by_id(scope.id)
            return video.title if video is not None else None
        repository = self.categories if scope.type == ScopeType.CATEGORY else self.tags
        item = repository.get_by_id(scope.id)
        return item.name if item is not None else None

    def clip(self, clip_id):
        from app.modules.videos.public import clip_facts

        video = self.videos.get_by_id(clip_id)
        return clip_facts(video) if video is not None else None


def build_rules_console(session: Session) -> RulesConsole:
    """For the backoffice, on a session it already has open."""
    rules = SqlAlchemyAccessRuleRepository(session)
    manage = ManageRules(
        rules, SqlAlchemyUnitOfWork(session), SqlAlchemyAuditLog(session), utc_now, get_user_directory(session),
        get_decision_cache(), SqlAlchemyOutbox(session),
    )
    return RulesConsole(rules, manage, _RuleTargets(session))


def build_rule_conflicts_of_merge(session: Session) -> RuleConflictsOfMerge:
    """For the «Fusionar cuentas» screen of accounts (B-082), on the session it has open."""
    return RuleConflictsOfMerge(SqlAlchemyAccessRuleRepository(session), _RuleTargets(session))


@contextmanager
def open_rules_console() -> Iterator[RulesConsole]:
    """The «Reglas de acceso» screen lives outside FastAPI's ``Depends``."""
    with SessionLocal() as session:
        yield build_rules_console(session)


def build_links_console(session: Session) -> LinksConsole:
    """For the backoffice «Enlaces temporales», on a session it already has open."""
    links = SqlAlchemyTemporaryLinkRepository(session)
    manage = ManageLinks(links, SqlAlchemyUnitOfWork(session), SqlAlchemyAuditLog(session), utc_now, _link_limits)
    return LinksConsole(links, manage, _RuleTargets(session), utc_now)


@contextmanager
def open_links_console() -> Iterator[LinksConsole]:
    with SessionLocal() as session:
        yield build_links_console(session)


def get_decision_cache() -> AccessDecisionCache | None:
    """The Redis cache of ACL answers (decision 27c); tests replace it with ``None`` (no cache)."""
    return RedisAccessDecisionCache(get_redis())


def get_check_access(
    rules: AccessRuleRepository = Depends(get_access_rule_repository),
    cache: AccessDecisionCache | None = Depends(get_decision_cache),
) -> CheckAccess:
    return CheckAccess(rules, cache)


def get_manage_rules(
    rules: AccessRuleRepository = Depends(get_access_rule_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit: AuditLog = Depends(get_audit_log),
    users: UserDirectory = Depends(get_user_directory),
    cache: AccessDecisionCache | None = Depends(get_decision_cache),
    outbox: Outbox = Depends(get_outbox),
) -> ManageRules:
    # The request's session for all of them: an upload saves the clip, its rules, the audit and the event in one commit.
    return ManageRules(rules, unit_of_work, audit, utc_now, users, cache, outbox)


def get_link_repository(db: Session = Depends(get_db)) -> TemporaryLinkRepository:
    return SqlAlchemyTemporaryLinkRepository(db)


def _link_limits() -> LinkLimits:
    settings = read_settings(AccessSettings)
    return LinkLimits(default_days=settings.link_default_days, max_days=settings.link_max_days)


def get_manage_links(
    links: TemporaryLinkRepository = Depends(get_link_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
    audit: AuditLog = Depends(get_audit_log),
) -> ManageLinks:
    return ManageLinks(links, unit_of_work, audit, utc_now, _link_limits)


def get_open_links(
    links: TemporaryLinkRepository = Depends(get_link_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> OpenLinks:
    return OpenLinks(links, unit_of_work, utc_now)


def get_link_grant(code: str, open_links: OpenLinks = Depends(get_open_links)) -> LinkGrant:
    """The grant of the ``{code}`` in the path of a ``/links/{code}`` route."""
    return open_links.grant(code)


def open_check_access(session: Session) -> CheckAccess:
    """For code outside FastAPI's ``Depends`` that already has a session (backoffice, worker)."""
    return CheckAccess(SqlAlchemyAccessRuleRepository(session), get_decision_cache())


def _delete_clip_rules(order: DeleteClipRulesOrder) -> None:
    with SessionLocal() as session:
        DeleteClipRules(
            SqlAlchemyAccessRuleRepository(session),
            SqlAlchemyUnitOfWork(session),
            get_decision_cache(),
            SqlAlchemyTemporaryLinkRepository(session),
        ).execute(order.clip_id)


def _purge_links(_order: PurgeLinks) -> None:
    with SessionLocal() as session:
        PurgeOldLinks(
            SqlAlchemyTemporaryLinkRepository(session),
            SqlAlchemyUnitOfWork(session),
            utc_now,
            read_settings(AccessSettings).link_retention_days,
        ).execute()


def _merge_user_access(order: MergeUserAccess) -> None:
    with SessionLocal() as session:
        MergeAccessOfUser(
            SqlAlchemyAccessRuleRepository(session),
            SqlAlchemyTemporaryLinkRepository(session),
            SqlAlchemyUnitOfWork(session),
            get_decision_cache(),
        ).execute(order.survivor_id, order.removed_id)


# The orders access runs; app.bootstrap gives them to the job runner.
JOB_ROUTES = (
    JobRoute(DeleteClipRulesOrder, _delete_clip_rules),
    JobRoute(PurgeLinks, _purge_links),
    JobRoute(MergeUserAccess, _merge_user_access),
)
