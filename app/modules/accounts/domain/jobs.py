"""Orders accounts runs (catalogue in `docs/notes/events.md` › Órdenes y trabajos)."""

from app.shared.domain.events import JobOrder


class PurgeSessions(JobOrder):
    """Delete the sessions closed longer ago than «Conservar sesiones cerradas» (step 1.9c)."""

    job_type = "accounts.sessions.purge"
    module = "accounts"
