"""What each app shares: the web base (web), the data layer (db), the errors services raise
(errors) and the conventions as tests (testing)."""

from .errors import AppError, Conflict, InvalidInput, NotFound, Unavailable
from .web import (
    APP_VERSION,
    Pages,
    create_app,
    is_owner,
    look_templates,
    per_request,
    see_other,
)

__all__ = [
    "APP_VERSION",
    "AppError",
    "Conflict",
    "InvalidInput",
    "NotFound",
    "Pages",
    "Unavailable",
    "create_app",
    "is_owner",
    "look_templates",
    "per_request",
    "see_other",
]
