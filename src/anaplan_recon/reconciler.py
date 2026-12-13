"""Automated SQL-vs-Anaplan Spoke financial reconciliation and Selective Access / RBAC auditor."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ReconciliationKPIs:
    """High-level audit metrics for a reconciliation run."""

    total_keys: int
    matched_count: int
    variance_count: int
    missing_in_spoke_count: int
    extra_in_spoke_count: int
    match_rate_pct: float
    sql_total_usd: float
    anaplan_total_usd: float
    net_variance_usd: float
    abs_variance_usd: float
    access_violations_count: int

    def to_dict(self) -> dict:
        return asdict(self)


def reconcile_source_vs_spoke(
    source_truth_df: pd.DataFrame,
    spoke_export_df: pd.DataFrame,
    tolerance_usd: float = 0.01,
) -> tuple[pd.DataFrame, ReconciliationKPIs]:
    """Outer-join SQL source truth against Anaplan Spoke export on (region, month, account)."""
    keys = ["region_code", "fiscal_month", "account_code"]
    src = source_truth_df[[*keys, "sql_amount_usd", "tx_count"]].copy()

    if spoke_export_df.empty:
        tgt = pd.DataFrame(columns=[*keys, "anaplan_amount_usd", "total_fte"])
    else:
        tgt = spoke_export_df[[*keys, "anaplan_amount_usd", "total_fte"]].copy()

    merged = src.merge(tgt, on=keys, how="outer", indicator=True)
    merged["sql_amount_usd"] = pd.to_numeric(merged["sql_amount_usd"], errors="coerce").fillna(0.0).round(2)
    merged["anaplan_amount_usd"] = (
        pd.to_numeric(merged["anaplan_amount_usd"], errors="coerce").fillna(0.0).round(2)
    )
    merged["tx_count"] = pd.to_numeric(merged["tx_count"], errors="coerce").fillna(0).astype(int)
    merged["total_fte"] = pd.to_numeric(merged["total_fte"], errors="coerce").fillna(0.0).round(2)

    merged["variance_usd"] = (merged["anaplan_amount_usd"] - merged["sql_amount_usd"]).round(2)
    merged["variance_pct"] = np.where(
        merged["sql_amount_usd"] != 0,
        ((merged["variance_usd"] / merged["sql_amount_usd"]) * 100.0).round(3),
        np.where(merged["anaplan_amount_usd"] == 0, 0.0, 100.0),
    )

    conditions = [
        merged["_merge"] == "left_only",
        merged["_merge"] == "right_only",
        merged["variance_usd"].abs() <= tolerance_usd,
    ]
    choices = ["MISSING_IN_SPOKE", "EXTRA_IN_SPOKE", "MATCHED"]
    merged["status"] = np.select(conditions, choices, default="VARIANCE")

    merged = (
        merged.drop(columns=["_merge"])
        .sort_values(["fiscal_month", "region_code", "account_code"])
        .reset_index(drop=True)
    )

    total_keys = int(len(merged))
    matched_count = int((merged["status"] == "MATCHED").sum())
    variance_count = int((merged["status"] == "VARIANCE").sum())
    missing_count = int((merged["status"] == "MISSING_IN_SPOKE").sum())
    extra_count = int((merged["status"] == "EXTRA_IN_SPOKE").sum())

    sql_total = round(float(merged["sql_amount_usd"].sum()), 2)
    ana_total = round(float(merged["anaplan_amount_usd"].sum()), 2)
    net_var = round(ana_total - sql_total, 2)
    abs_var = round(float(merged["variance_usd"].abs().sum()), 2)
    match_rate = round((matched_count / total_keys) * 100.0, 2) if total_keys else 100.0

    kpis = ReconciliationKPIs(
        total_keys=total_keys,
        matched_count=matched_count,
        variance_count=variance_count,
        missing_in_spoke_count=missing_count,
        extra_in_spoke_count=extra_count,
        match_rate_pct=match_rate,
        sql_total_usd=sql_total,
        anaplan_total_usd=ana_total,
        net_variance_usd=net_var,
        abs_variance_usd=abs_var,
        access_violations_count=0,
    )
    return merged, kpis


def audit_selective_access(
    expected_rules_df: pd.DataFrame,
    actual_rules_df: pd.DataFrame,
) -> pd.DataFrame:
    """Compare expected SQL RBAC matrix against Anaplan Spoke Selective Access export."""
    keys = ["user_email", "role_name", "allowed_region_code"]
    exp = expected_rules_df[[*keys, "can_write"]].rename(columns={"can_write": "expected_write"})

    if actual_rules_df.empty:
        act = pd.DataFrame(columns=[*keys, "actual_write"])
    else:
        act = actual_rules_df[[*keys, "can_write"]].rename(columns={"can_write": "actual_write"})

    merged = exp.merge(act, on=keys, how="outer", indicator=True)
    findings: list[dict] = []

    for _, row in merged.iterrows():
        m = row["_merge"]
        exp_w = None if pd.isna(row["expected_write"]) else int(row["expected_write"])
        act_w = None if pd.isna(row["actual_write"]) else int(row["actual_write"])

        if m == "both" and exp_w == act_w:
            status = "COMPLIANT"
        elif m == "left_only":
            status = "MISSING_ACCESS"
        elif m == "right_only":
            status = "UNAUTHORIZED_ACCESS"
        else:
            status = "WRITE_PERMISSION_DRIFT"

        findings.append(
            {
                "user_email": row["user_email"],
                "role_name": row["role_name"],
                "region_code": row["allowed_region_code"],
                "expected_write": exp_w if exp_w is not None else 0,
                "actual_write": act_w if act_w is not None else 0,
                "audit_status": status,
            }
        )

    return (
        pd.DataFrame(findings)
        .sort_values(["audit_status", "user_email", "region_code"])
        .reset_index(drop=True)
    )
