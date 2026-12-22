"""The example keeps every convention, and an app that ignores them fails every one."""

import os
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from raspi_kit.testing import LONGEST_ROUTE, Conventions

from example.main import ROOT, app

OWNER, ORIGIN = "me@example.com", "https://notes.test"
os.environ |= {"NOTES_OWNER": OWNER, "NOTES_ORIGIN": ORIGIN}


class ExampleTest(Conventions, unittest.TestCase):
    app, folder = app, ROOT
    owner, origin = OWNER, ORIGIN

    def setUp(self):
        os.environ["NOTES_DB"] = self.enterContext(tempfile.TemporaryDirectory()) + "/notes.db"
        self.web = self.enterContext(TestClient(app, headers=self.me()))

    def test_a_note_goes_through_every_layer(self):
        self.assertIn("Nothing yet.", self.web.get("/").text)
        self.assertIn(
            "Milk &amp; bread", self.web.post("/notes", data={"text": "Milk & bread"}).text
        )
        self.assertIn("Write something first.", self.web.post("/notes", data={"text": " "}).text)
        self.assertIn("Nothing yet.", self.web.post("/notes/1/delete").text)
        again = self.web.post("/notes/1/delete")
        self.assertEqual(again.status_code, 404)
        self.assertIn("That note is already gone.", again.text)


class ConventionsTest(unittest.TestCase):
    def test_an_app_that_ignores_them_fails_every_one(self):
        careless = FastAPI()
        careless.get("/")(lambda: "in")
        careless.post("/save")(lambda: "saved")
        careless.get("/health")(lambda: {"ok": True})
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "routes.py").write_text(
            "from .db.repositories import Notes\n@router.get('/')\ndef home():\n"
            + "    pass\n" * LONGEST_ROUTE
        )
        (folder / "home.html").write_text('<button onclick="go()">Go</button>')

        class CarelessTest(Conventions, unittest.TestCase):
            pass

        CarelessTest.app, CarelessTest.folder = careless, folder
        CarelessTest.owner, CarelessTest.origin = OWNER, ORIGIN
        names = unittest.defaultTestLoader.getTestCaseNames(CarelessTest)
        for name in names:
            with self.subTest(name):
                self.assertFalse(CarelessTest(name).run().wasSuccessful())
        self.assertEqual(len(names), 9)
