from agents.wip.chat_topic_clustering.evals.run import K, rank_of, summarize


def test_rank_of_is_one_based_or_none():
    hits = [{"conversation_id": "a"}, {"conversation_id": "b"}]
    assert rank_of("a", hits) == 1
    assert rank_of("b", hits) == 2
    assert rank_of("z", hits) is None


def test_summarize_pass_rate_recall_and_mrr():
    ranks = [1, 3, K, None]  # the last one is a miss
    s = summarize(ranks)
    assert s["cases"] == 4
    assert s["pass_rate"] == 0.75  # pass = target within the top K
    assert s["recall@1"] == 0.25
    assert s["recall@5"] == 0.5
    assert abs(s["mrr"] - (1 + 1 / 3 + 1 / K) / 4) < 1e-9
