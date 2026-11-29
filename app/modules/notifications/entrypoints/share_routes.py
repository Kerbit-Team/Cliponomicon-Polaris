"""``/share/{id}`` (decision 43): the card Discord and other sites unfold, and the files it points to."""

from html import escape
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, HTMLResponse

from app.modules.notifications.domain.ports import ShareableClips
from app.modules.notifications.domain.share import PRIVATE_TITLE, ShareCard, frontend_url
from app.modules.notifications.wiring import discord_config, frontend_clip_template, get_shareable_clips

router = APIRouter(tags=["share"])


def _base(request: Request) -> str:
    return (discord_config().public_base_url or str(request.base_url)).rstrip("/")


def _meta(prop: str, value: str) -> str:
    return f'<meta property="{prop}" content="{escape(value, quote=True)}">'


def _page(card: ShareCard | None, clip_id: UUID, base: str) -> str:
    """The HTML of the card. A clip that may not be shown outside gets a generic card, without its title."""
    target = frontend_url(frontend_clip_template(), clip_id)
    title = card.title if card is not None else PRIVATE_TITLE
    tags = [_meta("og:title", title), _meta("og:site_name", "Cliponomicon"), _meta("og:url", f"{base}/share/{clip_id}")]
    if card is not None:
        video = f"{base}/share/{clip_id}/video.mp4"
        tags += [
            _meta("og:type", "video.other"),
            _meta("og:description", f"Clip de {card.owner_name}"),
            _meta("og:video", video),
            _meta("og:video:secure_url", video),
            _meta("og:video:type", "video/mp4"),
        ]
        if card.width and card.height:
            tags += [_meta("og:video:width", str(card.width)), _meta("og:video:height", str(card.height))]
        if card.has_thumbnail:
            tags.append(_meta("og:image", f"{base}/share/{clip_id}/thumbnail.jpg"))
    else:
        tags.append(_meta("og:type", "website"))
    # People are sent on to the frontend; crawlers read the tags and do not follow a meta refresh.
    refresh = f'<meta http-equiv="refresh" content="0;url={escape(target, quote=True)}">' if target else ""
    link = f'<a href="{escape(target, quote=True)}">{escape(title)}</a>' if target else escape(title)
    head = "\n    ".join([*tags, refresh] if refresh else tags)
    return (
        "<!doctype html>\n<html lang=\"es\">\n<head>\n    <meta charset=\"utf-8\">\n"
        f"    <title>{escape(title)}</title>\n    {head}\n</head>\n<body>\n    <p>{link}</p>\n</body>\n</html>\n"
    )


@router.get("/share/{clip_id}", response_class=HTMLResponse)
def share_page(clip_id: UUID, request: Request, clips: ShareableClips = Depends(get_shareable_clips)) -> HTMLResponse:
    """Always 200: a clip that does not exist looks like a private one, so the page says nothing about it."""
    return HTMLResponse(_page(clips.card(clip_id), clip_id, _base(request)), headers={"Cache-Control": "no-store"})


def _file(path: Path | None, media_type: str) -> FileResponse:
    if path is None or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return FileResponse(path, media_type=media_type, content_disposition_type="inline")


@router.get("/share/{clip_id}/video.mp4")
def share_video(clip_id: UUID, clips: ShareableClips = Depends(get_shareable_clips)) -> FileResponse:
    return _file(clips.video_file(clip_id), "video/mp4")


@router.get("/share/{clip_id}/thumbnail.jpg")
def share_thumbnail(clip_id: UUID, clips: ShareableClips = Depends(get_shareable_clips)) -> FileResponse:
    return _file(clips.thumbnail_file(clip_id), "image/jpeg")
