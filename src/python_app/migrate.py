import argparse
import sqlite3
from contextlib import closing
from pathlib import Path


def migrate_shared_database(
    source_path: Path, auth_path: Path, items_path: Path
) -> tuple[int, int]:
    source_path = source_path.resolve()
    auth_path = auth_path.resolve()
    items_path = items_path.resolve()
    if source_path in {auth_path, items_path} or auth_path == items_path:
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
        if not {"users", "items"}.issubset(tables):
            raise ValueError("Source database must contain users and items tables.")
        users = source.execute(
            "SELECT id, username, password_hash FROM users ORDER BY id"
        ).fetchall()
        items = source.execute(
            "SELECT id, title, description, user_id FROM items ORDER BY id"
        ).fetchall()

    auth_path.parent.mkdir(parents=True, exist_ok=True)
    items_path.parent.mkdir(parents=True, exist_ok=True)
    _create_auth_schema(auth_path)
    _create_items_schema(items_path)
    _ensure_empty(auth_path, "users")
    _ensure_empty(items_path, "items")

    with closing(sqlite3.connect(auth_path)) as auth:
        with auth:
            auth.executemany(
                "INSERT INTO users (id, username, password_hash) VALUES (?, ?, ?)",
                users,
            )
    with closing(sqlite3.connect(items_path)) as item_store:
        with item_store:
            item_store.executemany(
                "INSERT INTO items (id, title, description, user_id) VALUES (?, ?, ?, ?)",
                items,
            )
    return len(users), len(items)


def _create_auth_schema(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER NOT NULL PRIMARY KEY,
                    username VARCHAR(50) COLLATE NOCASE NOT NULL UNIQUE,
                    password_hash VARCHAR NOT NULL
                )
                """
            )


def _create_items_schema(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER NOT NULL PRIMARY KEY,
                    title VARCHAR(200) NOT NULL,
                    description VARCHAR(2000) NOT NULL,
                    user_id INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS ix_items_user_id ON items (user_id)"
            )


def _ensure_empty(path: Path, table_name: str) -> None:
    with closing(sqlite3.connect(path)) as connection:
        count = connection.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    if count:
        raise ValueError(
            f"Destination database {path} already contains {table_name} rows."
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Split the old shared SQLite database into service databases."
    )
    parser.add_argument("--source", type=Path, default=Path("app.db"))
    parser.add_argument("--auth", type=Path, default=Path("data/auth/auth.db"))
    parser.add_argument("--items", type=Path, default=Path("data/items/items.db"))
    args = parser.parse_args()

    users, items = migrate_shared_database(args.source, args.auth, args.items)
    print(f"Migrated {users} users and {items} items.")


if __name__ == "__main__":
    main()
