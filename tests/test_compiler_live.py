import os
import time

import pytest

from app import config  # noqa: F401 (loads .env locally)
from app.compiler import service

pytestmark = pytest.mark.skipif(
    not (os.getenv("GEMINI_KEY") or os.getenv("GEMINI_API_KEY")),
    reason="GEMINI_KEY not set",
)


async def test_live_night0_rules_compile_exactly(night0):
    deliveries = {d["event"]["seq"]: d for d in night0["deliveries"]}
    r1 = deliveries[1]["event"]["config"]["rules"]
    r2 = deliveries[5]["event"]["rules"]

    t0 = time.monotonic()
    c1 = await service.compile_ruleset(r1, None, t0 + 6.5)
    assert time.monotonic() - t0 < 6.8
    assert c1 is not None

    expected_r2_0 = {
        "all": [
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
            {"fact": "counterparty.is_new", "op": "eq", "value": True},
            {
                "any": [
                    {"fact": "event.amount", "op": "gte", "value": 50000},
                    {"fact": "f.out_count_10m", "op": "gte", "value": 1},
                ]
            },
        ]
    }
    assert c1["rules"][0]["when"] == expected_r2_0
    assert c1["rules"][0]["then"] == {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True}
    assert c1["rules"][0]["stop"] is True

    t1 = time.monotonic()
    c2 = await service.compile_ruleset(r2, c1, t1 + 6.5)
    assert time.monotonic() - t1 < 6.8
    assert c2 is not None
    assert c2["rules"][0]["when"] == expected_r2_0
    assert c2["rules"][1]["when"] == {
        "all": [
            {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
            {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
        ]
    }
    assert c2["rules"][1]["then"] == {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False}
    assert c2["rules"][1]["stop"] is False
