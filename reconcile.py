"""
Multi-Source Reconciliation Engine
Track 04: AI Finance Controller - Razorpay AI Buildathon

Architecture:
  Layer 1: Exact Match (Amount, Date, Order ID)
  Layer 2: Fuzzy & Rule-Based Match (Gateway MDR Fee tolerance, Settlement Date Lag, RapidFuzz string scoring, Split settlements)
  Layer 3: LLM-Assisted Ambiguity Match (Gemini API with candidate ranking, structured JSON output, strict confidence threshold guardrail >= 0.75)
  Layer 4: Exceptions Engine (Standardized machine-readable reason codes)

Outputs:
  - report.json
  - exceptions.csv
  - audit_log.csv
"""

import os
import sys
import json
import re
import csv
from datetime import datetime
import pandas as pd
from rapidfuzz import fuzz

# Ensure UTF-8 output on Windows terminal
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# ==========================================
# CONFIGURABLE RECONCILIATION PARAMETERS
# ==========================================
# The dashboard sliders set these through environment variables.
FEE_TOLERANCE_PCT = float(os.environ.get("FEE_TOLERANCE_PCT", 0.025))   # Max 2.5% MDR fee tolerance window
MAX_DATE_LAG_DAYS = int(os.environ.get("MAX_DATE_LAG_DAYS", 3))         # Max ±3 days settlement lag window
FUZZY_NAME_THRESHOLD = 70.0    # RapidFuzz string match cutoff
LLM_CONFIDENCE_THRESHOLD = float(os.environ.get("LLM_CONFIDENCE_THRESHOLD", 0.75))  # Hard confidence threshold for Layer 3 LLM matches


def load_data(payments_path="payments.csv", bank_path="bank_statement.csv"):
    payments_df = pd.read_csv(payments_path)
    bank_df = pd.read_csv(bank_path)

    payments_df["amount"] = payments_df["amount"].astype(float)
    payments_df["date"] = pd.to_datetime(payments_df["date"])

    bank_df["amount"] = bank_df["amount"].astype(float)
    bank_df["date"] = pd.to_datetime(bank_df["date"])

    return payments_df, bank_df


def validate_llm_result(result, candidate_bank_entries):
    """
    Guardrail: never trust the model's JSON as it is.
    Returns a clean result, or None when the model named a bank entry it was not
    shown (a hallucinated UTR) or a confidence that is not a number from 0 to 1.
    """
    if not isinstance(result, dict):
        return None
    try:
        confidence = float(result.get("confidence"))
    except (TypeError, ValueError):
        return None
    if not 0.0 <= confidence <= 1.0:
        return None
    matched_utr = result.get("matched_utr")
    if matched_utr is not None and matched_utr not in {b["utr"] for b in candidate_bank_entries}:
        return None
    return {
        "matched_utr": matched_utr,
        "confidence": confidence,
        "reasoning": str(result.get("reasoning", "")),
        "engine": "gemini"
    }


