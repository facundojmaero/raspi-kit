"""The rules. A service asks the unit of work's repositories and commits once, at the end."""

from raspi_kit import InvalidInput, NotFound

from .db import Note, UnitOfWork


class NoteService:
    def __init__(self, uow: UnitOfWork):
        self._uow = uow

    def all(self) -> list[Note]:
        return self._uow.notes.newest_first()

    def add(self, text: str) -> None:
        if not text.strip():
            raise InvalidInput("Write something first.")
        self._uow.notes.add(Note(text=text.strip()))
        self._uow.commit()

    def delete(self, note_id: int) -> None:
        note = self._uow.notes.get(note_id)
        if note is None:
            raise NotFound("That note is already gone.")
        self._uow.notes.remove(note)
        self._uow.commit()
