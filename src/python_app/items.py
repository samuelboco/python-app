from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import Field as PydanticField
from sqlmodel import Field, Session, SQLModel, select

from .database import get_session
from .security import AuthenticatedUser

router = APIRouter()


class Item(SQLModel, table=True):
    __tablename__ = "items"

    id: int | None = Field(default=None, primary_key=True)
    title: str = Field(max_length=200)
    description: str = Field(default="", max_length=2000)
    user_id: int = Field(index=True)


class ItemCreate(SQLModel):
    title: str = PydanticField(min_length=1, max_length=200)
    description: str = PydanticField(default="", max_length=2000)


class ItemResponse(SQLModel):
    id: int
    title: str
    description: str


DatabaseSession = Annotated[Session, Depends(get_session)]


@router.post("/items", response_model=ItemResponse, status_code=status.HTTP_201_CREATED)
def create_item(
    item: ItemCreate,
    user: AuthenticatedUser,
    session: DatabaseSession,
) -> ItemResponse:
    database_item = Item(
        title=item.title,
        description=item.description,
        user_id=user.id,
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
def list_items(user: AuthenticatedUser, session: DatabaseSession) -> list[ItemResponse]:
    items = session.exec(
        select(Item).where(Item.user_id == user.id).order_by(Item.id)
    ).all()
    responses: list[ItemResponse] = []
    for item in items:
        if item.id is None:
            raise RuntimeError("The database returned an item without an ID.")
        responses.append(
            ItemResponse(id=item.id, title=item.title, description=item.description)
        )
    return responses
