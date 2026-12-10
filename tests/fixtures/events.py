"""Reusable valid event fixtures for all 15 event types (Night 0 / PS §7 aligned)."""
import copy


def base_customer(**overrides) -> dict:
    cust = {
        "id": "C-113",
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 1460,
        "last_active_days": 1,
        "avg_monthly_out": 30000,
        "home_geo": "Rajshahi",
    }
    cust.update(overrides)
    return cust


def base_rules(**overrides) -> dict:
    rs = {
        "version": "R-1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-ATO-02",
                "priority": 10,
                "enabled": True,
                "text": "If the customer's SIM was swapped 60 minutes ago or less, decline it as an account takeover, and don't check any further rules.",
            }
        ],
    }
    rs.update(overrides)
    return rs


def make_event(ev_type: str, session_id: str = "S-014", seq: int = 2, ts: str = "2026-12-10T23:20:00+06:00", **overrides) -> dict:
    env = {
        "session_id": session_id,
        "seq": seq,
        "ts": ts,
        "received_at": ts,
        "type": ev_type,
    }
    samples: dict[str, dict] = {
        "SESSION_START": {
            "seq": 1,
            "config": {
                "night_start": "2026-12-10T22:30:00+06:00",
                "night_end": "2026-12-11T04:00:00+06:00",
                "hold_capacity_per_hour": 5,
                "gap_timeout_ms": 1500,
                "accounts": [
                    {"account_id": "A-113", "customer_id": "C-113", "balance": 80000},
                ],
                "rules": base_rules(),
            },
        },
        "SESSION_END": {},
        "RULES_UPDATE": {"rules": base_rules(version="R-2")},
        "ANALYST_VERDICT": {"ref_seq": 6, "verdict": "FRAUD"},
        "BENEFICIARY_ADD": {
            "customer": base_customer(),
            "beneficiary": {"account_id": "X-771", "bank": "Eastern Bank", "name": "Rakib Traders"},
        },
        "BILL_PAY": {
            "customer": base_customer(),
            "account_id": "A-113",
            "amount": 2500,
            "biller_category": "ELECTRICITY",
        },
        "CARD_TXN": {
            "customer": base_customer(),
            "account_id": "A-113",
            "amount": 1200,
            "card_id": "CARD-1",
            "merchant": {"id": "M-1", "category": "GROCERY", "country": "BD"},
            "entry_mode": "POS",
        },
        "DEVICE_CHANGE": {
            "customer": base_customer(),
            "old_device_id": "D-old",
            "new_device_id": "D-new",
        },
        "LOGIN": {
            "customer": base_customer(),
            "device_id": "D-ff02",
            "geo": "Dhaka",
            "success": False,
        },
        "MFS_CASHOUT": {
            "customer": base_customer(),
            "account_id": "A-113",
            "amount": 5000,
            "agent_id": "AG-1",
            "geo": "Dhaka",
            "memo": "cash",
        },
        "PASSWORD_RESET": {
            "customer": base_customer(),
            "device_id": "D-ff02",
            "method": "SMS_OTP",
        },
        "REMITTANCE_IN": {
            "customer": base_customer(),
            "account_id": "A-113",
            "amount": 40000,
            "source_country": "AE",
        },
        "SALARY_CREDIT": {
            "customer": base_customer(),
            "account_id": "A-113",
            "amount": 50000,
            "source": "ACME Corp",
        },
        "SIM_SWAP": {
            "customer": base_customer(),
        },
        "TRANSFER": {
            "customer": base_customer(),
            "account_id": "A-113",
            "rail": "NPSB",
            "device_id": "D-ff02",
            "geo": "Dhaka",
            "counterparty": {
                "account_id": "X-771",
                "bank": "Eastern Bank",
                "name": "Rakib Traders",
                "first_seen": None,
            },
            "amount": 15000,
            "memo": "invest bonus",
        },
    }
    ev = copy.deepcopy(env)
    ev.update(copy.deepcopy(samples[ev_type]))
    ev.update(overrides)
    return ev
