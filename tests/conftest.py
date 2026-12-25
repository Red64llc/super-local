import threading
from http.server import ThreadingHTTPServer

import pytest

from bench import __main__ as cli
from bench import guard, linux, providers, report, stack
from tests import mock_server

LIMITS = {"max_run_cost_usd": 5, "max_total_cost_usd": 8, "eur_to_usd": 1.1, "max_hours": 2}


@pytest.fixture(autouse=True)
def results(tmp_path, monkeypatch):
    """Keep every test away from the real results and spending record."""
    for module in (stack, cli, linux):
        monkeypatch.setattr(module, "RUNS", tmp_path / "runs")
    for module in (guard, report, cli):
        monkeypatch.setattr(module, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(cli, "load_dotenv", lambda path: None)  # never use real keys
    for provider in providers.ALL.values():
        for variable in provider.needs:
            monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(providers, "find_image", lambda image: None)  # no test needs the internet for this
    (tmp_path / "results").mkdir()
    return tmp_path / "results"


@pytest.fixture
def limits(monkeypatch):
    real = guard.load
    monkeypatch.setattr(guard, "load", lambda name: LIMITS if name == "limits" else real(name))
    return LIMITS


@pytest.fixture
def serve_http():
    """Serve a request handler on a free port. Returns its address."""
    servers = []

    def start(handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in servers:
        server.shutdown()


@pytest.fixture
def model_server(serve_http, monkeypatch):
    monkeypatch.setattr(mock_server.Handler, "requests", [])
    return serve_http(mock_server.Handler)


@pytest.fixture
def bench(monkeypatch):
    """Run the command line in this process. Returns its exit code."""

    def run(*arguments):
        monkeypatch.setattr("sys.argv", ["bench", *arguments])
        return cli.main() or 0

    return run
