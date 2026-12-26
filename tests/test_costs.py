import json
import re

import pytest

from bench import costs, guard, open_models, publish, report
from bench.paths import ROOT
from tests.test_publish import NAME, site  # noqa: F401
from tests.test_report import STEP, write

LEVEL = {"input_tokens": 10000.0, "cached_tokens": 8000.0, "output_tokens": 500.0}
LISTED = guard.load("open-models")
FINISHED = LISTED["finished"]["scores"]


def test_the_price_of_a_step():
    price = {"usd_per_million_input": 2, "usd_per_million_output": 10}
    assert costs.step_price(price, LEVEL) == pytest.approx(1000 * (0.02 + 0.005))
    price |= {"usd_per_million_cached": 0.1, "usd_per_million_cache_write": 2.5}
    assert costs.step_price(price, LEVEL) == pytest.approx(1000 * (0.005 + 0.0008 + 0.005))


def test_from_when_a_server_costs_less():
    server = {"monthly": 800, "capacity": 1_000_000}
    assert costs.turn(server, {"usd": 8}) == pytest.approx(100_000)
    assert costs.turn(server, {"usd": 0.8}) is None  # only as cheap as a server that is always busy


def test_a_run_without_agents_has_no_cost_for_a_step(results, site):  # noqa: F811
    write(results, NAME, [STEP])
    assert "No server has been tested with agents yet" in publish.build()[0].read_text()


def test_the_words_on_the_page_are_true_for_the_published_results():
    limits = guard.load("limits")
    saved = [(p.stem, json.loads(p.read_text())) for p in sorted((ROOT / "results").glob("*.json"))]
    columns = [(report.Column(r, [r], limits), slug) for slug, r in saved if "workloads" in r]
    best = costs.rented(columns)[0]
    offers = {o["model"]: o for o in costs.services(report.published(limits), best["level"], FINISHED)}
    small, strong = offers[LISTED["minimum"]], offers["Claude Sonnet 5.6"]
    assert best["usd"] < small["usd"] < 1.5 * best["usd"]  # "about the same"
    assert strong["usd"] > 10 * best["usd"]  # "far more"
    assert open_models.more(FINISHED, strong["model"], best["model"]) > 10
    assert offers[best["model"]]["usd"] < best["usd"]  # "costs less as a service"
    page = publish.cost_and_strength(columns, report.published(limits))
    assert "$" + "{" not in page
    assert "[[" not in page
    assert page.count('<li class="never">') == 1
    rows = re.findall(r"<li class=.*?</li>", page)
    sonnet = next(row for row in rows if "<span>Claude Sonnet 5.6<" in row)
    assert "With Qwen4 35B-A3B, users confirmed 16 fewer tasks out of 100 (<a href=" in sonnet
    assert f"Arena</a>, {LISTED['finished']['date']})" in sonnet
    assert "Renting is cheaper above 61,000 steps a month</b><small>5% of what the server can do" in sonnet
    assert any("users confirmed as many tasks (" in row for row in rows)
    assert any("users confirmed 1 more task out of 100" in row for row in rows)
    assert "Renting is never cheaper" in next(row for row in rows if 'class="never"' in row)


def test_no_name_covers_another():
    taken = [(91, 91, 109, 109), (96, 91, 114, 109)]
    spots = costs.place([(100, 100, ["First model"]), (105, 100, ["Second model"])], (400, 300), taken)
    assert spots[0][:2] != spots[1][:2]
