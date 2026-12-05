from __future__ import annotations

import itertools
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from alembic.command import downgrade, revision, upgrade
from alembic.config import Config
from alembic.operations.ops import MigrationScript
from pytest_alembic.tests import (  # noqa: F401
    test_model_definitions_match_ddl,
    test_single_head_revision,
    test_up_down_consistency,
    test_upgrade,
)

from tests.utils import dump_db
from valens import app, database as db

DATA_DIR = Path("tests/data")
BASE_SCHEMA = DATA_DIR / "base.sql"


def assert_db_equality(
    tmp_path: Path, source: str, target: str, infix: str, migrate: Callable[[], None]
) -> None:
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript((DATA_DIR / f"{source}.sql").read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            migrate()
            filename = f"{target}_{infix}_{source}.sql"
            dump = dump_db(connection)
            (tmp_path / filename).write_text(dump)
            assert dump == (DATA_DIR / filename).read_text(encoding="utf-8")


ZERO_RPE_DATA = """
INSERT INTO user (id, name, sex, role) VALUES (1, 'Alice', 'FEMALE', 'USER');
INSERT INTO exercise (id, user_id, name) VALUES (1, 1, 'Squat');
INSERT INTO workout (id, user_id, date) VALUES (1, 1, '2002-02-20');
INSERT INTO workout_element (workout_id, position, type, automatic)
    VALUES (1, 1, 'workout_set', 0), (1, 2, 'workout_set', 0);
INSERT INTO workout_set (workout_id, position, exercise_id, reps, rpe, target_reps, target_rpe)
    VALUES (1, 1, 1, 5, 0.0, 5, 0.0), (1, 2, 1, 5, 8.0, 5, 8.0);
"""


def test_upgrade_replaces_zero_rpe_by_null(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "f3b9d17c5a2e")

        connection.executescript(ZERO_RPE_DATA)
        connection.commit()

        with app.app_context():
            upgrade(cfg, "head")

        assert connection.execute(
            "SELECT position, rpe, target_rpe FROM workout_set ORDER BY position"
        ).fetchall() == [(1, None, None), (2, 8.0, 8.0)]


TIME_DATA = """
INSERT INTO user (id, name, sex, role) VALUES (1, 'Alice', 'FEMALE', 'USER');
INSERT INTO exercise (id, user_id, name) VALUES (1, 1, 'Squat');
INSERT INTO routine (id, user_id, name, archived) VALUES (1, 1, 'A', 0);
INSERT INTO routine_part (id, type, routine_section_id, position)
    VALUES (1, 'routine_section', NULL, 1), (2, 'routine_activity', 1, 1),
    (3, 'routine_activity', 1, 2);
INSERT INTO routine_section (id, routine_id, rounds) VALUES (1, 1, 1);
INSERT INTO routine_activity (id, exercise_id, reps, time, weight, rpe, automatic)
    VALUES (2, 1, 8, 4, 0.0, 0.0, 0), (3, NULL, 0, 0, 0.0, 0.0, 0);
INSERT INTO workout (id, user_id, date) VALUES (1, 1, '2002-02-20');
INSERT INTO workout_element (workout_id, position, type, automatic)
    VALUES (1, 1, 'workout_set', 0), (1, 2, 'workout_set', 0);
INSERT INTO workout_set (workout_id, position, exercise_id, reps, target_reps, target_time)
    VALUES (1, 1, 1, 5, 5, 4), (1, 2, 1, 5, 5, NULL);
"""

TEMPO_DATA = """
INSERT INTO routine_part (id, type, routine_section_id, position)
    VALUES (4, 'routine_activity', 1, 3);
INSERT INTO routine_activity (id, exercise_id, reps, tempo, weight, rpe, automatic)
    VALUES (4, 1, 8, '[3, 1, 1, 0]', 0.0, 0.0, 0);
INSERT INTO workout_element (workout_id, position, type, automatic)
    VALUES (1, 3, 'workout_set', 0);
INSERT INTO workout_set (workout_id, position, exercise_id, reps, target_reps, target_tempo)
    VALUES (1, 3, 1, 5, 5, '[2, 0, 2]');
"""


def test_upgrade_replaces_time_by_tempo(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "d5e2b71c4a83")

        connection.executescript(TIME_DATA)
        connection.commit()

        with app.app_context():
            upgrade(cfg, "head")

        assert connection.execute(
            "SELECT id, tempo FROM routine_activity ORDER BY id"
        ).fetchall() == [(2, "[4]"), (3, "[]")]
        assert connection.execute(
            "SELECT position, target_tempo FROM workout_set ORDER BY position"
        ).fetchall() == [(1, "[4]"), (2, None)]

        connection.executescript(TEMPO_DATA)
        connection.commit()

        with app.app_context():
            downgrade(cfg, "d5e2b71c4a83")

        assert connection.execute(
            "SELECT id, time FROM routine_activity ORDER BY id"
        ).fetchall() == [(2, 4), (3, 0), (4, 5)]
        assert connection.execute(
            "SELECT position, target_time FROM workout_set ORDER BY position"
        ).fetchall() == [(1, 4), (2, None), (3, 4)]


SIDES_DATA = """
INSERT INTO user (id, name, sex, role) VALUES (1, 'Alice', 'FEMALE', 'USER');
INSERT INTO exercise (id, user_id, name) VALUES (1, 1, 'Lunge');
INSERT INTO routine (id, user_id, name, archived) VALUES (1, 1, 'A', 0);
INSERT INTO routine_part (id, type, routine_section_id, position)
    VALUES (1, 'routine_section', NULL, 1), (2, 'routine_activity', 1, 1);
INSERT INTO routine_section (id, routine_id, rounds) VALUES (1, 1, 1);
INSERT INTO routine_activity (id, exercise_id, reps, tempo, weight, rpe, automatic)
    VALUES (2, 1, 8, '[]', 0.0, 0.0, 0);
INSERT INTO workout (id, user_id, date) VALUES (1, 1, '2002-02-20');
INSERT INTO workout_element (workout_id, position, type, automatic)
    VALUES (1, 1, 'workout_set', 0);
INSERT INTO workout_set (workout_id, position, exercise_id, reps) VALUES (1, 1, 1, 5);
"""


def test_upgrade_adds_sides(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "c7a4e93f6b15")

        connection.executescript(SIDES_DATA)
        connection.commit()

        with app.app_context():
            upgrade(cfg, "head")

        assert connection.execute("SELECT id, sides FROM routine_activity").fetchall() == [(2, 1)]
        assert connection.execute("SELECT position, side FROM workout_set").fetchall() == [
            (1, None)
        ]

        with app.app_context():
            downgrade(cfg, "c7a4e93f6b15")

        assert "sides" not in [
            row[1] for row in connection.execute("PRAGMA table_info(routine_activity)")
        ]
        assert "side" not in [
            row[1] for row in connection.execute("PRAGMA table_info(workout_set)")
        ]
        assert connection.execute("SELECT id, reps FROM routine_activity").fetchall() == [(2, 8)]


STRETCH_BASE_DATA = """
INSERT INTO user (id, name, sex, role)
    VALUES (1, 'Alice', 'FEMALE', 'USER'), (2, 'Bob', 'MALE', 'USER'),
    (3, 'Carol', 'FEMALE', 'USER');
INSERT INTO exercise (id, user_id, name) VALUES (1, 1, 'Squat'), (2, 2, 'Squat'), (3, 3, 'Squat');
INSERT INTO exercise_muscle (user_id, exercise_id, muscle_id, stimulus)
    VALUES (1, 1, 81, 100), (2, 2, 81, 100), (3, 3, 81, 100);
INSERT INTO data_version (user_id, collection, version) VALUES (1, 'exercises', 4);
"""

STRETCH_DATA = """
INSERT INTO exercise (id, user_id, name, category) VALUES (4, 1, 'Couch Stretch', 3);
INSERT INTO exercise_muscle (user_id, exercise_id, muscle_id, stimulus, stretch)
    VALUES (1, 4, 82, 0, 100), (1, 4, 73, 0, 100), (1, 1, 74, 50, 0), (2, 2, 82, 50, 50);
"""


def test_upgrade_adds_stretch(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "8d7f1bc0db68")

        connection.executescript(STRETCH_BASE_DATA)
        connection.commit()

        with app.app_context():
            upgrade(cfg, "5b2e9d7c41fa")

        assert connection.execute(
            "SELECT exercise_id, stretch FROM exercise_muscle ORDER BY exercise_id"
        ).fetchall() == [(1, 0), (2, 0), (3, 0)]

        connection.executescript(STRETCH_DATA)
        connection.commit()

        with app.app_context():
            downgrade(cfg, "8d7f1bc0db68")

        assert "stretch" not in [
            row[1] for row in connection.execute("PRAGMA table_info(exercise_muscle)")
        ]
        assert connection.execute(
            "SELECT exercise_id, muscle_id, stimulus FROM exercise_muscle"
            " ORDER BY exercise_id, muscle_id"
        ).fetchall() == [(1, 81, 100), (2, 81, 100), (2, 82, 50), (3, 81, 100)]
        assert connection.execute("SELECT id, category FROM exercise ORDER BY id").fetchall() == [
            (1, None),
            (2, None),
            (3, None),
            (4, None),
        ]
        assert connection.execute(
            "SELECT user_id, version FROM data_version WHERE collection = 'exercises'"
            " ORDER BY user_id"
        ).fetchall() == [(1, 5), (2, 1)]


MEASUREMENT_DATA = """
INSERT INTO user (id, name, sex, role)
    VALUES (1, 'Alice', 'FEMALE', 'USER'), (2, 'Bob', 'MALE', 'USER');
INSERT INTO exercise (id, user_id, name) VALUES (1, 1, 'Pancake Stretch'), (2, 2, 'Squat');
INSERT INTO workout (id, user_id, date) VALUES (1, 1, '2002-02-20'), (2, 2, '2002-02-20');
INSERT INTO workout_exercise_measurement (workout_id, exercise_id, side, value)
    VALUES (1, 1, 0, -12.5), (1, 1, 1, 3.0);
INSERT INTO data_version (user_id, collection, version) VALUES (1, 'workouts', 2);
"""


def test_downgrade_drops_measurements(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "head")

        connection.executescript(MEASUREMENT_DATA)
        connection.commit()

        with app.app_context():
            downgrade(cfg, "5b2e9d7c41fa")

        assert "workout_exercise_measurement" not in [
            row[0] for row in connection.execute("SELECT name FROM sqlite_master")
        ]
        assert connection.execute(
            "SELECT user_id, version FROM data_version WHERE collection = 'workouts'"
            " ORDER BY user_id"
        ).fetchall() == [(1, 3)]


NOTE_DATA = """
INSERT INTO user (id, name, sex, role)
    VALUES (1, 'Alice', 'FEMALE', 'USER'), (2, 'Bob', 'MALE', 'USER'),
    (3, 'Carol', 'FEMALE', 'USER');
INSERT INTO exercise (id, user_id, name)
    VALUES (1, 1, 'Squat'), (2, 1, 'Deadlift'), (3, 2, 'Squat'), (4, 3, 'Squat');
INSERT INTO workout (id, user_id, date)
    VALUES (1, 1, '2002-02-20'), (2, 2, '2002-02-20'), (3, 3, '2002-02-20');
INSERT INTO workout_element (workout_id, position, type, automatic)
    VALUES (1, 1, 'workout_set', 0), (3, 1, 'workout_set', 0);
INSERT INTO workout_set (workout_id, position, exercise_id, reps) VALUES (1, 1, 1, 5), (3, 1, 4, 5);
INSERT INTO workout_exercise_note (workout_id, exercise_id, notes)
    VALUES (1, 1, 'Kept'), (1, 2, 'Removed'), (2, 3, 'Removed'), (3, 4, 'Kept');
INSERT INTO data_version (user_id, collection, version) VALUES (1, 'workouts', 2);
"""


def test_upgrade_deletes_notes_of_exercises_without_set(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "9e3c6a1f8b27")

        connection.executescript(NOTE_DATA)
        connection.commit()

        with app.app_context():
            upgrade(cfg, "c55e237099fd")

        assert connection.execute(
            "SELECT workout_id, exercise_id FROM workout_exercise_note ORDER BY workout_id"
        ).fetchall() == [(1, 1), (3, 4)]
        assert connection.execute(
            "SELECT user_id, version FROM data_version WHERE collection = 'workouts'"
            " ORDER BY user_id"
        ).fetchall() == [(1, 3), (2, 1)]


COUNTDOWN_DATA = """
INSERT INTO user (id, name, sex, role) VALUES (1, 'Alice', 'FEMALE', 'USER');
INSERT INTO exercise (id, user_id, name) VALUES (1, 1, 'Squat');
INSERT INTO routine (id, user_id, name, archived) VALUES (1, 1, 'A', 0);
INSERT INTO routine_part (id, type, routine_section_id, position)
    VALUES (1, 'routine_section', NULL, 1), (2, 'routine_activity', 1, 1),
    (3, 'routine_activity', 1, 2), (4, 'routine_activity', 1, 3), (5, 'routine_activity', 1, 4),
    (6, 'routine_activity', 1, 5), (7, 'routine_activity', 1, 6);
INSERT INTO routine_section (id, routine_id, rounds) VALUES (1, 1, 1);
INSERT INTO routine_activity (id, exercise_id, reps, tempo, weight, rpe, automatic)
    VALUES (2, 1, 8, '[3]', 0.0, 0.0, 1), (3, 1, 8, '[3]', 0.0, 0.0, 0),
    (4, 1, 8, '[]', 0.0, 0.0, 1), (5, 1, 0, '[30]', 0.0, 0.0, 1),
    (6, NULL, 0, '[60]', 0.0, 0.0, 1), (7, 1, 0, '[30]', 0.0, 0.0, 0);
INSERT INTO workout (id, user_id, date) VALUES (1, 1, '2002-02-20');
INSERT INTO workout_element (workout_id, position, type, automatic)
    VALUES (1, 1, 'workout_set', 1), (1, 2, 'workout_set', 0), (1, 3, 'workout_set', 1),
    (1, 4, 'workout_set', 1), (1, 5, 'workout_rest', 1), (1, 6, 'workout_set', 0);
INSERT INTO workout_set (workout_id, position, exercise_id, target_reps, target_tempo)
    VALUES (1, 1, 1, 8, '[3]'), (1, 2, 1, 8, '[3]'), (1, 3, 1, 8, NULL), (1, 4, 1, NULL, '[30]'),
    (1, 6, 1, NULL, '[30]');
INSERT INTO workout_rest (workout_id, position, target_time) VALUES (1, 5, 60);
"""


def test_upgrade_adds_countdown(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "c55e237099fd")

        connection.executescript(COUNTDOWN_DATA)
        connection.commit()

        with app.app_context():
            upgrade(cfg, "e4bce08a4bf6")

        assert connection.execute(
            "SELECT id, countdown FROM routine_activity ORDER BY id"
        ).fetchall() == [(2, 1), (3, 0), (4, 0), (5, 1), (6, 0), (7, 1)]
        assert connection.execute(
            "SELECT position, countdown FROM workout_set ORDER BY position"
        ).fetchall() == [(1, 1), (2, 0), (3, 0), (4, 1), (6, 1)]

        with app.app_context():
            downgrade(cfg, "c55e237099fd")

        assert "countdown" not in [
            row[1] for row in connection.execute("PRAGMA table_info(routine_activity)")
        ]
        assert "countdown" not in [
            row[1] for row in connection.execute("PRAGMA table_info(workout_set)")
        ]
        assert connection.execute(
            "SELECT user_id, collection, version FROM data_version ORDER BY user_id, collection"
        ).fetchall() == [(1, "routines", 1), (1, "workouts", 1)]


ALTERNATING_DATA = """
INSERT INTO user (id, name, sex, role)
    VALUES (1, 'Alice', 'FEMALE', 'USER'), (2, 'Bob', 'MALE', 'USER');
INSERT INTO exercise (id, user_id, name) VALUES (1, 1, 'Curl'), (2, 2, 'Curl');
INSERT INTO routine (id, user_id, name, archived) VALUES (1, 1, 'A', 0), (2, 2, 'B', 0);
INSERT INTO routine_part (id, type, routine_section_id, position)
    VALUES (1, 'routine_section', NULL, 1), (2, 'routine_activity', 1, 1),
    (3, 'routine_section', NULL, 1), (4, 'routine_activity', 3, 1);
INSERT INTO routine_section (id, routine_id, rounds) VALUES (1, 1, 1), (3, 2, 1);
INSERT INTO routine_activity (id, exercise_id, reps, tempo, weight, rpe, automatic, sides)
    VALUES (2, 1, 20, '[]', 0.0, 0.0, 0, 3), (4, 2, 10, '[]', 0.0, 0.0, 0, 1);
INSERT INTO workout (id, user_id, date) VALUES (1, 1, '2002-02-20'), (2, 2, '2002-02-20');
INSERT INTO workout_element (workout_id, position, type, automatic)
    VALUES (1, 1, 'workout_set', 0), (2, 1, 'workout_set', 0);
INSERT INTO workout_set (workout_id, position, exercise_id, reps, side)
    VALUES (1, 1, 1, 20, 3), (2, 1, 2, 10, NULL);
INSERT INTO data_version (user_id, collection, version) VALUES (1, 'routines', 2);
"""


def test_downgrade_removes_alternating_sides(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "e062925203fd")

        connection.executescript(ALTERNATING_DATA)
        connection.commit()

        with app.app_context():
            downgrade(cfg, "e4bce08a4bf6")

        assert connection.execute(
            "SELECT id, sides FROM routine_activity ORDER BY id"
        ).fetchall() == [(2, 1), (4, 1)]
        assert connection.execute(
            "SELECT workout_id, side FROM workout_set ORDER BY workout_id"
        ).fetchall() == [(1, None), (2, None)]
        assert connection.execute(
            "SELECT user_id, collection, version FROM data_version ORDER BY user_id, collection"
        ).fetchall() == [(1, "routines", 3), (1, "workouts", 1)]


SKILL_DATA = """
INSERT INTO user (id, name, sex, role)
    VALUES (1, 'Alice', 'FEMALE', 'USER'), (2, 'Bob', 'MALE', 'USER');
INSERT INTO exercise (id, user_id, name, category)
    VALUES (1, 1, 'Handstand', 4), (2, 2, 'Squat', 1);
INSERT INTO data_version (user_id, collection, version)
    VALUES (1, 'exercises', 2), (2, 'exercises', 5);
"""


def test_downgrade_removes_skill_category(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "0821cc3d9168")

        connection.executescript(SKILL_DATA)
        connection.commit()

        with app.app_context():
            downgrade(cfg, "e062925203fd")

        assert connection.execute("SELECT id, category FROM exercise ORDER BY id").fetchall() == [
            (1, None),
            (2, 1),
        ]
        assert connection.execute(
            "SELECT user_id, version FROM data_version WHERE collection = 'exercises'"
            " ORDER BY user_id"
        ).fetchall() == [(1, 3), (2, 5)]

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO exercise (id, user_id, name, category) VALUES (3, 1, 'Planche', 4)"
            )


