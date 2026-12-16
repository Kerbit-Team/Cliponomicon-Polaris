import pytest
from types import SimpleNamespace
from fastapi.testclient import TestClient

from app.modules.access.wiring import get_decision_cache as _real_get_decision_cache
from app.bootstrap.app_factory import create_app
from app.modules.interactions.wiring import (
    get_author_names,
    get_comment_repository,
    get_interaction_repository,
    get_view_repository,
)
from app.modules.accounts.wiring import get_user_names
from app.modules.catalog.wiring import get_read_catalog
from app.modules.media.wiring import get_clip_processing, get_clip_repository, get_files_of_clips, get_processing_records
from app.bootstrap.cli import generate_key
from app.modules.settings.domain.model import StoredValue
from app.modules.settings.domain.section import is_secret_field, plain_value
from app.modules.settings.infrastructure.cipher import FernetSecretCipher
from app.modules.settings.wiring import settings_store
from app.modules.videos.wiring import _InteractionsOfClips, get_interactions_of_clips, get_video_repository
from app.shared.infrastructure.messaging.outbox import set_outbox_notifier
from app.shared.wiring import get_audit_log, get_idempotency_repository, get_outbox, get_unit_of_work
from app.modules.accounts.wiring import get_session_repository
from tests.factories import make_steam_game, make_user, make_video
from tests.fakes import (
    FakeAccessTokenService,
    FakeAuditLog,
    FakeIdempotencyRepository,
    FakeInteractionRepository,
    FakeViewRepository,
    FakeAuthorNames,
    FakeCommentRepository,
    FakeFilesOfClips,
    FakeReadCatalog,
    FakeUserNames,
    FakeClipProcessing,
    FakeProcessingRecords,
    FakePasswordHasher,
    FakeSteamClient,
    FakeSteamGridDbClient,
    FakeSteamGameRepository,
    FakeUnitOfWork,
    FakeVideoCategoryRepository,
    FakeOutbox,
    FakeUserRepository,
    FakeVideoRepository,
    FakeVideoStorage,
    FakeVideoTagRepository,
    FakeVideoTranscoder,
)


TEST_CIPHER = FernetSecretCipher(generate_key())


@pytest.fixture(autouse=True)
def stored_settings(monkeypatch):
    """Settings the owner changed, for this test only (empty = code defaults). Never touches a database."""
    values: list = []
    monkeypatch.setattr(settings_store, "_loader", lambda: list(values))
    monkeypatch.setattr(settings_store, "_cipher_factory", lambda: TEST_CIPHER)
    settings_store.invalidate()
    yield values
    settings_store.invalidate()


@pytest.fixture
def configure(stored_settings):
    """Change settings for one test: ``configure(UploadSettings, max_size_mb=1)``.

    Values are given as Python values (enums, lists, plain strings for secrets),
    as the owner would leave them in the backoffice.
    """

    def apply(section, **values) -> None:
        for key, value in values.items():
            assert key in section.model_fields, f"{section.__name__} has no field {key}"
            secret = is_secret_field(section, key)
            if secret:
                stored = TEST_CIPHER.encrypt(plain_value(value))
            else:
                stored = section.model_construct(**{key: value}).model_dump(mode="json", include={key})[key]
            stored_settings[:] = [row for row in stored_settings if (row.section, row.key) != (section.section_key, key)]
            stored_settings.append(StoredValue(section.section_key, key, stored, secret))
        settings_store.invalidate()

    return apply


@pytest.fixture
def user_factory():
    return make_user


@pytest.fixture
def steam_game_factory():
    return make_steam_game


@pytest.fixture
def video_factory():
    return make_video


@pytest.fixture
def user_repository():
    return FakeUserRepository()


@pytest.fixture
def steam_game_repository():
    return FakeSteamGameRepository()


@pytest.fixture
def video_repository():
    return FakeVideoRepository()


@pytest.fixture
def video_category_repository():
    return FakeVideoCategoryRepository()


@pytest.fixture
def video_tag_repository():
    return FakeVideoTagRepository()


@pytest.fixture
def video_storage():
    return FakeVideoStorage()


@pytest.fixture
def video_transcoder():
    return FakeVideoTranscoder()


@pytest.fixture
def outbox():
    return FakeOutbox()


@pytest.fixture
def idempotency_repository():
    return FakeIdempotencyRepository()


@pytest.fixture
def unit_of_work():
    return FakeUnitOfWork()


@pytest.fixture
def password_hasher():
    return FakePasswordHasher()


@pytest.fixture
def access_token_service():
    return FakeAccessTokenService()


@pytest.fixture
def session_repository():
    from tests.fakes import FakeSessionRepository

    return FakeSessionRepository()


@pytest.fixture
def steam_client():
    return FakeSteamClient()


@pytest.fixture
def steamgriddb_client():
    return FakeSteamGridDbClient()


@pytest.fixture
def audit_log():
    return FakeAuditLog()


@pytest.fixture(autouse=True)
def no_decision_cache(monkeypatch):
    """Code built outside ``Depends`` (backoffice, worker) gets no Redis cache either; integration tests bring theirs."""
    from app.modules.access import wiring as access_wiring

    monkeypatch.setattr(access_wiring, "get_decision_cache", lambda: None)


