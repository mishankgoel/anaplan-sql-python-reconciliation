"""SQLite ERP/HR source database builder and SQL-driven data quality & extraction layer."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd


def load_named_sql_queries(sql_file: Path) -> dict[str, str]:
    """Parse named SQL statements from a `-- name: <query_name>` annotated .sql file."""
    content = sql_file.read_text(encoding="utf-8")
    queries: dict[str, str] = {}
    current_name: str | None = None
    buffer: list[str] = []

    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("-- name:"):
            if current_name and buffer:
                queries[current_name] = "\n".join(buffer).strip()
            current_name = stripped.split(":", maxsplit=1)[1].strip()
            buffer = []
        elif current_name is not None:
            buffer.append(line)

    if current_name and buffer:
        queries[current_name] = "\n".join(buffer).strip()
    return queries


def seed_erp_sqlite_database(db_path: Path) -> Path:
    """Create and seed a realistic ERP/HR SQLite database including intentional data defects."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    with sqlite3.connect(db_path) as conn:
        cur = conn.cursor()
        cur.executescript(
            """
            CREATE TABLE regions (
                region_code TEXT PRIMARY KEY,
                region_name TEXT NOT NULL,
                currency TEXT NOT NULL
            );

            CREATE TABLE cost_centers (
                cost_center_code TEXT PRIMARY KEY,
                cost_center_name TEXT NOT NULL,
                region_code TEXT NOT NULL,
                department TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (region_code) REFERENCES regions(region_code)
            );

            CREATE TABLE gl_actuals (
                tx_id TEXT NOT NULL,
                fiscal_month TEXT NOT NULL,
                cost_center_code TEXT NOT NULL,
                account_code TEXT NOT NULL,
                amount_usd REAL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE hr_headcount (
                employee_batch_id TEXT PRIMARY KEY,
                fiscal_month TEXT NOT NULL,
                cost_center_code TEXT NOT NULL,
                fte_count REAL
            );

            CREATE TABLE selective_access_rules (
                user_email TEXT NOT NULL,
                role_name TEXT NOT NULL,
                allowed_region_code TEXT NOT NULL,
                can_write INTEGER NOT NULL
            );
            """
        )

        cur.executemany(
            "INSERT INTO regions VALUES (?, ?, ?)",
            [
                ("NA", "North America", "USD"),
                ("EMEA", "Europe Middle East & Africa", "USD"),
                ("APAC", "Asia Pacific", "USD"),
            ],
        )

        cur.executemany(
            "INSERT INTO cost_centers VALUES (?, ?, ?, ?, ?)",
            [
                ("CC-100", "NA Enterprise Cloud", "NA", "Engineering", 1),
                ("CC-110", "NA Advisory Sales", "NA", "Sales", 1),
                ("CC-200", "EMEA Platform Ops", "EMEA", "Engineering", 1),
                ("CC-210", "EMEA Finance Shared", "EMEA", "Finance", 1),
                ("CC-300", "APAC Digital Delivery", "APAC", "Consulting", 1),
                ("CC-310", "APAC Analytics Hub", "APAC", "Consulting", 1),
                ("CC-999", "Legacy Decommissioned", "NA", "Ops", 0),
            ],
        )

        gl_rows = [
            # 2026-10
            ("TX-1001", "2026-10", "CC-100", "REV-CLOUD", 245000.50, "2026-11-01T08:00:00Z"),
            ("TX-1002", "2026-10", "CC-100", "OPEX-INFRA", 82400.25, "2026-11-01T08:00:00Z"),
            ("TX-1003", "2026-10", "CC-110", "REV-ADVISORY", 198500.00, "2026-11-01T08:00:00Z"),
            ("TX-1004", "2026-10", "CC-200", "REV-CLOUD", 174200.75, "2026-11-01T08:00:00Z"),
            ("TX-1005", "2026-10", "CC-200", "OPEX-PAYROLL", 95100.00, "2026-11-01T08:00:00Z"),
            ("TX-1006", "2026-10", "CC-210", "OPEX-INFRA", 41350.40, "2026-11-01T08:00:00Z"),
            ("TX-1007", "2026-10", "CC-300", "REV-ADVISORY", 162800.00, "2026-11-01T08:00:00Z"),
            ("TX-1008", "2026-10", "CC-310", "OPEX-PAYROLL", 74600.80, "2026-11-01T08:00:00Z"),
            # 2026-11
            ("TX-1009", "2026-11", "CC-100", "REV-CLOUD", 261400.00, "2026-12-01T08:00:00Z"),
            ("TX-1010", "2026-11", "CC-100", "OPEX-INFRA", 84900.15, "2026-12-01T08:00:00Z"),
            ("TX-1011", "2026-11", "CC-110", "REV-ADVISORY", 210750.00, "2026-12-01T08:00:00Z"),
            ("TX-1012", "2026-11", "CC-200", "REV-CLOUD", 183900.25, "2026-12-01T08:00:00Z"),
            ("TX-1013", "2026-11", "CC-200", "OPEX-PAYROLL", 96800.00, "2026-12-01T08:00:00Z"),
            ("TX-1014", "2026-11", "CC-210", "OPEX-INFRA", 43120.60, "2026-12-01T08:00:00Z"),
            ("TX-1015", "2026-11", "CC-300", "REV-ADVISORY", 179400.00, "2026-12-01T08:00:00Z"),
            ("TX-1016", "2026-11", "CC-310", "OPEX-PAYROLL", 78250.30, "2026-12-01T08:00:00Z"),
            # Intentional source anomalies to test SQL DQ gates:
            # 1) Duplicate tx_id (older revision)
            ("TX-1009", "2026-11", "CC-100", "REV-CLOUD", 259000.00, "2026-11-30T20:00:00Z"),
            # 2) Orphan unmapped Cost Center not in master hierarchy
            ("TX-9001", "2026-11", "CC-404-UNMAPPED", "OPEX-INFRA", 12500.00, "2026-12-01T09:00:00Z"),
            # 3) Inactive Cost Center posting
            ("TX-9002", "2026-11", "CC-999", "OPEX-INFRA", 4200.00, "2026-12-01T09:05:00Z"),
            # 4) Null amount
            ("TX-9003", "2026-11", "CC-300", "OPEX-PAYROLL", None, "2026-12-01T09:10:00Z"),
        ]
        cur.executemany("INSERT INTO gl_actuals VALUES (?, ?, ?, ?, ?, ?)", gl_rows)

        hr_rows = [
            ("HR-101", "2026-10", "CC-100", 24.0),
            ("HR-102", "2026-10", "CC-110", 18.5),
            ("HR-103", "2026-10", "CC-200", 19.0),
            ("HR-104", "2026-10", "CC-210", 11.0),
            ("HR-105", "2026-10", "CC-300", 22.0),
            ("HR-106", "2026-10", "CC-310", 15.0),
            ("HR-201", "2026-11", "CC-100", 25.0),
            ("HR-202", "2026-11", "CC-110", 19.0),
            ("HR-203", "2026-11", "CC-200", 20.0),
            ("HR-204", "2026-11", "CC-210", 11.0),
            ("HR-205", "2026-11", "CC-300", 24.0),
            ("HR-206", "2026-11", "CC-310", 16.0),
            # Intentional invalid HR row
            ("HR-999", "2026-11", "CC-300", -2.0),
        ]
        cur.executemany("INSERT INTO hr_headcount VALUES (?, ?, ?, ?)", hr_rows)

        access_rows = [
            ("lead.na@enterprise.com", "Regional_Planner", "NA", 1),
            ("lead.emea@enterprise.com", "Regional_Planner", "EMEA", 1),
            ("lead.apac@enterprise.com", "Regional_Planner", "APAC", 1),
            ("exec.cfo@enterprise.com", "Full_Access", "NA", 1),
            ("exec.cfo@enterprise.com", "Full_Access", "EMEA", 1),
            ("exec.cfo@enterprise.com", "Full_Access", "APAC", 1),
        ]
        cur.executemany("INSERT INTO selective_access_rules VALUES (?, ?, ?, ?)", access_rows)
        conn.commit()
    return db_path


