import itertools

import pytest

from bench import load
from tests import mock_server


def run(server, folder, workload, key="test-key"):
    url = server + "/v1/chat/completions"
    return list(load.run(url, key, {"reasoning_effort": "none"}, workload, folder / "w", "seed", lambda: 120))


def test_measures_the_known_delays(model_server, tmp_path):
    one, four = run(model_server, tmp_path, {"kind": "new", "input_words": 50, "users": [1, 4], "requests": [2, 12]})
    for result in (one, four):
        assert result["failed"] == 0
        assert result["within_limits"] == 1
        assert result["first_token_s_p50"] == pytest.approx(mock_server.FIRST_TOKEN_S, rel=0.15)
        assert result["per_token_s_p50"] == pytest.approx(mock_server.TOKEN_S, rel=0.15)
        # The answer only starts after the reasoning.
        assert result["first_answer_s_p50"] == pytest.approx(
            mock_server.FIRST_TOKEN_S + mock_server.REASONING * mock_server.TOKEN_S, rel=0.15
        )
        assert result["without_answer"] == 0
        assert result["output_tokens"] == mock_server.REASONING + mock_server.ANSWER
    assert (one["judged"], four["judged"]) == (2, 8)  # the first request of each of several users is not judged
    assert four["total_tokens_per_s"] > 3 * one["total_tokens_per_s"]


def test_every_prompt_is_new_and_carries_the_settings(model_server, tmp_path):
    run(model_server, tmp_path, {"kind": "new", "input_words": 50, "users": [1, 2], "requests": [3, 4]})
    requests = mock_server.Handler.requests
    starts = {r["messages"][0]["content"][:30] for r in requests}
    assert len(starts) == len(requests) == 9  # 7 measured and 2 to warm up
    assert all(r["reasoning_effort"] == "none" for r in requests)


def test_stops_after_the_first_step_that_is_too_slow(model_server, tmp_path, monkeypatch):
    monkeypatch.setattr(load, "FIRST_TOKEN_S", 0.1)
    [only] = run(model_server, tmp_path, {"kind": "new", "input_words": 50, "users": [1, 2], "requests": [2, 4]})
    assert only["within_limits"] == 0


def test_questions_share_one_document(model_server, tmp_path):
    run(model_server, tmp_path, {"kind": "questions", "input_words": 200, "users": [1], "requests": [3]})
    texts = [
        r["messages"][0]["content"] for r in mock_server.Handler.requests
    ]  # with the warm-up, which reads it first
    documents, questions = zip(*(t.split("\n\n") for t in texts), strict=True)
    assert len(set(documents)) == 1
    assert len(set(questions)) == 4


def test_conversation_grows_from_the_same_start_in_order(model_server, tmp_path):
    run(
        model_server,
        tmp_path,
        {"kind": "conversation", "input_words": 100, "turn_words": 20, "users": [1], "requests": [3]},
    )
    chats = [r["messages"] for r in mock_server.Handler.requests]
    assert [len(c) for c in chats] == [1, 3, 5, 7]
    for shorter, longer in itertools.pairwise(chats):
        assert longer[: len(shorter)] == shorter


def test_failed_requests_count_against_the_limits(model_server, tmp_path):
    [result] = run(
        model_server, tmp_path, {"kind": "new", "input_words": 50, "users": [1], "requests": [2]}, key="wrong"
    )
    assert (result["failed"], result["within_limits"], result["first_token_s_p50"]) == (2, 0, None)


def test_reply_lengths_average_500_and_repeat():
    for n in (5, 20, 170):
        assert sum(load.lengths(n)) / n == pytest.approx(500, abs=1)
        assert load.lengths(n) == load.lengths(n)


def test_unknown_workload_is_an_error():
    with pytest.raises(ValueError, match="Unknown kind"):
        load.chats({"kind": "x", "input_words": 1}, "s", 1)


def test_percentile_handles_few_values():
    assert load.percentile([], 50) is None
    assert load.percentile([None, 3], 95) == 3
    assert load.percentile([1, 2, 3], 50) == 2
