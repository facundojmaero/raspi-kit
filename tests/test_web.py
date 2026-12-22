"""The web base, on a small app with one address per case."""

import unittest
from typing import Annotated

from fastapi import APIRouter, Form
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient
from raspi_kit import (
    APP_VERSION,
    Conflict,
    InvalidInput,
    NotFound,
    Unavailable,
    create_app,
    look_templates,
    per_request,
)

from example.main import ROOT

OWNER, ORIGIN = "me@example.com", "https://notes.test"
ME = {"Tailscale-User-Login": OWNER, "Origin": ORIGIN}
private, public = APIRouter(), APIRouter()


@public.get("/open")
def open_to_all():
    return Response("for everyone")


@private.get("/photo")
def photo():
    return Response("photo", headers={"Cache-Control": "private, max-age=86400"})


@private.post("/form")
def form(unit_price: Annotated[float, Form()] = 0):
    return Response("saved")


@private.get("/fails/{kind}")
def fails(kind: str):
    kinds = {
        "input": InvalidInput,
        "gone": NotFound,
        "conflict": Conflict,
        "down": Unavailable,
    }
    raise kinds[kind](f"The {kind} message.")


@private.get("/crash")
def crash():
    raise ValueError("an inner detail")


def build(**options) -> TestClient:
    options = {
        "identity": lambda: (OWNER, ORIGIN),
        "private": [private],
        "public": [public],
    } | options
    app = create_app("Notes", ROOT, look_templates(ROOT), **options)
    return TestClient(app, headers=ME, raise_server_exceptions=False)


class AccessTest(unittest.TestCase):
    def test_only_the_owner_gets_in(self):
        web = build()
        self.assertEqual(web.get("/photo").status_code, 200)
        for login in ("", "you@example.com"):
            answer = web.get("/photo", headers={"Tailscale-User-Login": login})
            self.assertEqual(answer.status_code, 403)
            self.assertIn("Open Notes with the configured Tailscale account.", answer.text)
            self.assertEqual(
                web.get("/open", headers={"Tailscale-User-Login": login}).status_code, 200
            )

    def test_nobody_gets_in_when_the_owner_is_not_set(self):
        web = build(identity=lambda: ("", ORIGIN))
        for login in ("", OWNER):
            answer = web.get("/photo", headers={"Tailscale-User-Login": login})
            self.assertEqual(answer.status_code, 403)

    def test_forms_come_from_the_apps_own_pages(self):
        web = build()
        self.assertEqual(web.post("/form", data={"unit_price": "1"}).status_code, 200)
        for origin in ("https://evil.example", "null", ""):
            answer = web.post("/form", data={"unit_price": "1"}, headers={"Origin": origin})
            self.assertEqual(answer.status_code, 403)
            self.assertIn("own address", answer.text)

    def test_without_an_origin_the_address_it_was_sent_to_counts(self):
        web = build(identity=lambda: (OWNER, None))
        for host, status in (("notes.test", 200), ("other.test:8456", 403)):
            answer = web.post("/form", data={"unit_price": "1"}, headers={"Host": host})
            self.assertEqual(answer.status_code, status)

    def test_it_does_not_start_without_an_owner_and_address(self):
        for identity in (("", ORIGIN), ("", None), (OWNER, "")):
            web = build(identity=lambda identity=identity: identity)
            with self.subTest(identity):
                with self.assertRaisesRegex(Unavailable, "Notes"), web:
                    pass
                self.assertEqual(web.get("/health").status_code, 502)
        with build(identity=lambda: (OWNER, None)) as web:
            self.assertEqual(web.get("/health").status_code, 200)


