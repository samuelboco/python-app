from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pwdlib import PasswordHash
from pydantic import Field as PydanticField
from sqlalchemy import Column, Index, String, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, select

from .database import get_auth_session
from .security import ALGORITHM, AuthenticatedUser, SECRET_KEY, unauthorized

ACCESS_TOKEN_EXPIRE_MINUTES = 30

password_hash = PasswordHash.recommended()
router = APIRouter(tags=["User"])


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(sa_column=Column(String(50), nullable=False))
    password_hash: str


Index("uq_users_username_lower", func.lower(User.username), unique=True)


class UserCreate(SQLModel):
    username: str = PydanticField(
        min_length=3, max_length=50, pattern=r"^[a-zA-Z0-9_.-]+$"
    )
    password: str = PydanticField(min_length=8, max_length=128)


class UserResponse(SQLModel):
    id: int
    username: str


class TokenResponse(SQLModel):
    access_token: str
    token_type: str


DatabaseSession = Annotated[Session, Depends(get_auth_session)]


def create_access_token(username: str, user_id: int) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    return jwt.encode(
        {"sub": username, "uid": user_id, "exp": expires_at},
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


@router.post("/auth/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register_user(user: UserCreate, session: DatabaseSession) -> UserResponse:
    database_user = User(
        username=user.username,
        password_hash=password_hash.hash(user.password),
    )
    session.add(database_user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username is already registered",
        ) from None

    session.refresh(database_user)
    if database_user.id is None:
        raise RuntimeError("The database did not assign an ID to the new user.")
    return UserResponse(id=database_user.id, username=database_user.username)


@router.post("/auth/token", response_model=TokenResponse)
def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: DatabaseSession,
) -> TokenResponse:
    user = session.exec(
        select(User).where(func.lower(User.username) == form_data.username.lower())
    ).first()
    if user is None or not password_hash.verify(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.id is None:
        raise RuntimeError("The database returned a user without an ID.")
    return TokenResponse(
        access_token=create_access_token(user.username, user.id),
        token_type="bearer",
    )


@router.get("/users/me", response_model=UserResponse)
def read_current_user(
    user: AuthenticatedUser, session: DatabaseSession
) -> UserResponse:
    database_user = session.exec(
        select(User).where(User.id == user.id, User.username == user.username)
    ).first()
    if database_user is None or database_user.id is None:
        raise unauthorized()
    return UserResponse(id=database_user.id, username=database_user.username)
