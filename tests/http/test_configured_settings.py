"""The settings edited in the backoffice reach the code that uses them, without restarting (step 1.3b)."""

import pytest

from app.modules.accounts.public import CorsSettings, OidcDefaultRole, OidcSettings, SessionSettings
from app.modules.accounts.domain.sessions import SessionPolicy
from app.modules.accounts.wiring import (
    get_current_user,
    get_jwt_service,
    get_oidc_login,
    get_oidc_provider,
    session_policy,
)
from app.modules.media.application.errors import (
    VideoDurationTooShortError,
    VideoFileTooSmallError,
    VideoUnsupportedMimeTypeError,
)
from app.modules.media.public import ProcessingSettings, UploadSettings
from app.modules.media.wiring import get_video_storage, get_video_transcoder
from app.modules.steam.public import SteamSettings
from app.modules.steam.wiring import get_steam_client, get_steamgriddb_client
from app.modules.videos.public import VideosSettings
from app.modules.videos.wiring import get_video_repository
from app.modules.accounts.domain.user import UserRole
from tests.factories import make_video_tag
from tests.fakes import FakeVideoStorage

ORIGIN = "https://app.example.com"


def preflight(client, origin: str = ORIGIN):
    return client.options(
        "/health", headers={"Origin": origin, "Access-Control-Request-Method": "GET"}
    )


@pytest.mark.http
def test_cors_origins_change_without_restart(client, configure) -> None:
    assert "access-control-allow-origin" not in preflight(client).headers

    configure(CorsSettings, allowed_origins=[ORIGIN])
    response = preflight(client)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "access-control-allow-origin" not in preflight(client, "https://other.example.com").headers

    configure(CorsSettings, allowed_origins=["https://other.example.com"])
    assert "access-control-allow-origin" not in preflight(client).headers
    assert client.get("/health", headers={"Origin": "https://other.example.com"}).headers[
        "access-control-allow-origin"
    ] == "https://other.example.com"


@pytest.mark.http
def test_max_tags_comes_from_settings(app, client, configure, user_factory, video_factory, video_repository) -> None:
    owner = user_factory()
    tags = [video_repository.add_tag(make_video_tag(name=name)) for name in ("a", "b")]
    video = video_repository.add(video_factory(owner_id=owner.id))
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    app.dependency_overrides[get_current_user] = lambda: owner
    body = {"tag_ids": [str(tag.id) for tag in tags]}

    assert client.patch(f"/videos/{video.id}", json=body).status_code == 200
    configure(VideosSettings, max_tags_per_video=1)
    assert client.patch(f"/videos/{video.id}", json=body).status_code == 422


@pytest.mark.http
@pytest.mark.parametrize(
    ("error", "status", "detail"),
    [
        (
            VideoFileTooSmallError(size_bytes=10, limit_bytes=1048576),
            400,
            {"message": "Video file is too small", "size_bytes": 10, "limit_bytes": 1048576},
        ),
        (VideoDurationTooShortError(), 400, "Video duration is too short"),
        (VideoUnsupportedMimeTypeError(), 400, "Video type is not allowed"),
    ],
)
def test_upload_limit_errors(app, client, user_factory, video_repository, error, status, detail) -> None:
    app.dependency_overrides[get_video_repository] = lambda: video_repository
    app.dependency_overrides[get_video_storage] = lambda: FakeVideoStorage(error)
    app.dependency_overrides[get_current_user] = lambda: user_factory()

    response = client.post(
        "/videos", data={"title": "Boss clip"}, files={"file": ("clip.mp4", b"video-bytes", "video/mp4")}
    )

    assert response.status_code == status
    assert response.json()["detail"] == detail


@pytest.mark.unit
def test_wiring_builds_adapters_with_current_settings(configure) -> None:
    configure(SessionSettings, access_token_minutes=30, browser_session_hours=8, remember_days=10, absolute_days=20,
              reuse_grace_seconds=5)
    configure(UploadSettings, min_size_mb=1, max_size_mb=None)
    configure(ProcessingSettings, job_timeout_seconds=120)
    configure(SteamSettings, steam_web_api_key="steam-key", steamgriddb_api_key="grid-key")

    jwt_service = get_jwt_service()
    assert jwt_service.access_token_minutes == 30
    assert session_policy() == SessionPolicy(
        browser_hours=8, remember_days=10, absolute_days=20, reuse_grace_seconds=5
    )
    storage = get_video_storage()
    assert (storage.limits.min_size_bytes, storage.limits.max_size_bytes) == (1048576, None)
    assert get_video_transcoder().timeout_seconds() == 120
    assert get_steam_client().api_key == "steam-key"
    assert get_steamgriddb_client().api_key == "grid-key"


@pytest.mark.unit
def test_oidc_wiring_uses_current_settings(configure) -> None:
    configure(
        OidcSettings,
        client_id="cliponomicon",
        client_secret="oidc-secret",
        default_role=OidcDefaultRole.ADMIN,
        admin_group=" admins ",
    )

    provider = get_oidc_provider()
    assert provider.config.client_id == "cliponomicon"
    assert provider.config.client_secret.get_secret_value() == "oidc-secret"
    login = get_oidc_login(None, None, provider, None)
    assert (login.default_role, login.admin_group) == (UserRole.ADMIN, "admins")


@pytest.mark.http
def test_oidc_disabled_answers_503(client) -> None:
    assert client.get("/auth/oidc/authorize").status_code == 503
