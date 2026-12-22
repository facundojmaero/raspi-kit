"""The shared pieces: an app serves their files, and what moves works in a real browser.

The browser half needs Playwright (the `browser` extra and its browsers, see ci.yml), so it is
skipped where that is missing. KIT_CHROMIUM can point at another Chromium to use.
"""

import os
import socket
import threading
import time
import unittest

import uvicorn
from fastapi import APIRouter, Request
from fastapi.testclient import TestClient
from raspi_kit import create_app, look_templates

from example.main import ROOT

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    sync_playwright = None

OWNER = "me@example.com"
templates, router = look_templates(ROOT), APIRouter()
SHEET = """{% from "kit/sheet.html" import bottom_sheet %}
{% call bottom_sheet("list", "Salt & <pepper>", "60 lines") %}
<div class="sheet-body">{% for line in range(60) %}<p>Line {{ line }}</p>{% endfor %}</div>
<form class="sheet-foot"><button type="button">Save</button></form>
{% endcall %}"""
PAGE = """{% extends "base.html" %}{% block content %}
<button data-opens="list">Open</button><div style="height: 3000px">A long page</div>
{% endblock %}"""


@router.get("/")
def page(request: Request, sheet: bool = True):
    text = PAGE.replace("{% endblock %}", (SHEET if sheet else "") + "{% endblock %}")
    return templates.TemplateResponse(request, templates.env.from_string(text), {})


app = create_app("Pieces", ROOT, templates, identity=lambda: (OWNER, None), private=[router])


class FilesTest(unittest.TestCase):
    def test_the_app_serves_them_and_the_browser_keeps_them(self):
        web = TestClient(app)
        for name, kind in (("kit.css", "text/css"), ("kit.js", "text/javascript")):
            answer = web.get(f"/assets/kit/{name}")
            self.assertEqual(answer.status_code, 200)
            self.assertIn(kind, answer.headers["Content-Type"])
            self.assertNotIn("Cache-Control", answer.headers)
        self.assertEqual(web.get("/assets/site.css").status_code, 200)  # The app's own files too.

    def test_a_page_asks_for_them_before_the_apps_own_style(self):
        text = TestClient(app, headers={"Tailscale-User-Login": OWNER}).get("/").text
        self.assertLess(text.index("/assets/kit/kit.css?v=dev"), text.index("/assets/site.css"))
        self.assertIn('<script type="module" src="/assets/kit/kit.js?v=dev">', text)
        self.assertIn("Salt &amp; &lt;pepper&gt;</h2><p>60 lines</p>", text)


# One finger on the element, moved by each [pixels down, milliseconds later], then lifted.
DRAG = """async ([selector, moves]) => {
  const target = document.querySelector(selector), box = target.getBoundingClientRect();
  const x = box.x + box.width / 2, y = box.y + 5, stopped = [];
  const send = (type, down = 0) => {
    const touch = new Touch({ identifier: 1, target, clientX: x, clientY: y + down });
    const options = { bubbles: true, cancelable: true, changedTouches: [touch] };
    const event = new TouchEvent(type, { ...options, touches: type === "touchend" ? [] : [touch] });
    target.dispatchEvent(event);
    if (type === "touchmove") stopped.push(event.defaultPrevented);
  };
  send("touchstart", 0);
  for (const [down, wait] of moves) {
    await new Promise((resolve) => setTimeout(resolve, wait));
    send("touchmove", down);
  }
  send("touchend");
  return stopped;
}"""


