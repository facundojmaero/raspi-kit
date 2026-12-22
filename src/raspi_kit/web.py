"""The web base. `create_app` gives an app what each one used to write for itself: only the owner
gets in, forms come from the app's own pages and have a size limit, every answer carries the
security headers, a mistake or a crash is a page with a way back, and /health names the version.
"""

import os
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException

from .errors import AppError, Unavailable

# The release tag baked in at build time (Dockerfile ARG); "dev" outside an image.
APP_VERSION = os.environ.get("APP_VERSION", "dev")
MAX_POST = 512 * 1024  # Bytes.
UI = Path(__file__).with_name("ui")  # The shared pieces: kit/... templates and /assets/kit files.
# Inline styles carry colours and chart sizes; scripts only run from the app's own files.
POLICY = {
    "default-src": "'self'",
    "style-src": "'self' 'unsafe-inline'",
    "object-src": "'none'",
    "frame-ancestors": "'none'",
    "base-uri": "'none'",
    "form-action": "'self'",
}
TEXTS = {
    "account": "Open {app} with the configured Tailscale account.",
    "origin": "Send forms from {app}'s own address.",
    "size": "Request size missing or too large.",
    "invalid": "Something in it didn't look right. Go back and check:",
    "missing": "It may have been deleted, or the link is old.",
    "crash": "{app} hit an error of its own. The details are in its log.",
}

# (owner, origin). With origin None, a form must come from the address it is sent to.
Identity = Callable[[], tuple[str, str | None]]
# An app's own answer to an error (JSON for a script, say), or None for the usual page.
ErrorAnswer = Callable[[Request, int, str, list[str]], Response | None]


def look_templates(root: Path, **options) -> Jinja2Templates:
    """The app's templates, the shared pieces (kit/...), and /look: the theme picked for this app on
    the Settings page."""
    templates = Jinja2Templates([root / "templates", UI / "templates", "/look"], **options)
    templates.env.globals["version"] = APP_VERSION
    return templates


def is_owner(request: Request) -> None:
    """Tailscale Serve sets the login header, and the app only listens on the server itself."""
    owner, origin = request.app.state.identity()
    texts = request.app.state.texts
    if not owner or request.headers.get("Tailscale-User-Login") != owner:
        raise HTTPException(403, texts["account"])
    # A page on another site could send a form through the owner's own browser.
    origin = origin or "https://" + request.headers.get("host", "")
    if request.method not in ("GET", "HEAD") and request.headers.get("origin") != origin:
        raise HTTPException(403, texts["origin"])


@cache  # The same function for the same class, so FastAPI opens it once per request.
def per_request[U](unit_of_work: Callable[..., U]) -> Callable[[Request], Iterator[U]]:
    """The dependency that opens the app's unit of work: Depends(per_request(UnitOfWork))."""

    def opened(request: Request) -> Iterator[U]:
        with request.app.state.database.session() as session:
            yield unit_of_work(session)

    return opened


def see_other(url: str) -> RedirectResponse:
    """Redirect after a form post, so a reload doesn't post again."""
    return RedirectResponse(url, status_code=303)


class Pages:
    """Renders the app's templates. A subclass adds what every page of the app needs."""

    def __init__(self, request: Request):
        self.request = request

    def shared(self) -> dict:
        return {}

    def render(self, name: str, status_code: int = 200, **context) -> HTMLResponse:
        templates: Jinja2Templates = self.request.app.state.templates
        context = self.shared() | context
        return templates.TemplateResponse(self.request, name, context, status_code=status_code)


def create_app(
    name: str,
    root: Path,
    templates: Jinja2Templates,
    *,
    identity: Identity,
    private: Iterable[APIRouter],
    public: Iterable[APIRouter] = (),  # Open, or with a check of their own.
    database: Callable | None = None,  # Makes the db.Database when the app starts.
    start: Callable[[FastAPI], None] | None = None,  # Anything else to do then.
    max_post: int = MAX_POST,
    limits: Mapping[str, int] = {},  # Other sizes allowed, by address.
    policy: Mapping[str, str] = {},  # Changes to POLICY.
    texts: Mapping[str, str] = {},  # Changes to TEXTS, for an app in another language.
    error_answer: ErrorAnswer = lambda *_: None,
) -> FastAPI:
    def check_identity() -> None:
        owner, origin = identity()
        if not owner or origin == "":
            raise Unavailable(f"{name} doesn't work without its owner and address: set them.")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        check_identity()
        if database:
            app.state.database = database()
            app.state.database.migrate()
        if start:
            start(app)
        yield
        if database:
            app.state.database.dispose()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.identity, app.state.templates = identity, templates
    app.state.texts = {key: text.format(app=name) for key, text in (TEXTS | texts).items()}
    app.mount("/assets/kit", StaticFiles(directory=UI / "static"), name="kit")
    app.mount("/assets", StaticFiles(directory=root / "static"), name="assets")
    security = "; ".join(f"{key} {value}" for key, value in (POLICY | policy).items())

    def protect(request: Request, response: Response) -> Response:
        # Static files stay in the browser's cache, and so does what a route says may stay.
        if "/assets/" not in request.url.path:
            response.headers.setdefault("Cache-Control", "no-store")
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Keeps the Origin header on same-origin form posts.
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = security
        return response

    def answer(request: Request, status: int, message: str, problems: list[str] = ()) -> Response:
        if own := error_answer(request, status, message, list(problems)):
            return own
        context = {"status": status, "message": message, "problems": problems}
        return templates.TemplateResponse(request, "error.html", context, status_code=status)

    @app.middleware("http")
    async def guard(request: Request, call_next) -> Response:
        length = request.headers.get("content-length", "0")
        unknown = "transfer-encoding" in request.headers or not length.isdecimal()
        if unknown or int(length) > limits.get(request.url.path, max_post):
            return protect(request, answer(request, 413, app.state.texts["size"]))
        return protect(request, await call_next(request))

    @app.exception_handler(AppError)
    async def app_error(request: Request, error: AppError) -> Response:
        return answer(request, error.status, str(error))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> Response:
        plain = error.detail == "Not Found"  # Nobody wrote a message: an unknown address.
        message = app.state.texts["missing"] if plain else error.detail
        return answer(request, error.status_code, message)

    @app.exception_handler(RequestValidationError)
    async def bad_form(request: Request, error: RequestValidationError) -> Response:
        problems = [
            f"{str(e['loc'][-1]).replace('_', ' ').capitalize()}: {e['msg']}"
            for e in error.errors()
        ]
        return answer(request, 422, app.state.texts["invalid"], problems)

    @app.exception_handler(Exception)
    async def crash(request: Request, error: Exception) -> Response:
        # Runs outside the middleware; the error still reaches the log with its traceback.
        return protect(request, answer(request, 500, app.state.texts["crash"]))

    @app.get("/health")
    def health() -> JSONResponse:
        """Fails unless the app can work; says which version runs and nothing else."""
        check_identity()
        if database:
            app.state.database.check()
        return JSONResponse({"ok": True, "version": APP_VERSION})

    for router in public:
        app.include_router(router)
    for router in private:
        app.include_router(router, dependencies=[Depends(is_owner)])
    return app
