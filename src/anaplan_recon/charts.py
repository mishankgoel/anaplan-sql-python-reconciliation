"""Matplotlib static audit chart and Minimal & Elegant light-mode Plotly figures."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

BASE_PLOTLY_LAYOUT = dict(
    template="plotly_white",
    paper_bgcolor="#ffffff",
    plot_bgcolor="#ffffff",
    font=dict(color="#334155", family="Inter, -apple-system, BlinkMacSystemFont, sans-serif", size=11),
    margin=dict(l=14, r=10, t=14, b=52),
    legend=dict(
        orientation="h",
        yanchor="top",
        y=-0.22,
        xanchor="center",
        x=0.5,
        bgcolor="rgba(255,255,255,0)",
        borderwidth=0,
        font=dict(size=10.5),
    ),
)


def plot_reconciliation_dashboard(
    recon_df: pd.DataFrame,
    quarantine_df: pd.DataFrame,
    out_path: Path,
) -> Path:
    """Save a crisp 2-panel Matplotlib executive reconciliation PNG."""
    out_path.parent.mkdir(parents=True, exist_ok=True)

    region_agg = (
        recon_df.groupby("region_code", as_index=False)[["sql_amount_usd", "anaplan_amount_usd", "variance_usd"]]
        .sum()
        .sort_values("region_code")
    )

    fig, (ax_cmp, ax_stat) = plt.subplots(1, 2, figsize=(12.5, 5.0))

    x = np.arange(len(region_agg))
    w = 0.34
    b1 = ax_cmp.bar(x - w / 2, region_agg["sql_amount_usd"] / 1e3, width=w, label="Source SQL ($K)", color="#2563eb")
    b2 = ax_cmp.bar(x + w / 2, region_agg["anaplan_amount_usd"] / 1e3, width=w, label="Anaplan Spoke ($K)", color="#93c5fd")

    for bar in (*b1, *b2):
        h = bar.get_height()
        ax_cmp.annotate(
            f"${h:.1f}K",
            xy=(bar.get_x() + bar.get_width() / 2, h),
            xytext=(0, 3),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8,
        )

    ax_cmp.set_xticks(x)
    ax_cmp.set_xticklabels(region_agg["region_code"])
    ax_cmp.set_ylabel("Amount ($ Thousands)")
    ax_cmp.set_title("Source SQL vs. Anaplan Spoke by Region", fontweight="bold")
    ax_cmp.grid(axis="y", linestyle="--", alpha=0.25)
    ax_cmp.spines["top"].set_visible(False)
    ax_cmp.spines["right"].set_visible(False)
    ax_cmp.legend(frameon=True, facecolor="white")

    status_counts = recon_df["status"].value_counts()
    labels = list(status_counts.index)
    vals = [int(status_counts[k]) for k in labels]
    if not quarantine_df.empty:
        labels.append("SQL_QUARANTINED")
        vals.append(int(len(quarantine_df)))

    color_map = {
        "MATCHED": "#10b981",
        "VARIANCE": "#f59e0b",
        "MISSING_IN_SPOKE": "#f87171",
        "EXTRA_IN_SPOKE": "#8b5cf6",
        "SQL_QUARANTINED": "#64748b",
    }
    bar_colors = [color_map.get(lbl, "#2563eb") for lbl in labels]
    bars = ax_stat.barh(labels, vals, color=bar_colors, alpha=0.9)
    for bar in bars:
        w_val = bar.get_width()
        ax_stat.annotate(
            f"{int(w_val)}",
            xy=(w_val, bar.get_y() + bar.get_height() / 2),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            fontsize=8.5,
        )
    ax_stat.set_xlabel("Record / Key Count")
    ax_stat.set_title("Reconciliation & Data Quality Outcomes", fontweight="bold")
    ax_stat.grid(axis="x", linestyle="--", alpha=0.25)
    ax_stat.spines["top"].set_visible(False)
    ax_stat.spines["right"].set_visible(False)

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def build_plotly_regional_rollup_figure(recon_df: pd.DataFrame) -> go.Figure:
    """Minimal grouped regional comparison chart (Source SQL vs Anaplan Spoke)."""
    region_agg = (
        recon_df.groupby("region_code", as_index=False)[["sql_amount_usd", "anaplan_amount_usd"]]
        .sum()
        .sort_values("region_code")
    )
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=region_agg["region_code"],
            y=region_agg["sql_amount_usd"],
            name="Source SQL Truth",
            marker=dict(color="#2563eb"),
            hovertemplate="$%{y:,.2f}<extra>Source SQL</extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=region_agg["region_code"],
            y=region_agg["anaplan_amount_usd"],
            name="Anaplan Spoke Export",
            marker=dict(color="#93c5fd"),
            hovertemplate="$%{y:,.2f}<extra>Anaplan Spoke</extra>",
        )
    )
    fig.update_layout(**BASE_PLOTLY_LAYOUT, height=265, barmode="group")
    fig.update_xaxes(showgrid=False, tickangle=0)
    fig.update_yaxes(showgrid=True, gridcolor="#f1f5f9", zeroline=False)
    return fig


def build_plotly_variance_figure(recon_df: pd.DataFrame) -> go.Figure:
    """Minimal regional net variance chart."""
    region_agg = (
        recon_df.groupby("region_code", as_index=False)[["variance_usd"]]
        .sum()
        .sort_values("region_code")
    )
    var_colors = np.where(region_agg["variance_usd"] == 0, "#10b981", "#f87171")
    fig = go.Figure(
        go.Bar(
            x=region_agg["region_code"],
            y=region_agg["variance_usd"],
            name="Net Variance",
            marker=dict(color=var_colors),
            hovertemplate="$%{y:+,.2f}<extra>Variance</extra>",
        )
    )
    fig.add_hline(y=0.0, line_color="#cbd5e1", line_width=1)
    fig.update_layout(**BASE_PLOTLY_LAYOUT, height=265, showlegend=True)
    fig.update_xaxes(showgrid=False, tickangle=0, tickfont=dict(size=9.5))
    fig.update_yaxes(showgrid=True, gridcolor="#f1f5f9", zeroline=False)
    return fig


def build_plotly_reconciliation_figure(recon_df: pd.DataFrame) -> go.Figure:
    """Combined 2-panel regional SQL vs Spoke & Variance Plotly figure."""
    region_agg = (
        recon_df.groupby("region_code", as_index=False)[["sql_amount_usd", "anaplan_amount_usd", "variance_usd"]]
        .sum()
        .sort_values("region_code")
    )

    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=("SQL vs. Anaplan Spoke ($)", "Net Variance ($)"),
        horizontal_spacing=0.14,
    )
    fig.add_trace(
        go.Bar(
            x=region_agg["region_code"],
            y=region_agg["sql_amount_usd"],
            name="Source SQL Truth",
            marker_color="#2563eb",
            hovertemplate="$%{y:,.2f}<extra>Source SQL</extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=region_agg["region_code"],
            y=region_agg["anaplan_amount_usd"],
            name="Anaplan Spoke Export",
            marker_color="#93c5fd",
            hovertemplate="$%{y:,.2f}<extra>Anaplan Spoke</extra>",
        ),
        row=1,
        col=1,
    )
    var_colors = np.where(region_agg["variance_usd"] == 0, "#10b981", "#f87171")
    fig.add_trace(
        go.Bar(
            x=region_agg["region_code"],
            y=region_agg["variance_usd"],
            name="Variance ($)",
            marker_color=var_colors,
            showlegend=False,
            hovertemplate="$%{y:+,.2f}<extra>Variance</extra>",
        ),
        row=1,
        col=2,
    )
    fig.add_hline(y=0.0, line_color="#cbd5e1", row=1, col=2)
    fig.update_layout(**BASE_PLOTLY_LAYOUT, height=340, barmode="group")
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(showgrid=True, gridcolor="#f1f5f9")
    return fig


def build_plotly_dq_breakdown_figure(
    recon_df: pd.DataFrame,
    quarantine_df: pd.DataFrame,
    access_df: pd.DataFrame,
) -> go.Figure:
    """Minimal summary of pipeline control gates."""
    status_counts = recon_df["status"].value_counts().to_dict()
    access_violations = int((access_df["audit_status"] != "COMPLIANT").sum()) if not access_df.empty else 0

    categories = [
        "Matched",
        "Variances",
        "Missing<br>Keys",
        "Quarantined",
        "RBAC<br>Alerts",
    ]
    values = [
        int(status_counts.get("MATCHED", 0)),
        int(status_counts.get("VARIANCE", 0)),
        int(status_counts.get("MISSING_IN_SPOKE", 0)),
        int(len(quarantine_df)),
        access_violations,
    ]
    colors = ["#10b981", "#f59e0b", "#f87171", "#2563eb", "#8b5cf6"]

    max_val = max(values) if values else 1
    fig = go.Figure(
        go.Bar(
            x=categories,
            y=values,
            marker_color=colors,
            text=values,
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{x}: %{y}<extra></extra>",
        )
    )
    layout = {
        **BASE_PLOTLY_LAYOUT,
        "margin": dict(l=48, r=16, t=28, b=56),
    }
    fig.update_layout(**layout, height=320, showlegend=False)
    fig.update_yaxes(
        title_text="Count",
        showgrid=True,
        gridcolor="#f1f5f9",
        range=[0, max(max_val * 1.22, 4)],
    )
    fig.update_xaxes(showgrid=False, tickangle=0, tickfont=dict(size=10.5))
    return fig


def build_plotly_account_breakdown_figure(recon_df: pd.DataFrame) -> go.Figure:
    """Horizontal grouped Plotly comparison by GL Account."""
    acc_agg = (
        recon_df.groupby("account_code", as_index=False)[["sql_amount_usd", "anaplan_amount_usd"]]
        .sum()
        .sort_values("sql_amount_usd", ascending=True)
    )
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            y=acc_agg["account_code"],
            x=acc_agg["sql_amount_usd"],
            name="Source SQL Truth",
            orientation="h",
            marker_color="#2563eb",
            hovertemplate="$%{x:,.2f}<extra>SQL Truth</extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            y=acc_agg["account_code"],
            x=acc_agg["anaplan_amount_usd"],
            name="Anaplan Spoke Export",
            orientation="h",
            marker_color="#f59e0b",
            hovertemplate="$%{x:,.2f}<extra>Anaplan Spoke</extra>",
        )
    )
    fig.update_layout(
        **BASE_PLOTLY_LAYOUT,
        height=265,
        barmode="group",
    )
    fig.update_layout(margin=dict(l=94, r=12, t=14, b=52))
    fig.update_xaxes(tickfont=dict(size=9.5), dtick=400000)
    fig.update_yaxes(tickfont=dict(size=10))
    fig.update_layout(
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.22,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(255,255,255,0)",
            borderwidth=0,
            font=dict(size=10.5),
        )
    )
    fig.update_xaxes(showgrid=True, gridcolor="#f1f5f9", tickangle=0, nticks=5)
    fig.update_yaxes(showgrid=False, tickfont=dict(size=10.5))
    return fig
