from collections.abc import Generator, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import Table, event
from sqlmodel import Session, SQLModel, create_engine


class ServiceDatabase:
    def __init__(self, connection: str | Path, tables: Sequence[Table]) -> None:
        connection_string = str(connection)
        if "://" in connection_string:
            if connection_string.startswith(("postgres://", "postgresql://")):
                connection_string = connection_string.replace(
                    "postgres://", "postgresql+psycopg://", 1
                ).replace("postgresql://", "postgresql+psycopg://", 1)
            self.path: Path | None = None
            engine_options: dict[str, Any] = {}
        else:
            self.path = Path(connection)
            connection_string = f"sqlite:///{self.path.as_posix()}"
            engine_options = {"connect_args": {"check_same_thread": False}}

        self.tables = tuple(tables)
        self.engine = create_engine(connection_string, **engine_options)
        if self.engine.dialect.name == "sqlite":
            event.listen(self.engine, "connect", self._enable_sqlite_foreign_keys)

    @staticmethod
    def _enable_sqlite_foreign_keys(connection: Any, _: Any) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    def get_session(self) -> Generator[Session, None, None]:
        with Session(self.engine) as session:
            yield session

    def init_database(self) -> None:
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        SQLModel.metadata.create_all(self.engine, tables=list(self.tables))

    def dispose(self) -> None:
        self.engine.dispose()


def get_session() -> Generator[Session, None, None]:
    raise RuntimeError("Configure a service-specific database session dependency.")


def get_auth_session() -> Generator[Session, None, None]:
    raise RuntimeError("Configure the authentication database session dependency.")


def get_items_session() -> Generator[Session, None, None]:
    raise RuntimeError("Configure the items database session dependency.")
