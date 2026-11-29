"""A rule in Spanish words, for the backoffice screens that show rules (B-068, phase C)."""

from dataclasses import dataclass

from app.modules.access.application.console import RuleView
from app.modules.access.domain.rules import Action, Effect, ScopeType, SubjectType

SUBJECT_LABELS = {SubjectType.ANONYMOUS: "Anónimos", SubjectType.REGISTERED: "Registrados", SubjectType.USER: "Usuario"}
EFFECT_LABELS = {Effect.ALLOW: "Permitir", Effect.BLOCK: "Bloquear"}
ACTION_LABELS = {Action.VIEW: "Ver", Action.DOWNLOAD: "Descargar", Action.INTERACT: "Interactuar", Action.EMBED: "Incrustar"}
SCOPE_LABELS = {ScopeType.INSTANCE: "Instancia", ScopeType.CATEGORY: "Categoría", ScopeType.TAG: "Etiqueta", ScopeType.CLIP: "Vídeo"}


@dataclass(frozen=True)
class RuleText:
    id: str
    subject: str
    effect: str
    action: str
    scope: str


def describe(view: RuleView) -> RuleText:
    """«Usuario «ana»», «Bloquear», «Ver», «Categoría «Terror»»; a target that is gone says «borrado»."""
    rule = view.rule
    if rule.subject.type == SubjectType.USER:
        subject = f"Usuario «{view.subject_name}»" if view.subject_name else "Usuario borrado"
    else:
        subject = SUBJECT_LABELS[rule.subject.type]
    kind = SCOPE_LABELS[rule.scope.type]
    if rule.scope.type == ScopeType.INSTANCE:
        scope = kind
    else:
        scope = f"{kind} «{view.scope_name}»" if view.scope_name else f"{kind} borrado"
    return RuleText(str(rule.id), subject, EFFECT_LABELS[rule.effect], ACTION_LABELS[rule.action], scope)
