"""CLI entrypoint for the Anaplan-Style SQL & Python Data Hub Reconciliation Pipeline."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from anaplan_recon.pipeline import run_pipeline  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run SQL -> Python ETL -> Anaplan REST API v2 Data Hub & Spoke reconciliation."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "outputs",
        help="Output directory for reports, CSVs, and charts",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=0.01,
        help="Dollar tolerance threshold for MATCHED vs VARIANCE (default: 0.01)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Connect to a real Anaplan tenant configured via environment variables",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Disable simulated Spoke/Access drift in local server mode (fully clean run)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    res = run_pipeline(
        project_root=PROJECT_ROOT,
        output_dir=args.output_dir,
        live=args.live,
        tolerance_usd=args.tolerance,
        simulate_spoke_drift=not args.clean,
        simulate_access_drift=not args.clean,
    )

    kpis = res["kpis"]
    print(f"=== Anaplan Data Hub & SQL Reconciliation Complete ({res['mode']}) ===")
    print(
        f"SQL Truth: ${kpis.sql_total_usd:,.2f} | Anaplan Spoke: ${kpis.anaplan_total_usd:,.2f} | "
        f"Net Variance: ${kpis.net_variance_usd:+,.2f} | Match Rate: {kpis.match_rate_pct:.1f}%"
    )
    print(
        f"SQL Quarantined: {len(res['staging'].quarantine_df)} | "
        f"Anaplan Error Dumps: {len(res['error_dump_df'])} | "
        f"RBAC Violations: {kpis.access_violations_count}"
    )
    print(f"Report: {res['report_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
