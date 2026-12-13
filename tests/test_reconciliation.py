"""Unit and integration tests for the Anaplan-Style SQL & Python Reconciliation Pipeline."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from anaplan_recon.anaplan_client import AnaplanClient, AnaplanConfig  # noqa: E402
from anaplan_recon.charts import (  # noqa: E402
    build_plotly_account_breakdown_figure,
    build_plotly_dq_breakdown_figure,
    build_plotly_reconciliation_figure,
    build_plotly_regional_rollup_figure,
    build_plotly_variance_figure,
)
from anaplan_recon.etl import run_etl_staging  # noqa: E402
from anaplan_recon.mock_anaplan_server import MockAnaplanV2Server  # noqa: E402
from anaplan_recon.pipeline import run_pipeline  # noqa: E402
from anaplan_recon.reconciler import audit_selective_access, reconcile_source_vs_spoke  # noqa: E402
from anaplan_recon.sql_source import (  # noqa: E402
    SQLSourceRepository,
    execute_readonly_sql,
    insert_gl_transactions,
    seed_erp_sqlite_database,
)


def test_sql_quality_gates_catch_duplicates_orphans_and_invalid_rows(tmp_path: Path) -> None:
    db_path = seed_erp_sqlite_database(tmp_path / "erp.db")
    repo = SQLSourceRepository(db_path=db_path, sql_file=PROJECT_ROOT / "sql" / "queries.sql")
    bundle = run_etl_staging(repo=repo, staging_dir=tmp_path / "staging")

    reasons = set(bundle.quarantine_df["rejection_reason"])
    assert "DUPLICATE_TX_ID" in reasons
    assert "MISSING_COST_CENTER" in reasons
    assert "INACTIVE_COST_CENTER" in reasons
    assert "NULL_OR_ZERO_AMOUNT" in reasons
    assert "NEGATIVE_HEADCOUNT" in reasons
    assert len(bundle.clean_gl_df) == 16
    assert bundle.staging_files["hub_gl_actuals"].exists()


def test_anaplan_api_v2_client_and_mock_server_sync(tmp_path: Path) -> None:
    db_path = seed_erp_sqlite_database(tmp_path / "erp.db")
    repo = SQLSourceRepository(db_path=db_path, sql_file=PROJECT_ROOT / "sql" / "queries.sql")
    bundle = run_etl_staging(repo=repo, staging_dir=tmp_path / "staging")

    with MockAnaplanV2Server(simulate_spoke_drift=True, simulate_access_drift=True) as server:
        cfg = AnaplanConfig(
            base_url=server.base_url,
            auth_url=server.auth_url,
            username="consultant@enterprise.com",
            password="demo-password",
            workspace_id="ws-01",
            hub_model_id="model-data-hub",
            spoke_model_id="model-fpa-spoke",
        )
        client = AnaplanClient(cfg)
        server.configure_session(client.session)
        token = client.authenticate()
        assert token.startswith("tok_")

        client.upload_file(cfg.hub_model_id, cfg.hub_cost_center_file_id, bundle.staging_files["hub_cost_centers"], "CC")
        client.upload_file(cfg.hub_model_id, cfg.hub_gl_file_id, bundle.staging_files["hub_gl_actuals"], "GL")
        client.upload_file(cfg.hub_model_id, cfg.hub_headcount_file_id, bundle.staging_files["hub_headcount"], "HR")

        task = client.run_process(cfg.hub_model_id, cfg.hub_process_id, "Hub")
        dump_df = client.get_process_error_dump(cfg.hub_model_id, cfg.hub_process_id, task["taskId"])
        assert len(dump_df) == 1
        assert dump_df.iloc[0]["Error_Code"] == "ITEM_NOT_FOUND"

        client.run_process(cfg.spoke_model_id, cfg.spoke_process_id, "Spoke")
        client.run_export(cfg.spoke_model_id, cfg.spoke_export_id, "Export Summary")
        spoke_df = client.download_export_csv(cfg.spoke_model_id, cfg.spoke_export_file_id, "Download Summary")
        assert not spoke_df.empty


def test_reconciler_detects_variances_and_missing_records() -> None:
    src = pd.DataFrame(
        [
            {"region_code": "NA", "fiscal_month": "2026-11", "account_code": "REV-CLOUD", "sql_amount_usd": 1000.0, "tx_count": 2},
            {"region_code": "EMEA", "fiscal_month": "2026-11", "account_code": "OPEX-INFRA", "sql_amount_usd": 500.0, "tx_count": 1},
            {"region_code": "APAC", "fiscal_month": "2026-11", "account_code": "OPEX-PAYROLL", "sql_amount_usd": 300.0, "tx_count": 1},
        ]
    )
    tgt = pd.DataFrame(
        [
            {"region_code": "NA", "fiscal_month": "2026-11", "account_code": "REV-CLOUD", "anaplan_amount_usd": 1000.0, "total_fte": 10.0},
            {"region_code": "EMEA", "fiscal_month": "2026-11", "account_code": "OPEX-INFRA", "anaplan_amount_usd": 450.0, "total_fte": 5.0},
        ]
    )
    recon_df, kpis = reconcile_source_vs_spoke(src, tgt, tolerance_usd=0.01)

    assert kpis.matched_count == 1
    assert kpis.variance_count == 1
    assert kpis.missing_in_spoke_count == 1
    assert kpis.net_variance_usd == -350.0
    assert set(recon_df["status"]) == {"MATCHED", "VARIANCE", "MISSING_IN_SPOKE"}


def test_selective_access_auditor_flags_unauthorized_and_missing_grants() -> None:
    expected = pd.DataFrame(
        [
            {"user_email": "a@co.com", "role_name": "Planner", "allowed_region_code": "NA", "can_write": 1},
            {"user_email": "b@co.com", "role_name": "Planner", "allowed_region_code": "APAC", "can_write": 1},
        ]
    )
    actual = pd.DataFrame(
        [
            {"user_email": "a@co.com", "role_name": "Planner", "allowed_region_code": "NA", "can_write": 1},
            {"user_email": "a@co.com", "role_name": "Planner", "allowed_region_code": "EMEA", "can_write": 1},
        ]
    )
    audit_df = audit_selective_access(expected, actual)
    statuses = dict(zip(audit_df["region_code"], audit_df["audit_status"]))
    assert statuses["NA"] == "COMPLIANT"
    assert statuses["EMEA"] == "UNAUTHORIZED_ACCESS"
    assert statuses["APAC"] == "MISSING_ACCESS"


def test_end_to_end_pipeline_with_and_without_drift(tmp_path: Path) -> None:
    drift_res = run_pipeline(
        project_root=PROJECT_ROOT,
        output_dir=tmp_path / "drift",
        simulate_spoke_drift=True,
        simulate_access_drift=True,
    )
    assert drift_res["kpis"].variance_count == 1
    assert drift_res["kpis"].missing_in_spoke_count == 1
    assert drift_res["kpis"].access_violations_count == 2
    assert drift_res["chart_path"].exists()
    assert drift_res["report_path"].exists()

    summary = json.loads(drift_res["summary_path"].read_text(encoding="utf-8"))
    assert summary["quarantined_rows"] == 5
    assert summary["error_dump_rows"] == 1

    fig1 = build_plotly_reconciliation_figure(drift_res["recon_df"])
    fig2 = build_plotly_dq_breakdown_figure(drift_res["recon_df"], drift_res["staging"].quarantine_df, drift_res["access_df"])
    fig3 = build_plotly_account_breakdown_figure(drift_res["recon_df"])
    fig4 = build_plotly_regional_rollup_figure(drift_res["recon_df"])
    fig5 = build_plotly_variance_figure(drift_res["recon_df"])
    assert len(fig1.data) == 3
    assert len(fig2.data) == 1
    assert len(fig3.data) == 2
    assert len(fig4.data) == 2
    assert len(fig5.data) == 1

    clean_res = run_pipeline(
        project_root=PROJECT_ROOT,
        output_dir=tmp_path / "clean",
        simulate_spoke_drift=False,
        simulate_access_drift=False,
    )
    assert clean_res["kpis"].match_rate_pct == 100.0
    assert clean_res["kpis"].net_variance_usd == 0.0
    assert clean_res["kpis"].access_violations_count == 0


def test_readonly_sql_workbench_and_transaction_insert(tmp_path: Path) -> None:
    db_path = seed_erp_sqlite_database(tmp_path / "erp.db")
    insert_gl_transactions(
        db_path,
        [("TX-7777", "2026-11", "CC-100", "REV-CLOUD", 5000.0, "2026-12-13T10:00:00Z")],
    )
    df = execute_readonly_sql(
        db_path,
        "-- Verify leading comment handling\nSELECT tx_id, amount_usd FROM gl_actuals WHERE tx_id = 'TX-7777'",
    )
    assert len(df) == 1
    assert df.iloc[0]["amount_usd"] == 5000.0

    with pytest.raises(ValueError, match="read-only SELECT or WITH"):
        execute_readonly_sql(db_path, "DROP TABLE gl_actuals")
