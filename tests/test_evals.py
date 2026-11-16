import pytest
from evals.run import evaluate, score_case

def test_metrics_penalize_missing_and_late_results():
    assert score_case(["a", "b"], ["x", "a", "a"])["recall"] == 0.5
    assert score_case(["a"], ["x", "a"])["reciprocal_rank"] == 0.5
    assert score_case([], ["x"])["abstained"] is False

def test_eval_rejects_incomplete_predictions():
    with pytest.raises(ValueError): evaluate([{"id": "a", "relevant_urls": ["u"]}], {})

def test_top_k_gate():
    assert evaluate([{"id": "a", "relevant_urls": ["u"]}], {"a": ["x", "u"]}, 1)["recall_at_k"] == 0
