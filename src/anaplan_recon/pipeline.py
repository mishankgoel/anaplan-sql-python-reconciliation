"""End-to-end orchestration for SQL -> Python ETL -> Anaplan API v2 -> Reconciliation & Controls."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

import pandas as pd

from .anaplan_client import AnaplanClient, AnaplanConfig
from .charts import plot_reconciliation_dashboard
from .etl import ETLStagingBundle, run_etl_staging
from .mock_anaplan_server import MockAnaplanV2Server
from .reconciler import ReconciliationKPIs, audit_selective_access, reconcile_source_vs_spoke
from .sql_source import SQLSourceRepository, seed_erp_sqlite_database


def _build_live_config_from_env() -> AnaplanConfig:
    required = [
        "ANAPLAN_USERNAME",
        "ANAPLAN_PASSWORD",
        "ANAPLAN_WORKSPACE_ID",
        "ANAPLAN_HUB_MODEL_ID",
        "ANAPLAN_SPOKE_MODEL_ID",
    ]
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        raise ValueError(f"Live mode requires environment variables: {missing}")

    return AnaplanConfig(
        base_url=os.getenv("ANAPLAN_BASE_URL", "https://api.anaplan.com/2/0"),
        auth_url=os.getenv("ANAPLAN_AUTH_URL", "https://auth.anaplan.com/token/authenticate"),
        username=os.environ["ANAPLAN_USERNAME"],
        password=os.environ["ANAPLAN_PASSWORD"],
        workspace_id=os.environ["ANAPLAN_WORKSPACE_ID"],
        hub_model_id=os.environ["ANAPLAN_HUB_MODEL_ID"],
        spoke_model_id=os.environ["ANAPLAN_SPOKE_MODEL_ID"],
        hub_cost_center_file_id=os.getenv("ANAPLAN_HUB_CC_FILE_ID", "113000000001"),
        hub_gl_file_id=os.getenv("ANAPLAN_HUB_FILE_ID", "113000000002"),
        hub_headcount_file_id=os.getenv("ANAPLAN_HUB_HR_FILE_ID", "113000000003"),
        hub_process_id=os.getenv("ANAPLAN_HUB_PROCESS_ID", "112000000001"),
        spoke_process_id=os.getenv("ANAPLAN_SPOKE_PROCESS_ID", "112000000002"),
        spoke_export_id=os.getenv("ANAPLAN_SPOKE_EXPORT_ID", "116000000001"),
        spoke_export_file_id=os.getenv("ANAPLAN_SPOKE_EXPORT_FILE_ID", "113000000010"),
        spoke_security_export_id=os.getenv("ANAPLAN_SPOKE_SEC_EXPORT_ID", "116000000002"),
        spoke_security_file_id=os.getenv("ANAPLAN_SPOKE_SEC_FILE_ID", "113000000011"),
    )


def _execute_anaplan_sync(
    client: AnaplanClient,
    staging: ETLStagingBundle,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Run Hub upload -> Hub process -> error dump extraction -> Spoke sync -> exports."""
    cfg = client.config
    client.authenticate()

    client.upload_file(cfg.hub_model_id, cfg.hub_cost_center_file_id, staging.staging_files["hub_cost_centers"], "Upload Hub Cost Centers")
    client.upload_file(cfg.hub_model_id, cfg.hub_gl_file_id, staging.staging_files["hub_gl_actuals"], "Upload Hub GL Actuals")
    client.upload_file(cfg.hub_model_id, cfg.hub_headcount_file_id, staging.staging_files["hub_headcount"], "Upload Hub Headcount")

    hub_task = client.run_process(cfg.hub_model_id, cfg.hub_process_id, "Run Data Hub Load")
    error_dump_df = client.get_process_error_dump(cfg.hub_model_id, cfg.hub_process_id, hub_task["taskId"])

    client.run_process(cfg.spoke_model_id, cfg.spoke_process_id, "Run Hub-to-Spoke Sync")

    client.run_export(cfg.spoke_model_id, cfg.spoke_export_id, "Export Spoke Summary")
    spoke_export_df = client.download_export_csv(cfg.spoke_model_id, cfg.spoke_export_file_id, "Download Spoke Summary")

    client.run_export(cfg.spoke_model_id, cfg.spoke_security_export_id, "Export Spoke Security")
    spoke_access_df = client.download_export_csv(cfg.spoke_model_id, cfg.spoke_security_file_id, "Download Spoke Security")

    return spoke_export_df, spoke_access_df, error_dump_df


