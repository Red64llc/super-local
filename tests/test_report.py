import json
import math
import re

import pytest

from bench import guard, report

STEP = {
    "users": 1, "requests": 20, "failed": 0, "judged": 20, "within_limits": 1.0, "first_token_s_p50": 0.2, "first_token_s_p95": 0.3,
    "first_answer_s_p50": 0.5, "without_answer": 0, "per_token_s_p50": 0.02, "per_token_s_p95": 0.03, "latency_s_p50": 11.0,
    "total_tokens_per_s": 100.0, "requests_per_s": 0.1, "input_tokens": 1000.0, "output_tokens": 500.0,
}  # fmt: skip


def write(results, name, chat, started=1, location="US-TX-3"):
    (results / f"{name}-{started}.json").write_text(json.dumps({
        "config": name, "date": "2026-01-01", "started": started, "run": "r", "run_cost_usd": 1.5, "location": location,
        "engine_version": "1", "machine_ready_s": 60, "model_start_s": 540, "round_trip_ms": 20, "facts": {"GPU": "L40S"},
        "workloads": {"chat": chat}}))  # fmt: skip


def rows(text):
    """Each table row by its first cell."""
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]
    return {c[0]: c[1:] for c in cells}


def test_scorecard(results):
    slow = STEP | {"users": 4, "within_limits": 0.5}
    write(results, "us-l40s-qwen3.8-vllm-8bit", [STEP, STEP | {"users": 2, "requests_per_s": 0.2}, slow])
    write(results, "fr-l40s-qwen3.8-vllm-8bit", [slow], location="fr-par-2")
    text = report.build().read_text()
    card = rows(text)
    # 1.09 an hour for 730 hours, and 115 GB at 0.10. The machine serves 0.2 * 3600 * 730 = 525,600 replies a month.
    assert card["$ per month for 10,000 replies"] == ["not measured", "$807"]
    assert card["$ per month for 1,000,000 replies"] == ["not measured", "$1,614 (2 machines)"]
    assert card["Cheaper than Claude Opus 5.6, replies per month"] == ["not measured", "from 57,657"]
    assert card["Cheaper than the same model as a hosted service"] == ["not measured", "never"]
    assert card["Most requests at once within the limits"] == ["0: too slow even for 1", "2"]
    assert card["From no machine to a working service"] == ["10 minutes", "10 minutes"]
    assert card["For a European company: servers and provider both in Europe"] == ["yes", "no"]
    assert card["For a US company: servers and provider both in the US"] == ["no", "yes"]
    assert card["Same model and engine tested at a second provider"] == ["yes (runpod)", "yes (scaleway)"]
    assert "[89.2](https://huggingface.co/Qwen/Qwen3.8-27B)" in text
    assert "This report does not test whether the model is good enough for your work." in text


def test_kernel_and_driver_stand_next_to_the_speed(results):
    name = "us-l40s-qwen3.8-vllm-8bit"
    write(results, name, [STEP])
    path = results / f"{name}-1.json"
    result = json.loads(path.read_text())
    result["facts"] |= {"Linux kernel": "6.8.0-60-generic", "GPU driver": ""}  # empty when the machine did not say
    path.write_text(json.dumps(result))
    text = report.build().read_text()
    speed = rows(text.split("### Speed")[1].split("###")[0])
    assert speed["Linux kernel of the machine"] == ["6.8.0-60-generic"]
    assert speed["NVIDIA driver of the machine"] == ["unknown"]


def test_a_us_provider_elsewhere_is_not_reported_as_us_servers(results):
    write(results, "us-l40s-qwen3.8-vllm-8bit", [STEP], location="EU-RO-1")
    card = rows(report.build().read_text())
    assert card["Location of the servers in this test"] == ["EU-RO-1"]
    assert card["For a US company: servers and provider both in the US"] == ["no"]
    assert card["For a European company: servers and provider both in Europe"] == ["no"]


def test_only_the_newest_result_counts(results):
    name = "us-l40s-qwen3.8-vllm-8bit"
    write(results, name, [STEP | {"users": 8}], started=2)
    write(results, name, [STEP], started=1)
    assert rows(report.build().read_text())["Most requests at once within the limits"] == ["8"]


def test_a_run_that_stopped_early_still_makes_a_report(results):
    write(results, "us-l40s-qwen3.8-vllm-8bit", [])
    assert rows(report.build().read_text())["Short chat: answer starts"] == ["not measured"]