class SQLSourceRepository:
    """Executes SQL audit checks and clean Data Hub extracts against the ERP SQLite store."""

    def __init__(self, db_path: Path, sql_file: Path) -> None:
        self.db_path = db_path
        self.queries = load_named_sql_queries(sql_file)

    def _query_df(self, query_name: str) -> pd.DataFrame:
        sql = self.queries[query_name]
        with sqlite3.connect(self.db_path) as conn:
            return pd.read_sql_query(sql, conn)

    def run_pre_load_quality_checks(self) -> dict[str, pd.DataFrame]:
        """Run SQL data quality queries to catch duplicates, orphans, and invalid records."""
        return {
            "duplicates": self._query_df("find_duplicate_transactions"),
            "orphans": self._query_df("find_orphan_cost_centers"),
            "invalid_values": self._query_df("find_invalid_amounts_or_headcount"),
        }

    def extract_clean_gl_actuals(self) -> pd.DataFrame:
        return self._query_df("extract_clean_hub_gl_actuals")

    def extract_source_truth_rollup(self) -> pd.DataFrame:
        return self._query_df("extract_source_truth_rollup")

    def extract_clean_headcount(self) -> pd.DataFrame:
        return self._query_df("extract_clean_headcount_rollup")

    def extract_cost_center_hierarchy(self) -> pd.DataFrame:
        with sqlite3.connect(self.db_path) as conn:
            return pd.read_sql_query(
                """
                SELECT cc.cost_center_code, cc.cost_center_name, cc.region_code,
                       r.region_name, cc.department, cc.is_active
                FROM cost_centers cc
                INNER JOIN regions r ON cc.region_code = r.region_code
                WHERE cc.is_active = 1
                ORDER BY r.region_code, cc.cost_center_code
                """,
                conn,
            )

    def extract_selective_access_rules(self) -> pd.DataFrame:
        with sqlite3.connect(self.db_path) as conn:
            return pd.read_sql_query("SELECT * FROM selective_access_rules", conn)


def insert_gl_transactions(db_path: Path, rows: list[tuple[str, str, str, str, float | None, str]]) -> int:
    """Append custom GL actual transactions into the SQLite ERP source table."""
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO gl_actuals (tx_id, fiscal_month, cost_center_code, account_code, amount_usd, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    return len(rows)


def execute_readonly_sql(db_path: Path, sql: str) -> pd.DataFrame:
    """Execute a read-only SELECT or WITH query against the SQLite source database."""
    lines = [ln for ln in sql.splitlines() if not ln.strip().startswith("--")]
    cleaned = "\n".join(lines).strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("SQL query cannot be empty.")

    upper = cleaned.upper()
    if not (upper.startswith("SELECT") or upper.startswith("WITH")):
        raise ValueError("Only read-only SELECT or WITH queries are permitted in the SQL Workbench.")

    forbidden = ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER ", "CREATE ", "REPLACE ", "ATTACH ", "PRAGMA ")
    if any(tok in upper for tok in forbidden) or ";" in cleaned:
        raise ValueError("Write or multi-statement SQL operations are not permitted.")

    with sqlite3.connect(db_path) as conn:
        return pd.read_sql_query(cleaned, conn)
