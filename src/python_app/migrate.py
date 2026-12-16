import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


def migrate_items_database(source_path: Path, items_path: Path) -> int:
    source_path = source_path.resolve()
    items_path = items_path.resolve()
    if source_path == items_path:
        raise ValueError("Source and destination database paths must be different.")
    if not source_path.is_file():
        raise FileNotFoundError(f"Source database not found: {source_path}")

    with closing(sqlite3.connect(source_path)) as source:
        tables = {
            row[0]
            for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if "items" not in tables:
            raise ValueError("Source database must contain an items table.")
        items = source.execute(
            "SELECT id, title, description FROM items ORDER BY id"
        ).fetchall()

    items_path.parent.mkdir(parents=True, exist_ok=True)
    _create_items_schema(items_path)
    _ensure_empty(items_path, "items")
    _drop_legacy_item_owner(items_path)

    with closing(sqlite3.connect(items_path)) as item_store:
        with item_store:
            item_store.executemany(
                "INSERT INTO items (id, title, description) VALUES (?, ?, ?)",
                items,
            )
    return len(items)


def _create_items_schema(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER NOT NULL PRIMARY KEY,
                    title VARCHAR(200) NOT NULL,
                    description VARCHAR(2000) NOT NULL
                )
                """
            )


def _drop_legacy_item_owner(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(items)").fetchall()
        }
        if "user_id" in columns:
            with connection:
                connection.execute("DROP INDEX IF EXISTS ix_items_user_id")
                connection.execute("ALTER TABLE items DROP COLUMN user_id")


def _ensure_empty(path: Path, table_name: str) -> None:
    with closing(sqlite3.connect(path)) as connection:
        count = connection.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    if count:
        raise ValueError(
            f"Destination database {path} already contains {table_name} rows."
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Copy items from an existing SQLite database."
    )
    parser.add_argument("--source", type=Path, default=Path("app.db"))
    parser.add_argument("--items", type=Path, default=Path("data/items/items.db"))
    args = parser.parse_args()

    items = migrate_items_database(args.source, args.items)
    print(f"Migrated {items} items.")


if __name__ == "__main__":
    main()
