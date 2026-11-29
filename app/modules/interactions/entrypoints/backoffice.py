"""Backoffice screen of interactions, for admins: «Comentarios» (B-071)."""

from dataclasses import dataclass
from enum import Enum
from typing import Annotated
from uuid import UUID

from mateu_ui.uidl import (
    Filterable,
    Label,
    Listing,
    ListingData,
    Message,
    Searchable,
    SearchRequest,
    UserFacingException,
    eyes_only,
    list_toolbar_button,
    title,
    ui,
)

from app.modules.interactions.application.comments import CommentNotFoundError, CommentPermissionError
from app.shared.domain.actor import Role
from app.shared.entrypoints.backoffice import backoffice_actor

COMMENTS_ROUTE = "comments"
ADMIN_ROLES = [Role.ADMIN.value, Role.SUPER_ADMIN.value]
TEXT_PREVIEW = 200


class CommentState(Enum):
    VISIBLE = "visible"
    EDITED = "edited"
    DELETED = "deleted"

    def __str__(self) -> str:
        return {"visible": "Visible", "edited": "Editado", "deleted": "Eliminado"}[self.value]


def _open_comments_console():
    # Imported here so this module can be imported (and its views registered) without a database.
    from app.modules.interactions.wiring import open_comments_console

    return open_comments_console()


def _when(moment) -> str:
    return moment.strftime("%d/%m/%Y %H:%M") if moment is not None else ""


def _state(comment) -> CommentState:
    if comment.deleted:
        return CommentState.DELETED
    return CommentState.EDITED if comment.edited_at is not None else CommentState.VISIBLE


@dataclass
class CommentRow:
    id: str = ""
    clip: Annotated[str, Label("Vídeo")] = ""
    author: Annotated[str, Label("Autor")] = ""
    text: Annotated[str, Label("Texto")] = ""
    state: Annotated[str, Label("Estado")] = ""
    created_at: Annotated[str, Label("Escrito (UTC)")] = ""
    deleted_by: Annotated[str, Label("Eliminado por")] = ""


def comment_row(view) -> CommentRow:
    comment = view.comment
    text = comment.text if len(comment.text) <= TEXT_PREVIEW else comment.text[:TEXT_PREVIEW] + "…"
    deleted_by = ""
    if comment.deleted:
        deleted_by = view.deleted_by_name or str(comment.deleted_by or "")
    return CommentRow(
        id=str(comment.id),
        clip=view.clip_title,
        author=view.author_name or str(comment.author_id),
        text=text,  # admins see the text of a deleted comment too, to moderate
        state=str(_state(comment)),
        created_at=_when(comment.created_at),
        deleted_by=deleted_by,
    )


@dataclass
class CommentFilters:
    state: Annotated[CommentState | None, Label("Estado")] = None


@ui(COMMENTS_ROUTE)
@title("Comentarios")
@eyes_only(roles=ADMIN_ROLES)
class CommentsListing(Listing[CommentRow], Searchable, Filterable[CommentFilters]):
    """Every comment, newest first; search by clip, author or text (plan answer). «Borrar» is logical."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        text = (request.search_text or "").strip().lower()
        state = getattr(self.filters(request), "state", None)
        with _open_comments_console() as console:
            try:
                views = console.list(backoffice_actor())
            except CommentPermissionError:
                raise _not_admin() from None
        if state:
            views = [view for view in views if _state(view.comment).value == CommentState(state).value]
        rows = [comment_row(view) for view in views]
        if text:
            rows = [row for row in rows if text in f"{row.clip} {row.author} {row.text}".lower()]
        return ListingData.of(rows)

    @list_toolbar_button("Borrar", confirmation_required=True)
    def delete(self, rows: list[CommentRow]):
        actor = backoffice_actor()
        deleted = 0
        with _open_comments_console() as console:
            for row in rows:
                try:
                    console.delete(actor, UUID(row.id))
                    deleted += 1
                except CommentNotFoundError:
                    continue  # its clip was deleted meanwhile
                except CommentPermissionError:
                    raise _not_admin() from None
        return Message(f"Comentarios borrados: {deleted}.")


def _not_admin() -> UserFacingException:
    return UserFacingException("Solo un admin puede gestionar los comentarios.")