class AnswersTest(unittest.TestCase):
    def test_every_answer_carries_the_headers(self):
        web = build()
        answers = {
            200: web.get("/open"),
            403: web.get("/photo", headers={"Tailscale-User-Login": ""}),
            404: web.get("/nowhere"),
            405: web.get("/form"),
            413: web.post("/form", content=b"x" * (512 * 1024 + 1)),
            422: web.post("/form", data={"unit_price": "cheap"}),
            500: web.get("/crash"),
        }
        for status, answer in answers.items():
            with self.subTest(status):
                self.assertEqual(answer.status_code, status)
                self.assertEqual(answer.headers["Cache-Control"], "no-store")
                self.assertEqual(answer.headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(answer.headers["Referrer-Policy"], "same-origin")
                self.assertIn("default-src 'self'; ", answer.headers["Content-Security-Policy"])
                if status != 200:
                    self.assertIn("<h1>Something went wrong</h1>", answer.text)

    def test_the_browser_keeps_static_files_and_what_a_route_says(self):
        web = build()
        self.assertNotIn("Cache-Control", web.get("/assets/site.css").headers)
        self.assertEqual(web.get("/photo").headers["Cache-Control"], "private, max-age=86400")

    def test_posts_have_a_limit_and_a_known_size(self):
        web = build(max_post=100, limits={"/form": 1000})
        self.assertEqual(web.post("/elsewhere", content=b"x" * 101).status_code, 413)
        self.assertEqual(web.post("/elsewhere", content=b"x" * 100).status_code, 404)
        self.assertEqual(web.post("/form", data={"unit_price": "1" * 200}).status_code, 200)
        for headers in ({}, {"Content-Length": "many"}):
            unknown = web.post("/form", content=iter([b"unit_price=1"]), headers=headers)
            self.assertEqual(unknown.status_code, 413)
        self.assertEqual(web.delete("/form").status_code, 405)  # Nothing sent, nothing to measure.

    def test_a_services_error_is_a_page_with_its_status(self):
        web = build()
        for kind, status in (("input", 400), ("gone", 404), ("conflict", 409), ("down", 502)):
            with self.subTest(kind):
                answer = web.get(f"/fails/{kind}")
                self.assertEqual(answer.status_code, status)
                self.assertIn(f"The {kind} message.", answer.text)

    def test_a_form_with_mistakes_names_the_fields(self):
        answer = build().post("/form", data={"unit_price": "cheap"})
        self.assertIn("<li>Unit price: Input should be a valid number", answer.text)

    def test_a_crash_keeps_its_details_for_the_log(self):
        web = build()
        self.assertNotIn("an inner detail", web.get("/crash").text)
        with self.assertRaisesRegex(ValueError, "an inner detail"):
            TestClient(web.app, headers=ME).get("/crash")

    def test_an_app_can_answer_errors_its_own_way(self):
        def error_answer(request, status, message, problems):
            if request.url.path == "/form":
                return JSONResponse({"detail": message, "problems": problems}, status)

        web = build(error_answer=error_answer)
        mistake = web.post("/form", data={"unit_price": "cheap"}).json()
        self.assertEqual(len(mistake["problems"]), 1)
        too_big = web.post("/form", content=b"x" * (512 * 1024 + 1))
        self.assertEqual(too_big.json()["detail"], "Request size missing or too large.")
        self.assertIn("<h1>Something went wrong</h1>", web.get("/nowhere").text)

    def test_an_app_can_change_the_texts_and_the_policy(self):
        web = build(texts={"missing": "{app}: no existe."}, policy={"img-src": "'self' data:"})
        answer = web.get("/nowhere")
        self.assertIn("Notes: no existe.", answer.text)
        self.assertIn("img-src 'self' data:", answer.headers["Content-Security-Policy"])
        self.assertIn("default-src 'self'; ", answer.headers["Content-Security-Policy"])


class FakeDatabase:
    def __init__(self):
        self.calls = []

    def migrate(self):
        self.calls.append("migrate")

    def check(self):
        self.calls.append("check")

    def dispose(self):
        self.calls.append("dispose")


class LifeTest(unittest.TestCase):
    def test_the_database_is_ready_before_start_and_closed_at_the_end(self):
        database = FakeDatabase()
        options = {
            "database": lambda: database,
            "start": lambda app: app.state.database.calls.append("start"),
        }
        with build(**options) as web:
            self.assertEqual(web.get("/health").json(), {"ok": True, "version": APP_VERSION})
        self.assertEqual(database.calls, ["migrate", "start", "check", "dispose"])

    def test_health_fails_when_the_database_does(self):
        database = FakeDatabase()
        database.check = lambda: 1 / 0
        with build(database=lambda: database) as web:
            self.assertEqual(web.get("/health").status_code, 500)

    def test_a_request_has_one_unit_of_work(self):
        self.assertIs(per_request(FakeDatabase), per_request(FakeDatabase))
