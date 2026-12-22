import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from raspi_kit.db import Database
from sqlalchemy.exc import DatabaseError, IntegrityError

from example.db import MIGRATIONS, Note, UnitOfWork


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / "data" / "notes.db"  # The folder doesn't exist yet.

    def database(self, migrations: Path = MIGRATIONS, **options) -> Database:
        database = Database(self.path, migrations, **options)
        self.addCleanup(database.dispose)
        return database

    def read(self, sql: str):
        with closing(sqlite3.connect(self.path)) as connection:
            return connection.execute(sql).fetchall()

    def migrations(self, **scripts: str) -> Path:
        folder = self.folder / "migrations"
        folder.mkdir(exist_ok=True)
        for name, sql in scripts.items():
            (folder / f"{name.removeprefix('n')}.sql").write_text(sql)
        return folder


class MigrationsTest(DatabaseTest):
    def test_only_the_new_ones_run(self):
        folder = self.migrations(n001_a="CREATE TABLE a (x);")
        self.database(folder).migrate()
        self.migrations(n002_b="CREATE TABLE b (y); INSERT INTO b VALUES (1);")
        for _ in range(2):
            self.database(folder).migrate()
        self.assertEqual(self.read("PRAGMA user_version"), [(2,)])
        self.assertEqual(self.read("SELECT count(*) FROM b"), [(1,)])

    def test_a_failed_one_leaves_the_database_as_it_was(self):
        folder = self.migrations(
            n001_a="CREATE TABLE a (x); INSERT INTO a VALUES (1);",
            n002_b="DELETE FROM a; CREATE TABLE b (y); INSERT INTO nowhere VALUES (1);",
        )
        with self.assertRaisesRegex(sqlite3.OperationalError, "nowhere"):
            self.database(folder).migrate()
        self.assertEqual(self.read("PRAGMA user_version"), [(1,)])
        self.assertEqual(self.read("SELECT count(*) FROM a"), [(1,)])
        self.assertEqual(self.read("SELECT count(*) FROM sqlite_master WHERE name = 'b'"), [(0,)])

    def test_an_older_release_refuses_a_newer_database(self):
        folder = self.migrations(n001_a="CREATE TABLE a (x);", n002_b="CREATE TABLE b (y);")
        self.database(folder).migrate()
        (folder / "002_b.sql").unlink()
        with self.assertRaisesRegex(RuntimeError, "at schema 2; this version knows up to 1"):
            self.database(folder).migrate()


class SessionTest(DatabaseTest):
    def test_only_what_was_committed_stays(self):
        database = self.database()
        database.migrate()
        for text, commit in (("kept", True), ("lost", False)):
            with database.session() as session:
                uow = UnitOfWork(session)
                uow.notes.add(Note(text=text))
                if commit:
                    uow.commit()
        with database.session() as session:
            notes = UnitOfWork(session).notes
            self.assertEqual([note.text for note in notes.newest_first()], ["kept"])
            self.assertEqual(notes.get(1).text, "kept")
            self.assertIsNone(notes.get(2))

    def test_rows_stay_readable_after_the_commit(self):
        database = self.database()
        database.migrate()
        with database.session() as session:
            uow = UnitOfWork(session)
            note = uow.notes.add(Note(text="kept"))
            uow.commit()
        self.assertEqual((note.id, note.text), (1, "kept"))

    def test_references_are_enforced(self):
        folder = self.migrations(
            n001_a="CREATE TABLE a (id INTEGER PRIMARY KEY); CREATE TABLE b (a REFERENCES a);"
        )
        database = self.database(folder)
        database.migrate()
        with database.engine.connect() as connection, self.assertRaises(IntegrityError):
            connection.exec_driver_sql("INSERT INTO b VALUES (7)")

    def test_queries_can_use_the_apps_functions(self):
        database = self.database(functions={"shout": lambda text: text.upper() + "!"})
        database.migrate()
        with database.engine.connect() as connection:
            found = connection.exec_driver_sql("SELECT shout('año')").scalar()
        self.assertEqual(found, "AÑO!")

    def test_check_fails_on_a_file_that_is_not_a_database(self):
        database = self.database()
        database.migrate()
        database.check()
        database.dispose()
        for file in self.path.parent.iterdir():
            file.write_bytes(b"not a database, " * 100)
        with self.assertRaises(DatabaseError):
            database.check()
