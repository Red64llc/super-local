import re

import pytest

from bench import guard, open_models, publish
from tests.test_publish import site  # noqa: F401
from tests.test_report import STEP, write

LISTED, STRENGTH = guard.load("open-models"), guard.load("strength")
SCORES = STRENGTH["scores"]["agents"]


def row(text, model):
    return next(r for r in re.findall(r"<tr>.*?</tr>", text) if f">{model}</a>" in r)


def test_every_listed_model_passes_and_has_its_facts():
    found, chat = open_models.close(LISTED, STRENGTH)
    assert set(found) | set(chat) == set(LISTED["models"])
    makers = {m["name"]: m["maker"] for m in guard.load("models").values()}
    for name, m in LISTED["models"].items():
        assert m["source"].startswith("https://")
        assert m["read_on"]
        assert m["maker"] == makers.get(name, m["maker"])
        assert ("gpu" in m) == ("server_source" in m)


def test_words_say_no_more_than_the_scores():
    scores = {k: dict(zip(("low", "score", "high"), v, strict=True)) for k, v in {
        "small": (10, 12, 14), "big": (30, 32, 34), "near": (13, 15, 17), "between": (20, 22, 24), "top": (31, 33, 35),
        "under": (5, 7, 9),
    }.items()}  # fmt: skip
    frontier = ["small", "big"]
    assert not open_models.at_least(scores, "under", "small")
    assert not open_models.at_least(scores, "no score", "small")
    assert open_models.beside(scores, scores, "near", "small", frontier) == "About as strong as small"
    assert open_models.beside(scores, scores, "between", "small", frontier) == "Stronger than small, weaker than big"
    assert open_models.beside(scores, scores, "top", "small", frontier) == "Stronger than small"


def test_the_chart_counts_tasks_from_the_model_we_compare_with(results, site):  # noqa: F811
    finished = LISTED["finished"]["scores"]
    shown = [*open_models.close(LISTED, STRENGTH)[0], *LISTED["frontier"], *LISTED["weaker"]]
    assert set(shown) <= set(finished)
    assert open_models.more(finished, "Claude Opus 5.6", "Claude Haiku 5.5") == 20  # 0.209 - 0.012
    text = publish.build()[0].parent.joinpath("open-models", "index.html").read_text()
    chart = re.search(r'<ul class="ranges".*?</ul>', text, re.DOTALL)[0]
    assert [re.search(r"<b>(.+?)</b></li>", li)[1] for li in re.findall(r"<li.*?</li>", chart) if "Haiku" in li] == [
        "0"
    ]
    assert re.findall(r'<b style="left:[\d.]+%">(.+?)</b>', chart) == ["\u221220", "\u221210", "0", "+10", "+20", "+30"]


def test_the_page_would_need_new_words_if_an_open_model_reached_sonnet():
    found, _ = open_models.close(LISTED, STRENGTH)
    assert max(SCORES[name]["high"] for name in found) < SCORES["Claude Sonnet 5.6"]["low"]


def test_the_page(results, site):  # noqa: F811
    write(results, "us-l40s-qwen4-llamacpp-4bit", [STEP])
    first = publish.build()[0]
    text = (first.parent / "open-models" / "index.html").read_text()
    assert "$" + "{" not in text
    assert 'href="../us-l40s-qwen4-llamacpp-4bit-1/index.html">Tested</a>' in row(text, "Qwen4 35B-A3B")
    assert "1 GPU: L40S, 48 GB" in row(text, "Qwen4 35B-A3B")
    assert "Ready to test" in row(text, "Gemma 4 31B")
    large = row(text, "Mistral 5 Flash")
    assert "2 GPUs: B200, 360 GB" in large
    assert "$27" in large
    assert "Over our limit of $9.50" in large
    assert "<td>unknown</td>" in row(text, "Mistral Large 4")
    assert "No score for agent work yet" in row(text, "Gemma 4 31B")
    for linking in (first, first.parent / "compare" / "index.html"):
        assert "open-models/index.html" in linking.read_text()


def test_our_limit_decides_what_is_too_expensive():
    limits = guard.load("limits")
    cost = open_models.one_test("Mistral 5 Nano", [], LISTED, limits)["cost"]
    assert cost == pytest.approx(2.89 * 1.5)
