import pytest


@pytest.fixture(autouse=True)
def _clean(side_effect_cleanup):
    yield