def render_audit_markdown(
    kpis: ReconciliationKPIs,
    recon_df: pd.DataFrame,
    quarantine_df: pd.DataFrame,
    error_dump_df: pd.DataFrame,
    access_df: pd.DataFrame,
    api_calls: list[dict],
) -> str:
    """Render an EY-style executive reconciliation & controls audit report."""
    lines = [
        "# Anaplan Data Hub & SQL Reconciliation Audit Report",
        "",
        "## 1. Executive Summary",
        "",
        f"- **Source SQL Truth Total:** `${kpis.sql_total_usd:,.2f}`",
        f"- **Anaplan Spoke Total:** `${kpis.anaplan_total_usd:,.2f}`",
        f"- **Net Variance (Spoke - SQL):** `${kpis.net_variance_usd:+,.2f}` (`{kpis.match_rate_pct:.1f}%` key match rate across `{kpis.total_keys}` keys)",
        f"- **SQL Pre-Load Quarantined Rows:** `{len(quarantine_df)}`",
        f"- **Anaplan Import Error Dump Rows:** `{len(error_dump_df)}`",
        f"- **Selective Access / RBAC Violations:** `{kpis.access_violations_count}`",
        "",
        "## 2. Reconciliation Exceptions",
        "",
    ]

    exceptions = recon_df[recon_df["status"] != "MATCHED"]
    if exceptions.empty:
        lines.append("All Region x Fiscal Month x Account keys matched within tolerance.")
    else:
        lines.append("| Region | Month | Account | SQL Truth ($) | Anaplan Spoke ($) | Variance ($) | Status |")
        lines.append("|---|---|---|---:|---:|---:|---|")
        for _, row in exceptions.iterrows():
            lines.append(
                f"| {row['region_code']} | {row['fiscal_month']} | {row['account_code']} | "
                f"${row['sql_amount_usd']:,.2f} | ${row['anaplan_amount_usd']:,.2f} | "
                f"${row['variance_usd']:+,.2f} | **{row['status']}** |"
            )

    lines.extend(["", "## 3. SQL Pre-Load Data Quality Quarantine", ""])
    if quarantine_df.empty:
        lines.append("No source SQL records failed pre-load validation.")
    else:
        lines.append("| Source Table | Record ID | Month | Cost Center | Rejection Reason | Detail |")
        lines.append("|---|---|---|---|---|---|")
        for _, row in quarantine_df.iterrows():
            lines.append(
                f"| {row['source_table']} | {row['record_id']} | {row['fiscal_month']} | "
                f"{row['cost_center_code']} | `{row['rejection_reason']}` | {row['detail']} |"
            )

    lines.extend(["", "## 4. Selective Access / RBAC Audit", ""])
    violations = access_df[access_df["audit_status"] != "COMPLIANT"]
    if violations.empty:
        lines.append("All Selective Access assignments match SQL RBAC governance rules.")
    else:
        lines.append("| User Email | Role | Region | Expected Write | Actual Write | Audit Status |")
        lines.append("|---|---|---|---:|---:|---|")
        for _, row in violations.iterrows():
            lines.append(
                f"| {row['user_email']} | {row['role_name']} | {row['region_code']} | "
                f"{row['expected_write']} | {row['actual_write']} | **{row['audit_status']}** |"
            )

    lines.extend(["", f"## 5. Anaplan REST API v2.0 Execution Trace ({len(api_calls)} HTTP calls)", ""])
    lines.append("| Step | Method | Endpoint | Status | Summary |")
    lines.append("|---|---|---|---:|---|")
    for call in api_calls:
        lines.append(
            f"| {call['step']} | `{call['method']}` | `{call['endpoint']}` | {call['status_code']} | {call['summary']} |"
        )
    lines.append("")
    return "\n".join(lines)