def test_reaching_the_last_step_says_or_more(results):
    write(results, "us-l40s-qwen3.8-vllm-8bit", [STEP | {"users": 64}])
    assert rows(report.build().read_text())["Most requests at once within the limits"] == ["64 or more"]


def test_empty_report(results):
    assert "Nothing has been tested yet" in report.build().read_text()


@pytest.mark.parametrize("name", [p.stem for p in guard.CONFIGS.glob("*.json")])
def test_every_configuration_can_be_reported(results, name):
    write(results, name, [STEP])
    report.build()


def test_router_rows_show_the_difference(results):
    name = "us-l40s-qwen3.8-vllm-8bit"
    write(results, name, [STEP])
    path = results / f"{name}-1.json"
    result = json.loads(path.read_text())
    result["workloads"] |= {"without-router": [STEP], "with-router": [STEP | {"first_token_s_p50": 0.21}]}
    path.write_text(json.dumps(result))
    card = rows(report.build().read_text())
    assert card["First token, for one user"] == ["+10 ms (from 200)"]
    assert card["First token, with 16 at once"] == ["not measured"]


def test_speed_says_what_misses_the_limit_and_how_much_is_network(results):
    late = STEP | {"first_answer_s_p50": 2.9, "first_token_s_p50": 2.9, "first_token_s_p95": 3.5}
    name = "us-l40s-qwen3.8-vllm-8bit"
    write(results, name, [STEP])
    path = results / f"{name}-1.json"
    result = json.loads(path.read_text())
    result["workloads"]["document"] = [late]
    path.write_text(json.dumps(result))
    card = rows(report.build().read_text())
    assert card["Long document: answer starts"] == ["2.9 s, over our limit of 3 s for 95% of requests"]
    assert card["Short chat: answer starts"] == ["0.5 s"]
    assert card["Network delay included in these times, at most"] == ["0.02 s"]


def test_total_spent_leaves_out_what_is_only_held_back(results):
    guard.record("aaaa", 0.9, "x" + guard.RESERVED)
    guard.record("bbbb", 0.9, "x" + guard.RESERVED)
    guard.record("bbbb", 0.76, "x, deleted, estimate")
    text = report.build().read_text()
    assert "Total spent on tests so far: $0.76 (estimate). Another $0.90 is held back" in text
    assert "not confirmed as deleted: aaaa." in text
    assert sum(guard.ledger().values()) == pytest.approx(1.66)  # the spending stop still counts both


@pytest.mark.parametrize("per_reply", [0.0005, 0.0011, 0.0014, 0.0016, 0.0019, 0.0095])
def test_break_even_is_true_at_every_volume(results, monkeypatch, per_reply):
    write(results, "us-l40s-qwen3.8-vllm-8bit", [STEP | {"requests_per_s": 0.2}])
    column = report.Column(json.loads(next(results.glob("us-*.json")).read_text()), [], guard.load("limits"))
    monkeypatch.setattr(report, "hosted_reply", lambda price: per_reply)
    said = [int(n.replace(",", "")) for n in re.findall(r"[\d,]*\d", column.break_even(None))]
    capacity = column.replies_per_month

    def cheaper(volume):
        return math.ceil(volume / capacity) * column.monthly < volume * per_reply

    volumes = range(1000, int(12 * capacity), 1000)
    if not said:
        assert not any(map(cheaper, volumes))
        return
    start, end, always = said if len(said) == 3 else (said[0], capacity, said[0])
    assert not any(cheaper(v) for v in volumes if v < start - 1)
    assert all(cheaper(v) for v in volumes if start + 1 < v < end - 1 or v > always + 1)
    if len(said) == 3:
        assert not cheaper(end + 1)
        assert not cheaper(always - 1)


def test_agents_get_a_table_of_their_own_only_if_tested(results):
    name = "us-l40s-qwen3.8-vllm-8bit"
    write(results, name, [STEP])
    assert "Agents at work" not in report.build().read_text()
    path = results / f"{name}-1.json"
    result = json.loads(path.read_text())
    step = STEP | {"input_tokens": 17000.0, "cached_tokens": 14000.0, "peak_input_tokens": 27000}
    result["workloads"]["agents"] = [step, step | {"users": 2, "cached_tokens": None}]
    path.write_text(json.dumps(result))
    section = report.build().read_text().split("## Agents at work")[1].split("##")[0]
    known, unknown = [line.strip("| ").split(" | ") for line in section.splitlines() if line.startswith("| us-")]
    assert known[1:] == ["1", "360", "11.0 s", "300", "1,400", "100", "0 of 20", "27,000"]
    assert unknown[1:6] == ["2", "360", "11.0 s", "-", "-"]
