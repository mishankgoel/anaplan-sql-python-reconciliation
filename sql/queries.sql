-- ============================================================================
-- Enterprise ERP / HR Source SQL Queries for Anaplan Data Hub Ingestion
-- Uses CTEs, Window Functions (ROW_NUMBER, SUM OVER), LEFT JOINs & HAVING
-- ============================================================================

-- name: find_duplicate_transactions
WITH ranked_tx AS (
    SELECT
        tx_id,
        fiscal_month,
        cost_center_code,
        account_code,
        amount_usd,
        ROW_NUMBER() OVER (
            PARTITION BY tx_id
            ORDER BY updated_at DESC, rowid DESC
        ) AS rn
    FROM gl_actuals
)
SELECT
    tx_id,
    fiscal_month,
    cost_center_code,
    account_code,
    amount_usd,
    rn AS duplicate_rank
FROM ranked_tx
WHERE rn > 1;

-- name: find_orphan_cost_centers
SELECT
    g.tx_id,
    g.fiscal_month,
    g.cost_center_code,
    g.account_code,
    g.amount_usd,
    CASE
        WHEN cc.cost_center_code IS NULL THEN 'MISSING_COST_CENTER'
        WHEN r.region_code IS NULL THEN 'MISSING_REGION'
        WHEN cc.is_active = 0 THEN 'INACTIVE_COST_CENTER'
        ELSE 'UNKNOWN'
    END AS issue_type
FROM gl_actuals g
LEFT JOIN cost_centers cc ON g.cost_center_code = cc.cost_center_code
LEFT JOIN regions r ON cc.region_code = r.region_code
WHERE cc.cost_center_code IS NULL
   OR r.region_code IS NULL
   OR cc.is_active = 0;

-- name: find_invalid_amounts_or_headcount
SELECT
    'GL_ACTUALS' AS source_table,
    tx_id AS record_id,
    fiscal_month,
    cost_center_code,
    'NULL_OR_ZERO_AMOUNT' AS issue_type
FROM gl_actuals
WHERE amount_usd IS NULL
UNION ALL
SELECT
    'HR_HEADCOUNT' AS source_table,
    employee_batch_id AS record_id,
    fiscal_month,
    cost_center_code,
    'NEGATIVE_HEADCOUNT' AS issue_type
FROM hr_headcount
WHERE fte_count < 0 OR fte_count IS NULL;

-- name: extract_clean_hub_gl_actuals
WITH deduped_gl AS (
    SELECT
        tx_id,
        fiscal_month,
        cost_center_code,
        account_code,
        amount_usd,
        ROW_NUMBER() OVER (
            PARTITION BY tx_id
            ORDER BY updated_at DESC, rowid DESC
        ) AS rn
    FROM gl_actuals
    WHERE amount_usd IS NOT NULL
)
SELECT
    d.tx_id,
    d.fiscal_month,
    r.region_code,
    r.region_name,
    cc.cost_center_code,
    cc.cost_center_name,
    d.account_code,
    ROUND(d.amount_usd, 2) AS amount_usd
FROM deduped_gl d
INNER JOIN cost_centers cc ON d.cost_center_code = cc.cost_center_code
INNER JOIN regions r ON cc.region_code = r.region_code
WHERE d.rn = 1
  AND cc.is_active = 1
ORDER BY d.fiscal_month, r.region_code, cc.cost_center_code, d.account_code;

-- name: extract_source_truth_rollup
WITH clean_gl AS (
    SELECT
        tx_id,
        fiscal_month,
        cost_center_code,
        account_code,
        amount_usd,
        ROW_NUMBER() OVER (
            PARTITION BY tx_id
            ORDER BY updated_at DESC, rowid DESC
        ) AS rn
    FROM gl_actuals
    WHERE amount_usd IS NOT NULL
),
region_account_rollup AS (
    SELECT
        r.region_code,
        g.fiscal_month,
        g.account_code,
        ROUND(SUM(g.amount_usd), 2) AS sql_amount_usd,
        COUNT(*) AS tx_count
    FROM clean_gl g
    INNER JOIN cost_centers cc ON g.cost_center_code = cc.cost_center_code
    INNER JOIN regions r ON cc.region_code = r.region_code
    WHERE g.rn = 1
      AND cc.is_active = 1
    GROUP BY r.region_code, g.fiscal_month, g.account_code
)
SELECT
    region_code,
    fiscal_month,
    account_code,
    sql_amount_usd,
    tx_count,
    ROUND(
        SUM(sql_amount_usd) OVER (PARTITION BY region_code, fiscal_month),
        2
    ) AS region_month_total_usd
FROM region_account_rollup
ORDER BY fiscal_month, region_code, account_code;

-- name: extract_clean_headcount_rollup
SELECT
    r.region_code,
    h.fiscal_month,
    cc.cost_center_code,
    ROUND(SUM(h.fte_count), 2) AS total_fte
FROM hr_headcount h
INNER JOIN cost_centers cc ON h.cost_center_code = cc.cost_center_code
INNER JOIN regions r ON cc.region_code = r.region_code
WHERE h.fte_count >= 0
  AND cc.is_active = 1
GROUP BY r.region_code, h.fiscal_month, cc.cost_center_code
HAVING SUM(h.fte_count) > 0
ORDER BY h.fiscal_month, r.region_code, cc.cost_center_code;
