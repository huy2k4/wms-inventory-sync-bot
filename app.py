"""
================================================================================
  Automated Inventory Data Sync Bot — Streamlit UI
  app.py  |  Version 2.0.0
================================================================================
"""

import json
import time
import logging
import traceback

import streamlit as st
import pandas as pd

from inventory_sync_bot import InventorySyncBot

# ─── Page Config ──────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Inventory Sync Bot",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─── Custom CSS ───────────────────────────────────────────────────────────────
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');

    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }

    .main { background-color: #0e1117; }

    /* Hero Banner */
    .hero {
        background: linear-gradient(135deg, #1a1f2e 0%, #0d1117 50%, #1a1f2e 100%);
        border: 1px solid #30363d;
        border-radius: 16px;
        padding: 2.5rem 2rem;
        margin-bottom: 2rem;
        text-align: center;
    }
    .hero h1 {
        font-size: 2.2rem;
        font-weight: 700;
        background: linear-gradient(90deg, #58a6ff, #a371f7, #58a6ff);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin-bottom: 0.4rem;
    }
    .hero p {
        color: #8b949e;
        font-size: 1rem;
        margin: 0;
    }

    /* Metric Cards */
    .metric-card {
        background: #161b22;
        border: 1px solid #30363d;
        border-radius: 12px;
        padding: 1.2rem 1.5rem;
        text-align: center;
        transition: border-color 0.2s;
    }
    .metric-card:hover { border-color: #58a6ff; }
    .metric-label {
        color: #8b949e;
        font-size: 0.78rem;
        font-weight: 500;
        text-transform: uppercase;
        letter-spacing: 0.08em;
        margin-bottom: 0.4rem;
    }
    .metric-value {
        font-size: 2.2rem;
        font-weight: 700;
        line-height: 1;
    }
    .metric-ok       { color: #3fb950; }
    .metric-replen   { color: #d29922; }
    .metric-critical { color: #f85149; }
    .metric-total    { color: #58a6ff; }

    /* Status badges in table */
    .badge-ok       { background:#1a3a1f; color:#3fb950; padding:2px 10px; border-radius:20px; font-size:0.78rem; font-weight:600; }
    .badge-replen   { background:#3a2a00; color:#d29922; padding:2px 10px; border-radius:20px; font-size:0.78rem; font-weight:600; }
    .badge-critical { background:#3a0f0f; color:#f85149; padding:2px 10px; border-radius:20px; font-size:0.78rem; font-weight:600; }

    /* Log container */
    .log-box {
        background: #0d1117;
        border: 1px solid #30363d;
        border-radius: 10px;
        padding: 1rem 1.2rem;
        font-family: 'Fira Code', monospace;
        font-size: 0.8rem;
        max-height: 320px;
        overflow-y: auto;
        line-height: 1.7;
    }
    .log-info    { color: #58a6ff; }
    .log-warning { color: #d29922; }
    .log-error   { color: #f85149; }

    /* Section header */
    .section-header {
        font-size: 0.72rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.1em;
        color: #58a6ff;
        margin-bottom: 0.6rem;
    }

    /* Run button */
    .stButton > button {
        width: 100%;
        background: linear-gradient(135deg, #238636, #2ea043);
        color: white;
        font-weight: 600;
        font-size: 1rem;
        padding: 0.65rem;
        border: none;
        border-radius: 8px;
        transition: opacity 0.2s;
    }
    .stButton > button:hover { opacity: 0.85; }

    /* Sidebar */
    [data-testid="stSidebar"] {
        background-color: #161b22;
        border-right: 1px solid #30363d;
    }

    /* Divider */
    hr { border-color: #30363d; }
</style>
""", unsafe_allow_html=True)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def has_cloud_secrets() -> bool:
    """Safely check if Streamlit Cloud secrets are configured."""
    try:
        return "gcp_service_account" in st.secrets
    except Exception:
        return False


def load_credentials(source: str) -> dict:
    """
    Load service account credentials.
    Priority: st.secrets → uploaded file → local file path.
    """
    # 1. Streamlit Cloud secrets
    if has_cloud_secrets():
        return dict(st.secrets["gcp_service_account"])

    # 2. Uploaded via UI (stored in session_state)
    if source == "upload" and "creds_dict" in st.session_state:
        return st.session_state["creds_dict"]

    # 3. Local file fallback
    with open("service_account.json") as f:
        return json.load(f)


def badge(status: str) -> str:
    if "CRITICAL" in status:
        return f'<span class="badge-critical">{status}</span>'
    if "REPLENISHMENT" in status:
        return f'<span class="badge-replen">{status}</span>'
    return f'<span class="badge-ok">{status}</span>'


# ─── Hero ─────────────────────────────────────────────────────────────────────
st.markdown("""
<div class="hero">
    <h1>🤖 Inventory Data Sync Bot</h1>
    <p>WMS Integration Pipeline — Extract → Clean → Analyze → Sync to Google Sheets</p>
</div>
""", unsafe_allow_html=True)


# ─── Sidebar ──────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("### ⚙️ Configuration")
    st.markdown("---")

    sheet_name = st.text_input(
        "Google Sheet Name",
        value="WMS_Dashboard",
        placeholder="e.g. WMS_Dashboard",
        help="Exact name of your Google Spreadsheet",
    )

    st.markdown("---")
    st.markdown('<p class="section-header">📂 Data Source</p>', unsafe_allow_html=True)

    data_source = st.radio(
        "Input CSV",
        ["Use sample data", "Upload CSV file"],
        index=0,
    )

    uploaded_csv = None
    if data_source == "Upload CSV file":
        uploaded_csv = st.file_uploader(
            "Upload WMS CSV export",
            type=["csv"],
            help="Must contain: SKU_ID, Product_Name, Warehouse_Zone, Bin_Location, Current_Stock, Minimum_Threshold, Last_Updated",
        )

    st.markdown("---")
    st.markdown('<p class="section-header">🔐 Credentials</p>', unsafe_allow_html=True)

    creds_source = "auto"
    if not has_cloud_secrets():
        creds_option = st.radio(
            "Service Account JSON",
            ["Use local file", "Upload JSON"],
            index=0,
        )
        if creds_option == "Upload JSON":
            creds_source = "upload"
            creds_file = st.file_uploader("Upload service_account.json", type=["json"])
            if creds_file:
                st.session_state["creds_dict"] = json.load(creds_file)
                st.success("Credentials loaded ✅")
        else:
            creds_source = "local"

    st.markdown("---")
    run_btn = st.button("▶ Run Sync Bot", use_container_width=True)

    st.markdown("---")
    with st.expander("ℹ️ Required CSV Columns"):
        st.markdown("""
- `SKU_ID`
- `Product_Name`
- `Warehouse_Zone`
- `Bin_Location`
- `Current_Stock`
- `Minimum_Threshold`
- `Last_Updated`
        """)


# ─── Main Content ─────────────────────────────────────────────────────────────

# Preview pane (before run)
if not run_btn:
    col_l, col_r = st.columns([1, 1], gap="large")
    with col_l:
        st.markdown("#### 📋 Pipeline Steps")
        steps = [
            ("1", "EXTRACT",   "Load CSV data into pandas DataFrame"),
            ("2", "CLEAN",     "Fill missing Bin_Location → UNASSIGNED"),
            ("3", "ANALYZE",   "Detect low stock & critical items"),
            ("4", "SORT",      "Sort by Warehouse_Zone for pickers"),
            ("5", "ENRICH",    "Add Sync_Time audit column"),
            ("6", "SYNC",      "Batch push to Google Sheets (1 API call)"),
        ]
        for num, name, desc in steps:
            st.markdown(
                f"<div style='display:flex;align-items:center;gap:12px;padding:8px 0;"
                f"border-bottom:1px solid #21262d'>"
                f"<span style='background:#1f2937;color:#58a6ff;font-weight:700;"
                f"font-size:0.8rem;padding:4px 10px;border-radius:6px'>{num}</span>"
                f"<span style='color:#f0f6fc;font-weight:600;min-width:80px'>{name}</span>"
                f"<span style='color:#8b949e;font-size:0.85rem'>{desc}</span>"
                f"</div>",
                unsafe_allow_html=True,
            )

    with col_r:
        st.markdown("#### 📊 Sample Data Preview")
        try:
            sample_df = pd.read_csv("mock_inventory_data.csv")
            st.dataframe(
                sample_df.head(8),
                use_container_width=True,
                hide_index=True,
            )
        except Exception:
            st.info("Sample data not found. Upload a CSV to get started.")


# ─── Run Pipeline ─────────────────────────────────────────────────────────────
if run_btn:
    if not sheet_name.strip():
        st.error("❌ Please enter a Google Sheet name.")
        st.stop()

    # Collect logs
    log_lines = []
    log_placeholder = st.empty()

    def stream_log(level: str, msg: str):
        css_class = {"INFO": "log-info", "WARNING": "log-warning", "ERROR": "log-error"}.get(level, "log-info")
        ts = time.strftime("%H:%M:%S")
        log_lines.append(f'<span class="{css_class}">[{ts}] {level:7s} | {msg}</span>')
        log_placeholder.markdown(
            f'<div class="log-box">{"<br>".join(log_lines)}</div>',
            unsafe_allow_html=True,
        )

    st.markdown("#### 🔄 Live Execution Log")
    log_placeholder.markdown(
        '<div class="log-box"><span class="log-info">Initialising bot...</span></div>',
        unsafe_allow_html=True,
    )

    try:
        creds = load_credentials(creds_source)
        file_bytes = uploaded_csv.read() if uploaded_csv else None

        bot = InventorySyncBot(
            sheet_name    = sheet_name.strip(),
            credentials   = creds,
            log_callback  = stream_log,
            csv_path      = "mock_inventory_data.csv" if not uploaded_csv else None,
        )

        with st.spinner(""):
            results = bot.run(file_bytes=file_bytes)

        st.success(f"✅ Sync complete in **{results['elapsed']}s** — {results['total']} records pushed to Google Sheets!")

        # ── Metric Cards ──────────────────────────────────────────────────
        st.markdown("---")
        st.markdown("#### 📊 Results Summary")

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.markdown(f"""<div class="metric-card">
                <div class="metric-label">Total SKUs</div>
                <div class="metric-value metric-total">{results['total']}</div>
            </div>""", unsafe_allow_html=True)
        with c2:
            st.markdown(f"""<div class="metric-card">
                <div class="metric-label">✅ OK</div>
                <div class="metric-value metric-ok">{results['ok']}</div>
            </div>""", unsafe_allow_html=True)
        with c3:
            st.markdown(f"""<div class="metric-card">
                <div class="metric-label">⚠️ Replenishment</div>
                <div class="metric-value metric-replen">{results['replenishment']}</div>
            </div>""", unsafe_allow_html=True)
        with c4:
            st.markdown(f"""<div class="metric-card">
                <div class="metric-label">🔴 Critical</div>
                <div class="metric-value metric-critical">{results['critical']}</div>
            </div>""", unsafe_allow_html=True)

        # ── Processed Data Table ───────────────────────────────────────────
        st.markdown("---")
        st.markdown("#### 📋 Processed Inventory Report")

        col_filter, col_zone = st.columns([2, 2])
        with col_filter:
            status_filter = st.multiselect(
                "Filter by Status",
                ["OK", "NEEDS REPLENISHMENT", "CRITICAL — ZERO STOCK"],
                default=["NEEDS REPLENISHMENT", "CRITICAL — ZERO STOCK"],
            )
        with col_zone:
            zone_options = sorted(bot.df["Warehouse_Zone"].unique().tolist())
            zone_filter  = st.multiselect("Filter by Zone", zone_options, default=zone_options)

        display_df = bot.df.copy()
        if status_filter:
            display_df = display_df[display_df["Restock_Status"].isin(status_filter)]
        if zone_filter:
            display_df = display_df[display_df["Warehouse_Zone"].isin(zone_filter)]

        # Colour-code the Restock_Status column
        def highlight_status(val):
            if "CRITICAL" in str(val):
                return "background-color: #3a0f0f; color: #f85149; font-weight: 600"
            if "REPLENISHMENT" in str(val):
                return "background-color: #3a2a00; color: #d29922; font-weight: 600"
            return "background-color: #1a3a1f; color: #3fb950; font-weight: 600"

        styled = (
            display_df[[
                "SKU_ID", "Product_Name", "Warehouse_Zone", "Bin_Location",
                "Current_Stock", "Minimum_Threshold", "Restock_Status", "Sync_Time"
            ]]
            .style
            .map(highlight_status, subset=["Restock_Status"])
        )
        st.dataframe(styled, use_container_width=True, hide_index=True)

        st.caption(f"Showing {len(display_df)} of {results['total']} records  •  Sync_Time: {results['sync_time']}")

        # ── Sheet Link ────────────────────────────────────────────────────
        st.markdown("---")
        st.info(
            f"📊 **Google Sheets updated!** Open your spreadsheet "
            f"**'{sheet_name}'** → tab **INVENTORY_REPORT** to see the full report.",
            icon="📊",
        )

    except Exception as e:
        st.error(f"❌ Bot encountered an error: {e}")
        with st.expander("📋 Full traceback"):
            st.code(traceback.format_exc())
