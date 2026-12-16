from contextlib import asynccontextmanager

import pytest
from app.config import get_settings
from app.main import app


@asynccontextmanager
async def _test_lifespan(_app):
    """Keep tests independent from application startup side effects."""
    yield


app.router.lifespan_context = _test_lifespan

@pytest.fixture(autouse=True)
def disable_local_mode_in_tests():
    settings = get_settings()
    original_local_mode = settings.local_mode
    settings.local_mode = False
    yield
    settings.local_mode = original_local_mode