def run_pipeline(
    project_root: Path,
    output_dir: Path | None = None,
    live: bool = False,
    tolerance_usd: float = 0.01,
    simulate_spoke_drift: bool = True,
    simulate_access_drift: bool = True,
) -> dict:
    """Execute the full SQL -> Python ETL -> Anaplan API v2 -> Reconciliation pipeline."""
    out_dir = output_dir or (project_root / "outputs")
    staging_dir = out_dir / "staging"
    out_dir.mkdir(parents=True, exist_ok=True)

    db_path = out_dir / "erp_source.db"
    sql_file = project_root / "sql" / "queries.sql"

    seed_erp_sqlite_database(db_path)
    repo = SQLSourceRepository(db_path=db_path, sql_file=sql_file)
    staging = run_etl_staging(repo=repo, staging_dir=staging_dir)

    if live:
        config = _build_live_config_from_env()
        client = AnaplanClient(config)
        spoke_export_df, spoke_access_df, error_dump_df = _execute_anaplan_sync(client, staging)
        mode_label = "LIVE ANAPLAN TENANT"
    else:
        with MockAnaplanV2Server(
            simulate_spoke_drift=simulate_spoke_drift,
            simulate_access_drift=simulate_access_drift,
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
        mode_label = "LOCAL ANAPLAN API v2 SERVER"

    recon_df, kpis = reconcile_source_vs_spoke(
        staging.source_truth_rollup_df,
        spoke_export_df,
        tolerance_usd=tolerance_usd,
    )
    access_df = audit_selective_access(staging.selective_access_expected_df, spoke_access_df)
    access_violations = int((access_df["audit_status"] != "COMPLIANT").sum())
    kpis = replace(kpis, access_violations_count=access_violations)

    detail_csv = out_dir / "reconciliation_detail.csv"
    access_csv = out_dir / "access_audit.csv"
    dump_csv = out_dir / "anaplan_error_dump.csv"
    chart_png = out_dir / "reconciliation_dashboard.png"
    summary_json = out_dir / "reconciliation_summary.json"
    report_md_path = out_dir / "reconciliation_report.md"

    recon_df.to_csv(detail_csv, index=False)
    access_df.to_csv(access_csv, index=False)
    error_dump_df.to_csv(dump_csv, index=False)
    plot_reconciliation_dashboard(recon_df, staging.quarantine_df, chart_png)

    api_calls = [c.to_dict() for c in client.call_log]
    report_text = render_audit_markdown(
        kpis=kpis,
        recon_df=recon_df,
        quarantine_df=staging.quarantine_df,
        error_dump_df=error_dump_df,
        access_df=access_df,
        api_calls=api_calls,
    )
    report_md_path.write_text(report_text, encoding="utf-8")

    summary_payload = {
        "mode": mode_label,
        "kpis": kpis.to_dict(),
        "quarantined_rows": int(len(staging.quarantine_df)),
        "error_dump_rows": int(len(error_dump_df)),
        "api_calls_count": len(api_calls),
    }
    summary_json.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")

    return {
        "mode": mode_label,
        "kpis": kpis,
        "staging": staging,
        "recon_df": recon_df,
        "access_df": access_df,
        "error_dump_df": error_dump_df,
        "api_calls": api_calls,
        "report_text": report_text,
        "chart_path": chart_png,
        "report_path": report_md_path,
        "summary_path": summary_json,
        "detail_csv": detail_csv,
        "access_csv": access_csv,
        "dump_csv": dump_csv,
        "sql_queries": repo.queries,
    }