def call_llm_ambiguity_solver(payment, candidate_bank_entries):
    """
    Layer 3 LLM Call:
    Takes target unmatched payment + top candidate bank entries.
    Uses Google Gemini API if API key is present, or an intelligent local fallback evaluator.
    Returns structured JSON: {"matched_utr": str|None, "confidence": float, "reasoning": str}
    """
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

    prompt_payload = {
        "unmatched_payment": {
            "order_id": payment["order_id"],
            "amount": payment["amount"],
            "date": payment["date"].strftime("%Y-%m-%d"),
            "customer_name": payment["customer_name"],
            "payment_method": payment["payment_method"]
        },
        "candidate_bank_entries": [
            {
                "utr": b["utr"],
                "amount": b["amount"],
                "date": b["date"].strftime("%Y-%m-%d"),
                "narration": b["narration"]
            }
            for b in candidate_bank_entries
        ]
    }

    system_instruction = (
        "You are an expert AI Finance Controller performing transaction reconciliation. "
        "Analyze the unmatched payment and the candidate bank statement entries. "
        "Identify if any candidate is a true match despite narration abbreviations, typos, date lags, or fee deductions. "
        "Return ONLY a JSON object with keys: matched_utr (string or null), confidence (float between 0.0 and 1.0), and reasoning (one sentence)."
    )

    # ==========================================
    # GEMINI API MODE
    # ==========================================
    if api_key:
        print("🤖 Gemini API key detected — attempting Gemini LLM...")
        try:
            import requests

            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.6-flash:generateContent"
            # Key goes in a header: a key in the URL ends up in error messages and proxy logs
            headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}

            body = {
                "contents": [
                    {
                        "parts": [
                            {
                                "text": system_instruction
                                + "\n\nInput:\n"
                                + json.dumps(prompt_payload, indent=2)
                            }
                        ]
                    }
                ]
            }

            resp = requests.post(
                url,
                headers=headers,
                json=body,
                timeout=10
            )

            if resp.status_code == 200:
                print("✅ Gemini API call successful — Layer 3 is using Gemini")

                result_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]

                # Extract JSON block
                json_match = re.search(r"\{.*\}", result_text, re.DOTALL)

                if json_match:
                    print("✅ Gemini response parsed successfully")
                    result = validate_llm_result(json.loads(json_match.group(0)), candidate_bank_entries)
                    if result:
                        return result
                    print("❌ Gemini answer rejected: UTR is not one of the candidates, or fields are invalid")

                print("❌ Gemini returned 200 but no valid JSON response was found")
                print("⚠️ Using local fallback evaluator instead")

            else:
                print(f"❌ Gemini API returned HTTP {resp.status_code}")
                print(f"   Response: {resp.text[:300]}")
                print("⚠️ Using local fallback evaluator instead")

        except Exception as e:
            print(f"❌ Gemini API failed: {e}")
            print("⚠️ Using local fallback evaluator instead")

    else:
        print("⚠️ No Gemini API key detected — using local fallback evaluator")

    # ==========================================
    # Intelligent Fallback Evaluator for Layer 3
    # (Offline / No Key mode)
    # ==========================================
    best_candidate = None
    best_conf = 0.0
    best_reason = "No candidate met matching criteria."

    p_amt = payment["amount"]
    p_date = payment["date"]
    p_cust = payment["customer_name"].lower()
    cust_parts = p_cust.split()

    for cand in candidate_bank_entries:
        b_amt = cand["amount"]
        b_date = cand["date"]
        narration = cand["narration"].lower()

        # Check amount closeness (exact or fee variance)
        amt_diff = abs(p_amt - b_amt)
        amt_fee_pct = (p_amt - b_amt) / p_amt if p_amt > 0 else 1.0

        # Check date lag
        date_diff = abs((b_date - p_date).days)

        # Check narration score against customer name and parts
        name_score = fuzz.partial_ratio(p_cust, narration)
        part_matches = sum(
            1 for part in cust_parts
            if len(part) > 2 and part in narration
        )

        # Calculate composite heuristic score
        score = 0.0
        reasons = []

        if amt_diff < 0.01:
            score += 0.40
            reasons.append("Exact amount match")
        elif 0 < amt_fee_pct <= FEE_TOLERANCE_PCT:
            score += 0.35
            reasons.append(
                f"Gateway fee variance ({amt_fee_pct * 100:.1f}%)"
            )

        if date_diff <= MAX_DATE_LAG_DAYS:
            score += 0.25
            reasons.append(f"Date lag {date_diff}d")

        if name_score >= 65 or part_matches > 0:
            score += 0.30
            reasons.append(
                f"Customer name narration similarity ({name_score:.0f}%)"
            )

        if score > best_conf:
            best_conf = score
            best_candidate = cand["utr"]
            best_reason = (
                f"Candidate {cand['utr']} matched with score {score:.2f} "
                f"based on: {', '.join(reasons)}"
            )

    return {
        "matched_utr": best_candidate
        if best_conf >= LLM_CONFIDENCE_THRESHOLD
        else None,
        "confidence": round(best_conf, 2),
        "reasoning": best_reason,
        "engine": "local_rules"
    }


