"""Run with: python -m pytest -q"""
import csv
import json

import pytest

import generate_data
import reconcile

CANDIDATES = [{"utr": "UTR1"}, {"utr": "UTR2"}]


def test_model_answer_with_a_listed_utr_is_accepted():
    out = reconcile.validate_llm_result(
        {"matched_utr": "UTR2", "confidence": 0.9, "reasoning": "same customer"}, CANDIDATES)
    assert out["matched_utr"] == "UTR2" and out["engine"] == "gemini"


@pytest.mark.parametrize("answer", [
    {"matched_utr": "UTR999", "confidence": 0.99},     # hallucinated bank entry
    {"matched_utr": "UTR1", "confidence": 95},         # percent instead of 0-1
    {"matched_utr": "UTR1", "confidence": "high"},
    {"matched_utr": "UTR1"},
    ["UTR1"],
])
def test_bad_model_answers_are_rejected(answer):
    assert reconcile.validate_llm_result(answer, CANDIDATES) is None


@pytest.fixture
def report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    generate_data.generate_synthetic_data()
    return reconcile.run_reconciliation()


def test_full_batch_numbers(report):
    assert report["summary"]["matched_payments"] == 54
    assert report["summary"]["match_rate_pct"] == 94.74
    assert report["layer_3_decided_by"] == {"gemini": 0, "local_rules": 2}
    assert json.load(open("report.json", encoding="utf-8")) == report


def test_every_record_is_in_the_audit_log_once_and_no_bank_entry_is_used_twice(report):
    rows = list(csv.DictReader(open("audit_log.csv", encoding="utf-8")))
    assert len(rows) == len({r["record_id"] for r in rows}) == report["summary"]["total_records_processed"]
    used = [u for r in rows if r["source"] == "PAYMENT" and r["status"] == "MATCHED"
            for u in r["matched_partner"].split(",")]
    assert len(used) == len(set(used))
