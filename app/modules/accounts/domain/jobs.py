"""Orders accounts runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from uuid import UUID

from app.shared.domain.events import JobOrder


class PurgeSessions(JobOrder):
    """Delete the sessions closed longer ago than «Conservar sesiones cerradas» (step 1.9c)."""

    job_type = "accounts.sessions.purge"
    module = "accounts"


class DeleteMergedUser(JobOrder):
    """Delete the removed account of a merge, once the other modules moved what it had (B-082).

    The last step of the ``accounts.users.merge`` flow: deleting it earlier would cascade to its clips and favourites.
    """

    job_type = "accounts.user.delete_merged"
    module = "accounts"

    survivor_id: UUID
    removed_id: UUID
