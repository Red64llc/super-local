import json
import re
import shutil
import subprocess

import pytest

from bench import guard, publish, report, scenarios
from tests.test_publish import numbers
from tests.test_report import STEP

TESTED, FRENCH = "us-l40s-qwen3.8-llamacpp-8bit", "fr-l40s-qwen3.8-vllm-8bit"
SCENARIOS = guard.load("scenarios")["scenarios"]


@pytest.fixture
def pages(results, tmp_path, monkeypatch):
    """The site built from one result: reads 2,000 tokens a second, 10,000 when it remembers them, and writes 100."""
    monkeypatch.setattr(publish, "SITE", tmp_path / "site")
    document = STEP | {"input_tokens": 8000.0, "first_token_s_p50": 4.0}
    chat = [STEP | {"requests_per_s": 0.1}, STEP | {"users": 2, "requests_per_s": 0.2, "within_limits": 0.5}]
    result = {
        "config": TESTED, "date": "2026-01-01", "started": 1, "run": "r", "run_cost_usd": 1.5, "location": "US-TX-3",
        "engine_version": "1", "machine_ready_s": 60, "model_start_s": 540, "round_trip_ms": 20, "facts": {},
        "workloads": {"chat": chat, "document": [document], "document-again": [document | {"first_token_s_p50": 0.8}]},
    }  # fmt: skip
    (results / f"{TESTED}-1.json").write_text(json.dumps(result))
    publish.build()
    return tmp_path / "site"


def data(pages, key):
    return numbers((pages / key / "index.html").read_text())


def plan(found, key, changes=None):
    """Run the page's own sums, without a browser."""
    if not shutil.which("node"):
        pytest.skip("needs Node.js")
    script = (
        "const Plan = require(process.argv[1]), [data, key, changes] = JSON.parse(require('fs').readFileSync(0));"
        "const s = data.scenarios[key], v = { ...Plan.defaults(s), ...changes };"
        "console.log(JSON.stringify({ tokens: Plan.tokens(s, v), ...Plan.options(data, s, v) }));"
    )
    done = subprocess.run(
        ["node", "-e", script, publish.WEB / "plan.js"],
        input=json.dumps([found, key, changes or {}]), capture_output=True, text=True, check=True,
    )  # fmt: skip
    return json.loads(done.stdout)


def test_speeds_come_from_the_result(pages):
    own = {o["id"]: o for o in data(pages, "company-brain")["options"] if o["kind"] == "own"}
    assert set(own) == {TESTED, FRENCH}  # not the other engine at the same provider
    speed = own[TESTED]["speed"]
    assert (speed["read"], speed["again"], speed["write"], speed["write_waiting"]) == (2000, 10000, 100, 50)
    assert own[TESTED]["tested"]
    assert not own[FRENCH]["tested"]


def test_a_result_without_the_long_document_has_no_speed():
    assert scenarios.speeds(type("C", (), {"best": STEP, "result": {"workloads": {"chat": [STEP]}}})) is None


def test_the_sums(pages):
    found = data(pages, "migrate-code")
    each = {"new": 7200, "again": 36000, "out": 360}
    p = plan(found, "migrate-code", {"lines": 1000, "months": 1, "jobs": [each]})
    assert p["tokens"] == {"new": 7.2e6, "again": 36e6, "out": 360000}
    own = next(o for o in p["all"] if o["id"] == TESTED)
    assert own["hours"] == pytest.approx(1 + 1 + 1)
    assert own["cost"] == pytest.approx(3 * own["hourly"])
    assert (
        plan(found, "migrate-code", {"lines": 1000000, "months": 1, "jobs": [each]})["own"]["servers"] == 5
    )  # 3,000 h
    opus = next(o for o in p["all"] if o["model"] == "Claude Opus 5.6")
    assert opus["cost"] == pytest.approx(7.2 * 5 + 36 * 0.2 + 0.36 * 20)
    haiku = next(o for o in p["all"] if o["model"] == "Claude Haiku 5.5")
    assert haiku["cost"] == pytest.approx(7.2 * 0.625 + 36 * 0.05 + 0.36 * 2.5)  # the price for long prompts


def test_the_busiest_hour_decides_the_servers(pages):
    found = data(pages, "company-brain")
    # 2,000 questions a day, 400 in the busiest hour, each 8,200 / 2,000 + 500 / 50 = 14.1 seconds
    assert plan(found, "company-brain")["own"]["servers"] == 2


def test_the_answer_respects_the_country_and_who_may_run_it(pages):
    found = data(pages, "company-brain")
    p = plan(found, "company-brain")
    assert (p["pick"]["model"], p["pick"]["seller"]) == ("Qwen3.8 27B", "Scaleway")
    assert plan(found, "company-brain", {"leave": "no"})["pick"]["id"] == FRENCH


def test_a_weak_model_is_never_called_strong(pages):
    found = data(pages, "fix-tickets")
    p = plan(found, "fix-tickets")
    assert p["pick"]["strong"]
    assert all(o["cost"] >= p["pick"]["cost"] for o in p["all"] if o["strong"])
    assert plan(found, "fix-tickets", {"leave": "no"})["pick"]["strong"] is False
    assert next(o for o in p["all"] if o["model"] == "gpt-oss-120b")["strong"] is None


@pytest.mark.parametrize("key", SCENARIOS)
def test_every_scenario_is_complete(pages, key):
    s = SCENARIOS[key]
    text = (pages / key / "index.html").read_text()
    shown = text.partition('id="data"')[0]
    assert "[[" not in shown
    assert "$" + "{" not in shown
    names = {*s["inputs"], *s["choices"], "leave"}
    assert set(re.findall(r"\{(\w+)\}", s["sentence"])) == names - {k for k, x in s["inputs"].items() if x.get("more")}
    for name in names:
        assert f'name="{name}"' in text or s["inputs"][name]["more"]
    for job in s["jobs"]:
        assert set(job["times"]) <= set(s["inputs"])
        assert not job.get("by") or set(job["tokens"]) == set(job["why"]) == set(s["choices"][job["by"]]["options"])
    assert s["need"] in [name for name, _ in data(pages, key)["levels"][s["domain"]]]
    assert f'href="{key}/index.html"' in (pages / "index.html").read_text()


def test_prices_in_euros_become_dollars():
    price = next(p for p in report.published({"eur_to_usd": 2})["prices"] if p["model"] == "Qwen3.8 27B at Scaleway")
    assert price["usd_per_million_input"] == 2 * price["eur_per_million_input"]


def test_a_site_without_results_still_answers(results, tmp_path, monkeypatch):
    monkeypatch.setattr(publish, "SITE", tmp_path / "site")
    publish.build()
    p = plan(data(tmp_path / "site", "migrate-code"), "migrate-code")
    assert p["pick"]["kind"] == "hosted"
    assert "own" not in p
