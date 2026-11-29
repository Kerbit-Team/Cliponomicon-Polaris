"""Backoffice screen «Reglas de acceso»: every ACL rule, for admins (B-068, phase C)."""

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
    Searchable,
    SearchRequest,
    UserFacingException,
    eyes_only,
    title,
    ui,
)

from app.modules.access.application.console import NewRule, TargetNotFoundError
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
