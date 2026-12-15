from collections.abc import Generator, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import Table, event
from sqlmodel import Session, SQLModel, create_engine


class ServiceDatabase:
    def __init__(self, path: str | Path, tables: Sequence[Table]) -> None:
        self.path = Path(path)
        self.tables = tuple(tables)
        self.engine = create_engine(
            f"sqlite:///{self.path.as_posix()}",
            # "postgres://c474db9759e2003978a5c9eaed00e77fff6159a3e9e0772b538895ecb414942d:sk_F3cL3-0W6elSUOFjBB_HO@db.prisma.io:5432/postgres?sslmode=require"
            connect_args={"check_same_thread": False},
        )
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
        self.path.parent.mkdir(parents=True, exist_ok=True)
        SQLModel.metadata.create_all(self.engine, tables=list(self.tables))

    def dispose(self) -> None:
        self.engine.dispose()


def get_session() -> Generator[Session, None, None]:
    raise RuntimeError("Configure a service-specific database session dependency.")
