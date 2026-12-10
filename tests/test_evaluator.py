from app.engine.evaluator import MISSING, eval_cond, eval_leaf, evaluate, facts_read


def _lookup(mapping: dict):
    return lambda name: mapping.get(name, MISSING)


def test_strict_types_bool_vs_int():
    assert eval_leaf(True, "eq", 1) is False
    assert eval_leaf(1, "eq", True) is False
    assert eval_leaf(True, "neq", 1) is False
    assert eval_leaf(True, "in", [1]) is False
    assert eval_leaf(True, "not_in", [1]) is True
    assert eval_leaf(True, "gte", 0) is False
    assert eval_leaf(True, "lte", 2) is False
    assert eval_leaf(1, "gte", True) is False


def test_missing_and_none_semantics():
    for missing_val in (MISSING, None):
        assert eval_leaf(missing_val, "eq", 1) is False
        assert eval_leaf(missing_val, "neq", 1) is False
        assert eval_leaf(missing_val, "in", [1]) is False
        assert eval_leaf(missing_val, "not_in", [1]) is False
        assert eval_leaf(missing_val, "not_in", []) is False
        assert eval_leaf(missing_val, "contains_any", ["a"]) is False
        assert eval_leaf(missing_val, "is_missing", None) is True
        assert eval_cond({"not": {"fact": "x", "op": "neq", "value": 1}}, _lookup({"x": missing_val})) is True


def test_contains_any_nfc_empty_and_type():
    assert eval_leaf("Invest BONUS", "contains_any", ["bonus"]) is True
    decomposed = "Cafe\u0301"  # e + combining acute
    composed = "caf\u00e9"
    assert eval_leaf(decomposed, "contains_any", [composed]) is True
    assert eval_leaf("hello", "contains_any", [""]) is True
    assert eval_leaf("", "contains_any", [""]) is True
    assert eval_leaf("hello", "contains_any", []) is False
    assert eval_leaf(123, "contains_any", ["123"]) is False


def test_all_any_empty_and_rule_ordering_stop_disabled():
    assert eval_cond({"all": []}, _lookup({})) is True
    assert eval_cond({"any": []}, _lookup({})) is False

    ruleset = {
        "version": "v1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-2",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "f.out_count_10m", "op": "gte", "value": 0},
                "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False},
                "stop": False,
            },
            {
                "id": "R-10",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
                "stop": True,
            },
            {
                "id": "R-DIS",
                "priority": 1,
                "enabled": False,
                "when": {"fact": "f.cashouts_10m", "op": "gte", "value": 0},
                "then": {"decision": "DECLINE", "reason": "CARD_TESTING", "freeze": True},
                "stop": True,
            },
            {
                "id": "R-AFTER",
                "priority": 20,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "event.amount", "op": "gte", "value": 100},
                        {"fact": "f.failed_logins_45m", "op": "gte", "value": 1},
                        {"fact": "unknown.risk_score", "op": "is_missing", "value": None},
                    ]
                },
                "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                "stop": False,
            },
        ],
    }

    # R-10 sorts before R-2 by code point ("1" < "2") and stops when it matches.
    matched = evaluate(
        ruleset,
        _lookup({"f.mins_since_sim_swap": 10, "f.out_count_10m": 0, "f.failed_logins_45m": 2, "event.amount": 500}),
    )
    assert [r["id"] for r in matched] == ["R-10"]

    # Non-matching stop rule does not halt evaluation.
    matched2 = evaluate(
        ruleset,
        _lookup({"f.mins_since_sim_swap": 90, "f.out_count_10m": 0, "f.failed_logins_45m": 2, "event.amount": 500}),
    )
    assert [r["id"] for r in matched2] == ["R-2", "R-AFTER"]

    # facts_read walks ALL enabled rules (including after stop), excludes event.*, disabled, and unknown.*
    assert facts_read(ruleset) == ["f.mins_since_sim_swap", "f.out_count_10m", "f.failed_logins_45m"]
