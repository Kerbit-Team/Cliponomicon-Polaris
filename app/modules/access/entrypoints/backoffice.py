"""Backoffice screens of access, for admins: «Reglas de acceso» (B-068) and «Enlaces temporales» (B-069)."""

from dataclasses import dataclass
from enum import Enum
from typing import Annotated
from uuid import UUID

from mateu_ui.uidl import (
    Creatable,
    Deletable,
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

from app.modules.access.application.console import NewRule, TargetNotFoundError
from app.modules.access.application.links import LinkNotFoundError
from app.modules.access.domain.links import LinkAudience, LinkStatus
from app.modules.access.application.rules import (
    AccessError,
    AccessPermissionError,
    DuplicateRuleError,
    RuleNotFoundError,
    UnknownUserError,
)
from app.modules.access.domain.rules import Action, Effect, ScopeType, SubjectType
from app.modules.access.application.rule_text import ACTION_LABELS, EFFECT_LABELS, SCOPE_LABELS, SUBJECT_LABELS, describe
from app.shared.domain.actor import Role
from app.shared.entrypoints.backoffice import backoffice_actor

RULES_ROUTE = "access-rules"
ADMIN_ROLES = [Role.ADMIN.value, Role.SUPER_ADMIN.value]

_NOT_FOUND = {
    SubjectType.USER: "No hay ningún usuario con ese nombre.",
    ScopeType.CATEGORY: "No hay ninguna categoría con ese nombre.",
    ScopeType.TAG: "No hay ninguna etiqueta con ese nombre.",
    ScopeType.CLIP: "No hay ningún vídeo con ese id.",
}


def _open_rules_console():
    # Imported here so this module can be imported (and its views registered) without a database.
    from app.modules.access.wiring import open_rules_console

    return open_rules_console()


def _choice(name: str, labels: dict) -> type[Enum]:
    """An enum for a dropdown whose option text is the Spanish label (Mateu shows ``__str__``)."""
    choice = Enum(name, {member.name: member.value for member in labels})
    choice.__str__ = lambda self: labels[type(next(iter(labels)))(self.value)]
    return choice


SubjectChoice = _choice("SubjectChoice", SUBJECT_LABELS)
EffectChoice = _choice("EffectChoice", EFFECT_LABELS)
ActionChoice = _choice("ActionChoice", ACTION_LABELS)
ScopeChoice = _choice("ScopeChoice", SCOPE_LABELS)


@dataclass
class RuleRow:
    id: str = ""
    subject: Annotated[str, Label("Quién")] = ""
    effect: Annotated[str, Label("Efecto")] = ""
    action: Annotated[str, Label("Acción")] = ""
    scope: Annotated[str, Label("Alcance")] = ""


def rule_row(view) -> RuleRow:
    text = describe(view)
    return RuleRow(id=text.id, subject=text.subject, effect=text.effect, action=text.action, scope=text.scope)


@dataclass
class RuleFilters:
    scope: Annotated[ScopeChoice | None, Label("Alcance")] = None


@title("Nueva regla")
@dataclass
class NewRuleForm:
    subject: Annotated[SubjectChoice, Label("Quién")] = SubjectChoice.ANONYMOUS
    username: Annotated[str, Label("Usuario (si «Quién» es un usuario)")] = ""
    effect: Annotated[EffectChoice, Label("Efecto")] = EffectChoice.BLOCK
    action: Annotated[ActionChoice, Label("Acción")] = ActionChoice.VIEW
    scope: Annotated[ScopeChoice, Label("Alcance")] = ScopeChoice.INSTANCE
    target: Annotated[str, Label("Categoría o etiqueta (nombre), o vídeo (id)")] = ""


def _user_facing(error: AccessError) -> UserFacingException:
    if isinstance(error, TargetNotFoundError):
        text = _NOT_FOUND[error.what]
    elif isinstance(error, DuplicateRuleError):
        text = "Ya hay una regla para ese «Quién», esa acción y ese alcance."
    elif isinstance(error, RuleNotFoundError):
        text = "Esa regla ya no existe."
    elif isinstance(error, UnknownUserError):
        text = "No hay ningún usuario con ese nombre."
    elif isinstance(error, AccessPermissionError):
        text = "Solo un admin puede gestionar las reglas de acceso."
    else:
        text = "No se pudo guardar la regla."
    return UserFacingException(text)


@ui(RULES_ROUTE)
@title("Reglas de acceso")
@eyes_only(roles=ADMIN_ROLES)
class AccessRulesListing(
    Listing[RuleRow],
    Searchable,
    Filterable[RuleFilters],
    Creatable[NewRuleForm, str],
    Deletable[str],
):
    """Every rule: instance, category, tag and clip (plan answer, phase C).

    The «Vídeos» detail shows the rules of a clip without buttons, because Mateu
    does not run buttons in a listing detail (finding 2026-11-28-mateu-boton-detalle).
    """

    def search(self, request: SearchRequest, http=None) -> ListingData:
        text = (request.search_text or "").strip().lower()
        scope = getattr(self.filters(request), "scope", None)
        with _open_rules_console() as console:
            try:
                views = console.list(backoffice_actor())
            except AccessError as error:
                raise _user_facing(error) from None
        if scope:
            views = [view for view in views if view.rule.scope.type.value == ScopeChoice(scope).value]
        rows = [rule_row(view) for view in views]
        if text:
            rows = [row for row in rows if text in f"{row.subject} {row.scope}".lower()]
        return ListingData.of(rows)

    def creation_form(self, http=None) -> NewRuleForm:
        return NewRuleForm()

    def create(self, form: NewRuleForm, http=None) -> str:
        new = NewRule(
            subject=SubjectType(SubjectChoice(form.subject).value),
            effect=Effect(EffectChoice(form.effect).value),
            action=Action(ActionChoice(form.action).value),
            scope=ScopeType(ScopeChoice(form.scope).value),
            username=form.username,
            target=form.target,
        )
        with _open_rules_console() as console:
            try:
                return str(console.add(backoffice_actor(), new).rule.id)
            except AccessError as error:
                raise _user_facing(error) from None

    def delete_all_by_id(self, selected_ids: list, http=None) -> None:
        actor = backoffice_actor()
        with _open_rules_console() as console:
            for raw_id in selected_ids:
                try:
                    console.remove(actor, UUID(str(raw_id)))
                except RuleNotFoundError:
                    continue
                except AccessError as error:
                    raise _user_facing(error) from None


# «Enlaces temporales» (B-069): every link, for admins, with its state and a way to revoke it.

LINKS_ROUTE = "temporary-links"

STATUS_LABELS = {LinkStatus.ACTIVE: "Activo", LinkStatus.EXPIRED: "Caducado", LinkStatus.REVOKED: "Revocado"}
AUDIENCE_LABELS = {LinkAudience.ANYONE: "Cualquiera con el enlace", LinkAudience.REGISTERED: "Solo registrados"}
StatusChoice = _choice("StatusChoice", STATUS_LABELS)


def _open_links_console():
    from app.modules.access.wiring import open_links_console

    return open_links_console()


def _when(moment) -> str:
    return moment.strftime("%d/%m/%Y %H:%M") if moment is not None else ""


@dataclass
class LinkRow:
    id: str = ""
    clip: Annotated[str, Label("Vídeo")] = ""
    creator: Annotated[str, Label("Creado por")] = ""
    code: Annotated[str, Label("Código")] = ""
    audience: Annotated[str, Label("Para")] = ""
    actions: Annotated[str, Label("Acciones")] = ""
    status: Annotated[str, Label("Estado")] = ""
    expires_at: Annotated[str, Label("Caduca (UTC)")] = ""
    uses: Annotated[int, Label("Usos")] = 0
    last_used_at: Annotated[str, Label("Último uso (UTC)")] = ""


def link_row(view) -> LinkRow:
    link = view.link
    return LinkRow(
        id=str(link.id),
        clip=view.clip_title or "(vídeo borrado)",
        creator=view.creator_name or str(link.created_by),
        code=f"{link.code_prefix}…",  # the code itself is never stored
        audience=AUDIENCE_LABELS[link.audience],
        actions=", ".join(ACTION_LABELS[action] for action in Action if action in link.actions),
        status=STATUS_LABELS[view.status],
        expires_at=_when(link.expires_at),
        uses=link.uses,
        last_used_at=_when(link.last_used_at),
    )


@dataclass
class LinkFilters:
    status: Annotated[StatusChoice | None, Label("Estado")] = None


@ui(LINKS_ROUTE)
@title("Enlaces temporales")
@eyes_only(roles=ADMIN_ROLES)
class TemporaryLinksListing(Listing[LinkRow], Searchable, Filterable[LinkFilters]):
    """Every link, newest first (plan answer). Revoking keeps it, marked, until the nightly purge."""

    def search(self, request: SearchRequest, http=None) -> ListingData:
        text = (request.search_text or "").strip().lower()
        status = getattr(self.filters(request), "status", None)
        with _open_links_console() as console:
            try:
                views = console.list(backoffice_actor())
            except AccessError as error:
                raise _link_user_facing(error) from None
        if status:
            views = [view for view in views if view.status.value == StatusChoice(status).value]
        rows = [link_row(view) for view in views]
        if text:
            rows = [row for row in rows if text in f"{row.clip} {row.creator}".lower()]
        return ListingData.of(rows)

    @list_toolbar_button("Revocar", confirmation_required=True)
    def revoke(self, rows: list[LinkRow]):
        actor = backoffice_actor()
        revoked = 0
        with _open_links_console() as console:
            for row in rows:
                try:
                    console.revoke(actor, UUID(row.id))
                    revoked += 1
                except LinkNotFoundError:
                    continue  # already purged
                except AccessError as error:
                    raise _link_user_facing(error) from None
        return Message(f"Enlaces revocados: {revoked}.")


def _link_user_facing(error: AccessError) -> UserFacingException:
    if isinstance(error, AccessPermissionError):
        return UserFacingException("Solo un admin puede gestionar los enlaces temporales.")
    return UserFacingException("No se pudo revocar el enlace.")
