"""The conventions as tests. An app adds one small class; when it drifts, its own CI fails:

    class ConventionsTest(Conventions, unittest.TestCase):
        app, folder = app, ROOT
        owner, origin = OWNER, ORIGIN
        public = {"/health", "/manifest.webmanifest"}

The app must be running, so start it in setUp if it needs its database to answer /health.
"""

import ast
import re
from pathlib import Path

from fastapi.testclient import TestClient

HEADERS = ("Cache-Control", "Content-Security-Policy", "Referrer-Policy", "X-Content-Type-Options")
# What each folder (or module) of an app may not import. Pages ask services, services ask
# repositories, and only db talks SQL.
PAGES = ("sqlalchemy", "repositories", "models")
SERVICES = ("fastapi", "starlette", "sqlalchemy", "routers", "routes")
DATA = ("fastapi", "starlette", "services", "service", "routers", "routes")
FORBIDDEN = {
    **dict.fromkeys(("routers", "routes"), PAGES),
    **dict.fromkeys(("services", "service"), SERVICES),
    "db": DATA,
}
LONGEST_ROUTE = 50  # Lines. Past that, a page is doing a service's work.


def addresses(routes, prefix=""):
    """(method, path) of every route, also the ones inside included routers."""
    for route in routes:
        if hasattr(route, "original_router"):
            inner = prefix + (route.include_context.prefix or "")
            yield from addresses(route.original_router.routes, inner)
        elif getattr(route, "methods", None):
            for method in sorted(route.methods - {"HEAD"}):
                yield method, prefix + route.path


class Conventions:
    app = folder = None
    owner = origin = ""
    public = {"/health"}  # Open to anyone, or with a check of their own.

    def visit(self, method: str, path: str, **headers):
        client = TestClient(self.app, raise_server_exceptions=False, follow_redirects=False)
        client.headers["Host"] = self.origin.split("//")[1]
        path = re.sub(r"\{[^}]+\}", "1", path)
        body = {"data": {"x": "1"}} if method != "GET" else {}
        return client.request(method, path, headers=headers, **body)

    def me(self, **headers):
        return {"Tailscale-User-Login": self.owner, "Origin": self.origin} | headers

    def test_only_the_owner_gets_in(self):
        for method, path in addresses(self.app.routes):
            if path not in self.public:
                with self.subTest(f"{method} {path}"):
                    self.assertEqual(self.visit(method, path).status_code, 403)

    def test_forms_come_from_the_app(self):
        for method, path in addresses(self.app.routes):
            if method != "GET" and path not in self.public:
                with self.subTest(f"{method} {path}"):
                    sent = self.visit(method, path, **self.me(Origin="https://evil.example"))
                    self.assertEqual(sent.status_code, 403)

    def test_every_answer_carries_the_headers(self):
        for path in ("/", "/health", "/an-address-nobody-has"):
            answer = self.visit("GET", path, **self.me())
            for header in HEADERS:
                with self.subTest(f"{header} on {path}"):
                    self.assertIn(header, answer.headers)

    def test_a_huge_post_is_refused(self):
        client = TestClient(self.app, raise_server_exceptions=False)
        sent = client.post("/an-address", content=b"x" * 20_000_000, headers=self.me())
        self.assertEqual(sent.status_code, 413)
        self.assertIn("Content-Security-Policy", sent.headers)

    def test_a_mistake_or_a_crash_is_a_page(self):
        async def crash(scope, receive, send):
            raise ValueError("boom")

        self.app.mount("/crash-for-the-test", crash)
        self.addCleanup(self.app.router.routes.pop)
        for path, status in (("/an-address-nobody-has", 404), ("/crash-for-the-test/", 500)):
            with self.subTest(path):
                answer = self.visit("GET", path, **self.me())
                self.assertEqual(answer.status_code, status)
                self.assertIn("<html", answer.text)

    def test_scripts_are_files(self):
        """The browser refuses any other, and says so only in its console. Data in JSON may stay."""
        inline = r"<script(?![^>]*( src=|application/json))|\son[a-z]+="
        for page in Path(self.folder).rglob("*.html"):
            with self.subTest(page.name):
                self.assertNotRegex(page.read_text(), inline)

    def test_health_says_the_version(self):
        self.assertIn("version", self.visit("GET", "/health").json())

    def test_layers(self):
        for layer, forbidden in FORBIDDEN.items():
            for file in Path(self.folder).rglob("*.py"):
                parts = file.relative_to(self.folder).with_suffix("").parts
                if layer not in parts:
                    continue
                for node in ast.walk(ast.parse(file.read_text())):
                    if not isinstance(node, ast.Import | ast.ImportFrom):
                        continue
                    names = [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                    names = names or [alias.name for alias in node.names]
                    for name in names:
                        with self.subTest(f"{'/'.join(parts)}.py imports {name}"):
                            self.assertFalse(set(name.split(".")) & set(forbidden))

    def test_routes_are_short(self):
        for file in Path(self.folder).rglob("*.py"):
            for node in ast.walk(ast.parse(file.read_text())):
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and any(
                    isinstance(mark, ast.Call) and getattr(mark.func, "attr", "") in ("get", "post")
                    for mark in node.decorator_list
                ):
                    lines = node.end_lineno - node.lineno + 1
                    with self.subTest(f"{file.name} {node.name}, {lines} lines"):
                        self.assertLessEqual(lines, LONGEST_ROUTE)
