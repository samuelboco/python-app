import os
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pydantic import BaseModel

SECRET_KEY = os.getenv("SECRET_KEY")
if SECRET_KEY is None or len(SECRET_KEY) < 32:
    raise RuntimeError("SECRET_KEY must be configured with at least 32 characters.")

ALGORITHM = "HS256"
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")
CurrentToken = Annotated[str, Depends(oauth2_scheme)]


class AuthenticatedIdentity(BaseModel):
    id: int
    username: str


def unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired access token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_authenticated_identity(token: CurrentToken) -> AuthenticatedIdentity:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except InvalidTokenError:
        raise unauthorized() from None

    user_id = payload.get("uid")
    username = payload.get("sub")
    if (
        isinstance(user_id, bool)
        or not isinstance(user_id, int)
        or not isinstance(username, str)
    ):
        raise unauthorized()
    return AuthenticatedIdentity(id=user_id, username=username)


AuthenticatedUser = Annotated[
    AuthenticatedIdentity, Depends(get_authenticated_identity)
]
