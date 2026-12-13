"""Python ETL layer: pre-load SQL quality gating, quarantine export, and Data Hub CSV staging."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .sql_source import SQLSourceRepository


@dataclass
class ETLStagingBundle:
    """Outputs of the SQL -> Python ETL validation and staging stage."""

    cost_centers_df: pd.DataFrame
    clean_gl_df: pd.DataFrame
    clean_headcount_df: pd.DataFrame
    source_truth_rollup_df: pd.DataFrame
    selective_access_expected_df: pd.DataFrame
    quarantine_df: pd.DataFrame
    staging_files: dict[str, Path]


def build_quarantine_frame(dq_checks: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Consolidate SQL quality-gate failures into a single auditable quarantine table."""
    records: list[dict] = []

    dupes = dq_checks.get("duplicates", pd.DataFrame())
    for _, row in dupes.iterrows():
        records.append(
            {
                "source_table": "gl_actuals",
                "record_id": row["tx_id"],
                "fiscal_month": row["fiscal_month"],
                "cost_center_code": row["cost_center_code"],
                "amount_or_fte": row["amount_usd"],
                "rejection_reason": "DUPLICATE_TX_ID",
                "detail": f"Superseded revision (rank={int(row['duplicate_rank'])})",
            }
        )

    orphans = dq_checks.get("orphans", pd.DataFrame())
    for _, row in orphans.iterrows():
        records.append(
            {
                "source_table": "gl_actuals",
                "record_id": row["tx_id"],
                "fiscal_month": row["fiscal_month"],
                "cost_center_code": row["cost_center_code"],
                "amount_or_fte": row["amount_usd"],
                "rejection_reason": row["issue_type"],
                "detail": "Cost center missing or inactive in master hierarchy",
            }
        )

    invalid = dq_checks.get("invalid_values", pd.DataFrame())
    for _, row in invalid.iterrows():
        records.append(
            {
                "source_table": str(row["source_table"]).lower(),
                "record_id": row["record_id"],
                "fiscal_month": row["fiscal_month"],
                "cost_center_code": row["cost_center_code"],
                "amount_or_fte": None,
                "rejection_reason": row["issue_type"],
                "detail": "Null amount or negative headcount blocked before Data Hub load",
            }
        )

    columns = [
        "source_table",
        "record_id",
        "fiscal_month",
        "cost_center_code",
        "amount_or_fte",
        "rejection_reason",
        "detail",
    ]
    return pd.DataFrame(records, columns=columns)


def run_etl_staging(repo: SQLSourceRepository, staging_dir: Path) -> ETLStagingBundle:
    """Execute SQL DQ gates, quarantine bad records, and write Anaplan Data Hub CSV files."""
    staging_dir.mkdir(parents=True, exist_ok=True)

    dq_checks = repo.run_pre_load_quality_checks()
    quarantine_df = build_quarantine_frame(dq_checks)

    cost_centers_df = repo.extract_cost_center_hierarchy()
    clean_gl_df = repo.extract_clean_gl_actuals()
    clean_headcount_df = repo.extract_clean_headcount()
    source_truth_rollup_df = repo.extract_source_truth_rollup()
    selective_access_expected_df = repo.extract_selective_access_rules()

    files = {
        "hub_cost_centers": staging_dir / "hub_cost_centers.csv",
        "hub_gl_actuals": staging_dir / "hub_gl_actuals.csv",
        "hub_headcount": staging_dir / "hub_headcount.csv",
        "quarantine_bad_rows": staging_dir / "quarantine_bad_rows.csv",
    }

    cost_centers_df.to_csv(files["hub_cost_centers"], index=False)
    clean_gl_df.to_csv(files["hub_gl_actuals"], index=False)
    clean_headcount_df.to_csv(files["hub_headcount"], index=False)
    quarantine_df.to_csv(files["quarantine_bad_rows"], index=False)

    return ETLStagingBundle(
        cost_centers_df=cost_centers_df,
        clean_gl_df=clean_gl_df,
        clean_headcount_df=clean_headcount_df,
        source_truth_rollup_df=source_truth_rollup_df,
        selective_access_expected_df=selective_access_expected_df,
        quarantine_df=quarantine_df,
        staging_files=files,
    )