SERRATUS_ANTERIOR_DATA = """
INSERT INTO user (id, name, sex, role)
    VALUES (1, 'Alice', 'FEMALE', 'USER'), (2, 'Bob', 'MALE', 'USER'),
    (3, 'Carol', 'FEMALE', 'USER');
INSERT INTO exercise (id, user_id, name)
    VALUES (1, 1, 'Push Up'), (2, 2, 'Bench Press'), (3, 3, 'Serratus Punch');
INSERT INTO exercise_muscle (user_id, exercise_id, muscle_id, stimulus, stretch)
    VALUES (1, 1, 11, 100, 0), (1, 1, 12, 50, 0), (2, 2, 11, 100, 0), (3, 3, 12, 100, 0);
INSERT INTO data_version (user_id, collection, version)
    VALUES (1, 'exercises', 2), (2, 'exercises', 5);
"""


def test_downgrade_removes_serratus_anterior(tmp_path: Path) -> None:
    cfg = Config("alembic.ini")
    test_db = tmp_path / "test.db"
    app.config["DATABASE"] = f"sqlite:///{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

        with app.app_context():
            upgrade(cfg, "a3c5e7f9b1d2")

        connection.executescript(SERRATUS_ANTERIOR_DATA)
        connection.commit()

        with app.app_context():
            downgrade(cfg, "0821cc3d9168")

        assert connection.execute(
            "SELECT exercise_id, muscle_id FROM exercise_muscle ORDER BY exercise_id, muscle_id"
        ).fetchall() == [(1, 11), (2, 11)]
        assert connection.execute(
            "SELECT user_id, version FROM data_version WHERE collection = 'exercises'"
            " ORDER BY user_id"
        ).fetchall() == [(1, 3), (2, 5), (3, 1)]


