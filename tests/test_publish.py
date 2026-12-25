import io
import json
import re
import subprocess
from types import SimpleNamespace

import pytest
from rich.console import Console

from bench import go, guard, load, publish, report
from tests.test_report import STEP, write

NAME = "us-l40s-qwen3.8-vllm-8bit"


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(publish, "SITE", tmp_path / "site")
    return tmp_path / "site"


def page(slug=f"{NAME}-1", **options):
    return publish.build(**options)[1][slug].read_text()


def comparison():
    return (publish.build()[0].parent / "compare" / "index.html").read_text()


def numbers(text):
    return json.loads(re.search(r'id="data">(.*?)</script>', text, re.DOTALL)[1])


def test_the_page_says_what_the_result_says(results, site):
    slow = STEP | {"users": 4, "within_limits": 0.5, "per_token_s_p95": 0.12}
    write(results, NAME, [STEP, STEP | {"users": 2, "requests_per_s": 0.2}, slow])
    text = page()
    assert "Qwen3.8 27B in 8-bit on a rented L40S keeps 2 chats going at once" in text
    assert "At 4, the words come out too slowly." in text
    found = numbers(text)
    assert [(x["users"], x["within"]) for x in found["levels"]] == [(1, 1.0), (2, 1.0), (4, 0.5)]
    assert found["capacity"] == pytest.approx(0.2 * 3600 * 730)
    cheaper = {h["name"]: h["from"] for h in found["hosted"]}
    assert cheaper["Claude Opus 5.6"] == "from 57,657"  # the same as in the report
    assert cheaper["The same model at DeepInfra"] == "never"
    assert "The same model at Amazon Bedrock" not in cheaper


@pytest.mark.parametrize(
    ("step", "why"),
    [
        ({"first_token_s_p95": 4.0}, "people wait too long for the first word"),
        ({"failed": 3}, "3 of 20 requests failed"),
        ({}, "too many replies are over our limits"),
    ],
)
def test_why_a_crowd_was_too_large(results, site, step, why):
    write(results, NAME, [STEP, STEP | {"users": 2, "within_limits": 0.5} | step])
    assert f"At 2, {why}." in page()


def test_runs_without_a_good_crowd_still_have_a_page(results, site):
    write(results, NAME, [], started=1)
    write(results, NAME, [STEP | {"within_limits": 0.0}], started=2)
    write(results, NAME, [STEP | {"users": 64}], started=3)
    pages = publish.build()[1]
    assert "This run stopped before the load test" in pages[f"{NAME}-1"].read_text()
    assert "is too slow, even for one" in pages[f"{NAME}-2"].read_text()
    assert "It may handle more." in pages[f"{NAME}-3"].read_text()


@pytest.mark.parametrize("name", [p.stem for p in guard.CONFIGS.glob("*.json")])
def test_every_configuration_has_a_page(results, site, name):
    write(results, name, [STEP])
    assert "$" + "{" not in page(f"{name}-1")


def test_comparison_shows_the_newest_and_links_the_rest(results, site):
    write(results, NAME, [STEP], started=1)
    write(results, NAME, [STEP], started=2)
    text = comparison()
    cards, _, earlier = text.partition("Earlier runs")
    assert f"{NAME}-2/index.html" in cards
    assert f"{NAME}-1/index.html" not in cards
    assert f"{NAME}-1/index.html" in earlier
    assert f"1 of {len(list(guard.CONFIGS.glob('*.json')))} setups tested so far" in text


def test_comparison_without_results(results, site):
    assert "Nothing has been tested yet" in comparison()


def test_text_in_a_result_cannot_become_part_of_the_page(results, site):
    write(results, NAME, [STEP], location="</script><script>alert(1)</script>")
    assert "<script>alert(1)" not in page()


def test_every_label_that_needs_it_is_explained(results, site):
    write(results, NAME, [STEP])
    text = page()
    known = publish.words()
    for label in [k for p in guard.load("providers").values() for k in p["security"]]:
        assert label in known
    for word in ("reply", "crowd", "token", "month", "even", "GPU server", "complexity"):
        assert f'data-info="{publish.e(known[word])}"' in text
    assert "[[" not in text
    assert set(numbers(text)["words"]) <= set(known)


def test_the_explanations_use_the_real_limits():
    known = publish.words()
    assert f"within {load.FIRST_TOKEN_S} seconds" in known["limits"]
    assert f"{load.PER_TOKEN_S * 1000:.0f} ms" in known["limits"]
    assert f"{load.SHARE:.0%}" in known["limits"]
    assert f"{report.STANDARD_INPUT:,} tokens in" in known["reply"]
    assert f"{report.STANDARD_OUTPUT} tokens out" in known["reply"]
    assert f"{report.HOURS_PER_MONTH} hours" in known["month"]


def test_a_shared_link_has_a_picture_only_when_the_address_is_known(results, site):
    write(results, NAME, [STEP])
    assert "og:image" not in page()
    assert f'content="https://example.org/x/{NAME}-1/card.png"' in page(url="https://example.org/x")


@pytest.mark.parametrize("secret", ["10.1.2.3", "me@example.org", "/Users/me", "rpa_ABCDEFGH1234"])
def test_a_private_value_is_never_built(results, site, secret):
    write(results, NAME, [STEP], location=f"at {secret}")
    with pytest.raises(guard.Refused, match="seems to hold"):
        publish.build()
    assert not site.exists()


def test_versions_are_not_mistaken_for_addresses(results, site):
    write(results, NAME, [STEP], location="595.112.13 6.8.0-149-generic")
    page()


