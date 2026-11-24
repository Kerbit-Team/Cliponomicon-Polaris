import pytest
from fastapi.testclient import TestClient

from app.bootstrap.app_factory import create_app
from app.modules.interactions.wiring import get_interaction_repository
from app.modules.media.wiring import get_media_processing_repository, get_video_processing_queue
from app.modules.videos.wiring import get_video_repository
from app.shared.wiring import get_idempotency_repository, get_unit_of_work
from tests.factories import make_steam_game, make_user, make_video
from tests.fakes import (
    FakeAccessTokenService,
    FakeIdempotencyRepository,
    FakeInteractionRepository,
    FakeMediaProcessingRepository,
    FakePasswordHasher,
    FakeSteamClient,
    FakeSteamGridDbClient,
    FakeSteamGameRepository,
    FakeUnitOfWork,
    FakeVideoCategoryRepository,
    FakeVideoProcessingQueue,
    FakeUserRepository,
    FakeVideoRepository,
    FakeVideoStorage,
    FakeVideoTagRepository,
    FakeVideoTranscoder,
)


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
def video_processing_queue():
    return FakeVideoProcessingQueue()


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
def steam_client():
    return FakeSteamClient()


@pytest.fixture
def steamgriddb_client():
    return FakeSteamGridDbClient()


@pytest.fixture
def app(video_processing_queue, idempotency_repository, unit_of_work):
    app = create_app()
    app.dependency_overrides[get_video_processing_queue] = lambda: video_processing_queue
    app.dependency_overrides[get_idempotency_repository] = lambda: idempotency_repository
    app.dependency_overrides[get_unit_of_work] = lambda: unit_of_work

    def current_video_fake():
        # Interactions and media share state with the video fake the test installed (B-086, 0.4 and 0.5).
        video_override = app.dependency_overrides.get(get_video_repository)
        return video_override() if video_override else FakeVideoRepository()

    app.dependency_overrides[get_interaction_repository] = lambda: FakeInteractionRepository(
        current_video_fake()
    )
    app.dependency_overrides[get_media_processing_repository] = lambda: FakeMediaProcessingRepository(
        current_video_fake()
    )
    try:
        yield app
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def client(app):
    return TestClient(app)