def test_completeness(tmp_path: Path) -> None:
    """Ensure that all constraints defined in the model are added during the upgrade."""
    # Based on alembic-autogen-check (https://github.com/4Catalyzer/alembic-autogen-check)
    # The MIT License (MIT), Copyright (c) 2019 4Catalyzer

    cfg = Config("alembic.ini")
    test_db = f"/{tmp_path}/valens_test.db"
    app.config["DATABASE"] = f"sqlite://{test_db}"

    with closing(sqlite3.connect(test_db)) as connection:
        connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
        connection.commit()

    revisions = []

    def process_revision_directives(
        _context: object, _revision: object, directives: list[MigrationScript]
    ) -> None:
        nonlocal revisions
        revisions = list(directives)
        # Prevent actually generating a migration
        directives[:] = []

    with app.app_context():
        upgrade(cfg, "head")
        revision(cfg, autogenerate=True, process_revision_directives=process_revision_directives)
        diff = list(
            itertools.chain.from_iterable(
                op.as_diffs() for script in revisions for op in script.upgrade_ops_list
            )
        )

        assert not diff, "some model changes are missing in migrations"


def test_completeness_constraints(tmp_path: Path) -> None:
    """Ensure that all constraints defined in the model are added during the upgrade."""

    def constraints(connection: sqlite3.Connection) -> list[str]:
        return sorted(
            [
                l.strip()[:-1] if l.strip().endswith(",") else l.strip()
                for l in "\n".join(list(connection.iterdump())).split("\n")
                if "CONSTRAINT" in l
            ]
        )

    with app.app_context():
        migrations_db = f"{tmp_path}/migrations.db"
        app.config["DATABASE"] = f"sqlite:///{migrations_db}"

        with closing(sqlite3.connect(migrations_db)) as connection:
            connection.executescript(BASE_SCHEMA.read_text(encoding="utf-8"))
            connection.commit()
            upgrade(Config("alembic.ini"), "head")

            migrated_constraints = constraints(connection)

        models_db = f"{tmp_path}/models.db"
        app.config["DATABASE"] = f"sqlite:///{models_db}"

        db.init()

        with closing(sqlite3.connect(models_db)) as connection:
            model_constraints = constraints(connection)

        assert migrated_constraints == model_constraints


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("4b6051594962", "b9f4e42c7135"),
        ("b9f4e42c7135", "8a0dc258bf2a"),
        ("8a0dc258bf2a", "22f3ddb25741"),
        ("22f3ddb25741", "06f82ead211b"),
    ],
)
def test_up(tmp_path: Path, source: str, target: str) -> None:
    assert_db_equality(
        tmp_path, source, target, "up_from", lambda: upgrade(Config("alembic.ini"), target)
    )


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("b9f4e42c7135", "4b6051594962"),
        ("8a0dc258bf2a", "b9f4e42c7135"),
        ("22f3ddb25741", "8a0dc258bf2a"),
        ("06f82ead211b", "22f3ddb25741"),
    ],
)
def test_down(tmp_path: Path, source: str, target: str) -> None:
    assert_db_equality(
        tmp_path, source, target, "down_from", lambda: downgrade(Config("alembic.ini"), target)
    )
