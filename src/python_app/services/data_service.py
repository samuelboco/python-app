from ..data_science import router as pandas_router
from ..machine_learning_api import router as machine_learning_router
from ..service_factory import create_service_app
from ..web_scraping_api import router as web_scraping_router

app = create_service_app(
    "Data Service",
    [pandas_router, machine_learning_router, web_scraping_router],
)
