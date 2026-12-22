# raspi-kit

What a handful of small, private FastAPI apps share, written once: the web base, the data layer, the pieces of the screen and the conventions. Each app keeps its own pages, colours and rules, and pins one version of this package.

It is made for apps with one owner, [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) in front (it sets the login header), pages rendered with Jinja, and one SQLite file each.

| Part | What an app gets |
| --- | --- |
| `create_app` | Only the owner gets in. Forms must come from the app's own pages and have a size limit. Every answer carries the security headers. A mistake or a crash is a page with a way back. `/health` says the version. Nothing starts without an owner. |
| `raspi_kit.db` | `Database` (one SQLite file with numbered SQL migrations), `Repository` and `UnitOfWork`, on SQLAlchemy. |
| `raspi_kit.errors` | `InvalidInput`, `NotFound`, `Conflict` and `Unavailable`. Services raise them with a message for the person, and `create_app` turns them into pages. |
| `kit/` templates | The [pieces of the screen](#the-pieces-of-the-screen). So far: titles, cards, lists, badges, buttons, chips, fields, segmented controls, a tab bar, "Show more", an info button, the page's foot and a bottom sheet. |
| `raspi_kit.testing` | `Conventions`: tests that every app runs on itself, so it can't drift. |

## Use it

[`example/`](example) is a whole app on it, and the kit's own tests run it. Copy it to start a new one. An app needs:

**One line in `requirements.txt`.** It brings FastAPI, Uvicorn, Jinja and SQLAlchemy in the versions the kit was tested with, so the app doesn't list them. The address is a plain archive: images need no git and no token. The kit isn't on PyPI, so never install it by name alone.

```
raspi-kit[db,test] @ https://github.com/facundojmaero/raspi-kit/archive/refs/tags/v1.3.0.tar.gz
```

**A `templates/error.html`.** It gets `status`, `message` and `problems` (the fields of a form that didn't pass).

**Three layers.** Each one only talks to the next:

| Layer | Does | Never imports |
| --- | --- | --- |
| `routers` | Read the request, ask a service, answer | SQLAlchemy, repositories, models |
| `services` | The rules. Commit once, at the end | FastAPI, SQLAlchemy |
| `db` | Models, repositories, the unit of work, migrations | FastAPI, services |

**The conventions, in its tests.** They fail when a page is open to others, accepts forms from another site, misses the headers, takes a huge post, or crashes without a page; when `/health` hides the version; when a layer imports what it shouldn't; when a route is longer than 50 lines; and when a template has a script written in it, which the browser would refuse.

```python
class ConventionsTest(Conventions, unittest.TestCase):
    app, folder = app, ROOT
    owner, origin = OWNER, ORIGIN
    public = {"/health", "/manifest.webmanifest"}
```

## The pieces of the screen

Parts of a page that look and act the same in every app. A page needs one line in its `<head>`, before the app's own stylesheet, which can then change a piece:

```jinja
{% include "kit/head.html" %}
```

The pieces wear the app's colours. It sets these eight: `--background`, `--surface`, `--text`, `--muted`, `--line`, `--accent`, `--accent-ink` and `--pale`. It can also name its red, `--danger`.

**Titles.** An `h1` names the page and an `h2` a card or a part of the page, with no class. `card-title` gives that look to something else, such as a field's label. The space around them is the app's. `<h2 class="section">` names a group of cards or rows, right above it.

**Card.** `<section class="card">`, or any other element.

**List.** Rows inside one card. A row that opens something is a link or a button, all of it, and gets an arrow by itself. `detail` holds one fact, such as a size; a second one goes in the `small`.

```html
<ul class="card list">
  <li><a class="list-row" href="/decks/1"><span class="name">Watched <small>22 cards</small></span><span class="detail">584.2 GB</span></a></li>
</ul>
```

A row that opens in place is `<details><summary class="list-row">…</summary><p>…</p></details>`.

**Badge.** `<span class="badge">Failed</span>`, only for the exception. `badge warn` is amber.

**Show more.** The rest of a long list, with no script: `<details class="more"><summary>Show more</summary>…</details>`. As the last child of a `list`, rows can go right inside it.

**Segmented.** Two to four views, one picked: `<div class="segmented">` around buttons (`aria-pressed`), links (`aria-current`) or labels with a radio inside. Keep the picked view in the address.

**Chips.** Short choices: `<div class="chips">` (or `chips scroll`, on one line) around `chip` links, buttons or labels, picked the same way as in a segmented control.

**Field.** `<label class="field">Name <input name="name"></label>`, with `<span class="error">` below when something is wrong.

**Page head.** `<header class="page-head">` around the `h1` and one action.

**Facts.** `<p class="fact-row"><span>Uniqlo</span><span>M</span></p>`, with a gap instead of a dot.

**Tab bar.** `<nav class="tabbar" aria-label="Sections">` around links, each an `svg` and a word. The page it opens has that word as its title.

**Info.** A round "i" that opens a short text on a tap, for what helps but isn't needed: `{% from "kit/info.html" import info %}`, then `{% call info("average", "About the average") %}Only finished months.{% endcall %}`. Each needs its own id.

**The page's foot.** The way to Settings and the version: `{% from "kit/foot.html" import page_foot %}`, then `{{ page_foot("Notes", version) }}`. A third argument says "Settings" in another language.

**Button.** `<button class="button">`, or a link with that class. Alone it is the main thing to do on the page. Add to it:

| Class | For |
| --- | --- |
| `quiet` | Everything else |
| `danger` | What deletes |
| `quiet danger` | What asks before it deletes, or is easy to undo |
| `small`, `wide` | Its size |

**Bottom sheet.** It slides up over the page. Its cross, a tap outside it, Escape and a pull down close it, and so does any button inside with `data-close`.

```jinja
{% from "kit/sheet.html" import bottom_sheet %}

<button data-opens="filters" aria-haspopup="dialog">Filter</button>
{% call bottom_sheet("filters", "Filter") %}
<form class="sheet-body">What scrolls</form>
<div class="sheet-foot">What stays below it, if anything</div>
{% endcall %}
```

In a script, `document.getElementById("filters")` has `open()`, `close()`, the `dialog` itself, and `busy`: while it is `true`, the sheet stays open.

## What a page should look like

- Delete the words a person can act without. Each fact is on the page once, and each thing has one name in the whole app.
- A button says what it does: "Delete 3 items", not "Confirm".
- No all caps, no small label above a title, and no dots or bars between facts: use a list's `name` and `detail`.
- An explanation that helps but isn't needed goes behind an info button.
- Colour means something. Lines are few and never one box inside another.
- One main button in sight. A badge is only for the exception.
- Nothing moves while it loads or when something is picked: keep its space.
- A view that can be picked is in the address, so a refresh keeps it. A form answers with a redirect.

## Releases

A merge to `main` that passes CI is released by itself. Label the pull request `release:minor` when apps get something new, `release:major` when they have to change, or `release:skip`; otherwise it is a patch.

Each app gets a pull request with the new version from Renovate, and its own tests say whether it fits. For that, the app's `renovate.json` extends this repo's [`default.json`](default.json):

```json
{ "extends": ["github>facundojmaero/raspi-kit"] }
```

## Develop

```sh
python3.13 -m venv .venv && .venv/bin/pip install -e ".[db,test]"
.venv/bin/python -m unittest discover -s tests -t .
pip install pre-commit && pre-commit install   # ruff, the same as CI

# The pieces in real browsers. Without Playwright these tests are skipped.
.venv/bin/pip install -e ".[browser]" && .venv/bin/playwright install chromium webkit
```
