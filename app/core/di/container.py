from dishka import AsyncContainer, Provider, make_async_container

from app.core.config import Settings
from app.core.di.providers import InfrastructureProvider
from app.domains.accounts.providers import AccountProvider
from app.domains.catalog.providers import CatalogProvider
from app.domains.exclusions.providers import ExclusionProvider
from app.domains.health.providers import HealthProvider
from app.domains.history.providers import HistoryProvider
from app.domains.invention.providers import InventionProvider

# from app.domains.local_supply.providers import LocalSupplyProvider
from app.domains.manufacturing.providers import ManufacturingProvider
from app.domains.market.providers import MarketProvider
from app.domains.notifications.providers import NotificationProvider
from app.domains.production.providers import ProductionProvider
from app.domains.profiles.providers import ProfileProvider
from app.domains.trading.providers import TradingProvider


def create_container(settings: Settings, *extra_providers: Provider) -> AsyncContainer:
    """Builds the application container. Each new domain registers its provider here."""
    return make_async_container(
        InfrastructureProvider(),
        CatalogProvider(),
        MarketProvider(),
        HistoryProvider(),
        ManufacturingProvider(),
        InventionProvider(),
        ProfileProvider(),
        HealthProvider(),
        AccountProvider(),
        NotificationProvider(),
        ProductionProvider(),
        TradingProvider(),
        # LocalSupplyProvider(),  # FW supply prototype disabled pending redesign.
        ExclusionProvider(),
        *extra_providers,
        context={Settings: settings},
    )
