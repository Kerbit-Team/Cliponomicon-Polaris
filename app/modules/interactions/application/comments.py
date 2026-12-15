"""Comment on a clip, edit, delete and list (B-071, decision 34)."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID, uuid4

from app.modules.access.public import Action, CheckAccess, ClipFacts
from app.modules.interactions.application.errors import ClipNotFoundError, ClipNotVisibleError
from app.modules.interactions.domain.comments import CommentPage, VideoComment, comment_text
from app.modules.interactions.domain.ports import AuthorNames, CommentRepository
from app.modules.videos.public import Clips
from app.shared.domain.actor import Actor, Role, has_role_at_least
from app.shared.domain.audit import AuditEntry, AuditLog
from app.shared.domain.unit_of_work import UnitOfWork


class CommentNotFoundError(Exception):
    """No such comment on that clip."""


class CommentPermissionError(Exception):
    """The actor may not edit or delete that comment (decision 34)."""


@dataclass(frozen=True)
class CommentsPage:
    page: CommentPage
    authors: dict[UUID, str]  # usernames of the authors on the page
    clip_owner_id: UUID


class Comments:
    """Who may read, write, edit and delete the comments of a clip.

    Why it exists:
        Reading needs «ver» and writing «interactuar», decided by the ACL or by
        a temporary link's grant (decision 34, plan answers). Editing also needs
        «interactuar» and being the author; deleting only needs being the
        author, the clip's owner or an admin, so one can always take back what
        one wrote. An admin deleting someone else's comment on someone else's
        clip is audited. Deleting is logical: the comment keeps its place.

    Raises:
        ClipNotFoundError: no such clip.
        ClipNotVisibleError: the ACL, or the link, does not allow the action.
        CommentNotFoundError: no such comment on that clip.
        CommentPermissionError: not the author (edit), nor owner or admin (delete).
        CommentLengthError: the text is empty or too long, once trimmed.
    """

    def __init__(
        self,
        clips: Clips,
        comments: CommentRepository,
        authors: AuthorNames,
        unit_of_work: UnitOfWork,
        check_access: CheckAccess,
        audit: AuditLog,
        now: Callable[[], datetime],
        max_length: Callable[[], int],
    ) -> None:
        self.clips = clips
        self.comments = comments
        self.authors = authors
        self.unit_of_work = unit_of_work
        self.check_access = check_access
        self.audit = audit
        self.now = now
        self.max_length = max_length

    def list(self, video_id: UUID, actor: Actor | None, limit: int, offset: int) -> CommentsPage:
        clip = self._allowed(video_id, actor, Action.VIEW)
        page = self.comments.of_clip(video_id, limit, offset)
        authors = self.authors.usernames(list({comment.author_id for comment in page.items}))
        return CommentsPage(page, authors, clip.owner_id)

    def username(self, user_id: UUID) -> str | None:
        return self.authors.usernames([user_id]).get(user_id)

    def post(self, video_id: UUID, actor: Actor, text: str) -> VideoComment:
        self._allowed(video_id, actor, Action.INTERACT)
        comment = self.comments.add(
            VideoComment(
                id=uuid4(), video_id=video_id, author_id=actor.id,
                text=comment_text(text, self.max_length()), created_at=self.now(),
            )
        )
        self.unit_of_work.commit()
        return comment

    def edit(self, video_id: UUID, comment_id: UUID, actor: Actor, text: str) -> VideoComment:
        self._allowed(video_id, actor, Action.INTERACT)
        comment = self._comment(video_id, comment_id)
        if not comment.can_edit(actor):
            raise CommentPermissionError
        edited = replace(comment, text=comment_text(text, self.max_length()), edited_at=self.now())
        self.comments.save(edited)
        self.unit_of_work.commit()
        return edited

    def delete(self, video_id: UUID, comment_id: UUID, actor: Actor) -> None:
        """Delete logically; deleting it again keeps the first deletion."""
        clip = self._clip(video_id)
        comment = self._comment(video_id, comment_id)
        if not comment.can_delete(actor, clip.owner_id):
            raise CommentPermissionError
        if comment.deleted:
            return
        self.comments.save(replace(comment, deleted_at=self.now(), deleted_by=actor.id))
        if actor.id not in (comment.author_id, clip.owner_id):
            self._audit(actor, comment)
        self.unit_of_work.commit()

    def _audit(self, actor: Actor, comment: VideoComment) -> None:
        self.audit.record(
            AuditEntry(
                actor_id=actor.id,
                actor_name=actor.display_name,
                action="interactions.comment.delete",
                entity_type="video_comment",
                entity_id=str(comment.id),
                metadata={"clip_id": str(comment.video_id), "author_id": str(comment.author_id)},
            )
        )

    def _clip(self, video_id: UUID) -> ClipFacts:
        clip = self.clips.facts(video_id)
        if clip is None:
            raise ClipNotFoundError
        return clip

    def _allowed(self, video_id: UUID, actor: Actor | None, action: Action) -> ClipFacts:
        clip = self._clip(video_id)
        if not self.check_access.can(actor, action, clip):
            raise ClipNotVisibleError
        return clip

    def _comment(self, video_id: UUID, comment_id: UUID) -> VideoComment:
        comment = self.comments.get(comment_id)
        if comment is None or comment.video_id != video_id:
            raise CommentNotFoundError  # also a comment asked for through another clip
        return comment


@dataclass(frozen=True)
class CommentView:
    """A comment as the backoffice shows it."""

    comment: VideoComment
    clip_title: str
    author_name: str | None
    deleted_by_name: str | None


class CommentsConsole:
    """Every comment, for admins, and deleting any of them (B-071, «Comentarios»).

    Raises:
        CommentPermissionError: the actor is not an admin.
    """

    def __init__(self, clips: Clips, comments: CommentRepository, authors: AuthorNames, manage: Comments) -> None:
        self.clips = clips
        self.comments = comments
        self.authors = authors
        self.manage = manage

    def list(self, actor: Actor) -> list[CommentView]:
        self._require_admin(actor)
        comments = self.comments.newest_first()
        titles = self.clips.titles({comment.video_id for comment in comments})
        ids = {comment.author_id for comment in comments} | {c.deleted_by for c in comments if c.deleted_by}
        names = self.authors.usernames(list(ids))
        return [
            CommentView(
                comment, titles.get(comment.video_id, ""), names.get(comment.author_id), names.get(comment.deleted_by)
            )
            for comment in comments
        ]

    def delete(self, actor: Actor, comment_id: UUID) -> None:
        self._require_admin(actor)
        comment = self.comments.get(comment_id)
        if comment is None:
            raise CommentNotFoundError
        self.manage.delete(comment.video_id, comment_id, actor)

    def _require_admin(self, actor: Actor) -> None:
        if not has_role_at_least(actor.role, Role.ADMIN):
            raise CommentPermissionError