@pytest.fixture
def access_rules():
    """The ACL rules the test app sees (B-068); empty: everyone may do everything."""
    from tests.fakes import FakeAccessRuleRepository

    return FakeAccessRuleRepository()


@pytest.fixture
def known_users():
    """The users a rule may name in the test app; ``None``: every id is a user."""
    from tests.fakes import FakeUserDirectory

    return FakeUserDirectory()


@pytest.fixture
def temporary_links():
    """The temporary links the test app sees (B-069)."""
    from tests.fakes import FakeTemporaryLinkRepository

    return FakeTemporaryLinkRepository()


@pytest.fixture
def comment_authors():
    """Usernames of comment authors (B-071); a test adds ``comment_authors.names[user.id] = ...``."""
    return FakeAuthorNames()


@pytest.fixture
def catalog_references():
    """Which category and tag ids the test app treats as unknown (B-004): add them to ``.missing``."""
    from tests.fakes import FakeCatalogReferences

    return FakeCatalogReferences()


@pytest.fixture
def app(
    outbox, idempotency_repository, unit_of_work, audit_log, session_repository, access_rules, known_users, temporary_links,
    comment_authors, catalog_references,
):
    from app.modules.access.wiring import get_access_rule_repository, get_link_repository, get_user_directory
    from app.modules.videos.wiring import get_catalog_references

    app = create_app()
    app.dependency_overrides[get_access_rule_repository] = lambda: access_rules
    app.dependency_overrides[get_user_directory] = lambda: known_users
    app.dependency_overrides[get_link_repository] = lambda: temporary_links
    app.dependency_overrides[get_catalog_references] = lambda: catalog_references
    # Keyed by the real function: no_decision_cache has already replaced the module's name by then.
    app.dependency_overrides[_real_get_decision_cache] = lambda: None  # no Redis in tests: answers come from the rules
    set_outbox_notifier(None)  # create_app installs the real NATS signal; tests must not reach NATS
    app.state.maintenance_on = lambda: False  # the real check reads NATS
    app.dependency_overrides[get_audit_log] = lambda: audit_log
    app.dependency_overrides[get_outbox] = lambda: outbox
    app.dependency_overrides[get_idempotency_repository] = lambda: idempotency_repository
    app.dependency_overrides[get_unit_of_work] = lambda: unit_of_work
    app.dependency_overrides[get_session_repository] = lambda: session_repository

    def current_video_fake():
        # Interactions and media share state with the video fake the test installed (B-086, 0.4 and 0.5).
        video_override = app.dependency_overrides.get(get_video_repository)
        return video_override() if video_override else FakeVideoRepository()

    app.dependency_overrides[get_interaction_repository] = lambda: FakeInteractionRepository(
        current_video_fake()
    )
    app.dependency_overrides[get_view_repository] = lambda: FakeViewRepository(current_video_fake())
    app.dependency_overrides[get_comment_repository] = lambda: FakeCommentRepository(current_video_fake())
    app.dependency_overrides[get_interactions_of_clips] = lambda: _InteractionsOfClips(
        FakeInteractionRepository(current_video_fake()),
        FakeViewRepository(current_video_fake()),
        FakeCommentRepository(current_video_fake()),
    )
    app.dependency_overrides[get_author_names] = lambda: comment_authors
    app.dependency_overrides[get_user_names] = lambda: FakeUserNames(current_video_fake())
    app.dependency_overrides[get_read_catalog] = lambda: FakeReadCatalog(current_video_fake())
    app.dependency_overrides[get_files_of_clips] = lambda: FakeFilesOfClips(current_video_fake())
    app.dependency_overrides[get_clip_repository] = current_video_fake
    app.dependency_overrides[get_clip_processing] = lambda: FakeClipProcessing(current_video_fake())
    app.dependency_overrides[get_processing_records] = lambda: FakeProcessingRecords(current_video_fake())
    try:
        yield app
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def quiet_status_panel(monkeypatch):
    """The backoffice home («Estado») fed by fakes; returns them to adjust per test."""
    from app.bootstrap.backoffice import status as status_backoffice
    from app.modules.videos.application.list_videos import ListVideos
    from app.modules.videos.application.storage_use import ReadStorageUse
    from tests.fakes import FakeUserNames, FakeUserRepository, FakeVideoRepository, FakeVideoStorage, open_access

    fakes = SimpleNamespace(users=FakeUserRepository(), videos=FakeVideoRepository([]))
    monkeypatch.setattr(
        status_backoffice,
        "_load_overview",
        lambda actor: status_backoffice.gather_overview(
            actor, fakes.users, ListVideos(fakes.videos, open_access()), FakeUserNames(fakes.videos),
            ReadStorageUse(fakes.videos, FakeVideoStorage()),
        ),
    )
    monkeypatch.setattr(
        status_backoffice, "_load_messaging", lambda: status_backoffice.gather_messaging(dict, lambda: 0, lambda: 0)
    )
    monkeypatch.setattr(status_backoffice, "_load_workers", list)
    return fakes
