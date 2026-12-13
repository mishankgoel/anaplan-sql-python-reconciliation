"""Minimal & Elegant Multi-Page Web App for SQL & Anaplan Data Hub Reconciliation."""

from __future__ import annotations

import html
import io
import json
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from anaplan_recon.anaplan_client import AnaplanClient, AnaplanConfig  # noqa: E402
from anaplan_recon.charts import (  # noqa: E402
    build_plotly_account_breakdown_figure,
    build_plotly_dq_breakdown_figure,
    build_plotly_regional_rollup_figure,
    build_plotly_variance_figure,
)
from anaplan_recon.etl import run_etl_staging  # noqa: E402
from anaplan_recon.mock_anaplan_server import MockAnaplanV2Server  # noqa: E402
from anaplan_recon.pipeline import _execute_anaplan_sync, render_audit_markdown  # noqa: E402
from anaplan_recon.reconciler import audit_selective_access, reconcile_source_vs_spoke  # noqa: E402
from anaplan_recon.sql_source import (  # noqa: E402
    SQLSourceRepository,
    execute_readonly_sql,
    insert_gl_transactions,
    seed_erp_sqlite_database,
)

st.set_page_config(
    page_title="DataHub Reconcile Pro • Minimal & Elegant",
    page_icon="💠",
    layout="wide",
    initial_sidebar_state="expanded",
)

NAV_PAGES = [
    ("overview", "🏠 Overview"),
    ("ingest", "📤 Data Ingestion"),
    ("sql", "🗄️ SQL Workbench"),
    ("recon", "⚖️ Reconciliation"),
    ("api", "🔌 API v2 Lab"),
    ("rbac", "🔐 RBAC Manager"),
    ("reports", "📑 Audit Reports"),
]


