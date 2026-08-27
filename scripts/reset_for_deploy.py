"""Back up and remove all local personal data before a clean deployment."""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_DIR / "data" / "travel.db"
DEFAULT_UPLOAD_DIR = PROJECT_DIR / "uploads"
PERSONAL_TABLES = ("photos", "restaurants", "spot_visits", "city_visits", "users")
SHARED_TABLES = ("provinces", "cities", "scenic_spots")


def require_project_path(path: Path, label: str) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(PROJECT_DIR):
        raise RuntimeError(f"Refusing to modify {label} outside the project: {resolved}")
    return resolved


def table_names(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {row[0] for row in rows}


def count_rows(connection: sqlite3.Connection, table: str) -> int:
    return int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])


def column_names(connection: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}


def snapshot_counts(connection: sqlite3.Connection) -> dict[str, int]:
    existing = table_names(connection)
    return {
        table: count_rows(connection, table)
        for table in (*SHARED_TABLES, *PERSONAL_TABLES)
        if table in existing
    }


def main() -> None:
    if os.getenv("DATABASE_URL", "").strip():
        raise RuntimeError(
            "DATABASE_URL is set. This safety tool only clears the project's local SQLite data."
        )

    db_path = require_project_path(
        Path(os.getenv("TRAVEL_TRACKER_DB_PATH", DEFAULT_DB_PATH)), "database"
    )
    upload_dir = require_project_path(
        Path(os.getenv("TRAVEL_TRACKER_UPLOAD_DIR", DEFAULT_UPLOAD_DIR)), "upload directory"
    )
    if not db_path.is_file():
        raise FileNotFoundError(f"Local database was not found: {db_path}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = require_project_path(
        PROJECT_DIR / "runtime" / "backups" / f"pre-deploy-{stamp}",
        "backup directory",
    )
    backup_dir.mkdir(parents=True, exist_ok=False)

    with sqlite3.connect(db_path) as source, sqlite3.connect(
        backup_dir / "travel.db"
    ) as backup:
        source.backup(backup)

    if upload_dir.exists():
        shutil.copytree(upload_dir, backup_dir / "uploads")

    with sqlite3.connect(db_path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        existing = table_names(connection)
        missing = set((*SHARED_TABLES, *PERSONAL_TABLES)) - existing
        if missing:
            raise RuntimeError(f"Database is missing required tables: {sorted(missing)}")

        before = snapshot_counts(connection)
        shared_before = {table: before[table] for table in SHARED_TABLES}
        if any(value == 0 for value in shared_before.values()):
            raise RuntimeError("Shared geography is incomplete; refusing to clear the database")

        for table in PERSONAL_TABLES:
            connection.execute(f'DELETE FROM "{table}"')

        # Old local builds stored visit state directly on shared rows. Reset
        # those columns when present; fresh cloud databases no longer create them.
        city_columns = column_names(connection, "cities")
        legacy_city_values = {
            "is_visited": 0,
            "visited_at": None,
            "notes": None,
        }
        city_assignments = [
            f'"{column}" = ?' for column in legacy_city_values if column in city_columns
        ]
        if city_assignments:
            values = [
                value for column, value in legacy_city_values.items() if column in city_columns
            ]
            connection.execute(f"UPDATE cities SET {', '.join(city_assignments)}", values)

        spot_columns = column_names(connection, "scenic_spots")
        legacy_spot_values = {"is_visited": 0, "visited_at": None}
        spot_assignments = [
            f'"{column}" = ?' for column in legacy_spot_values if column in spot_columns
        ]
        if spot_assignments:
            values = [
                value
                for column, value in legacy_spot_values.items()
                if column in spot_columns
            ]
            connection.execute(
                f"UPDATE scenic_spots SET {', '.join(spot_assignments)}", values
            )

        if "sqlite_sequence" in existing:
            placeholders = ", ".join("?" for _ in PERSONAL_TABLES)
            connection.execute(
                f"DELETE FROM sqlite_sequence WHERE name IN ({placeholders})",
                PERSONAL_TABLES,
            )

        connection.commit()
        after = snapshot_counts(connection)
        shared_after = {table: after[table] for table in SHARED_TABLES}
        if shared_after != shared_before:
            raise RuntimeError("Shared geography counts changed unexpectedly")
        if any(after[table] != 0 for table in PERSONAL_TABLES):
            raise RuntimeError("Personal data was not completely cleared")
        connection.execute("VACUUM")

    if upload_dir.exists():
        for child in upload_dir.iterdir():
            if child.name == ".gitkeep":
                continue
            resolved_child = child.resolve()
            if resolved_child.parent != upload_dir:
                raise RuntimeError(f"Refusing to remove unexpected upload path: {child}")
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()

    print(f"Backup: {backup_dir}")
    print("Before:", before)
    print("After: ", after)


if __name__ == "__main__":
    main()
