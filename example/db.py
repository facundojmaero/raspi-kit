"""The data layer: the tables, their repositories and the unit of work. The only place with SQL."""

from pathlib import Path

from raspi_kit import db
from sqlalchemy import select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

MIGRATIONS = Path(__file__).parent / "migrations"


class Base(DeclarativeBase):
    pass


class Note(Base):
    __tablename__ = "note"

    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]


class NoteRepository(db.Repository[Note]):
    model = Note

    def newest_first(self) -> list[Note]:
        return list(self.session.scalars(select(Note).order_by(Note.id.desc())))


class UnitOfWork(db.UnitOfWork):
    def __init__(self, session: Session):
        super().__init__(session)
        self.notes = NoteRepository(session)
