# Anaplan-Style SQL & Python Data Hub Reconciliation & Controls Platform

An end-to-end **SQL, Python, and Anaplan Connected Planning** engineering & consulting project that demonstrates how enterprise FP&A/EPM pipelines extract ERP/HR data via SQL, enforce pre-load quality gates, orchestrate **Data Hub → Spoke** syncs over the **Anaplan REST API v2.0**, audit **Selective Access / RBAC** rules, and reconcile SQL source truth against Spoke exports.

## Architecture

```text
SQLite ERP/HR Source ──► sql/queries.sql (CTEs, JOINs, ROW_NUMBER, SUM OVER)
        │
        ▼
Python ETL (etl.py) ──► Quarantine Bad Rows (Duplicates, Orphans, Nulls, Neg FTE)
        │               + Stage Clean Data Hub CSVs
        ▼
Anaplan API v2 Client ─► Live Local HTTP Server (or --live Anaplan Tenant)
(anaplan_client.py)     Authenticate → Upload Hub CSVs → Run Hub Process → /dumps
                        → Sync FP&A Spoke → Export Summary & Selective Access Matrix
        │
        ▼
Reconciler & Controls ─► Outer-Join SQL vs Spoke + Selective Access Audit
(reconciler.py)         → reconciliation_report.md, PNG Chart & Live Streamlit UI
```

## Key Consulting & Technical Capabilities

1. **SQL Data Engineering & Auditing (`sql/queries.sql`, `src/anaplan_recon/sql_source.py`)**
   - Uses **CTEs**, **`ROW_NUMBER() OVER (PARTITION BY tx_id ...)`**, **`LEFT JOIN`**, **`GROUP BY / HAVING`**, and **`SUM() OVER`** to catch duplicate revisions, orphan/inactive cost centers, null amounts, and negative headcount before Data Hub loading.
2. **Anaplan Integration API v2.0 Orchestration (`src/anaplan_recon/anaplan_client.py`, `mock_anaplan_server.py`)**
   - Speaks authentic Anaplan REST API v2.0 endpoints (`POST /token/authenticate`, `PUT .../files/{fileId}`, `POST .../processes/{id}/tasks`, task polling, `GET .../dumps`, and `GET .../files/{id}/chunks/0`) against either a **built-in live local HTTP server** or a **real Anaplan tenant (`--live`)**.
3. **Automated Reconciliation & Selective Access Audit (`src/anaplan_recon/reconciler.py`)**
   - Flags `MATCHED`, `VARIANCE`, `MISSING_IN_SPOKE`, and `EXTRA_IN_SPOKE` rows and verifies **Selective Access / RBAC** user-region write permissions (`COMPLIANT`, `UNAUTHORIZED_ACCESS`, `MISSING_ACCESS`).
4. **Live Control Tower UI (`app.py`) & Executive Reporting (`main.py`)**
   - Dark fintech **Streamlit + Plotly** dashboard allowing interactive tolerance tuning, drift simulation, CSV/Markdown downloads, and inspection of live SQL queries & HTTP traces.

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 1. Run pytest suite
pytest -v

# 2. Run CLI reconciliation pipeline
python main.py

# 3. Launch live Streamlit Control Tower UI
streamlit run app.py
```
