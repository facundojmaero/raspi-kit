# raspi-kit

What a handful of small, private FastAPI apps share, written once: the web base, the data layer and the conventions. Each app keeps its own pages, colours and rules, and pins one version of this package.

It is made for apps with one owner, [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) in front (it sets the login header), pages rendered with Jinja, and one SQLite file each.

| Part | What an app gets |
| --- | --- |
| `create_app` | Only the owner gets in. Forms must come from the app's own pages and have a size limit. Every answer carries the security headers. A mistake or a crash is a page with a way back. `/health` says the version. Nothing starts without an owner. |
| `raspi_kit.db` | `Database` (one SQLite file with numbered SQL migrations), `Repository` and `UnitOfWork`, on SQLAlchemy. |
| `raspi_kit.errors` | `InvalidInput`, `NotFound`, `Conflict` and `Unavailable`. Services raise them with a message for the person, and `create_app` turns them into pages. |
| `raspi_kit.testing` | `Conventions`: tests that every app runs on itself, so it can't drift. |

## Use it

[`example/`](example) is a whole app on it, and the kit's own tests run it. Copy it to start a new one. An app needs:

**One line in `requirements.txt`.** It brings FastAPI, Uvicorn, Jinja and SQLAlchemy in the versions the kit was tested with, so the app doesn't list them. The address is a plain archive: images need no git and no token. The kit isn't on PyPI, so never install it by name alone.

```
raspi-kit[db,test] @ https://github.com/facundojmaero/raspi-kit/archive/refs/tags/v1.0.0.tar.gz
```

**A `templates/error.html`.** It gets `status`, `message` and `problems` (the fields of a form that didn't pass).

**Three layers.** Each one only talks to the next:

| Layer | Does | Never imports |
| --- | --- | --- |
| `routers` | Read the request, ask a service, answer | SQLAlchemy, repositories, models |
| `services` | The rules. Commit once, at the end | FastAPI, SQLAlchemy |
| `db` | Models, repositories, the unit of work, migrations | FastAPI, services |

**The conventions, in its tests.** They fail when a page is open to others, accepts forms from another site, misses the headers, takes a huge post, or crashes without a page; when `/health` hides the version; when a layer imports what it shouldn't; and when a route is longer than 50 lines.

```python
class ConventionsTest(Conventions, unittest.TestCase):
    app, folder = app, ROOT
    owner, origin = OWNER, ORIGIN
    public = {"/health", "/manifest.webmanifest"}
```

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
```
