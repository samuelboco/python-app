import os

from ..database import ServiceDatabase, get_auth_session
from ..service_factory import create_service_app
from ..users import User, router

database = ServiceDatabase(
    os.getenv("AUTH_DATABASE_URL")
    or os.getenv("AUTH_DATABASE_PATH", "data/auth.db"),
    tables=[User.__table__],
)
app = create_service_app(
    "Authentication Service",
    [router],
    database,
    session_dependency=get_auth_session,
)