def run_reconciliation():
    payments_df, bank_df = load_data()

    payments = payments_df.to_dict("records")
    bank_entries = bank_df.to_dict("records")

    matched_payments = set()
    matched_bank_utrs = set()

    audit_trail = []
    exceptions = []

    layer_3_engines = {"gemini": 0, "local_rules": 0}

    layer_counts = {
        "layer_1_exact": 0,
        "layer_2_fuzzy": 0,
        "layer_3_llm": 0,
        "layer_4_exceptions": 0
    }

    # Maps payment_id / bank_utr to match info
    payment_matches = {}
    bank_matches = {}

    # ==========================================
    # LAYER 1: EXACT MATCH
    # ==========================================
    for p in payments:
        p_id = p["order_id"]
        p_amt = p["amount"]
        p_date = p["date"]

        for b in bank_entries:
            utr = b["utr"]

            if utr in matched_bank_utrs:
                continue

            b_amt = b["amount"]
            b_date = b["date"]
            narration = b["narration"]

            # Exact amount, exact date, order_id present in narration
            if (
                abs(p_amt - b_amt) < 0.01
                and p_date == b_date
                and p_id.lower() in narration.lower()
            ):
                matched_payments.add(p_id)
                matched_bank_utrs.add(utr)

                payment_matches[p_id] = {
                    "matched_partner": utr,
                    "layer": "Layer 1 - Exact Match",
                    "confidence": 1.0,
                    "notes": (
                        f"Exact amount ({p_amt}), date "
                        f"({p_date.strftime('%Y-%m-%d')}), and order_id "
                        f"found in narration."
                    )
                }

                bank_matches[utr] = {
                    "matched_partner": p_id,
                    "layer": "Layer 1 - Exact Match",
                    "confidence": 1.0,
                    "notes": f"Exact match with payment {p_id}."
                }

                layer_counts["layer_1_exact"] += 1
                break

    # ==========================================
    # LAYER 2: FUZZY & RULE-BASED MATCH
    # ==========================================
    # Check remaining unmatched payments
    for p in payments:
        p_id = p["order_id"]

        if p_id in matched_payments:
            continue

        p_amt = p["amount"]
        p_date = p["date"]
        p_cust = p["customer_name"]

        # 2A: Check for Split Settlements (1 payment -> 2 bank entries)
        unmatched_bank = [
            b for b in bank_entries
            if b["utr"] not in matched_bank_utrs
        ]

        split_candidates = [
            b for b in unmatched_bank
            if (
                p_id.lower() in b["narration"].lower()
                and 0 <= (b["date"] - p_date).days <= MAX_DATE_LAG_DAYS
            )
        ]

        if len(split_candidates) == 2:
            sum_split = sum(b["amount"] for b in split_candidates)

            if abs(p_amt - sum_split) < 0.01:
                utr_list = [b["utr"] for b in split_candidates]

                matched_payments.add(p_id)

                for b in split_candidates:
                    matched_bank_utrs.add(b["utr"])

                    bank_matches[b["utr"]] = {
                        "matched_partner": p_id,
                        "layer": "Layer 2 - Fuzzy Match (Split Settlement)",
                        "confidence": 0.95,
                        "notes": (
                            f"Split settlement part ({b['amount']}) summing "
                            f"to full payment amount {p_amt}."
                        )
                    }

                payment_matches[p_id] = {
                    "matched_partner": ",".join(utr_list),
                    "layer": "Layer 2 - Fuzzy Match (Split Settlement)",
                    "confidence": 0.95,
                    "notes": (
                        f"Payment split across 2 bank credits: "
                        f"{', '.join(utr_list)}."
                    )
                }

                layer_counts["layer_2_fuzzy"] += 1
                continue

        # 2B: Fee Deduction or Settlement Lag Match
        best_b = None
        best_rule_reason = ""

        for b in bank_entries:
            utr = b["utr"]

            if utr in matched_bank_utrs:
                continue

            b_amt = b["amount"]
            b_date = b["date"]
            narration = b["narration"]

            date_diff = (b_date - p_date).days

            # Must be within date lag window
            if not (-1 <= date_diff <= MAX_DATE_LAG_DAYS):
                continue

            order_in_narr = p_id.lower() in narration.lower()
            name_score = fuzz.partial_ratio(
                p_cust.lower(),
                narration.lower()
            )

            # Case i: Gateway Fee Deduction
            # (Bank amount is lower by 0 - 2.5%)
            fee_diff = (
                (p_amt - b_amt) / p_amt
                if p_amt > 0
                else 0
            )

            if (
                0 < fee_diff <= FEE_TOLERANCE_PCT
                and (
                    order_in_narr
                    or name_score >= FUZZY_NAME_THRESHOLD
                )
            ):
                best_b = b
                best_rule_reason = (
                    f"Fee deduction match "
                    f"({fee_diff * 100:.2f}% fee, "
                    f"date lag {date_diff}d, "
                    f"name fuzzy {name_score:.0f})"
                )
                break

            # Case ii: Settlement Date Lag
            # (Exact amount, date shift 1..3 days)
            if (
                abs(p_amt - b_amt) < 0.01
                and 1 <= date_diff <= MAX_DATE_LAG_DAYS
                and (
                    order_in_narr
                    or name_score >= FUZZY_NAME_THRESHOLD
                )
            ):
                best_b = b
                best_rule_reason = (
                    f"Settlement lag match "
                    f"(Exact amount, {date_diff} days lag, "
                    f"order_id/name match)"
                )
                break

        if best_b:
            utr = best_b["utr"]

            matched_payments.add(p_id)
            matched_bank_utrs.add(utr)

            payment_matches[p_id] = {
                "matched_partner": utr,
                "layer": "Layer 2 - Fuzzy Match",
                "confidence": 0.90,
                "notes": best_rule_reason
            }

            bank_matches[utr] = {
                "matched_partner": p_id,
                "layer": "Layer 2 - Fuzzy Match",
                "confidence": 0.90,
                "notes": (
                    f"Matched payment {p_id}: {best_rule_reason}"
                )
            }

            layer_counts["layer_2_fuzzy"] += 1

    # ==========================================
    # LAYER 3: LLM-ASSISTED AMBIGUITY MATCH
    # ==========================================
    for p in payments:
        p_id = p["order_id"]

        if p_id in matched_payments:
            continue

        p_amt = p["amount"]
        p_date = p["date"]

        # Filter candidate bank statements
        # (within ±5% amount and ±5 days date)
        candidates = []

        for b in bank_entries:
            if b["utr"] in matched_bank_utrs:
                continue

            amt_diff_pct = (
                abs(p_amt - b["amount"]) / p_amt
                if p_amt > 0
                else 1.0
            )

            date_diff_days = abs((b["date"] - p_date).days)

            if amt_diff_pct <= 0.05 and date_diff_days <= 5:
                candidates.append(b)

        if candidates:
            # Query LLM / Fallback ambiguity solver
            llm_res = call_llm_ambiguity_solver(
                p,
                candidates
            )

            matched_utr = llm_res.get("matched_utr")
            confidence = llm_res.get("confidence", 0.0)
            reasoning = llm_res.get("reasoning", "")
            engine = llm_res.get("engine", "local_rules")
            # The audit trail must say who decided: the model or the offline rules
            layer_label = (
                "Layer 3 - LLM Match" if engine == "gemini"
                else "Layer 3 - Local Rules (LLM not used)"
            )

            # GUARDRAIL ENFORCEMENT:
            # Strictly verify confidence threshold
            if (
                confidence >= LLM_CONFIDENCE_THRESHOLD
                and matched_utr
                and matched_utr not in matched_bank_utrs
            ):
                matched_payments.add(p_id)
                matched_bank_utrs.add(matched_utr)

                payment_matches[p_id] = {
                    "matched_partner": matched_utr,
                    "layer": layer_label,
                    "confidence": confidence,
                    "notes": (
                        f"{layer_label} (Conf: {confidence}): "
                        f"{reasoning}"
                    )
                }

                bank_matches[matched_utr] = {
                    "matched_partner": p_id,
                    "layer": layer_label,
                    "confidence": confidence,
                    "notes": (
                        f"{layer_label} with payment {p_id}: "
                        f"{reasoning}"
                    )
                }

                layer_counts["layer_3_llm"] += 1
                layer_3_engines[engine] += 1

            else:
                # LLM confidence was below threshold
                # -> Route to Exceptions
                pass

    # ==========================================
    # LAYER 4: EXCEPTIONS ENGINE
    # ==========================================
    # Unmatched Payments
    for p in payments:
        p_id = p["order_id"]

        if p_id not in matched_payments:
            p_amt = p["amount"]
            p_date = p["date"]

            # Determine machine-readable reason code
            nearby_bank = [
                b for b in bank_entries
                if abs(b["amount"] - p_amt) < 100.0
            ]

            narr_bank = [
                b for b in bank_entries
                if p_id.lower() in b["narration"].lower()
            ]

            if narr_bank:
                reason_code = "AMOUNT_MISMATCH"
                what_tried = (
                    f"Order ID found in bank narration, but amount diff "
                    f"({abs(narr_bank[0]['amount'] - p_amt):.2f}) "
                    f"exceeded fee tolerance."
                )

            elif nearby_bank:
                reason_code = "LOW_CONFIDENCE"
                what_tried = (
                    f"Found {len(nearby_bank)} candidate bank entries, "
                    f"but confidence score fell below threshold "
                    f"({LLM_CONFIDENCE_THRESHOLD})."
                )

            else:
                reason_code = "NO_CANDIDATE"
                what_tried = (
                    "No candidate bank entry found within amount "
                    "and date bounds."
                )

            exceptions.append({
                "record_id": p_id,
                "source": "GATEWAY_PAYMENT",
                "amount": f"{p_amt:.2f}",
                "date": p_date.strftime("%Y-%m-%d"),
                "customer_name": p["customer_name"],
                "reason_code": reason_code,
                "what_was_tried": what_tried
            })

            layer_counts["layer_4_exceptions"] += 1

    # Unmatched Bank Entries
    for b in bank_entries:
        utr = b["utr"]

        if utr not in matched_bank_utrs:
            exceptions.append({
                "record_id": utr,
                "source": "BANK_STATEMENT",
                "amount": f"{b['amount']:.2f}",
                "date": b["date"].strftime("%Y-%m-%d"),
                "customer_name": "N/A",
                "reason_code": "UNMATCHED_BANK_CREDIT",
                "what_was_tried": (
                    f"Bank credit of {b['amount']} has no "
                    f"corresponding payment in gateway export. "
                    f"Narration: {b['narration']}"
                )
            })

    # ==========================================
    # COMPILING AUDIT TRAIL FOR EVERY SINGLE RECORD
    # ==========================================
    for p in payments:
        p_id = p["order_id"]

        if p_id in payment_matches:
            m = payment_matches[p_id]

            audit_trail.append({
                "record_id": p_id,
                "source": "PAYMENT",
                "amount": f"{p['amount']:.2f}",
                "date": p["date"].strftime("%Y-%m-%d"),
                "status": "MATCHED",
                "matched_partner": m["matched_partner"],
                "layer_resolved": m["layer"],
                "confidence_score": m["confidence"],
                "audit_notes": m["notes"]
            })

        else:
            exp = next(
                (
                    e for e in exceptions
                    if e["record_id"] == p_id
                ),
                None
            )

            audit_trail.append({
                "record_id": p_id,
                "source": "PAYMENT",
                "amount": f"{p['amount']:.2f}",
                "date": p["date"].strftime("%Y-%m-%d"),
                "status": "UNMATCHED",
                "matched_partner": "NONE",
                "layer_resolved": "Layer 4 - Exception",
                "confidence_score": 0.0,
                "audit_notes": (
                    exp["what_was_tried"]
                    if exp
                    else "Unresolved exception."
                )
            })

    for b in bank_entries:
        utr = b["utr"]

        if utr in bank_matches:
            m = bank_matches[utr]

            audit_trail.append({
                "record_id": utr,
                "source": "BANK_STATEMENT",
                "amount": f"{b['amount']:.2f}",
                "date": b["date"].strftime("%Y-%m-%d"),
                "status": "MATCHED",
                "matched_partner": m["matched_partner"],
                "layer_resolved": m["layer"],
                "confidence_score": m["confidence"],
                "audit_notes": m["notes"]
            })

        else:
            exp = next(
                (
                    e for e in exceptions
                    if e["record_id"] == utr
                ),
                None
            )

            audit_trail.append({
                "record_id": utr,
                "source": "BANK_STATEMENT",
                "amount": f"{b['amount']:.2f}",
                "date": b["date"].strftime("%Y-%m-%d"),
                "status": "UNMATCHED",
                "matched_partner": "NONE",
                "layer_resolved": "Layer 4 - Exception",
                "confidence_score": 0.0,
                "audit_notes": (
                    exp["what_was_tried"]
                    if exp
                    else "Unmatched bank line item."
                )
            })

    # ==========================================
    # CALCULATE EXACT COMPUTED MATCH RATE %
    # ==========================================
    total_payments_cnt = len(payments)
    total_matched_cnt = len(matched_payments)
    total_unmatched_cnt = (
        total_payments_cnt - total_matched_cnt
    )

    match_rate_pct = round(
        (total_matched_cnt / total_payments_cnt) * 100.0,
        2
    )

    # ==========================================
    # SAVE REPORT.JSON
    # ==========================================
    report_data = {
        "summary": {
            "total_gateway_payments": total_payments_cnt,
            "total_bank_statement_lines": len(bank_entries),
            "matched_payments": total_matched_cnt,
            "unmatched_payments": total_unmatched_cnt,
            "match_rate_pct": match_rate_pct,
            "total_records_processed": (
                len(payments) + len(bank_entries)
            )
        },
        "layer_breakdown": {
            "layer_1_exact_match": layer_counts["layer_1_exact"],
            "layer_2_fuzzy_match": layer_counts["layer_2_fuzzy"],
            "layer_3_llm_match": layer_counts["layer_3_llm"],
            "layer_4_exceptions": layer_counts["layer_4_exceptions"]
        },
        "layer_3_decided_by": layer_3_engines,
        "exceptions_summary": {
            "total_exceptions": len(exceptions),
            "reason_code_counts": (
                pd.DataFrame(exceptions)["reason_code"]
                .value_counts()
                .to_dict()
                if exceptions
                else {}
            )
        },
        "configuration": {
            "fee_tolerance_pct": FEE_TOLERANCE_PCT,
            "max_date_lag_days": MAX_DATE_LAG_DAYS,
            "fuzzy_name_threshold": FUZZY_NAME_THRESHOLD,
            "llm_confidence_threshold": LLM_CONFIDENCE_THRESHOLD
        }
    }

    with open(
        "report.json",
        "w",
        encoding="utf-8"
    ) as f:
        json.dump(
            report_data,
            f,
            indent=2
        )

    # ==========================================
    # SAVE EXCEPTIONS.CSV
    # ==========================================
    with open(
        "exceptions.csv",
        "w",
        newline="",
        encoding="utf-8"
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "record_id",
                "source",
                "amount",
                "date",
                "customer_name",
                "reason_code",
                "what_was_tried"
            ]
        )

        writer.writeheader()
        writer.writerows(exceptions)

    # ==========================================
    # SAVE AUDIT_LOG.CSV
    # ==========================================
    with open(
        "audit_log.csv",
        "w",
        newline="",
        encoding="utf-8"
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "record_id",
                "source",
                "amount",
                "date",
                "status",
                "matched_partner",
                "layer_resolved",
                "confidence_score",
                "audit_notes"
            ]
        )

        writer.writeheader()
        writer.writerows(audit_trail)

    # ==========================================
    # PRINT SUMMARY TO CONSOLE
    # ==========================================
    print("\n========================================================")
    print("      RAZORPAY RECONCILIATION AGENT — RUN SUMMARY       ")
    print("========================================================")
    print(
        f" Total Gateway Payments  : {total_payments_cnt}"
    )
    print(
        f" Total Bank Statement    : {len(bank_entries)}"
    )
    print(
        f" Matched Payments        : {total_matched_cnt}"
    )
    print(
        f" Unmatched Payments      : {total_unmatched_cnt}"
    )
    print(
        f" COMPUTED MATCH RATE %   : {match_rate_pct}%"
    )
    print("--------------------------------------------------------")
    print(" LAYER MATCH BREAKDOWN:")
    print(
        f"  • Layer 1 (Exact Match)     : "
        f"{layer_counts['layer_1_exact']}"
    )
    print(
        f"  • Layer 2 (Fuzzy / Rules)   : "
        f"{layer_counts['layer_2_fuzzy']}"
    )
    print(
        f"  • Layer 3 (Ambiguous)       : "
        f"{layer_counts['layer_3_llm']} "
        f"(Gemini {layer_3_engines['gemini']}, local rules {layer_3_engines['local_rules']})"
    )
    print(
        f"  • Layer 4 (Exceptions)      : "
        f"{layer_counts['layer_4_exceptions']}"
    )
    print("--------------------------------------------------------")
    print(
        " Saved artifacts: "
        "report.json, exceptions.csv, audit_log.csv"
    )
    print("========================================================\n")


    return report_data


if __name__ == "__main__":
    run_reconciliation()
