"""Isolate concurrent Windows runs and avoid reusing another account's temp tree."""
from uuid import uuid4


def pytest_configure(config):
    if config.option.basetemp is None:
        config.option.basetemp = str(config.rootpath / "data" / "pytest" / uuid4().hex)
        (config.rootpath / "data" / "pytest").mkdir(parents=True, exist_ok=True)


import pytest


@pytest.fixture(autouse=True)
def isolate_desktop_warmup(monkeypatch):
    # Tests constructing a window should not build GPU engines or start Ollama.
    from desktop.workers import ModelWarmup
    monkeypatch.setattr(ModelWarmup, "run", lambda self: self.ready.emit("test"))
