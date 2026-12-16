from dataclasses import dataclass, field
from datetime import datetime
from typing import BinaryIO
from uuid import UUID, uuid4

from app.modules.access.public import ManageRules, RuleSpec, Scope
from app.modules.videos.application.access import clip_facts
from app.modules.videos.application.errors import check_catalog_references
from app.modules.videos.domain.ports import CatalogReferences, OriginalFiles, VideoRepository
from app.modules.videos.domain.video import Video, VideoCreate
from app.shared.domain.actor import Actor
from app.shared.domain.unit_of_work import UnitOfWork


@dataclass(frozen=True)
class UploadVideoCommand:
    owner_id: UUID
    title: str
    description: str
    original_filename: str
    content_type: str | None
    file: BinaryIO
    edited: bool = False
    source_created_at: datetime | None = None
    category_ids: list[UUID] = field(default_factory=list)
    tag_ids: list[UUID] = field(default_factory=list)
    access_rules: list[RuleSpec] = field(default_factory=list)


class UploadVideo:
    def __init__(
        self,
        video_repository: VideoRepository,
        video_storage: OriginalFiles,
        unit_of_work: UnitOfWork,
        manage_rules: ManageRules,
        catalog: CatalogReferences | None = None,
    ) -> None:
        self.video_repository = video_repository
        self.video_storage = video_storage
        self.unit_of_work = unit_of_work
        self.manage_rules = manage_rules
        self.catalog = catalog

    def execute(self, command: UploadVideoCommand, uploader: Actor) -> Video:
        """Store the original and create the clip, with its access rules.

        Why it exists:
            A clip shows in listings as soon as it is created, so its rules
            (``access_rules``) are saved in the same commit: a restricted clip
            is never public, not even for a moment (ACL plan, B-068). If
            anything fails, the row is rolled back and the original deleted.

        Raises:
            VideoUploadError: the file is rejected by the storage.
            DuplicateRuleError: two rules with the same subject and action.
            UnknownCatalogReferencesError: a category or tag does not exist; checked before storing anything.
        """
        check_catalog_references(self.catalog, command.category_ids, command.tag_ids)
        video_id = uuid4()
        self.video_storage.save_original(
            video_id=video_id,
            original_filename=command.original_filename,
            content_type=command.content_type,
            file=command.file,
        )

        try:
            video = self.video_repository.create(
                VideoCreate(
                    id=video_id,
                    owner_id=command.owner_id,
                    title=command.title,
                    description=command.description,
                    original_filename=command.original_filename,
                    edited=command.edited,
                    source_created_at=command.source_created_at,
                    category_ids=command.category_ids,
                    tag_ids=command.tag_ids,
                    storage_bytes=self.video_storage.size_of(video_id),
                )
            )
            facts = clip_facts(video)
            for spec in command.access_rules:
                self.manage_rules.stage(uploader, spec.subject, spec.effect, spec.action, Scope.clip(video.id), facts)
            video.announce_created()
            self.unit_of_work.track(video)
            self.unit_of_work.commit()
        except Exception:
            self.unit_of_work.rollback()
            self.video_storage.delete_original(video_id)
            raise
        if command.access_rules:
            # After the commit: an answer cached in between would not know the new clip's rules.
            self.manage_rules.rules_saved()
        return video
