import json

import pytest

from bench import guard, publish, strength
from tests.test_publish import NAME, numbers, site  # noqa: F401
from tests.test_report import STEP, write


def test_a_share_of_votes_follows_the_gap():
    assert strength.share(1500, 1500) == 0.5
    assert strength.share(1900, 1500) == pytest.approx(10 / 11)
    assert strength.share(1500, 1900) + strength.share(1900, 1500) == pytest.approx(1)


def test_cost_for_strength_needs_votes_and_a_score():
    data = guard.load("strength")
    shown = strength.of(data, "Qwen3.8 27B", 806)
    assert shown["web"]["price"] == "$45 per vote"
    assert shown["web"]["text"] == "18 of 100 votes"
    assert shown["web"]["note"] == "against Claude Opus 5.6"
    assert strength.of(data, "Claude Sonnet 5.6")["chat"]["note"] == "a tie with Claude Opus 5.6"
    assert shown["general"]["note"].startswith("Claude Opus 5.6 has 1")  # no votes, so its score is the comparison
    assert shown["general"]["worth"] is None  # its zero is arbitrary
    assert shown["french"]["worth"] is None  # the model we compare with has no score there
    assert strength.of(data, data["against"], 1400)["web"]["worth"] == pytest.approx(28)
    assert {s["text"] for s in strength.of(data, "Nobody's model", 1).values()} == {"no score yet"}


def test_every_score_has_what_a_reader_needs():
    data = guard.load("strength")
    for domain, scores in data["scores"].items():
        assert domain in data["domains"]
        for model, s in scores.items():
            assert model in data["models"]
            assert s["low"] <= s["score"] <= s["high"]
            assert s["date"]
            assert s["as"]


def test_the_page_offers_levels_and_credits_the_sources(results, site):  # noqa: F811
    write(results, NAME, [STEP])
    write(results, "us-3090-qwen4-llamacpp-4bit", [STEP])
    text = publish.build()[0].read_text()
    found = numbers(text)
    web = [score for _, score in found["levels"]["web"]]
    assert web == sorted(web, reverse=True)
    assert found["strengths"]["us-3090-qwen4-llamacpp-4bit-1"]["chat"]["high"] is None
    assert text.count("https://creativecommons.org/licenses/by/4.0/") == 2
    assert "We don't test strength ourselves." in text
    assert "Claude Opus 5.6 costs $1,400 ÷ 50 votes = $28 per vote." in text
    assert '<th class="name">gpt-oss-120b<small></small></th><td>Amazon Bedrock, Sydney</td>' in text
    assert "you, on a rented Runpod RTX 3090" in text
    assert text.count('<tr data-setup="us-3090-qwen4-llamacpp-4bit-1">') == 2  # also beside the hosted services


# ---- download ----

EPOCH = "Model,Display name,eci,eci_ci_low,eci_ci_high\nx,Known,150,,\ny,Ours,140.04,138,142\n"


@pytest.fixture
def small(tmp_path, monkeypatch):
    data = {
        "against": "Known",
        "sources": {"epoch": {"data": "https://epoch"}, "arena": {"data": "https://arena?split=latest"}},
        "domains": {
            "chat": {"name": "Chat", "source": "arena", "table": "text", "category": "overall", "votes": True},
            "general": {"name": "General", "source": "epoch", "votes": False},
        },
        "models": {"Known": {"epoch": "Known", "arena": "Known"}, "Ours": {"epoch": "Ours", "arena": "Ours"}},
        "scores": {
            "chat": {"Known": {"score": 1500.0}, "Ours": {"score": 1.0}},
            "general": {"Known": {"score": 150.0}},
        },
    }
    monkeypatch.setattr(guard, "CONFIG", tmp_path)
    strength.save(data)
    (tmp_path / "workloads.json").write_text("{}")  # the command line reads it to list its options
    return tmp_path / "strength.json"


def row(name, rating, votes, category="overall"):
    names = {"rating": rating, "rating_lower": rating - 5, "rating_upper": rating + 5, "vote_count": votes}
    return names | {"model_name": name, "category": category, "leaderboard_publish_date": "2026-12-24"}


def serve(monkeypatch, rows, total=None):
    def get(url):
        if url == "https://epoch":
            return EPOCH
        start = int(url.partition("offset=")[2].partition("&")[0])
        page = rows[start : start + strength.PAGE]
        return json.dumps({"num_rows_total": total or len(rows), "rows": [{"row": r} for r in page]})

    monkeypatch.setattr(strength, "get", get)


def test_refresh_takes_the_entry_with_the_most_votes(small, monkeypatch):
    others = [row(f"Other {i}", 1000, 9) for i in range(150)]  # more than one answer holds
    ours = [row("Ours (High)", 1450, 10), row("Ours (Max)", 1440, 900), row("Ours", 1700, 9999, "french")]
    serve(monkeypatch, [row("Known", 1500, 5), *others, *ours])
    changes = strength.refresh("2026-12-25")
    saved = json.loads(small.read_text())["scores"]
    assert saved["chat"]["Ours"]["as"] == "Ours (Max)"
    assert saved["chat"]["Ours"]["score"] == 1440
    assert saved["general"]["Known"]["low"] == 150  # a fixed point of the scale has no margin
    assert changes == ["Chat, Ours: 1.0 -> 1440", "General, Ours: no score -> 140.0"]


@pytest.mark.parametrize(
    ("rows", "total", "why"),
    [([row("Known", 1500, 5)], 7, "1 of 7 rows"), ([row("Ours", 1500, 5)], None, "Known has no score any more")],
)
def test_refresh_changes_nothing_when_something_is_missing(small, monkeypatch, rows, total, why):
    before = small.read_text()
    serve(monkeypatch, rows, total)
    with pytest.raises(RuntimeError, match=why):
        strength.refresh("2026-12-25")
    assert small.read_text() == before


def test_scores_command(small, monkeypatch, bench, capsys):
    serve(monkeypatch, [row("Known", 1500, 5), row("Ours", 1, 5)])
    assert bench("scores") == 0
    assert "General, Ours: no score -> 140.0" in capsys.readouterr().out
