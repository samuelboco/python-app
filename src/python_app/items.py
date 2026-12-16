from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import Field as PydanticField
from sqlalchemy import Engine, inspect, text
from sqlmodel import Field, Session, SQLModel, select

from .database import get_items_session

router = APIRouter(tags=["CRUD Operations"])


class Item(SQLModel, table=True):
    __tablename__ = "items"

    id: int | None = Field(default=None, primary_key=True)
    title: str = Field(max_length=200)
    description: str = Field(default="", max_length=2000)


class ItemCreate(SQLModel):
    title: str = PydanticField(min_length=1, max_length=200)
    description: str = PydanticField(default="", max_length=2000)


class ItemUpdate(SQLModel):
    title: str | None = PydanticField(default=None, min_length=1, max_length=200)
    description: str | None = PydanticField(default=None, max_length=2000)


class ItemResponse(SQLModel):
    id: int
    title: str
    description: str


DatabaseSession = Annotated[Session, Depends(get_items_session)]


def migrate_legacy_item_owner(engine: Engine) -> None:
    inspector = inspect(engine)
    if not inspector.has_table("items"):
        return
    columns = {column["name"] for column in inspector.get_columns("items")}
    if "user_id" not in columns:
        return

    with engine.begin() as connection:
        if engine.dialect.name == "sqlite":
            connection.execute(text("DROP INDEX IF EXISTS ix_items_user_id"))
        connection.execute(text("ALTER TABLE items DROP COLUMN user_id"))


@router.post("/items", response_model=ItemResponse, status_code=status.HTTP_201_CREATED)
def create_item(
    item: ItemCreate,
    session: DatabaseSession,
) -> ItemResponse:
    database_item = Item(
        title=item.title,
        description=item.description,
    )
    session.add(database_item)
    session.commit()
    session.refresh(database_item)
    if database_item.id is None:
        raise RuntimeError("The database did not assign an ID to the new item.")
    return ItemResponse(
        id=database_item.id,
        title=database_item.title,
        description=database_item.description,
    )


@router.get("/items", response_model=list[ItemResponse])
def list_items(session: DatabaseSession) -> list[ItemResponse]:
    items = session.exec(select(Item).order_by(Item.id)).all()
    responses: list[ItemResponse] = []
    for item in items:
        if item.id is None:
            raise RuntimeError("The database returned an item without an ID.")
        responses.append(
            ItemResponse(id=item.id, title=item.title, description=item.description)
        )
    return responses


def get_item(item_id: int, session: DatabaseSession) -> Item:
    item = session.get(Item, item_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Item not found",
        )
    return item


@router.put("/items/{item_id}", response_model=ItemResponse)
@router.patch("/items/{item_id}", response_model=ItemResponse)
def update_item(
    item_id: int,
    item: ItemUpdate,
    session: DatabaseSession,
) -> ItemResponse:
    database_item = get_item(item_id, session)
    if item.title is not None:
        database_item.title = item.title
    if item.description is not None:
        database_item.description = item.description

    session.add(database_item)
    session.commit()
    session.refresh(database_item)
    return ItemResponse(
        id=item_id,
        title=database_item.title,
        description=database_item.description,
    )


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(
    item_id: int,
    session: DatabaseSession,
) -> None:
    database_item = get_item(item_id, session)
    session.delete(database_item)
    session.commit()
