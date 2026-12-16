import os

from ..database import ServiceDatabase, get_items_session
from ..items import Item, migrate_legacy_item_owner, router
from ..service_factory import create_service_app

database = ServiceDatabase(
    os.getenv("ITEMS_DATABASE_URL")
    or os.getenv("ITEMS_DATABASE_PATH", "data/items.db"),
    tables=[Item.__table__],
)
app = create_service_app(
    "Items Service",
    [router],
    database,
    session_dependency=get_items_session,
    database_initializer=lambda: migrate_legacy_item_owner(database.engine),
)
