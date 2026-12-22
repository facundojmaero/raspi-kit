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
LOOKS = ("", "quiet", "danger", "quiet danger", "small", "wide")
BUTTONS = """{% extends "base.html" %}{% block content %}{% for look in looks %}
<button class="button {{ look }}">Go</button> <a class="button {{ look }}" href="/">Go</a>
{% endfor %}<div class="card" hidden>Not yet</div>{% endblock %}"""
PIECES = """{% extends "base.html" %}{% from "kit/info.html" import info %}{% block content %}
<h1>Notes {% call info("average", "About the average") %}Only finished months.{% endcall %}</h1>
<ul class="card list">
  <li><a class="list-row" href="/"><span class="name">Opens
    <small class="fact-row"><span>A</span><span>B</span></small></span>
    <span class="detail">1 GB</span></a></li>
  <li class="list-row"><span class="name">Stays</span><span class="badge">Failed</span></li>
  <li><details><summary class="list-row"><span class="name">Unfolds</span></summary><p>Inside</p></details></li>
</ul>
<details class="more"><summary>Show more</summary><p>The rest</p></details>
<div class="segmented">
  <button aria-pressed="true">On</button><button aria-pressed="false">Off</button>
  <a href="/" aria-current="page">On</a><a href="/">Off</a>
  <label><input type="radio" name="x" checked>On</label><label><input type="radio" name="x">Off</label>
</div>
<div class="chips">
  <button class="chip" aria-pressed="true">On</button><button class="chip">Off</button>
  <label class="chip"><input type="checkbox" checked>On</label>
  <label class="chip"><input type="checkbox">Off</label>
</div>
<label class="field">Day <input type="date"></label>
<nav class="tabbar"><a href="/" aria-current="page">Notes</a></nav>{% endblock %}"""


@router.get("/")
def page(request: Request, sheet: bool = True):
    text = PAGE.replace("{% endblock %}", (SHEET if sheet else "") + "{% endblock %}")
    return templates.TemplateResponse(request, templates.env.from_string(text), {})


@router.get("/buttons")
def buttons(request: Request):
    page = templates.env.from_string(BUTTONS)
    return templates.TemplateResponse(request, page, {"looks": LOOKS})


@router.get("/pieces")
def pieces(request: Request):
    return templates.TemplateResponse(request, templates.env.from_string(PIECES), {})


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


# One finger on the element, moved by each [pixels down, milliseconds later], then lifted. Plain
# events with what the sheet reads: WebKit on Linux can't make a TouchEvent.
DRAG = """async ([selector, moves]) => {
  const target = document.querySelector(selector), box = target.getBoundingClientRect();
  const x = box.x + box.width / 2, y = box.y + 5, stopped = [];
  const send = (type, down) => {
    const event = new Event(type, { bubbles: true, cancelable: true });
    event.touches = type === "touchend" ? [] : [{ clientX: x, clientY: y + down }];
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


class BrowserTest:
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

    def visit(self, path="/", motion="reduce", scheme="light"):
        context = self.browser.new_context(
            extra_http_headers={"Tailscale-User-Login": OWNER},
            viewport={"width": 390, "height": 664},
            has_touch=True,
            reduced_motion=motion,
            color_scheme=scheme,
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

    def test_a_button_and_a_link_look_the_same_and_each_look_is_its_own(self):
        for scheme in ("light", "dark"):
            page = self.visit("/buttons", scheme=scheme)
            seen = page.eval_on_selector_all(
                ".button",
                """all => all.map(one => {
                  const { backgroundColor, color } = getComputedStyle(one);
                  return [backgroundColor, color, one.offsetHeight, one.offsetWidth];
                })""",
            )
            self.assertEqual(seen[::2], seen[1::2])
            fills, inks, heights, widths = zip(*seen[::2], strict=True)
            self.assertEqual(len(set(zip(fills, inks, strict=True))), 4)
            self.assertNotIn("rgba(0, 0, 0, 0)", fills)  # Red too: this app doesn't name one.
            self.assertEqual(heights, (44, 44, 44, 44, 36, 44))
            self.assertEqual(widths[-1], page.locator("main").evaluate("m => m.clientWidth - 32"))
            expect(page.get_by_text("Not yet")).to_be_hidden()

    def test_lists_segments_and_show_more(self):
        page = self.visit("/pieces")
        arrows = "all => all.map(one => getComputedStyle(one, '::after').content.includes('›'))"
        self.assertEqual(page.eval_on_selector_all(".list-row", arrows), [True, False, True])
        gap = "row => row.children[1].offsetLeft - row.children[0].offsetLeft"
        self.assertGreater(page.eval_on_selector(".fact-row", gap), 14)
        page.get_by_text("Unfolds").tap()
        expect(page.get_by_text("Inside")).to_be_visible()
        fills = page.eval_on_selector_all(
            ".segmented > *", "all => all.map(one => getComputedStyle(one).backgroundColor)"
        )
        self.assertEqual([fill != "rgba(0, 0, 0, 0)" for fill in fills], [True, False] * 3)
        chips = page.eval_on_selector_all(
            ".chip", "all => all.map(one => getComputedStyle(one).backgroundColor)"
        )
        self.assertEqual(chips[:2], chips[2:])
        self.assertNotEqual(chips[0], chips[1])
        self.assertEqual(page.locator(".chip").first.bounding_box()["height"], 44)
        expect(page.get_by_text("The rest")).to_be_hidden()
        page.get_by_text("Show more").tap()
        expect(page.get_by_text("The rest")).to_be_visible()
        expect(page.get_by_text("Show more")).to_be_hidden()
        bar, height = page.locator(".tabbar").bounding_box(), page.viewport_size["height"]
        self.assertEqual(bar["y"] + bar["height"], height)
        expect(page.get_by_role("link", name="Settings")).to_have_attribute("href", "/ui/")

    def test_an_info_button_opens_its_text(self):
        page, text = self.visit("/pieces"), "Only finished months"
        expect(page.get_by_text(text)).to_be_hidden()
        page.get_by_role("button", name="About the average").tap()
        expect(page.get_by_text(text)).to_be_visible()
        page.touchscreen.tap(10, 10)
        expect(page.get_by_text(text)).to_be_hidden()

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
class ChromiumTest(BrowserTest, unittest.TestCase):
    kind = "chromium"


@unittest.skipIf(sync_playwright is None, "Playwright is not installed")
class WebKitTest(BrowserTest, unittest.TestCase):
    kind = "webkit"
