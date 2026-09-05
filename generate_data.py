"""
Synthetic Data Generator for Razorpay Multi-Source Reconciliation Agent
Track 04: AI Finance Controller

Generates:
1. payments.csv - Gateway payment records
2. bank_statement.csv - Bank statement line items

Injected edge cases:
- 1:1 Exact matches (~70%)
- Gateway MDR fee deductions (~2% difference)
- Settlement date lags (1-3 days shift)
- Split settlements (1 payment -> 2 bank credits)
- Ambiguous/Fuzzy narration matches (missing order_id, customer abbreviations)
- Unmatched gateway payments (no bank credit)
- Unmatched bank credits (direct bank interest/transfers)
"""

import csv
import random
from datetime import datetime, timedelta

def generate_synthetic_data(num_exact=42, seed=42):
    random.seed(seed)
    
    payments = []
    bank_statements = []
    
    base_date = datetime(2026, 3, 1)
    
    customer_names = [
        "Aarav Sharma", "Aditi Rao", "Amit Patel", "Ananya Deshmukh", "Ananya Roy",
        "Arjun Verma", "Bhavya Nair", "Deepak Gupta", "Devansh Joshi", "Divya Menon",
        "Ishaan Kulkarni", "Kavya Iyer", "Karan Malhotra", "Meera Sen", "Neha Agarwal",
        "Nikhil Bansal", "Pooja Reddy", "Pranav Hegde", "Priya Saxena", "Rahul Sundaram",
        "Rohan Kapoor", "Riya Singh", "Sameer Bhatt", "Siddharth Jain", "Sneha Mukherjee",
        "Tanvi Shah", "Utkarsh Choudhury", "Vaishnavi Pillai", "Varun Mehta", "Yash Chopra",
        "Vikram Das", "Swati Bose", "Gaurav Shinde", "Tarun Kaushik", "Nisha Rastogi",
        "Manish Tiwari", "Preeti Sinha", "Suresh Nambiar", "Rajesh Khanna", "Archana Bhat",
        "Harish Varma", "Sunita Thakur"
    ]
    
    methods = ["UPI", "CREDIT_CARD", "NETBANKING", "DEBIT_CARD"]
    
    order_counter = 1001
    utr_counter = 5001
    
    # ----------------------------------------------------
    # Category 1: Clean 1:1 Matches (~42 records)
    # ----------------------------------------------------
    for i in range(num_exact):
        order_id = f"ORD-{order_counter}"
        utr = f"UTR{utr_counter}"
        cust = customer_names[i % len(customer_names)]
        amount = round(random.uniform(500.0, 25000.0), 2)
        date_offset = random.randint(0, 5)
        p_date = base_date + timedelta(days=date_offset)
        date_str = p_date.strftime("%Y-%m-%d")
        method = random.choice(methods)
        
        payments.append({
            "order_id": order_id,
            "amount": f"{amount:.2f}",
            "date": date_str,
            "customer_name": cust,
            "payment_method": method
        })
        
        # Narration explicitly contains order_id and customer name
        narration = f"{method}/CR/{utr}/{order_id}/{cust.replace(' ', '_')}/RAZORPAY"
        bank_statements.append({
            "utr": utr,
            "amount": f"{amount:.2f}",
            "date": date_str,
            "narration": narration
        })
        
        order_counter += 1
        utr_counter += 1
        
    # ----------------------------------------------------
    # Category 2: Gateway Fee Deductions (4 records)
    # ----------------------------------------------------
    fee_cases = [
        (10000.00, 0.02, "ORD-1043", "Rohan Sharma", "NETBANKING"),    # 2.0% MDR fee -> ₹9800.00 bank credit
        (15500.00, 0.018, "ORD-1044", "Kavya Iyer", "CREDIT_CARD"),    # 1.8% fee -> ₹15221.00
        (8200.00, 0.022, "ORD-1045", "Deepak Gupta", "CREDIT_CARD"),   # 2.2% fee -> ₹8019.60
        (25000.00, 0.02, "ORD-1046", "Ananya Deshmukh", "NETBANKING")   # 2.0% fee -> ₹24500.00
    ]
    
    for base_amt, fee_pct, order_id, cust, method in fee_cases:
        utr = f"UTR{utr_counter}"
        p_date = base_date + timedelta(days=2)
        date_str = p_date.strftime("%Y-%m-%d")
        
        payments.append({
            "order_id": order_id,
            "amount": f"{base_amt:.2f}",
            "date": date_str,
            "customer_name": cust,
            "payment_method": method
        })
        
        net_amt = round(base_amt * (1 - fee_pct), 2)
        narration = f"{method}/CR/{utr}/{order_id}/RZP_SETTLE_NET_FEE"
        bank_statements.append({
            "utr": utr,
            "amount": f"{net_amt:.2f}",
            "date": date_str,
            "narration": narration
        })
        order_counter += 1
        utr_counter += 1

    # ----------------------------------------------------
    # Category 3: Settlement Date Lag (4 records)
    # ----------------------------------------------------
    lag_cases = [
        (4500.00, 2, "ORD-1047", "Vikram Das", "UPI"),         # 2 days lag
        (18900.00, 3, "ORD-1048", "Meera Sen", "NETBANKING"),  # 3 days lag
        (3200.00, 1, "ORD-1049", "Archana Bhat", "UPI"),       # 1 day lag
        (14200.00, 3, "ORD-1050", "Tarun Kaushik", "DEBIT_CARD") # 3 days lag
    ]
    
    for amt, lag_days, order_id, cust, method in lag_cases:
        utr = f"UTR{utr_counter}"
        p_date = base_date + timedelta(days=1)
        b_date = p_date + timedelta(days=lag_days)
        
        payments.append({
            "order_id": order_id,
            "amount": f"{amt:.2f}",
            "date": p_date.strftime("%Y-%m-%d"),
            "customer_name": cust,
            "payment_method": method
        })
        
        narration = f"ACH/CR/{utr}/{order_id}/SETTLEMENT_BATCH"
        bank_statements.append({
            "utr": utr,
            "amount": f"{amt:.2f}",
            "date": b_date.strftime("%Y-%m-%d"),
            "narration": narration
        })
        order_counter += 1
        utr_counter += 1

    # ----------------------------------------------------
    # Category 4: Split Settlement (1 payment -> 2 bank credits)
    # ----------------------------------------------------
    split_order_id = "ORD-1051"
    split_amt = 15000.00
    split_cust = "Sunita Thakur"
    p_date = base_date + timedelta(days=3)
    
    payments.append({
        "order_id": split_order_id,
        "amount": f"{split_amt:.2f}",
        "date": p_date.strftime("%Y-%m-%d"),
        "customer_name": split_cust,
        "payment_method": "NETBANKING"
    })
    
    # Split into 10,000 + 5,000
    utr1 = f"UTR{utr_counter}"
    utr_counter += 1
    utr2 = f"UTR{utr_counter}"
    utr_counter += 1
    
    bank_statements.append({
        "utr": utr1,
        "amount": "10000.00",
        "date": (p_date + timedelta(days=1)).strftime("%Y-%m-%d"),
        "narration": f"BANK_TRF/CR/{utr1}/{split_order_id}_PART1/RAZORPAY"
    })
    bank_statements.append({
        "utr": utr2,
        "amount": "5000.00",
        "date": (p_date + timedelta(days=1)).strftime("%Y-%m-%d"),
        "narration": f"BANK_TRF/CR/{utr2}/{split_order_id}_PART2/RAZORPAY"
    })
    order_counter += 1

    # ----------------------------------------------------
    # Category 5: Ambiguous / Near-Duplicates (3 records)
    # ----------------------------------------------------
    ambiguous_cases = [
        # ORD-1052: Customer "Rohan Verma", bank narration missing order_id, has abbreviation "R_Verma"
        ("ORD-1052", 6400.00, "Rohan Verma", "UPI", "UPI/CR/UTR5055/R_Verma_Payment/RZP", 1),
        # ORD-1053: Customer "Aarav Patel", narration has "APatel_Remit", date 2 days lag
        ("ORD-1053", 8500.00, "Aarav Patel", "NETBANKING", "NEFT/CR/UTR5056/APatel_Remit/BANK", 2),
        # ORD-1054: Customer "Priya Saxena", amount ₹11940.00 (fee) + narration "Priya_Saxena_Settle"
        ("ORD-1054", 12000.00, "Priya Saxena", "CREDIT_CARD", "IMPS/CR/UTR5057/Priya_Saxena_Settle", 1)
    ]
    
    for order_id, amt, cust, method, narration, lag in ambiguous_cases:
        utr = f"UTR{utr_counter}"
        p_date = base_date + timedelta(days=4)
        b_date = p_date + timedelta(days=lag)
        
        payments.append({
            "order_id": order_id,
            "amount": f"{amt:.2f}",
            "date": p_date.strftime("%Y-%m-%d"),
            "customer_name": cust,
            "payment_method": method
        })
        
        # Bank entry with ambiguous narration (no order_id explicitly written!)
        b_amt = amt if "11940" not in narration else 11940.00
        bank_statements.append({
            "utr": utr,
            "amount": f"{b_amt:.2f}",
            "date": b_date.strftime("%Y-%m-%d"),
            "narration": narration
        })
        order_counter += 1
        utr_counter += 1

    # ----------------------------------------------------
    # Category 6A: Unmatched Gateway Payments (3 records - No bank credit exists)
    # ----------------------------------------------------
    unmatched_payments = [
        ("ORD-1055", 7200.00, "Harish Varma", "CREDIT_CARD", "2026-03-05"), # Failed settlement
        ("ORD-1056", 3100.00, "Nisha Rastogi", "UPI", "2026-03-06"),      # Chargeback hold
        ("ORD-1057", 19500.00, "Rajesh Khanna", "NETBANKING", "2026-03-07") # Pending payout
    ]
    for order_id, amt, cust, method, p_date_str in unmatched_payments:
        payments.append({
            "order_id": order_id,
            "amount": f"{amt:.2f}",
            "date": p_date_str,
            "customer_name": cust,
            "payment_method": method
        })
        order_counter += 1

    # ----------------------------------------------------
    # Category 6B: Unmatched Bank Credits (3 records - No gateway payment exists)
    # ----------------------------------------------------
    unmatched_bank = [
        ("UTR9001", "450.00", "2026-03-02", "CREDIT_INTEREST/HDFC_BANK_SAVINGS"),
        ("UTR9002", "3200.00", "2026-03-05", "TAX_REFUND/INCOME_TAX_DEPT_GOI"),
        ("UTR9003", "50000.00", "2026-03-08", "DIRECT_WIRE/CORP_INVESTOR_TRF")
    ]
    for utr, amt_str, b_date_str, narration in unmatched_bank:
        bank_statements.append({
            "utr": utr,
            "amount": amt_str,
            "date": b_date_str,
            "narration": narration
        })

    # Shuffle bank statements slightly to simulate realistic real-world out-of-order bank feeds
    random.shuffle(bank_statements)

    # Write payments.csv
    with open("payments.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["order_id", "amount", "date", "customer_name", "payment_method"])
        writer.writeheader()
        writer.writerows(payments)

    # Write bank_statement.csv
    with open("bank_statement.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["utr", "amount", "date", "narration"])
        writer.writeheader()
        writer.writerows(bank_statements)

    print(f"✅ Generated dataset successfully!")
    print(f"   • payments.csv: {len(payments)} records")
    print(f"   • bank_statement.csv: {len(bank_statements)} records")
    print(f"   • Total records generated: {len(payments) + len(bank_statements)}")

if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding='utf-8')
    generate_synthetic_data()
