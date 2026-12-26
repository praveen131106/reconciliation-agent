"""
Streamlit Web Dashboard for Razorpay Reconciliation Agent
Track 04: AI Finance Controller
"""

import streamlit as st
import pandas as pd
import json
import os
import subprocess
import sys

st.set_page_config(
    page_title="Razorpay AI Reconciliation Controller",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom Styling
st.markdown("""
<style>
    .main-header {
        font-size: 2.2rem;
        font-weight: 700;
        color: #0F62FE;
        margin-bottom: 0.2rem;
    }
    .sub-header {
        font-size: 1.1rem;
        color: #6E7681;
        margin-bottom: 2rem;
    }
    .metric-card {
        background-color: #1F2937;
        border-radius: 8px;
        padding: 1.2rem;
        box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1);
        text-align: center;
        border: 1px solid #374151;
    }
    .metric-val {
        font-size: 2.2rem;
        font-weight: 800;
        color: #60A5FA;
    }
    .metric-lbl {
        font-size: 0.9rem;
        color: #9CA3AF;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
</style>
""", unsafe_allow_html=True)

st.markdown('<div class="main-header">⚡ Razorpay AI Finance Controller</div>', unsafe_allow_html=True)
st.markdown('<div class="sub-header">Multi-Source Financial Reconciliation Engine (Gateway Payments vs Bank Feeds)</div>', unsafe_allow_html=True)

# Sidebar controls
st.sidebar.image("https://razorpay.com/assets/razorpay-logo.svg", width=180)
st.sidebar.markdown("---")
st.sidebar.header("⚙️ Rule Guardrails")
fee_tol = st.sidebar.slider("Gateway Fee Tolerance %", 0.0, 5.0, 2.5, 0.1) / 100.0
date_lag = st.sidebar.slider("Max Settlement Lag (Days)", 0, 7, 3)
llm_thresh = st.sidebar.slider("LLM Confidence Threshold", 0.50, 0.95, 0.75, 0.05)

# The run button comes after the sliders so that their values are used
if st.sidebar.button("🔄 Generate & Run Full Batch", type="primary", use_container_width=True):
    run_env = {
        **os.environ,
        "FEE_TOLERANCE_PCT": str(fee_tol),
        "MAX_DATE_LAG_DAYS": str(date_lag),
        "LLM_CONFIDENCE_THRESHOLD": str(llm_thresh),
    }
    with st.spinner("Generating synthetic data and running reconciliation pipeline..."):
        subprocess.run([sys.executable, "generate_data.py"], check=True)
        subprocess.run([sys.executable, "reconcile.py"], check=True, env=run_env)
    st.cache_data.clear()
    st.sidebar.success("Pipeline executed successfully!")

# Load data artifacts
@st.cache_data(ttl=5)
def load_artifacts():
    report, exceptions_df, audit_df = None, None, None
    if os.path.exists("report.json"):
        with open("report.json", "r", encoding="utf-8") as f:
            report = json.load(f)
    if os.path.exists("exceptions.csv"):
        exceptions_df = pd.read_csv("exceptions.csv")
    if os.path.exists("audit_log.csv"):
        audit_df = pd.read_csv("audit_log.csv")
    return report, exceptions_df, audit_df

report, exceptions_df, audit_df = load_artifacts()

if report:
    summary = report["summary"]
    layers = report["layer_breakdown"]
    
    # Top KPI Cards
    col1, col2, col3, col4, col5 = st.columns(5)
    with col1:
        st.metric("Total Payments", summary["total_gateway_payments"])
    with col2:
        st.metric("Bank Line Items", summary["total_bank_statement_lines"])
    with col3:
        st.metric("Matched Payments", summary["matched_payments"])
    with col4:
        st.metric("Unmatched Payments", summary["unmatched_payments"])
    with col5:
        st.metric("Match Rate %", f"{summary['match_rate_pct']}%")
        
    st.markdown("---")
    
    tab1, tab2, tab3 = st.tabs(["📊 Matching Layer Breakdown", "⚠️ Exceptions List", "🔍 Complete Audit Trail"])
    
    with tab1:
        col_chart, col_details = st.columns([3, 2])
        with col_chart:
            st.subheader("Matching Distribution by Layer")
            layer_data = pd.DataFrame({
                "Layer": ["Layer 1 (Exact)", "Layer 2 (Fuzzy / Rules)", "Layer 3 (Ambiguous)", "Layer 4 (Exceptions)"],
                "Count": [
                    layers["layer_1_exact_match"],
                    layers["layer_2_fuzzy_match"],
                    layers["layer_3_llm_match"],
                    layers["layer_4_exceptions"]
                ]
            })
            st.bar_chart(layer_data.set_index("Layer"))
            
        with col_details:
            st.subheader("Layer Performance")
            st.write(f"• **Layer 1 (Exact Amount, Date & Order ID)**: {layers['layer_1_exact_match']} matches")
            st.write(f"• **Layer 2 (Fee Variance & Settlement Lag)**: {layers['layer_2_fuzzy_match']} matches")
            st.write(f"• **Layer 3 (Gemini, or local rules without a key)**: {layers['layer_3_llm_match']} matches")
            st.write(f"• **Layer 4 (Unresolved Exceptions)**: {layers['layer_4_exceptions']} records")
            
            st.markdown("---")
            st.subheader("Configured Guardrails")
            st.json(report["configuration"])
            
    with tab2:
        st.subheader("Honest Exception Report (Unresolved Records)")
        if exceptions_df is not None and not exceptions_df.empty:
            source_filter = st.multiselect("Filter by Source", exceptions_df["source"].unique(), default=exceptions_df["source"].unique())
            reason_filter = st.multiselect("Filter by Reason Code", exceptions_df["reason_code"].unique(), default=exceptions_df["reason_code"].unique())
            
            filtered_exp = exceptions_df[
                (exceptions_df["source"].isin(source_filter)) & 
                (exceptions_df["reason_code"].isin(reason_filter))
            ]
            st.dataframe(filtered_exp, use_container_width=True)
            
            # Download Exception CSV button
            csv_exp = filtered_exp.to_csv(index=False).encode('utf-8')
            st.download_button("📥 Download Exceptions CSV", csv_exp, "exceptions.csv", "text/csv")
        else:
            st.info("No exceptions generated.")

    with tab3:
        st.subheader("Complete Record Audit Log")
        if audit_df is not None and not audit_df.empty:
            status_filter = st.radio("Filter Status", ["ALL", "MATCHED", "UNMATCHED"], horizontal=True)
            search_query = st.text_input("Search Record ID / Partner UTR", "")
            
            filtered_audit = audit_df.copy()
            if status_filter != "ALL":
                filtered_audit = filtered_audit[filtered_audit["status"] == status_filter]
            if search_query:
                filtered_audit = filtered_audit[
                    filtered_audit["record_id"].str.contains(search_query, case=False, na=False) |
                    filtered_audit["matched_partner"].str.contains(search_query, case=False, na=False)
                ]
                
            st.dataframe(filtered_audit, use_container_width=True)
            
            csv_audit = filtered_audit.to_csv(index=False).encode('utf-8')
            st.download_button("📥 Download Full Audit Log CSV", csv_audit, "audit_log.csv", "text/csv")
else:
    st.warning("No reconciliation report found. Click 'Generate & Run Full Batch' in the sidebar to execute the pipeline.")
