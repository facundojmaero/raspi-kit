"""Errors a service raises, with a message for the person. The web base turns them into pages."""


class AppError(Exception):
    """The base. Each kind knows its HTTP status, so services never import FastAPI."""

    status = 400


class InvalidInput(AppError):
    status = 400


class NotFound(AppError):
    status = 404


class Conflict(AppError):
    status = 409


class Unavailable(AppError):
    """Another service, or a file the app needs, didn't answer."""

    status = 502
