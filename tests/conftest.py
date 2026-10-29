import pytest

from app import apple, main


@pytest.fixture(autouse=True)
def _isolate_state(monkeypatch):
    apple.clear_cache()
    main._results.clear()
    monkeypatch.setattr(apple, "BACKOFF_S", (0.0, 0.0, 0.0))
    yield
    apple.clear_cache()
    main._results.clear()
