import json
from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.accounts.domain.avatars import avatar_media_type
from app.modules.accounts.domain.ports import UserName, UserNames, UserPersistenceConflictError, UserRepository
from app.modules.accounts.domain.user import OIDC_PASSWORD_HASH, AuthProvider, User, UserCreate, UserRole
from app.modules.accounts.infrastructure.mappers import (
    user_create_to_model,
    user_model_to_domain,
)
from app.modules.accounts.infrastructure.models import UserModel
from app.shared.infrastructure.db.unit_of_work import flush_changes


class SqlAlchemyUserNames(UserNames):
    def __init__(self, session: Session) -> None:
        self.session = session

    def read(self, user_ids: Iterable[UUID]) -> dict[UUID, UserName]:
        wanted = {str(user_id) for user_id in user_ids}
        if not wanted:
            return {}
        rows = self.session.execute(
            select(UserModel.id, UserModel.username, UserModel.display_name, UserModel.avatar_image.is_not(None)).where(
                UserModel.id.in_(wanted)
            )
        )
        return {
            UUID(user_id): UserName(UUID(user_id), username, display_name, bool(has_avatar))
            for user_id, username, display_name, has_avatar in rows
        }

    def avatar(self, user_id: UUID) -> tuple[bytes, str] | None:
        image = self.session.scalar(select(UserModel.avatar_image).where(UserModel.id == str(user_id)))
        return (image, avatar_media_type(image)) if image else None


class SqlAlchemyUserRepository(UserRepository):
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, user_uuid: UUID, *, lock: bool = False) -> User | None:
        statement = select(UserModel).where(UserModel.id == str(user_uuid))
        if lock:
            statement = statement.with_for_update()
        model = self.session.scalar(statement)

        if model is None:
            return None

        return user_model_to_domain(model)

    def has_user_with_role(self, role: UserRole) -> bool:
        statement = select(UserModel.id).where(UserModel.role == role.value).limit(1)
        return self.session.scalar(statement) is not None

    def count_with_role(self, role: UserRole) -> int:
        statement = select(func.count()).select_from(UserModel).where(UserModel.role == role.value)
        return self.session.scalar(statement) or 0

    def move_oidc_identity(self, from_uuid: UUID, to_uuid: UUID) -> User | None:
        source = self.session.get(UserModel, str(from_uuid))
        target = self.session.get(UserModel, str(to_uuid))
        if source is None or target is None:
            return None
        identity = (source.oidc_subject, source.oidc_email, source.oidc_name, source.oidc_groups)
        # oidc_subject is unique: the source lets go of it before the target takes it.
        source.oidc_subject = None
        flush_changes(self.session)
        target.oidc_subject, target.oidc_email, target.oidc_name, target.oidc_groups = identity
        target.auth_provider = AuthProvider.OIDC.value
        target.password_hash = OIDC_PASSWORD_HASH
        flush_changes(self.session)
        self.session.refresh(target)
        return user_model_to_domain(target)

    def get_by_username(self, username: str) -> User | None:
        statement = select(UserModel).where(UserModel.username == username)
        model = self.session.scalar(statement)

        if model is None:
            return None

        return user_model_to_domain(model)

    def get_by_oidc_subject(self, subject: str) -> User | None:
        statement = select(UserModel).where(UserModel.oidc_subject == subject)
        model = self.session.scalar(statement)

        if model is None:
            return None

        return user_model_to_domain(model)

    def list_users(self) -> list[User]:
        statement = select(UserModel).order_by(UserModel.created_at.desc())
        models = self.session.scalars(statement).all()

        return [user_model_to_domain(model) for model in models]

    def create(self, user: UserCreate) -> User:
        model = user_create_to_model(user)

        try:
            with self.session.begin_nested():  # only the repeated user is undone (B-105)
                self.session.add(model)
                self.session.flush()
        except IntegrityError as error:
            raise UserPersistenceConflictError from error
        flush_changes(self.session)
        self.session.refresh(model)

        return user_model_to_domain(model)

    def update(
        self,
        user_uuid: UUID,
        *,
        username: str | None = None,
        display_name: str | None = None,
        bio: str | None = None,
        avatar_image: bytes | None = None,
        password_hash: str | None = None,
        oidc_email: str | None = None,
        oidc_name: str | None = None,
        oidc_groups: list[str] | None = None,
        role: str | None = None,
        is_active: bool | None = None,
        last_login_at: datetime | None = None,
        clear_display_name: bool = False,
        clear_bio: bool = False,
        clear_avatar_image: bool = False,
    ) -> User | None:
        statement = select(UserModel).where(UserModel.id == str(user_uuid))
        model = self.session.scalar(statement)

        if model is None:
            return None

        try:
            with self.session.begin_nested():  # only this change is undone (B-105)
                if username is not None:
                    model.username = username
                if display_name is not None or clear_display_name:
                    model.display_name = display_name
                if bio is not None or clear_bio:
                    model.bio = bio
                if avatar_image is not None or clear_avatar_image:
                    model.avatar_image = avatar_image
                if password_hash is not None:
                    model.password_hash = password_hash
                if oidc_email is not None:
                    model.oidc_email = oidc_email
                if oidc_name is not None:
                    model.oidc_name = oidc_name
                if oidc_groups is not None:
                    model.oidc_groups = json.dumps(oidc_groups)
                if role is not None:
                    model.role = role
                if is_active is not None:
                    model.is_active = is_active
                if last_login_at is not None:
                    model.last_login_at = last_login_at
                self.session.flush()
        except IntegrityError as error:
            raise UserPersistenceConflictError from error
        flush_changes(self.session)
        self.session.refresh(model)

        return user_model_to_domain(model)

    def delete(self, user_uuid: UUID) -> bool:
        statement = select(UserModel).where(UserModel.id == str(user_uuid))
        model = self.session.scalar(statement)

        if model is None:
            return False

        self.session.delete(model)
        flush_changes(self.session)

        return True
