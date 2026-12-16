"""Helpers shared by the backoffice screens of every module (Mateu views)."""

from uuid import UUID

from mateu_ui.core.request_context import current_request
from mateu_ui.uidl import UserFacingException

from app.shared.domain.actor import Actor, Role
from app.shared.infrastructure.messaging.context import remember_actor


def backoffice_actor() -> Actor:
    """Who is acting, from the identity the backoffice middleware set on this request.

    Why it exists:
        Screens outside ``accounts`` must not depend on it. The middleware
        reads the user from the database on every request, so the role is
        current. Raises ``UserFacingException`` when there is no valid session.
    """
    request = current_request()
    principal = request.principal if request is not None else None
    claims = dict(principal.claims or {}) if principal is not None else {}
    roles = principal.roles if principal is not None else ()
    if not claims.get("sub") or not roles:
        raise UserFacingException("Tu sesión ya no es válida. Vuelve a entrar.")
    remember_actor(claims["sub"])
    return Actor(id=UUID(claims["sub"]), role=Role(roles[0]), name=principal.name)


def require_super_admin(actor: Actor, what: str) -> None:
    """Raises ``UserFacingException`` («Solo un super admin puede <what>.») for any other role."""
    if actor.role != Role.SUPER_ADMIN:
        raise UserFacingException(f"Solo un super admin puede {what}.")


def size_text(size_bytes: int | None) -> str:
    """«95,0 KB», «1,5 GB»; empty without a figure."""
    if size_bytes is None:
        return ""
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            break
        size /= 1024
    text = f"{size:.0f}" if unit == "B" else f"{size:.1f}".replace(".", ",")
    return f"{text} {unit}"
