"""The Docker supervisor can be tested without Linux privileges or a real NAS."""
import asyncio
import subprocess
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from cliplab_backend.web import container
from cliplab_backend.web.browser_client import PlatformBrowser
from cliplab_backend.web_main import create_app


def test_nas_identity_does_not_grant_root_or_copy_groups_to_browser():
    assert container.web_identity({}, [0]) == container.Identity(10001, 10001)
    env = {"PUID": "1028", "PGID": "100", "CLIPLAB_EXTRA_GID": "101"}
    assert container.web_identity(env, [0, 100, 101, 200]) == container.Identity(1028, 100, (101, 200))
    assert container.browser_identity(10001) == container.Identity(10001, 10001)
    for owner in [0, 10002, 1028]:
        assert container.browser_identity(owner) == container.Identity(10002, 10002)


@pytest.mark.parametrize("name, value", [
    ("PUID", "0"), ("PGID", "root"), ("PGID", "-1"), ("CLIPLAB_EXTRA_GID", "0"),
    ("PUID", "2147483648"), ("CLIPLAB_EXTRA_GID", "100,101"),
])
def test_invalid_identity_fails_before_starting_services(name, value):
    with pytest.raises(ValueError, match=name):
        container.web_identity({name: value}, [])


def test_browser_is_loopback_only_and_receives_no_nas_environment(monkeypatch):
    monkeypatch.setenv("CLIPLAB_EXTRA_GID", "100")
    monkeypatch.setenv("CLIPLAB_KEY_DIR", "/keys")
    popen = Mock()
    monkeypatch.setattr(subprocess, "Popen", popen)
    container.start(True, container.browser_identity(10002), True)
    command = popen.call_args.args[0]
    options = popen.call_args.kwargs
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert options["user"] == 10002 and options["extra_groups"] == ()
    assert not any(key.startswith("CLIPLAB_") for key in options["env"])
    container.start(False, container.Identity(1028, 100, (101,)), True)
    assert popen.call_args.kwargs["extra_groups"] == (101,)
    assert popen.call_args.kwargs["env"]["CLIPLAB_BROWSER"] == "1"


def test_supervisor_ends_with_either_worker_and_stops_queue_first(monkeypatch):
    signals = {}
    monkeypatch.setattr(container.signal, "signal", signals.__setitem__)
    monkeypatch.setattr(container.os, "getuid", lambda: 0, raising=False)
    monkeypatch.setattr(container.os, "getgroups", lambda: [], raising=False)
    monkeypatch.delenv("CLIPLAB_BROWSER", raising=False)
    monkeypatch.setattr(container, "Path", Mock())
    opener = Mock()
    opener.open.return_value = Mock()
    opener.open.return_value.__enter__ = lambda _: Mock(status=200)
    opener.open.return_value.__exit__ = lambda *_: None
    monkeypatch.setattr(container, "build_opener", lambda *_: opener)
    browser, web = Mock(), Mock()
    browser.poll.side_effect = [None, 1]
    web.poll.return_value = None
    start = Mock(side_effect=[browser, web])
    stop = Mock()
    monkeypatch.setattr(container, "start", start)
    monkeypatch.setattr(container, "stop", stop)
    assert container.main() == 1
    assert [call.args[0] for call in start.call_args_list] == [True, False]
    assert [call.args[0] for call in stop.call_args_list] == [web, browser]


def test_old_two_service_compose_does_not_start_another_browser(monkeypatch):
    monkeypatch.setattr(container.signal, "signal", lambda *_: None)
    monkeypatch.setattr(container.os, "getuid", lambda: 10001, raising=False)
    monkeypatch.setenv("CLIPLAB_BROWSER", "1")
    launch = Mock()
    monkeypatch.setattr(container, "start", launch)
    assert container.main() == 1
    launch.assert_called_once_with(False, None, False)


def test_embedded_browser_health(monkeypatch, tmp_path):
    monkeypatch.setenv("CLIPLAB_BROWSER", "1")
    monkeypatch.setenv("CLIPLAB_EMBEDDED_BROWSER", "1")
    monkeypatch.delenv("CLIPLAB_REQUIRE_MOUNTS", raising=False)
    get = AsyncMock(side_effect=[httpx.Response(200), httpx.ConnectError("closed")])
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    app = create_app(data=tmp_path / "db", keys=tmp_path / "keys",
                     downloads=tmp_path / "files", start_worker=False)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/health").status_code == 503
    monkeypatch.delenv("CLIPLAB_EMBEDDED_BROWSER")
    assert asyncio.run(PlatformBrowser().ready())
    assert get.await_count == 2
