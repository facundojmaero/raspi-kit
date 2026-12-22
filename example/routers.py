"""The pages. Each one reads the request, asks the service and answers: no rules, no SQL."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form
from raspi_kit import Pages, per_request, see_other

from .db import UnitOfWork
from .services import NoteService

router = APIRouter()


def get_notes(uow: Annotated[UnitOfWork, Depends(per_request(UnitOfWork))]) -> NoteService:
    return NoteService(uow)


PagesDep = Annotated[Pages, Depends()]
Notes = Annotated[NoteService, Depends(get_notes)]


@router.get("/")
def home(pages: PagesDep, notes: Notes):
    return pages.render("home.html", notes=notes.all())


@router.post("/notes")
def add(notes: Notes, text: Annotated[str, Form()]):
    notes.add(text)
    return see_other("/")


@router.post("/notes/{note_id}/delete")
def delete(notes: Notes, note_id: int):
    notes.delete(note_id)
    return see_other("/")