class SheetTest:
    """The same tests in each browser. WebKit is the one closest to the iPhone's Safari."""

    kind = ""

    @classmethod
    def setUpClass(cls):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        cls.address = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 10)
        cls.addClassCleanup(setattr, server, "should_exit", True)
        while not server.started and thread.is_alive():
            time.sleep(0.05)
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        path = os.environ.get(f"KIT_{cls.kind.upper()}")
        cls.browser = getattr(playwright, cls.kind).launch(executable_path=path)
        cls.addClassCleanup(cls.browser.close)

    def visit(self, path="/", motion="reduce"):
        context = self.browser.new_context(
            extra_http_headers={"Tailscale-User-Login": OWNER},
            viewport={"width": 390, "height": 664},
            has_touch=True,
            reduced_motion=motion,
        )
        self.addCleanup(context.close)
        page = context.new_page()
        page.set_default_timeout(5000)
        self.said = []  # What the browser complains about: a blocked script, an error in one.
        page.on("pageerror", lambda error: self.said.append(str(error)))
        page.on("console", lambda m: m.type == "error" and self.said.append(m.text))
        page.goto(self.address + path)
        self.sheet = page.get_by_role("dialog", name="Salt & <pepper>")
        return page

    def opened(self, motion="reduce"):
        page = self.visit(motion=motion)
        page.get_by_role("button", name="Open").tap()
        expect(self.sheet).to_be_visible()
        return page

    def place(self, page):
        return page.eval_on_selector(".sheet", "sheet => sheet.style.translate")

    def test_the_cross_a_tap_outside_and_escape_close_it(self):
        page = self.opened()
        expect(page.get_by_role("heading", name="Salt")).to_be_focused()
        for close in (
            lambda: page.get_by_role("button", name="Close").tap(),
            lambda: page.touchscreen.tap(195, 20),
            lambda: page.keyboard.press("Escape"),
        ):
            close()
            expect(self.sheet).to_be_hidden()
            self.assertEqual(self.place(page), "")
            page.get_by_role("button", name="Open").tap()
            expect(self.sheet).to_be_visible()
        self.assertEqual(self.said, [])

    def test_a_press_that_began_inside_does_not_close_it(self):
        page = self.opened()
        page.mouse.move(195, 400)
        page.mouse.down()
        page.mouse.move(195, 20)
        page.mouse.up()
        page.wait_for_timeout(100)
        expect(self.sheet).to_be_visible()

    def test_a_pull_down_closes_it_and_a_short_one_does_not(self):
        page = self.opened(motion="no-preference")
        slow, flick = [[20, 0], [60, 120], [90, 120]], [[20, 0], [60, 16], [90, 16]]
        page.evaluate(DRAG, [".sheet-head", slow])
        page.wait_for_timeout(500)  # It springs back.
        expect(self.sheet).to_be_visible()
        self.assertIn(self.place(page), ("0px", "0px 0px"))
        page.evaluate(DRAG, [".sheet-head", flick])
        expect(self.sheet).to_be_hidden()
        page.get_by_role("button", name="Open").tap()
        page.evaluate(DRAG, [".sheet-head", [*slow, [180, 120], [181, 120]]])  # Far, but no flick.
        expect(self.sheet).to_be_hidden()
        self.assertEqual(self.said, [])

    def test_what_scrolls_inside_goes_first(self):
        page, pull = self.opened(), [[20, 0], [180, 120]]
        page.eval_on_selector(".sheet-body", "body => body.scrollTop = 100")
        self.assertEqual(page.evaluate(DRAG, [".sheet-body p:nth-child(9)", pull]), [False, False])
        expect(self.sheet).to_be_visible()
        # The page behind doesn't move with a finger on the part that stays, or on the shade.
        up = [[-20, 0], [-90, 50]]
        self.assertEqual(page.evaluate(DRAG, [".sheet-foot", up]), [True, True])
        self.assertEqual(page.evaluate(DRAG, [".sheet", up]), [True, True])
        page.eval_on_selector(".sheet-body", "body => body.scrollTop = 0")
        page.evaluate(DRAG, [".sheet-body p:nth-child(3)", pull])
        expect(self.sheet).to_be_hidden()

    def test_it_stays_while_it_is_busy(self):
        page = self.opened()
        page.eval_on_selector("bottom-sheet", "sheet => sheet.busy = true")
        page.get_by_role("button", name="Close").tap()
        page.keyboard.press("Escape")
        page.wait_for_timeout(100)
        expect(self.sheet).to_be_visible()

    def test_one_that_arrives_later_works_too(self):
        page = self.visit("/?sheet=false")
        page.evaluate(
            "html => document.body.insertAdjacentHTML('beforeend', html)",
            templates.env.from_string(SHEET).render(),
        )
        page.get_by_role("button", name="Open").tap()
        page.get_by_role("button", name="Close").tap()
        expect(self.sheet).to_be_hidden()
        self.assertEqual(self.said, [])


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class ChromiumTest(SheetTest, unittest.TestCase):
    kind = "chromium"


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class WebKitTest(SheetTest, unittest.TestCase):
    kind = "webkit"
