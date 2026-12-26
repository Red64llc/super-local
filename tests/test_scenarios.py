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
    p = plan(found, "migrate-code", {"lines": 1000, "jobs": [each]})
    assert p["tokens"] == {"new": 7.2e6, "again": 36e6, "out": 360000}
    own = next(o for o in p["all"] if o["id"] == TESTED)
    assert own["hours"] == pytest.approx(1 + 1 + 1)
    assert own["cost"] == pytest.approx(3 * own["hourly"])
    assert own["days"] == pytest.approx(3 / 24)
    opus = next(o for o in p["all"] if o["model"] == "Claude Opus 5.6")
    assert opus["cost"] == pytest.approx(7.2 * 5 + 36 * 0.2 + 0.36 * 20)
    assert sum(opus["parts"].values()) == pytest.approx(opus["cost"])
    haiku = next(o for o in p["all"] if o["model"] == "Claude Haiku 5.5")
    assert haiku["cost"] == pytest.approx(7.2 * 0.625 + 36 * 0.05 + 0.36 * 2.5)  # the price for long prompts


def test_a_price_that_depends_on_the_length_of_a_request_is_a_range(pages):
    found = data(pages, "migrate-code")
    p = plan(found, "migrate-code", {"lines": 1000, "jobs": [{"new": 7200, "again": 36000, "out": 360}]})
    haiku = next(o for o in p["all"] if o["model"] == "Claude Haiku 5.5")
    assert haiku["least"] == pytest.approx(7.2 * 0.125 + 36 * 0.01 + 0.36 * 0.5)
    assert haiku["cost"] == pytest.approx(5 * haiku["least"])
    sonnet = next(o for o in p["all"] if o["model"] == "Claude Sonnet 5.6")
    assert sonnet["least"] == sonnet["cost"]


def conclusion(found, key, changes=None):
    if not shutil.which("node"):
        pytest.skip("needs Node.js")
    script = (
        "const Plan = require(process.argv[1]), [data, key, changes] = JSON.parse(require('fs').readFileSync(0));"
        "const s = data.scenarios[key];"
        "console.log(JSON.stringify(Plan.conclusion(data, s, { ...Plan.defaults(s), ...changes })));"
    )
    done = subprocess.run(
        ["node", "-e", script, publish.WEB / "plan.js"],
        input=json.dumps([found, key, changes or {}]), capture_output=True, text=True, check=True,
    )  # fmt: skip
    return json.loads(done.stdout)


def test_stay_until_the_server_is_busy_enough(pages):
    found = data(pages, "fix-tickets")
    few = conclusion(found, "fix-tickets", {"tickets": 100})
    assert few["verdict"] == "Stay"
    turn = int(re.search(r"from about ([\d,]+) tickets", few["why"])[1].replace(",", ""))
    assert conclusion(found, "fix-tickets", {"tickets": turn * 0.9})["verdict"] == "Stay"
    more = conclusion(found, "fix-tickets", {"tickets": turn * 1.1})
    assert more["own"]["cost"] < more["service"]["cost"]
    assert more["verdict"] == "Not proven yet"  # cheaper, but weaker, so never "Rent"
    assert conclusion(found, "fix-tickets", {"tickets": turn * 1.1, "need": "Mistral Large 4"})["verdict"] in (
        "Rent",
        "Stay",
    )


def test_the_same_model_as_a_service_stands_beside_the_rented_one(pages):
    alike = conclusion(data(pages, "migrate-code"), "migrate-code")["alike"]
    assert alike[0].startswith("Qwen3.8 27B at DeepInfra, $")
    assert conclusion(data(pages, "company-brain"), "company-brain")["alike"] == []  # it is the service already


def test_the_busiest_hour_decides_the_servers(pages):
    found = data(pages, "company-brain")
    # 2,000 questions a day, 400 in the busiest hour, each 8,200 / 2,000 + 500 / 50 = 14.1 seconds
    assert plan(found, "company-brain")["own"]["servers"] == 2


def test_the_answer_respects_the_country(pages):
    found = data(pages, "company-brain")
    p = plan(found, "company-brain")
    assert (p["pick"]["model"], p["pick"]["seller"]) == ("Qwen3.8 27B", "Scaleway")
    assert p["own"]["id"] == FRENCH
    assert p["cheap"] == next(o for o in p["all"] if o["country"] == "France")


def test_a_weak_model_is_never_called_strong(pages):
    found = data(pages, "fix-tickets")
    p = plan(found, "fix-tickets")
    assert p["pick"]["strong"]
    assert all(o["cost"] >= p["pick"]["cost"] for o in p["all"] if o["strong"])
    assert p["own"]["strong"] is False
    assert next(o for o in p["all"] if o["model"] == "gpt-oss-120b")["strong"] is None


@pytest.mark.parametrize("key", SCENARIOS)
def test_every_scenario_is_complete(pages, key):
    s = SCENARIOS[key]
    text = (pages / key / "index.html").read_text()
    shown = text.partition('id="data"')[0]
    assert "[[" not in shown
    assert "$" + "{" not in shown
    asked = [k for k, x in s["inputs"].items() if not x.get("more")]
    assert re.findall(r"\{(\w+)\}", s["sentence"]) == asked
    assert re.findall(r"\{(\w+)\}", s["row"]) == asked
    assert next(iter(s["inputs"])) == asked[0]  # the one that Plan.turn changes
    assert len(asked) == 1  # one question on the page, the rest is in the details
    assert f'name="{asked[0]}"' in shown
    assert set(re.findall(r"\{(\w+)\}", s["basis"])) <= set(s["inputs"])
    for job in s["jobs"]:
        assert set(job["times"]) <= set(s["inputs"])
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


def test_the_price_of_a_weaker_model_is_a_minimum():
    if not shutil.which("node"):
        pytest.skip("needs Node.js")
    script = (
        "const Plan = require(process.argv[1]), s = { period: 'job', unit: 'the job', extra: 'before repairs' };"
        "console.log(JSON.stringify([false, true].map((strong) => Plan.price({ cost: 2783, strong }, s))));"
    )
    done = subprocess.run(["node", "-e", script, publish.WEB / "plan.js"], capture_output=True, text=True, check=True)
    weak, strong = json.loads(done.stdout)
    assert weak == {"amount": "At least $2,800", "per": "for the job, before repairs"}
    assert strong == {"amount": "About $2,800", "per": "for the job"}


def test_the_same_model_at_the_same_company_reads_as_two_different_offers(pages):
    if not shutil.which("node"):
        pytest.skip("needs Node.js")
    script = (
        "const Plan = require(process.argv[1]), data = JSON.parse(require('fs').readFileSync(0));"
        "const s = data.scenarios['company-brain'], { pick, own } = Plan.options(data, s, Plan.defaults(s));"
        "console.log(JSON.stringify([pick, own].map((o) => [o.model, o.seller, Plan.name(o), Plan.price(o, s).per])));"
    )
    done = subprocess.run(
        ["node", "-e", script, publish.WEB / "plan.js"],
        input=json.dumps(data(pages, "company-brain")), capture_output=True, text=True, check=True,
    )  # fmt: skip
    service, server = json.loads(done.stdout)
    assert service[:2] == server[:2] == ["Qwen3.8 27B", "Scaleway"]
    assert "as a service" in service[2]
    assert "whole" in server[2]
    assert service[3].endswith("paid by use")
    assert server[3].endswith("paid day and night")
