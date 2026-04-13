from src.app import create_app
from src.config import Settings
from src.models import Opportunity
from src.storage import InMemoryStorage


def test_smoke_imports_and_defaults() -> None:
    app = create_app()
    assert isinstance(app.settings, Settings)
    assert isinstance(app.storage, InMemoryStorage)
    app.storage.save_opportunity(Opportunity("o1", "m1", 0.7))
    assert len(app.storage.list_opportunities()) == 1
