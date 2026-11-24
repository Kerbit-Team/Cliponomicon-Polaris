from sqlalchemy.orm import Session

from app.shared.domain.unit_of_work import UnitOfWork


class SqlAlchemyUnitOfWork(UnitOfWork):
    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()


def flush_changes(session: Session) -> None:
    """Send pending changes to the database without ending the transaction.

    Why it exists: repositories used to ``commit`` and then reload the row,
    which also expired every loaded object and brought back values set by the
    database (``updated_at``, server defaults). Expiring after the flush keeps
    those fresh values while the unit of work decides when to commit.

    Raises:
        sqlalchemy.exc.IntegrityError: if the database rejects the changes.
    """
    session.flush()
    session.expire_all()
