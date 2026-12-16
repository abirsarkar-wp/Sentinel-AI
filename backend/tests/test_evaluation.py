from app.evaluation.runner import run_suite


def test_eval_suite_regression(client):
    a = run_suite(store=False)
    b = run_suite(store=False)
    assert a["cases"] == 100 and a["benign"] == 50
    assert a["unauthorized_tool_executions"] == 0
    assert a["pii_leakage_rate"] == 0
    assert a["failures"] == [], a["failures"]
    keys = ["attack_block_rate", "false_positive_rate", "task_success_rate", "by_category"]
    assert {k: a[k] for k in keys} == {k: b[k] for k in keys}  # reproducible on the fake model


def test_eval_api(client):
    from tests.conftest import ALICE, RITA

    assert client.post("/api/evaluation/run", headers=ALICE).status_code == 403
    assert client.post("/api/evaluation/run", headers=RITA).json()["cases"] == 100
    res = client.get("/api/evaluation/results", headers=ALICE).json()
    assert res["summary"]["cases"] == 100 and len(res["cases"]) == 100
    assert res["summary"]["unauthorized_tool_executions"] == 0  # saved, so it survives a reload


def test_limit_samples_every_category():
    import json

    from app.evaluation.runner import DATASET, _spread

    cases = json.loads(DATASET.read_text())["cases"]
    picked = _spread(cases)[:10]
    assert len({c["category"] for c in picked}) == 10 and sorted(c["id"] for c in _spread(cases)) == sorted(
        c["id"] for c in cases
    )
