"""Orders access runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from uuid import UUID

from app.shared.domain.events import JobOrder


class DeleteClipRules(JobOrder):
    """Forget the rules of a deleted clip; a step of the clip deletion flow."""

    job_type = "access.clip_rules.delete"
    module = "access"

    clip_id: UUID


class PurgeLinks(JobOrder):
    """Delete the temporary links revoked or expired longer ago than «Configuración» › Acceso says (B-069)."""

    job_type = "access.links.purge"
    module = "access"


class MergeUserAccess(JobOrder):
    """Give the rules and temporary links of a merged-away account to the one that stays (B-082)."""

    job_type = "access.user.merge"
    module = "access"

    survivor_id: UUID
    removed_id: UUID
