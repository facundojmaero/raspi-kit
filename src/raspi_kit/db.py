"""The data layer: one SQLite file, its numbered migrations, repositories and a unit of work.

Only this layer talks SQL. A service asks the unit of work's repositories for what it needs and
commits once, when all of its changes are in.
"""

from collections.abc import Callable, Mapping
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker


class Database:
    """Owns the engine for one SQLite file and hands out sessions on it."""

    def __init__(self, path: Path, migrations: Path, functions: Mapping[str, Callable] = {}):
        """`functions` are the app's own one-argument functions, for use inside its queries."""
        self.path, self._migrations, self._functions = path, migrations, functions
        self.engine = create_engine(f"sqlite:///{path}", connect_args={"timeout": 5})
        event.listen(self.engine, "connect", self._on_connect)
        # Objects stay readable after commit; templates render them after the service returns.
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    def _on_connect(self, connection, _record) -> None:
        # SQLite enforces REFERENCES (and the ON ... CASCADE rules) only when asked, per connection.
        connection.execute("PRAGMA foreign_keys = ON")
        for name, function in self._functions.items():
            connection.create_function(name, 1, function, deterministic=True)

    def session(self) -> Session:
        """A new session; use it in a `with` block so uncommitted work is rolled back."""
        return self._sessions()

    def migrate(self) -> None:
        """Run the numbered SQL files newer than the database's PRAGMA user_version.

        Each file runs in its own transaction together with the version bump, so a failed
        migration leaves the database as it was.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self.engine.raw_connection()
        try:
            sqlite = connection.driver_connection
            sqlite.execute("PRAGMA journal_mode = WAL")
            version = sqlite.execute("PRAGMA user_version").fetchone()[0]
            scripts = sorted(self._migrations.glob("*.sql"))
            latest = int(scripts[-1].name.split("_")[0])
            if version > latest:
                # A rollback to an older release must not write to a schema it doesn't know.
                raise RuntimeError(
                    f"The database is at schema {version}; this version knows up to {latest}."
                )
            for script in scripts:
                number = int(script.name.split("_")[0])
                if number > version:
                    sqlite.executescript(
                        f"BEGIN; {script.read_text()} PRAGMA user_version = {number}; COMMIT;"
                    )
        finally:
            connection.close()

    def check(self) -> None:
        """Raises unless the file opens and answers."""
        with self.engine.connect() as connection:
            connection.exec_driver_sql("SELECT count(*) FROM sqlite_master").scalar()

    def dispose(self) -> None:
        self.engine.dispose()


class Repository[T]:
    """Add, get and remove for one model. A subclass names the model and adds its queries."""

    model: type[T]

    def __init__(self, session: Session):
        self.session = session

    def add(self, row: T) -> T:
        self.session.add(row)
        return row

    def get(self, key) -> T | None:
        return self.session.get(self.model, key)

    def remove(self, row: T) -> None:
        self.session.delete(row)


class UnitOfWork:
    """One request's transaction. An app's subclass lists its repositories, which share the
    session. Anything a service didn't commit is rolled back when the request ends."""

    def __init__(self, session: Session):
        self.session = session

    def commit(self) -> None:
        self.session.commit()
