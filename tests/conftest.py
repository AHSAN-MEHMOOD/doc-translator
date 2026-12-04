import pytest


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch):
    """The engine waits between retry rounds after provider errors; tests must not."""
    import doctranslate.translate.engine as engine

    monkeypatch.setattr(engine.time, "sleep", lambda seconds: None)