def test_setups_stand_side_by_side(results, site):
    write(results, NAME, [STEP])
    assert "Side by side" not in comparison()
    write(results, "fr-l40s-qwen3.8-vllm-8bit", [STEP | {"first_answer_s_p50": 0.9}], location="fr-par-2")
    write(results, "us-3090-qwen3.8-llamacpp-4bit", [STEP | {"within_limits": 0.0}], location="EU-RO-1")
    text = comparison()
    rows = dict(re.findall(r'<tr data-setup="(.*?)">(.*?)</tr>', text.partition('id="hosted"')[0]))
    assert len(rows) == text.count('<article class="card" data-setup=') == 3
    assert '<td data-value="0.9"><span>0.9 s</span></td>' in rows["fr-l40s-qwen3.8-vllm-8bit-1"]
    assert '<td data-value="0"><span>0</span></td>' in rows["us-3090-qwen3.8-llamacpp-4bit-1"]
    assert '<td data-value=""><span>not measured</span></td>' in rows[f"{NAME}-1"]
    setups = numbers(text)["setups"]
    assert {slug: s["region"] for slug, s in setups.items()} == {
        "fr-l40s-qwen3.8-vllm-8bit-1": "Europe",
        "us-3090-qwen3.8-llamacpp-4bit-1": None,  # a US provider's servers in Europe suit neither
        f"{NAME}-1": "US",
    }
    assert setups[f"{NAME}-1"]["maker"] == "China"
    assert 'href="../compare/index.html"' in page()


def test_site_command_opens_the_comparison(results, site, bench, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    write(results, NAME, [STEP], started=9)
    assert bench("site") == 0
    write(results, NAME, [STEP], started=10)
    assert bench("site") == 0
    assert opened == [(site / f"{NAME}-9" / "index.html").as_uri(), (site / "index.html").as_uri()]


# ---- publish ----


@pytest.fixture
def copy(tmp_path, monkeypatch, site):
    """A copy of a small repository with a stand-in for GitHub."""

    def git(*arguments, at=tmp_path / "copy"):
        return subprocess.run(["git", "-C", at, *arguments], check=True, capture_output=True, text=True).stdout.strip()

    git("init", "--quiet", "--bare", "-b", "main", tmp_path / "github", at=tmp_path)
    git("clone", "--quiet", tmp_path / "github", tmp_path / "copy", at=tmp_path)
    git("config", "user.name", "Someone")
    git("config", "user.email", "someone@example.org")
    git("checkout", "-b", "main")
    (tmp_path / "copy" / "results").mkdir()
    (tmp_path / "copy" / "notes.txt").write_text("a")
    git("add", ".")
    git("commit", "-m", "Start")
    git("push", "-u", "origin", "main")
    for module, name in ((publish, "ROOT"), (go, "ROOT")):
        monkeypatch.setattr(module, name, tmp_path / "copy")
    monkeypatch.setattr(publish.report, "RESULTS", tmp_path / "copy" / "results")
    monkeypatch.setattr(go, "unfinished", list)
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    return SimpleNamespace(git=git, results=tmp_path / "copy" / "results", folder=tmp_path / "copy")


def send(monkeypatch, answer):
    monkeypatch.setattr(publish.Confirm, "ask", lambda *a, **k: answer)
    console = Console(file=io.StringIO(), width=200)
    publish.publish(console)
    return console.file.getvalue()


def test_publish_sends_the_new_result_and_nothing_else(copy, monkeypatch):
    write(copy.results, NAME, [STEP])
    (copy.folder / "notes.txt").write_text("my own change")
    copy.git("add", "notes.txt")
    text = send(monkeypatch, True)
    assert "Someone <someone@example.org>" in text
    assert copy.git("show", "--name-only", "--format=", "origin/main") == f"results/{NAME}-1.json"
    assert copy.git("diff", "--cached", "--name-only") == "notes.txt"
    assert "Every result is on GitHub already" in send(monkeypatch, True)


def test_publish_sends_nothing_without_a_yes(copy, monkeypatch):
    write(copy.results, NAME, [STEP])
    before = copy.git("rev-parse", "HEAD")
    assert "Nothing was sent" in send(monkeypatch, False)
    assert copy.git("rev-parse", "HEAD") == before


def test_publish_refuses_another_branch(copy, monkeypatch):
    copy.git("checkout", "-b", "mine")
    with pytest.raises(guard.Refused, match="git switch main"):
        send(monkeypatch, True)


def test_publish_says_when_github_refuses(copy, monkeypatch):
    write(copy.results, NAME, [STEP])
    hook = copy.folder.parent / "github" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(RuntimeError, match="committed here but not sent"):
        send(monkeypatch, True)
    assert "1 commits are not on GitHub yet" in send(monkeypatch, True)


def test_agents_have_a_section_only_if_they_were_tested(results, site):
    write(results, NAME, [STEP])
    assert "agents can work at once" not in page()
    assert "Agents at once" not in comparison()
    path = results / f"{NAME}-1.json"
    result = json.loads(path.read_text())
    step = STEP | {"peak_input_tokens": 26000, "cached_tokens": 800.0, "within_limits": 0.2}
    result["workloads"]["agents"] = [step, step | {"users": 2}, step | {"users": 4, "failed": 3}]
    path.write_text(json.dumps(result))
    assert "2 agents at once worked without a failure" in page()
    assert "With 4, 3 of 20 steps failed." in page()
    write(results, "us-l40s-qwen3.8-llamacpp-8bit", [STEP])  # a table needs two setups to compare
    assert re.search(r'<td data-value="2"><span>2</span></td>', comparison())
