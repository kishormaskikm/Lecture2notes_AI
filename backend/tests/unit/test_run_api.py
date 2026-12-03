from __future__ import annotations

import signal
from types import SimpleNamespace

import pytest

from scripts import run_api


def test_main_starts_server_without_reload(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = SimpleNamespace(
        api_host="127.0.0.1",
        api_port=8000,
        log_level="INFO",
        is_development=True,
    )
    config_args: dict[str, object] = {}
    server_args: dict[str, object] = {}

    class FakeServer:
        def __init__(self, config: object) -> None:
            server_args["config"] = config

        def run(self) -> None:
            server_args["ran"] = True

    monkeypatch.setattr(run_api, "get_settings", lambda: settings)
    monkeypatch.setattr(
        run_api.uvicorn,
        "Config",
        lambda app, **kwargs: config_args.update(app=app, **kwargs) or object(),
    )
    monkeypatch.setattr(run_api, "_SynthesisAwareServer", FakeServer)

    run_api.main()

    assert config_args["app"] == "app.main:app"
    assert config_args["reload"] is False
    assert server_args["ran"] is True


def test_interrupts_are_deferred_until_synthesis_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = run_api._SynthesisAwareServer(uvicorn_config_for_test())
    monkeypatch.setattr(run_api, "_phase11_synthesis_is_active", lambda: True)

    server.handle_exit(signal.SIGINT, None)
    server.handle_exit(signal.SIGINT, None)

    assert server.should_exit is False
    assert server._captured_signals == []
    assert server.force_exit is False


def test_interrupt_shuts_down_server_when_synthesis_is_idle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = run_api._SynthesisAwareServer(uvicorn_config_for_test())
    monkeypatch.setattr(run_api, "_phase11_synthesis_is_active", lambda: False)

    server.handle_exit(signal.SIGINT, None)
    assert server.should_exit is True
    assert server.force_exit is False

    server.handle_exit(signal.SIGINT, None)
    assert server.force_exit is True
    assert server._captured_signals == [signal.SIGINT, signal.SIGINT]


def uvicorn_config_for_test() -> run_api.uvicorn.Config:
    return run_api.uvicorn.Config("app.main:app")