def _inject_minimal_css() -> None:
    st.markdown(
        """
        <style>
        [data-testid="stHeader"] {
            background: transparent !important;
        }
        .block-container {
            max-width: 1360px;
            padding-top: 2.35rem;
            padding-left: 1.5rem;
            padding-right: 1.5rem;
            padding-bottom: 1.25rem;
        }
        /* Compact Clean White Left Sidebar */
        [data-testid="stSidebar"] {
            min-width: 222px !important;
            max-width: 222px !important;
            background-color: #ffffff;
            border-right: 1px solid #e2e8f0;
        }
        [data-testid="stSidebar"] .block-container {
            padding-top: 0.65rem;
            padding-left: 0.85rem;
            padding-right: 0.85rem;
            padding-bottom: 0.75rem;
        }
        .sidebar-brand {
            padding: 0 2px 8px 2px;
            margin-bottom: 4px;
            border-bottom: 1px solid #f1f5f9;
        }
        .sidebar-logo {
            font-size: 1.2rem;
            font-weight: 800;
            color: #2563eb;
            letter-spacing: -0.02em;
            line-height: 1.1;
        }
        .sidebar-name {
            font-size: 0.84rem;
            font-weight: 700;
            color: #0f172a;
            margin-top: 2px;
            line-height: 1.2;
        }
        /* Sidebar Nav Buttons */
        [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] {
            background: transparent !important;
            border: 1px solid transparent !important;
            color: #475569 !important;
            justify-content: flex-start !important;
            font-size: 0.82rem !important;
            font-weight: 500 !important;
            border-radius: 8px !important;
            padding: 0.24rem 0.6rem !important;
            min-height: 30px !important;
            box-shadow: none !important;
        }
        [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]:hover {
            background: #f8fafc !important;
            color: #0f172a !important;
        }
        [data-testid="stSidebar"] [data-testid="stBaseButton-primary"] {
            background: #eff6ff !important;
            border: 1px solid #dbeafe !important;
            color: #2563eb !important;
            justify-content: flex-start !important;
            font-size: 0.82rem !important;
            font-weight: 600 !important;
            border-radius: 8px !important;
            padding: 0.24rem 0.6rem !important;
            min-height: 30px !important;
            box-shadow: none !important;
        }
        [data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {
            display: flex;
            flex-direction: column;
            min-height: calc(100vh - 1.5rem);
        }
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
            flex: 1 1 auto;
            display: flex;
            flex-direction: column;
            gap: 0.35rem !important;
        }
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] > div:last-child {
            margin-top: auto !important;
        }
        .sidebar-card {
            margin-top: 6px;
            padding: 8px 10px;
            border-radius: 10px;
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            font-size: 0.72rem;
            color: #334155;
        }
        .sidebar-card-title {
            font-size: 0.62rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            color: #64748b;
            margin-bottom: 5px;
        }
        .sidebar-kv {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-top: 3px;
            font-size: 0.72rem;
            color: #475569;
        }
        .sidebar-kv strong {
            color: #0f172a;
            font-weight: 600;
        }
        .sidebar-bar-track {
            width: 100%;
            height: 5px;
            border-radius: 999px;
            background: #e2e8f0;
            overflow: hidden;
            margin: 3px 0 5px 0;
        }
        .sidebar-bar-fill {
            height: 100%;
            border-radius: 999px;
            background: linear-gradient(90deg, #2563eb 0%, #3b82f6 100%);
        }
        .sidebar-flow-item {
            display: flex;
            align-items: center;
            gap: 6px;
            font-size: 0.71rem;
            color: #475569;
            margin-top: 3px;
        }
        .flow-dot {
            width: 6px;
            height: 6px;
            border-radius: 999px;
            background: #3b82f6;
            flex-shrink: 0;
        }
        .flow-dot-green {
            background: #10b981;
        }
        .sidebar-footer-wrap {
            margin-top: auto;
            padding-top: 6px;
        }
        .sidebar-sparkline {
            margin: 2px 4px 6px 4px;
            text-align: center;
        }
        .sidebar-status {
            padding-top: 8px;
            border-top: 1px solid #f1f5f9;
            font-size: 0.71rem;
            color: #64748b;
        }
        .status-dot {
            display: inline-block;
            width: 8px;
            height: 8px;
            border-radius: 999px;
            background: #10b981;
            margin-right: 6px;
        }
        /* Main Top Header Card (Minimal & Elegant Reference Match) */
        .minimal-header-card {
            background: radial-gradient(circle at 86% 15%, rgba(219, 234, 254, 0.55) 0%, #ffffff 56%);
            border: 1px solid #e6edf5;
            border-radius: 14px;
            padding: 14px 18px 12px 18px;
            margin-bottom: 6px;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.025);
        }
        .header-top-row {
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            gap: 12px;
        }
        .minimal-title {
            font-size: 1.36rem;
            font-weight: 700;
            color: #0f172a;
            letter-spacing: -0.02em;
            margin: 0;
            line-height: 1.18;
            white-space: nowrap;
        }
        .minimal-sub {
            font-size: 0.77rem;
            color: #64748b;
            margin-top: 4px;
        }
        .header-right-col {
            display: flex;
            flex-direction: column;
            align-items: flex-end;
            gap: 8px;
        }
        .header-icons-row {
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .bell-icon {
            color: #475569;
            font-size: 0.95rem;
            line-height: 1;
        }
        .header-pills-row {
            display: flex;
            align-items: center;
            flex-wrap: nowrap;
            justify-content: flex-end;
            gap: 6px;
        }
        .soft-pill {
            font-size: 0.69rem;
            font-weight: 600;
            padding: 3px 9px;
            border-radius: 999px;
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            color: #475569;
            white-space: nowrap;
        }
        .soft-pill-green {
            background: #ecfdf5;
            border-color: #bbf7d0;
            color: #047857;
        }
        .soft-pill-amber {
            background: #ecfdf5;
            border-color: #bbf7d0;
            color: #065f46;
        }
        .soft-pill-violet {
            background: #f5f3ff;
            border-color: #ddd6fe;
            color: #4c1d95;
        }
        .avatar-badge {
            width: 28px;
            height: 28px;
            border-radius: 999px;
            background: #334155;
            color: #ffffff;
            font-size: 0.7rem;
            font-weight: 700;
            display: inline-flex;
            align-items: center;
            justify-content: center;
        }
        /* Clean Horizontal Underline Tabs */
        .st-key-top_tabs_nav {
            border-bottom: 1px solid #e2e8f0;
            margin-bottom: 10px;
            padding-bottom: 0;
        }
        .st-key-top_tabs_nav [data-testid="stBaseButton-secondary"] {
            background: transparent !important;
            border: none !important;
            border-bottom: 2.5px solid transparent !important;
            border-radius: 0 !important;
            color: #475569 !important;
            font-size: 0.82rem !important;
            font-weight: 500 !important;
            padding: 5px 2px 8px 2px !important;
            min-height: 0 !important;
            box-shadow: none !important;
            white-space: nowrap !important;
        }
        .st-key-top_tabs_nav [data-testid="stBaseButton-secondary"]:hover {
            color: #0f172a !important;
        }
        .st-key-top_tabs_nav [data-testid="stBaseButton-primary"] {
            background: transparent !important;
            border: none !important;
            border-bottom: 2.5px solid #2563eb !important;
            border-radius: 0 !important;
            color: #2563eb !important;
            font-size: 0.82rem !important;
            font-weight: 600 !important;
            padding: 5px 2px 8px 2px !important;
            min-height: 0 !important;
            box-shadow: none !important;
            white-space: nowrap !important;
        }
        /* Responsive 1x4 Pastel KPI Strip on Desktop */
        .kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 12px;
            margin: 10px 0 12px 0;
        }
        @media (max-width: 960px) {
            .kpi-grid {
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }
        }
        @media (max-width: 600px) {
            .kpi-grid {
                grid-template-columns: 1fr;
            }
        }
        .kpi-pastel {
            border-radius: 12px;
            padding: 11px 11px;
            border: 1px solid rgba(148, 163, 184, 0.22);
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
            display: flex;
            align-items: center;
            gap: 9px;
            min-width: 0;
        }
        .kpi-blue { background: linear-gradient(135deg, #f8fbff 0%, #eff6ff 100%); }
        .kpi-mint { background: linear-gradient(135deg, #f7fefc 0%, #ecfdf5 100%); }
        .kpi-violet { background: linear-gradient(135deg, #faf8ff 0%, #f5f3ff 100%); }
        .kpi-amber { background: linear-gradient(135deg, #fffdf7 0%, #fffbeb 100%); }
        .kpi-icon {
            width: 32px;
            height: 32px;
            border-radius: 9px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-size: 0.96rem;
            flex-shrink: 0;
        }
        .ico-blue { background: #dbeafe; color: #2563eb; }
        .ico-mint { background: #d1fae5; color: #059669; }
        .ico-violet { background: #ede9fe; color: #7c3aed; }
        .ico-amber { background: #fef3c7; color: #d97706; }
        .kpi-num {
            font-size: clamp(0.96rem, 1.28vw, 1.08rem);
            font-weight: 700;
            color: #0f172a;
            font-variant-numeric: tabular-nums;
            line-height: 1.18;
            white-space: nowrap;
        }
        .kpi-lbl {
            font-size: 0.72rem;
            font-weight: 600;
            color: #475569;
            margin-top: 2px;
        }
        .kpi-sub {
            font-size: 0.68rem;
            color: #64748b;
            margin-top: 1px;
        }
        .sub-green { color: #059669; font-weight: 600; }
        .sub-red { color: #dc2626; font-weight: 600; }
        /* White Chart Card Title */
        .chart-card-title {
            font-size: 0.85rem;
            font-weight: 700;
            color: #0f172a;
            margin-bottom: 2px;
        }
        /* Ensure Markdown tables scroll horizontally instead of clipping */
        [data-testid="stMarkdownContainer"] table {
            display: block;
            overflow-x: auto;
            max-width: 100%;
        }
        /* Minimal Light Footer */
        .minimal-footer {
            margin-top: 26px;
            padding-top: 12px;
            border-top: 1px solid #e2e8f0;
            display: flex;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 8px;
            font-size: 0.76rem;
            color: #64748b;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _get_workspace_dir() -> Path:
    out_dir = PROJECT_ROOT / "outputs" / "interactive_workspace"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def _set_flash(kind: str, message: str) -> None:
    st.session_state["flash_message"] = (kind, message)


def _render_flash() -> None:
    flash = st.session_state.pop("flash_message", None)
    if not flash:
        return
    kind, msg = flash
    if kind == "success":
        st.success(msg)
    elif kind == "warning":
        st.warning(msg)
    else:
        st.info(msg)


def _run_interactive_sync(
    reset_db: bool = False,
    tolerance_usd: float | None = None,
    simulate_spoke_drift: bool | None = None,
    simulate_access_drift: bool | None = None,
) -> None:
    """Execute SQL -> Python ETL -> Anaplan API v2 -> Reconciler and store live state."""
    ws = _get_workspace_dir()
    db_path = ws / "erp_source.db"
    sql_file = PROJECT_ROOT / "sql" / "queries.sql"

    if reset_db or not db_path.exists():
        seed_erp_sqlite_database(db_path)

    tol = float(
        tolerance_usd if tolerance_usd is not None else st.session_state.get("tolerance_usd", 0.01)
    )
    spoke_drift = bool(
        simulate_spoke_drift
        if simulate_spoke_drift is not None
        else st.session_state.get("simulate_spoke_drift", True)
    )
    access_drift = bool(
        simulate_access_drift
        if simulate_access_drift is not None
        else st.session_state.get("simulate_access_drift", True)
    )

    repo = SQLSourceRepository(db_path=db_path, sql_file=sql_file)
    staging = run_etl_staging(repo=repo, staging_dir=ws / "staging")

    with MockAnaplanV2Server(
        simulate_spoke_drift=spoke_drift,
        simulate_access_drift=access_drift,
    ) as server:
        config = AnaplanConfig(
            base_url=server.base_url,
            auth_url=server.auth_url,
            username="consultant@enterprise.com",
            password="demo-password",
            workspace_id="ws-enterprise-01",
            hub_model_id="model-data-hub",
            spoke_model_id="model-fpa-spoke",
        )
        client = AnaplanClient(config)
        server.configure_session(client.session)
        spoke_export_df, spoke_access_df, error_dump_df = _execute_anaplan_sync(client, staging)

    resolved_keys: dict[tuple[str, str, str], dict] = st.session_state.get("resolved_exceptions", {})
    if resolved_keys:
        for (reg, mon, acc), resolution in resolved_keys.items():
            mask = (
                (spoke_export_df["region_code"] == reg)
                & (spoke_export_df["fiscal_month"] == mon)
                & (spoke_export_df["account_code"] == acc)
            )
            target_amt = resolution["new_spoke_amount"]
            if mask.any():
                spoke_export_df.loc[mask, "anaplan_amount_usd"] = target_amt
            else:
                spoke_export_df = pd.concat(
                    [
                        spoke_export_df,
                        pd.DataFrame(
                            [
                                {
                                    "region_code": reg,
                                    "fiscal_month": mon,
                                    "account_code": acc,
                                    "anaplan_amount_usd": target_amt,
                                    "total_fte": 0.0,
                                }
                            ]
                        ),
                    ],
                    ignore_index=True,
                )

    rbac_override = st.session_state.get("rbac_actual_override")
    if rbac_override is not None:
        spoke_access_df = rbac_override.copy()

    recon_df, kpis = reconcile_source_vs_spoke(
        staging.source_truth_rollup_df,
        spoke_export_df,
        tolerance_usd=tol,
    )
    access_df = audit_selective_access(staging.selective_access_expected_df, spoke_access_df)
    access_violations = int((access_df["audit_status"] != "COMPLIANT").sum())
    kpis = replace(kpis, access_violations_count=access_violations)
    api_calls = [c.to_dict() for c in client.call_log]
    report_text = render_audit_markdown(
        kpis=kpis,
        recon_df=recon_df,
        quarantine_df=staging.quarantine_df,
        error_dump_df=error_dump_df,
        access_df=access_df,
        api_calls=api_calls,
    )

    st.session_state["pipeline_state"] = {
        "db_path": db_path,
        "sql_queries": repo.queries,
        "staging": staging,
        "spoke_export_df": spoke_export_df,
        "spoke_access_df": spoke_access_df,
        "error_dump_df": error_dump_df,
        "recon_df": recon_df,
        "kpis": kpis,
        "access_df": access_df,
        "api_calls": api_calls,
        "report_text": report_text,
        "last_run_utc": datetime.now(timezone.utc).strftime("%b %d, %H:%M UTC"),
    }


def _ensure_state() -> dict:
    if "active_page" not in st.session_state:
        st.session_state["active_page"] = "overview"
    if "tolerance_usd" not in st.session_state:
        st.session_state["tolerance_usd"] = 0.01
    if "overview_tolerance_input" not in st.session_state:
        st.session_state["overview_tolerance_input"] = 0.01
    if "simulate_spoke_drift" not in st.session_state:
        st.session_state["simulate_spoke_drift"] = True
    if "simulate_access_drift" not in st.session_state:
        st.session_state["simulate_access_drift"] = True
    if "resolved_exceptions" not in st.session_state:
        st.session_state["resolved_exceptions"] = {}
    if "resolution_log" not in st.session_state:
        st.session_state["resolution_log"] = []
    if "pipeline_state" not in st.session_state:
        _run_interactive_sync(reset_db=True)
    return st.session_state["pipeline_state"]


TOP_TABS = [
    ("overview", "Overview"),
    ("ingest", "Data Ingestion"),
    ("sql", "SQL Workbench"),
    ("recon", "Reconciliation"),
    ("api", "API v2 Lab"),
    ("rbac", "RBAC Manager"),
    ("reports", "Audit Reports"),
]


def _render_sidebar(state: dict) -> None:
    with st.sidebar:
        st.markdown(
            """
            <div class="sidebar-brand">
              <div class="sidebar-logo">DRP</div>
              <div class="sidebar-name">DataHub Reconcile Pro</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        for page_key, label in NAV_PAGES:
            btn_type = "primary" if st.session_state["active_page"] == page_key else "secondary"
            if st.button(label, key=f"side_{page_key}", type=btn_type, use_container_width=True):
                st.session_state["active_page"] = page_key
                st.rerun()

        kpis = state["kpis"]
        recon_df = state["recon_df"]
        matched_n = int((recon_df["status"] == "MATCHED").sum()) if not recon_df.empty else 0
        total_n = int(len(recon_df))
        quarantine_n = int(len(state["staging"].quarantine_df))
        rbac_n = int(kpis.access_violations_count)
        api_n = int(len(state["api_calls"]))

        st.markdown(
            f"""
            <div class="sidebar-card">
              <div class="sidebar-card-title">Control Health</div>
              <div class="sidebar-kv" style="margin-top:0;">
                <span>Match Rate</span>
                <strong>{kpis.match_rate_pct:.1f}%</strong>
              </div>
              <div class="sidebar-bar-track">
                <div class="sidebar-bar-fill" style="width:{min(max(kpis.match_rate_pct, 0.0), 100.0):.1f}%;"></div>
              </div>
              <div class="sidebar-kv"><span>Clean Keys</span><strong>{matched_n} / {total_n}</strong></div>
              <div class="sidebar-kv"><span>Quarantined</span><strong>{quarantine_n} rows</strong></div>
              <div class="sidebar-kv"><span>RBAC Alerts</span><strong>{rbac_n}</strong></div>
            </div>
            <div class="sidebar-card">
              <div class="sidebar-card-title">Pipeline Architecture</div>
              <div class="sidebar-flow-item"><span class="flow-dot"></span>SQLite ERP Truth</div>
              <div class="sidebar-flow-item"><span class="flow-dot"></span>Python ETL Gates</div>
              <div class="sidebar-flow-item"><span class="flow-dot"></span>Anaplan REST API v2 ({api_n})</div>
              <div class="sidebar-flow-item"><span class="flow-dot flow-dot-green"></span>Variance &amp; RBAC Audit</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown(
            f"""
            <div class="sidebar-footer-wrap">
              <div class="sidebar-sparkline">
                <svg viewBox="0 0 180 54" width="100%" height="38" xmlns="http://www.w3.org/2000/svg">
                  <rect x="8" y="36" width="14" height="14" rx="2.5" fill="#e2e8f0"/>
                  <rect x="28" y="32" width="14" height="18" rx="2.5" fill="#dbeafe"/>
                  <rect x="48" y="27" width="14" height="23" rx="2.5" fill="#dbeafe"/>
                  <rect x="68" y="23" width="14" height="27" rx="2.5" fill="#bfdbfe"/>
                  <rect x="88" y="28" width="14" height="22" rx="2.5" fill="#bfdbfe"/>
                  <rect x="108" y="19" width="14" height="31" rx="2.5" fill="#93c5fd"/>
                  <rect x="128" y="14" width="14" height="36" rx="2.5" fill="#93c5fd"/>
                  <rect x="148" y="10" width="14" height="40" rx="2.5" fill="#60a5fa"/>
                  <polyline points="14,30 35,25 55,19 75,15 95,20 115,12 135,8 155,4"
                    fill="none" stroke="#3b82f6" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
                  <polyline points="150,4 155,4 155,9"
                    fill="none" stroke="#3b82f6" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
                </svg>
              </div>
              <div class="sidebar-status">
                <div><span class="status-dot"></span><strong>System Online</strong></div>
                <div style="margin-top:3px;">Last Sync: {html.escape(state['last_run_utc'])}</div>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def _render_main_header(state: dict) -> None:
    kpis = state["kpis"]
    open_issues = kpis.variance_count + kpis.missing_in_spoke_count + kpis.access_violations_count
    pill_cls = "soft-pill soft-pill-green" if open_issues == 0 else "soft-pill soft-pill-amber"
    pill_txt = "● All Controls Passed" if open_issues == 0 else f"● {open_issues} Open Exceptions"

    st.markdown(
        f"""
        <div class="minimal-header-card">
          <div class="header-top-row">
            <div>
              <h1 class="minimal-title">DataHub Reconcile Pro</h1>
              <div class="minimal-sub">Anaplan Connected Planning &bull; SQL Data Engineering &bull; Controls Console</div>
            </div>
            <div class="header-right-col">
              <div class="header-icons-row">
                <span class="bell-icon" title="Controls Alerts">🔔</span>
                <span class="avatar-badge">MG</span>
              </div>
              <div class="header-pills-row">
                <span class="{pill_cls}">{pill_txt}</span>
                <span class="soft-pill">Match Rate: {kpis.match_rate_pct:.1f}%</span>
                <span class="soft-pill soft-pill-violet">🕒 Last Sync: {html.escape(state['last_run_utc'])}</span>
              </div>
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(key="top_tabs_nav"):
        tab_cols = st.columns([0.85, 1.15, 1.25, 1.15, 0.95, 1.15, 1.1], gap="small")
        for col, (page_key, short_label) in zip(tab_cols, TOP_TABS):
            with col:
                t_type = "primary" if st.session_state["active_page"] == page_key else "secondary"
                if st.button(short_label, key=f"top_tab_{page_key}", type=t_type, use_container_width=True):
                    st.session_state["active_page"] = page_key
                    st.rerun()

    _render_flash()


def _reset_demo_callback() -> None:
    """Reset session state, widget controls, and ERP database before widget instantiation."""
    st.session_state["resolved_exceptions"] = {}
    st.session_state["resolution_log"] = []
    st.session_state.pop("rbac_actual_override", None)
    st.session_state["tolerance_usd"] = 0.01
    st.session_state["overview_tolerance_input"] = 0.01
    st.session_state["simulate_spoke_drift"] = True
    st.session_state["simulate_access_drift"] = True
    _run_interactive_sync(
        reset_db=True,
        tolerance_usd=0.01,
        simulate_spoke_drift=True,
        simulate_access_drift=True,
    )
    _set_flash("info", "Reset ERP database, tolerance ($0.01), and default demo drift state.")


def _render_overview_page(state: dict) -> None:
    recon_df = state["recon_df"]
    quarantine_df = state["staging"].quarantine_df
    access_df = state["access_df"]
    error_dump_df = state["error_dump_df"]

    with st.container(key="overview_filter_bar", border=True):
        c1, c2, c3, c4, c5 = st.columns([1.2, 1.15, 0.92, 1.0, 0.78], vertical_alignment="bottom", gap="small")
        with c1:
            regions = ["All Regions", *sorted(recon_df["region_code"].unique().tolist())]
            sel_region = st.selectbox("Region", options=regions)
        with c2:
            months = ["All Months", *sorted(recon_df["fiscal_month"].unique().tolist())]
            sel_month = st.selectbox("Fiscal Month", options=months)
        with c3:
            new_tol = st.number_input(
                "Tolerance ($)",
                min_value=0.0,
                max_value=500.0,
                step=1.0,
                key="overview_tolerance_input",
            )
        with c4:
            if st.button("▶ Re-Run Sync", type="primary", use_container_width=True):
                st.session_state["tolerance_usd"] = float(new_tol)
                _run_interactive_sync(tolerance_usd=float(new_tol))
                _set_flash("success", f"Pipeline synced with tolerance ±${float(new_tol):.2f}.")
                st.rerun()
        with c5:
            st.button("🔄 Reset", use_container_width=True, on_click=_reset_demo_callback)

    filtered = recon_df.copy()
    if sel_region != "All Regions":
        filtered = filtered[filtered["region_code"] == sel_region]
    if sel_month != "All Months":
        filtered = filtered[filtered["fiscal_month"] == sel_month]

    sql_tot = float(filtered["sql_amount_usd"].sum())
    ana_tot = float(filtered["anaplan_amount_usd"].sum())
    net_var = ana_tot - sql_tot
    matched_n = int((filtered["status"] == "MATCHED").sum())
    total_n = int(len(filtered))
    match_pct = (matched_n / total_n * 100.0) if total_n else 100.0
    var_sub_cls = "sub-green" if abs(net_var) <= float(st.session_state["tolerance_usd"]) else "sub-red"

    st.markdown(
        f"""
        <div class="kpi-grid">
          <div class="kpi-pastel kpi-blue">
            <div class="kpi-icon ico-blue">🗄️</div>
            <div>
              <div class="kpi-num">${sql_tot:,.2f}</div>
              <div class="kpi-lbl">Source SQL Truth</div>
              <div class="kpi-sub">↑ {total_n} audited accounts</div>
            </div>
          </div>
          <div class="kpi-pastel kpi-mint">
            <div class="kpi-icon ico-mint">📈</div>
            <div>
              <div class="kpi-num">${ana_tot:,.2f}</div>
              <div class="kpi-lbl">Anaplan Spoke Total</div>
              <div class="kpi-sub"><span class="sub-green">↑ REST API v2.0</span></div>
            </div>
          </div>
          <div class="kpi-pastel kpi-violet">
            <div class="kpi-icon ico-violet">⚖️</div>
            <div>
              <div class="kpi-num">${net_var:+,.2f}</div>
              <div class="kpi-lbl">Net Variance</div>
              <div class="kpi-sub"><span class="{var_sub_cls}">↓ {match_pct:.1f}% matched</span></div>
            </div>
          </div>
          <div class="kpi-pastel kpi-amber">
            <div class="kpi-icon ico-amber">🛡️</div>
            <div>
              <div class="kpi-num">{len(quarantine_df)} / {len(error_dump_df)} / {state['kpis'].access_violations_count}</div>
              <div class="kpi-lbl">Governance Gates</div>
              <div class="kpi-sub">SQL • Dumps • RBAC</div>
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    ch1, ch2, ch3 = st.columns([1.0, 0.88, 1.12], gap="small")
    with ch1:
        with st.container(border=True):
            st.markdown('<div class="chart-card-title">Regional SQL vs. Anaplan Spoke Rollup</div>', unsafe_allow_html=True)
            st.plotly_chart(build_plotly_regional_rollup_figure(filtered), use_container_width=True)
    with ch2:
        with st.container(border=True):
            st.markdown('<div class="chart-card-title">Net Variance ($)</div>', unsafe_allow_html=True)
            st.plotly_chart(build_plotly_variance_figure(filtered), use_container_width=True)
    with ch3:
        with st.container(border=True):
            st.markdown('<div class="chart-card-title">GL Account Breakdown (Revenue vs. OpEx)</div>', unsafe_allow_html=True)
            st.plotly_chart(build_plotly_account_breakdown_figure(filtered), use_container_width=True)

    with st.container(border=True):
        st.markdown('<div class="chart-card-title">Control Gate Outcomes Summary</div>', unsafe_allow_html=True)
        st.plotly_chart(
            build_plotly_dq_breakdown_figure(filtered, quarantine_df, access_df),
            use_container_width=True,
        )


def _render_ingestion_page(state: dict) -> None:
    st.subheader("ERP Data Ingestion & Live SQL Quarantine")
    st.caption("Insert a live GL transaction or upload a CSV batch. Records pass through SQLite CTE & FK validation before Data Hub staging.")

    col_form, col_csv = st.columns(2, gap="large")
    db_path: Path = state["db_path"]

    with col_form:
        with st.container(border=True):
            st.markdown("**Add Single ERP GL Transaction**")
            with st.form("add_tx_form"):
                tx_id = st.text_input("Transaction ID", value="TX-2050")
                f_month = st.selectbox("Fiscal Month", options=["2026-10", "2026-11", "2026-12"])
                cc_code = st.selectbox(
                    "Cost Center (Pick CC-404-UNMAPPED or CC-999 to test quarantine)",
                    options=["CC-100", "CC-110", "CC-200", "CC-210", "CC-300", "CC-310", "CC-999", "CC-404-UNMAPPED"],
                )
                acc_code = st.selectbox("Account Code", options=["REV-CLOUD", "REV-ADVISORY", "OPEX-INFRA", "OPEX-PAYROLL"])
                amt = st.number_input("Amount ($ USD)", min_value=-100000.0, max_value=5000000.0, value=25000.0, step=500.0)
                submitted = st.form_submit_button("Insert & Re-Run Pipeline", type="primary", use_container_width=True)

            if submitted:
                prev_q = len(state["staging"].quarantine_df)
                now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                insert_gl_transactions(db_path, [(tx_id.strip(), f_month, cc_code, acc_code, float(amt), now_iso)])
                _run_interactive_sync(reset_db=False)
                new_q = len(st.session_state["pipeline_state"]["staging"].quarantine_df)
                if new_q > prev_q:
                    _set_flash("warning", f"Transaction `{tx_id.strip()}` ({cc_code}) was blocked by SQL Data Quality gates and added to Quarantine.")
                else:
                    _set_flash("success", f"Transaction `{tx_id.strip()}` (${amt:,.2f}) validated, staged clean, and synced to Anaplan Spoke.")
                st.rerun()

    with col_csv:
        with st.container(border=True):
            st.markdown("**Bulk CSV Upload into ERP Source**")
            sample_csv = pd.DataFrame(
                [
                    {"tx_id": "TX-3001", "fiscal_month": "2026-11", "cost_center_code": "CC-100", "account_code": "REV-CLOUD", "amount_usd": 15000.0},
                    {"tx_id": "TX-3002", "fiscal_month": "2026-11", "cost_center_code": "CC-BAD-99", "account_code": "OPEX-INFRA", "amount_usd": 4200.0},
                ]
            ).to_csv(index=False)
            st.download_button(
                "Download Sample GL CSV",
                data=sample_csv.encode("utf-8"),
                file_name="sample_gl_upload.csv",
                mime="text/csv",
                use_container_width=True,
            )
            uploaded = st.file_uploader("Upload GL Actuals CSV", type=["csv"])
            if uploaded is not None and st.button("Ingest CSV & Re-Run", type="primary", use_container_width=True):
                up_df = pd.read_csv(io.BytesIO(uploaded.getvalue()), keep_default_na=False)
                required = {"tx_id", "fiscal_month", "cost_center_code", "account_code", "amount_usd"}
                if not required.issubset(set(up_df.columns)):
                    st.error(f"CSV must contain columns: {sorted(required)}")
                else:
                    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    parsed_amounts = pd.to_numeric(up_df["amount_usd"], errors="coerce")
                    rows = [
                        (
                            str(r["tx_id"]),
                            str(r["fiscal_month"]),
                            str(r["cost_center_code"]),
                            str(r["account_code"]),
                            None if pd.isna(amt_val) else float(amt_val),
                            now_iso,
                        )
                        for (_, r), amt_val in zip(up_df.iterrows(), parsed_amounts)
                    ]
                    insert_gl_transactions(db_path, rows)
                    _run_interactive_sync(reset_db=False)
                    _set_flash("success", f"Ingested {len(rows)} CSV row(s) into SQLite and refreshed Data Hub.")
                    st.rerun()

    tab_q, tab_gl, tab_hr = st.tabs(
        [
            f"Quarantined Rows ({len(state['staging'].quarantine_df)})",
            f"Clean Staged GL ({len(state['staging'].clean_gl_df)})",
            f"Clean Staged Headcount ({len(state['staging'].clean_headcount_df)})",
        ]
    )
    with tab_q:
        st.dataframe(state["staging"].quarantine_df, use_container_width=True, hide_index=True)
    with tab_gl:
        st.dataframe(state["staging"].clean_gl_df, use_container_width=True, hide_index=True)
    with tab_hr:
        st.dataframe(state["staging"].clean_headcount_df, use_container_width=True, hide_index=True)


def _render_sql_workbench_page(state: dict) -> None:
    st.subheader("Interactive SQL Query Workbench")
    st.caption("Load a consulting SQL template (CTEs, Window Functions, JOINs) or run custom read-only SQL against `erp_source.db`.")

    queries = state["sql_queries"]
    preset_names = list(queries.keys())
    selected_preset = st.selectbox("Load SQL Template from `sql/queries.sql`", options=preset_names)

    if "sql_editor_text" not in st.session_state or st.session_state.get("last_sql_preset") != selected_preset:
        st.session_state["sql_editor_text"] = queries[selected_preset]
        st.session_state["last_sql_preset"] = selected_preset

    sql_input = st.text_area("SQL Query Editor (Read-Only SELECT / WITH)", height=210, key="sql_editor_text")
    st.button("▶ Run SQL Query", type="primary")

    try:
        t0 = time.perf_counter()
        result_df = execute_readonly_sql(state["db_path"], sql_input)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        st.caption(f"Returned **{len(result_df)} row(s)** in **{elapsed_ms:.1f} ms**")
        st.dataframe(result_df, use_container_width=True, hide_index=True)
        st.download_button(
            "Download Query CSV",
            data=result_df.to_csv(index=False).encode("utf-8"),
            file_name=f"{selected_preset}.csv",
            mime="text/csv",
        )
    except Exception as exc:
        st.error(f"SQL Error: {exc}")


def _render_reconciliation_page(state: dict) -> None:
    st.subheader("Reconciliation Workbench & Exception Resolution")
    recon_df = state["recon_df"]

    f1, f2 = st.columns(2)
    with f1:
        status_filter = st.multiselect(
            "Status Filter",
            options=["MATCHED", "VARIANCE", "MISSING_IN_SPOKE", "EXTRA_IN_SPOKE"],
            default=["MATCHED", "VARIANCE", "MISSING_IN_SPOKE", "EXTRA_IN_SPOKE"],
        )
    with f2:
        region_filter = st.multiselect(
            "Region Filter",
            options=sorted(recon_df["region_code"].unique().tolist()),
            default=sorted(recon_df["region_code"].unique().tolist()),
        )

    account_filter = st.multiselect(
        "Account Filter",
        options=sorted(recon_df["account_code"].unique().tolist()),
        default=sorted(recon_df["account_code"].unique().tolist()),
    )

    filtered = recon_df[
        recon_df["status"].isin(status_filter)
        & recon_df["region_code"].isin(region_filter)
        & recon_df["account_code"].isin(account_filter)
    ]

    st.dataframe(
        filtered,
        use_container_width=True,
        hide_index=True,
        column_config={
            "sql_amount_usd": st.column_config.NumberColumn("SQL Truth ($)", format="$%,.2f"),
            "anaplan_amount_usd": st.column_config.NumberColumn("Anaplan Spoke ($)", format="$%,.2f"),
            "variance_usd": st.column_config.NumberColumn("Variance ($)", format="$%+,.2f"),
            "variance_pct": st.column_config.NumberColumn("Var (%)", format="%+.2f%%"),
            "total_fte": st.column_config.NumberColumn("FTE", format="%.1f"),
        },
    )

    exceptions = recon_df[recon_df["status"] != "MATCHED"]
    with st.container(border=True):
        st.markdown("**Interactive Exception Resolution**")
        if exceptions.empty:
            st.success("All reconciliation keys are MATCHED within tolerance!")
        else:
            ex_labels = {
                f"{r['region_code']} | {r['fiscal_month']} | {r['account_code']} (Var: ${r['variance_usd']:+,.2f} — {r['status']})": (
                    r["region_code"],
                    r["fiscal_month"],
                    r["account_code"],
                    float(r["sql_amount_usd"]),
                )
                for _, r in exceptions.iterrows()
            }
            chosen_ex = st.selectbox("Select Open Exception to Remediate", options=list(ex_labels.keys()))
            reg, mon, acc, sql_amt = ex_labels[chosen_ex]

            r1, r2 = st.columns(2)
            with r1:
                action = st.selectbox(
                    "Remediation Action",
                    options=["Re-Sync Spoke to Match SQL Truth", "Approve Custom Spoke Adjustment"],
                )
                custom_amt = st.number_input(
                    "Adjusted Spoke Amount ($)",
                    min_value=0.0,
                    value=sql_amt,
                    step=100.0,
                    disabled=(action == "Re-Sync Spoke to Match SQL Truth"),
                )
            with r2:
                note = st.text_input("Consultant Audit Note", value="Verified ERP GL posting & triggered Spoke re-sync.")
                st.write("")
                if st.button("✅ Apply Resolution & Re-Reconcile", type="primary", use_container_width=True):
                    final_amt = sql_amt if action == "Re-Sync Spoke to Match SQL Truth" else float(custom_amt)
                    st.session_state["resolved_exceptions"][(reg, mon, acc)] = {
                        "new_spoke_amount": round(final_amt, 2),
                        "note": note,
                    }
                    st.session_state["resolution_log"].append(
                        {"Key": f"{reg}/{mon}/{acc}", "Action": action, "Set Amount ($)": final_amt, "Note": note}
                    )
                    _run_interactive_sync(reset_db=False)
                    _set_flash("success", f"Resolved {reg} / {mon} / {acc} to ${final_amt:,.2f} and updated reconciliation.")
                    st.rerun()

    if st.session_state["resolution_log"]:
        st.markdown("**Session Remediation Audit Log**")
        st.dataframe(pd.DataFrame(st.session_state["resolution_log"]), use_container_width=True, hide_index=True)


def _render_api_lab_page(state: dict) -> None:
    st.subheader("Anaplan REST API v2.0 Live Runner & Dump Inspector")
    st.caption("Run Data Hub → Spoke HTTP orchestration, inspect endpoint payloads, and extract `/tasks/{taskId}/dumps` failure rows.")

    c1, c2 = st.columns([1.3, 1.0], vertical_alignment="center")
    with c1:
        drift_on = st.toggle("Inject Spoke Drift & /dumps Error", value=bool(st.session_state["simulate_spoke_drift"]))
    with c2:
        if st.button("▶ Run API v2 Sync", type="primary", use_container_width=True):
            st.session_state["simulate_spoke_drift"] = drift_on
            if not drift_on:
                st.session_state["resolved_exceptions"] = {}
            _run_interactive_sync(reset_db=False, simulate_spoke_drift=drift_on)
            mode_txt = "with simulated Spoke drift" if drift_on else "in clean mode (0 drift)"
            _set_flash("success", f"Executed {len(st.session_state['pipeline_state']['api_calls'])} Anaplan API v2 HTTP calls {mode_txt}.")
            st.rerun()

    st.metric("HTTP Calls Executed", len(state["api_calls"]))
    st.dataframe(pd.DataFrame(state["api_calls"]), use_container_width=True, hide_index=True)

    col_dump, col_json = st.columns(2, gap="medium")
    with col_dump:
        st.markdown("**Extracted `/dumps` Error Rows**")
        if state["error_dump_df"].empty:
            st.success("Zero import dump errors returned by Data Hub process.")
        else:
            st.dataframe(state["error_dump_df"], use_container_width=True, hide_index=True)
    with col_json:
        st.markdown("**Inspect API Call Payload**")
        call_labels = {f"{i+1}. {c['step']} ({c['method']} {c['status_code']})": c for i, c in enumerate(state["api_calls"])}
        picked_call = st.selectbox("Select Executed Endpoint", options=list(call_labels.keys()))
        cinfo = call_labels[picked_call]
        st.json(
            {
                "step": cinfo["step"],
                "method": cinfo["method"],
                "endpoint": cinfo["endpoint"],
                "status_code": cinfo["status_code"],
                "summary": cinfo["summary"],
                "failureDumpAvailable": not state["error_dump_df"].empty,
            }
        )


def _render_rbac_page(state: dict) -> None:
    st.subheader("Selective Access / RBAC Governance Manager")
    st.caption("Audit Anaplan Spoke user-region permissions against SQL governance policy and remediate violations live.")

    access_df = state["access_df"]
    violations = access_df[access_df["audit_status"] != "COMPLIANT"]

    c_top1, c_top2, c_top3 = st.columns([1.0, 1.0, 1.3], vertical_alignment="center")
    c_top1.metric("Role Rules Audited", len(access_df))
    c_top2.metric("Active Violations", len(violations))
    with c_top3:
        if st.button("⚡ Auto-Remediate RBAC", type="primary", use_container_width=True):
            st.session_state["simulate_access_drift"] = False
            st.session_state.pop("rbac_actual_override", None)
            _run_interactive_sync(reset_db=False, simulate_access_drift=False)
            _set_flash("success", "All Spoke Selective Access rules synchronized with SQL Governance Policy (0 violations).")
            st.rerun()

    st.dataframe(access_df, use_container_width=True, hide_index=True)

    with st.container(border=True):
        st.markdown("**Grant or Revoke Spoke Selective Access Manually**")
        with st.form("rbac_edit_form"):
            r1_c1, r1_c2 = st.columns(2)
            user_email = r1_c1.selectbox(
                "User Email",
                options=["lead.na@enterprise.com", "lead.emea@enterprise.com", "lead.apac@enterprise.com", "exec.cfo@enterprise.com"],
            )
            role_name = r1_c2.selectbox("Role", options=["Regional_Planner", "Full_Access"])

            r2_c1, r2_c2 = st.columns(2)
            region = r2_c1.selectbox("Region", options=["NA", "EMEA", "APAC"])
            action = r2_c2.selectbox("Action", options=["Grant Write Access", "Revoke Access"])

            apply_rbac = st.form_submit_button("Update Spoke Security Matrix", type="primary")

        if apply_rbac:
            current_actual = state["spoke_access_df"].copy()
            mask = (
                (current_actual["user_email"] == user_email)
                & (current_actual["role_name"] == role_name)
                & (current_actual["allowed_region_code"] == region)
            )
            if action == "Revoke Access":
                current_actual = current_actual.loc[~mask].reset_index(drop=True)
            elif not mask.any():
                current_actual = pd.concat(
                    [
                        current_actual,
                        pd.DataFrame(
                            [{"user_email": user_email, "role_name": role_name, "allowed_region_code": region, "can_write": 1}]
                        ),
                    ],
                    ignore_index=True,
                )
            st.session_state["rbac_actual_override"] = current_actual
            _run_interactive_sync(reset_db=False)
            _set_flash("info", f"Updated Spoke security: {action} for {user_email} ({role_name} / {region}).")
            st.rerun()


def _render_reports_page(state: dict) -> None:
    st.subheader("Executive Close Sign-Off & Export Center")

    kpis = state["kpis"]
    c1, c2 = st.columns([1.05, 1.15], gap="large")
    with c1:
        with st.container(border=True):
            st.markdown("**Period-End Control Checklist**")
            st.checkbox("SQL Pre-Load Quarantine Reviewed", value=True)
            st.checkbox("Anaplan Data Hub Error Dumps Triaged", value=True)
            st.checkbox(
                f"Financial Variances Resolved (Open: {kpis.variance_count + kpis.missing_in_spoke_count})",
                value=(kpis.variance_count + kpis.missing_in_spoke_count == 0),
            )
            st.checkbox(
                f"Selective Access Matrix Compliant (Alerts: {kpis.access_violations_count})",
                value=(kpis.access_violations_count == 0),
            )
    with c2:
        with st.container(border=True):
            st.markdown("**Export Close Artifacts**")
            st.download_button(
                "Audit Report (.md)",
                data=state["report_text"].encode("utf-8"),
                file_name="reconciliation_report.md",
                mime="text/markdown",
                use_container_width=True,
            )
            st.download_button(
                "Variance Ledger (.csv)",
                data=state["recon_df"].to_csv(index=False).encode("utf-8"),
                file_name="reconciliation_detail.csv",
                mime="text/csv",
                use_container_width=True,
            )
            st.download_button(
                "Quarantine Rows (.csv)",
                data=state["staging"].quarantine_df.to_csv(index=False).encode("utf-8"),
                file_name="quarantine_bad_rows.csv",
                mime="text/csv",
                use_container_width=True,
            )
            summary_json = json.dumps(
                {
                    "last_run_utc": state["last_run_utc"],
                    "kpis": kpis.to_dict(),
                    "resolutions_applied": st.session_state["resolution_log"],
                },
                indent=2,
            )
            st.download_button(
                "Summary JSON (.json)",
                data=summary_json.encode("utf-8"),
                file_name="reconciliation_summary.json",
                mime="application/json",
                use_container_width=True,
            )

    st.divider()
    st.markdown("### 1. Executive Summary")
    st.markdown(
        f"""
- **Source SQL Truth Total:** `${kpis.sql_total_usd:,.2f}`
- **Anaplan Spoke Total:** `${kpis.anaplan_total_usd:,.2f}`
- **Net Variance (Spoke - SQL):** `${kpis.net_variance_usd:+,.2f}` (`{kpis.match_rate_pct:.1f}%` key match rate across `{kpis.total_keys}` keys)
- **SQL Pre-Load Quarantined Rows:** `{len(state['staging'].quarantine_df)}`
- **Anaplan Import Error Dump Rows:** `{len(state['error_dump_df'])}`
- **Selective Access / RBAC Violations:** `{kpis.access_violations_count}`
"""
    )

    st.markdown("### 2. Reconciliation Exceptions")
    exceptions_df = state["recon_df"][state["recon_df"]["status"] != "MATCHED"]
    if exceptions_df.empty:
        st.success("All Region x Fiscal Month x Account keys matched within tolerance.")
    else:
        st.dataframe(exceptions_df, use_container_width=True, hide_index=True)

    st.markdown("### 3. SQL Pre-Load Data Quality Quarantine")
    if state["staging"].quarantine_df.empty:
        st.success("No source SQL records failed pre-load validation.")
    else:
        st.dataframe(state["staging"].quarantine_df, use_container_width=True, hide_index=True)

    st.markdown("### 4. Selective Access / RBAC Audit")
    violations_df = state["access_df"][state["access_df"]["audit_status"] != "COMPLIANT"]
    if violations_df.empty:
        st.success("All Selective Access assignments match SQL RBAC governance rules.")
    else:
        st.dataframe(violations_df, use_container_width=True, hide_index=True)

    st.markdown("### 5. REST API v2 Execution Summary")
    st.dataframe(pd.DataFrame(state["api_calls"]), use_container_width=True, hide_index=True)

    with st.expander("Preview Raw Markdown Report (.md)"):
        st.code(state["report_text"], language="markdown")


def _render_footer(state: dict) -> None:
    kpis = state["kpis"]
    st.markdown(
        f"""
        <div class="minimal-footer">
          <span><strong>DataHub Reconcile Pro</strong> &bull; Built by Mishank Goel &bull; SQLite CTEs + Python ETL + Anaplan REST API v2.0 + Selective Access RBAC</span>
          <span>{kpis.total_keys} keys audited &bull; {len(state['api_calls'])} API calls &bull; {html.escape(state['last_run_utc'])}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    _inject_minimal_css()
    state = _ensure_state()
    _render_sidebar(state)
    _render_main_header(state)

    page = st.session_state["active_page"]
    if page == "overview":
        _render_overview_page(state)
    elif page == "ingest":
        _render_ingestion_page(state)
    elif page == "sql":
        _render_sql_workbench_page(state)
    elif page == "recon":
        _render_reconciliation_page(state)
    elif page == "api":
        _render_api_lab_page(state)
    elif page == "rbac":
        _render_rbac_page(state)
    elif page == "reports":
        _render_reports_page(state)

    _render_footer(state)


if __name__ == "__main__":
    main()
