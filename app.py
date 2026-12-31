"""FinOpsFlow unit economics dashboard. Run from the project root: streamlit run app.py"""
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

DB_PATH = Path(__file__).resolve().parent / "warehouse" / "finops_dbt.duckdb"
DEFAULT_TIERS = ("free", "premium", "enterprise")

st.set_page_config(
    page_title="FinOpsFlow | Unit Economics",
    page_icon="📊",
    layout="wide",
)


@st.cache_data(ttl=300)
def load_unit_economics(db_path: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load the optimized daily and monthly dbt views."""
    con = duckdb.connect(db_path, read_only=True)
    try:
        daily = con.execute("""
            select
                usage_date,
                usage_month,
                tier,
                daily_active_users,
                api_calls,
                allocated_database_cost,
                allocated_compute_cost,
                allocated_shared_cost,
                unallocated_shared_cost,
                shared_cost_per_active_user
            from vw_daily_unit_economics
            order by usage_date, tier
        """).df()
        monthly = con.execute("""
            select
                usage_month,
                tier,
                active_user_days,
                api_calls,
                allocated_database_cost,
                allocated_compute_cost,
                allocated_shared_cost,
                unallocated_shared_cost,
                shared_cost_per_active_user_day
            from vw_monthly_unit_economics
            order by usage_month, tier
        """).df()
    finally:
        con.close()

    daily["usage_date"] = pd.to_datetime(daily["usage_date"])
    daily["usage_month"] = pd.to_datetime(daily["usage_month"])
    monthly["usage_month"] = pd.to_datetime(monthly["usage_month"])
    return daily, monthly


def money(value: float) -> str:
    return f"${value:,.2f}"


st.markdown(
    """
    <style>
    .block-container {padding-top: 2rem; padding-bottom: 3rem;}
    [data-testid="stMetric"] {
        background: linear-gradient(135deg, rgba(28, 43, 62, .68), rgba(20, 30, 45, .42));
        border: 1px solid rgba(148, 163, 184, .18);
        padding: 1rem 1.15rem;
        border-radius: 14px;
    }
    [data-testid="stMetricLabel"] p {font-size: .88rem; color: #aab9ca;}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Unit Economics")
st.caption("Shared infrastructure cost, allocated by daily active users.")

if not DB_PATH.exists():
    st.error(
        f"dbt warehouse not found at `{DB_PATH}`. Run `dbt build --profiles-dir .` "
        "from the `dbt` directory, then refresh this page."
    )
    st.stop()

try:
    daily_data, monthly_data = load_unit_economics(str(DB_PATH))
except duckdb.Error as exc:
    st.error(
        "Could not read the dbt unit-economics views. Build the dashboard models "
        "with `dbt build --select vw_daily_unit_economics vw_monthly_unit_economics` "
        f"from the `dbt` directory.\n\nDatabase error: {exc}"
    )
    st.stop()

if daily_data.empty or monthly_data.empty:
    st.warning("The dbt unit-economics views contain no rows yet.")
    st.stop()

with st.sidebar:
    st.header("Dashboard filters")
    earliest = daily_data["usage_date"].min().date()
    latest = daily_data["usage_date"].max().date()
    date_range = st.date_input(
        "Date range",
        value=(earliest, latest),
        min_value=earliest,
        max_value=latest,
    )
    tier_options = sorted(daily_data["tier"].dropna().unique().tolist())
    defaults = [tier for tier in DEFAULT_TIERS if tier in tier_options]
    selected_tiers = st.multiselect("Product tiers", tier_options, default=defaults)

if isinstance(date_range, tuple):
    start_date = date_range[0]
    end_date = date_range[-1]
else:
    start_date = end_date = date_range

daily = daily_data.loc[
    daily_data["usage_date"].dt.date.between(start_date, end_date)
    & daily_data["tier"].isin(selected_tiers)
].copy()
monthly = monthly_data.loc[
    monthly_data["usage_month"].dt.date.between(
        pd.Timestamp(start_date).replace(day=1).date(),
        pd.Timestamp(end_date).replace(day=1).date(),
    )
    & monthly_data["tier"].isin(selected_tiers)
].copy()
unallocated = daily_data.loc[
    daily_data["usage_date"].dt.date.between(start_date, end_date)
    & (daily_data["tier"] == "unallocated")
].copy()

if not selected_tiers:
    st.info("Choose at least one product tier in the sidebar to display metrics.")
    st.stop()
if daily.empty:
    st.info("No unit-economics data matches the selected date range and tiers.")
    st.stop()

active_user_days = int(daily["daily_active_users"].sum())
allocated_cost = float(daily["allocated_shared_cost"].sum())
api_calls = int(daily["api_calls"].sum())
weighted_cost_per_user_day = allocated_cost / active_user_days if active_user_days else 0.0
unallocated_cost = float(unallocated["unallocated_shared_cost"].sum())

metric_cols = st.columns(4)
metric_cols[0].metric("Allocated shared cost", money(allocated_cost))
metric_cols[1].metric("Active user-days", f"{active_user_days:,}")
metric_cols[2].metric("Cost per active user-day", money(weighted_cost_per_user_day))
metric_cols[3].metric("API calls", f"{api_calls:,}")

if unallocated_cost > 0:
    st.warning(
        f"{money(unallocated_cost)} in shared costs had no active users and remains "
        "unallocated. It is intentionally excluded from the per-user cost."
    )

st.caption(
    f"Showing {start_date:%b %d, %Y} – {end_date:%b %d, %Y} · "
    f"{len(selected_tiers)} tier(s) · per-user cost is weighted by active user-days."
)

st.subheader("Daily cost per active user")
unit_cost_chart = px.line(
    daily,
    x="usage_date",
    y="shared_cost_per_active_user",
    color="tier",
    markers=True,
    labels={
        "usage_date": "Date",
        "shared_cost_per_active_user": "Cost per active user",
        "tier": "Tier",
    },
    color_discrete_sequence=px.colors.qualitative.Safe,
    template="plotly_dark",
)
unit_cost_chart.update_layout(
    legend_title_text="Product tier",
    hovermode="x unified",
    yaxis_tickprefix="$",
    yaxis_tickformat=".4f",
    margin=dict(l=12, r=12, t=18, b=12),
)
st.plotly_chart(unit_cost_chart, width="stretch")

cost_col, activity_col = st.columns(2)
with cost_col:
    st.subheader("Allocated cost by service")
    service_costs = daily.melt(
        id_vars=["usage_date", "tier"],
        value_vars=["allocated_database_cost", "allocated_compute_cost"],
        var_name="service",
        value_name="allocated_cost",
    )
    service_costs["service"] = service_costs["service"].map({
        "allocated_database_cost": "Databases",
        "allocated_compute_cost": "Compute",
    })
    service_chart = px.bar(
        service_costs.groupby(["service", "tier"], as_index=False)["allocated_cost"].sum(),
        x="service",
        y="allocated_cost",
        color="tier",
        barmode="stack",
        labels={"service": "Service", "allocated_cost": "Allocated cost", "tier": "Tier"},
        color_discrete_sequence=px.colors.qualitative.Safe,
        template="plotly_dark",
    )
    service_chart.update_layout(
        yaxis_tickprefix="$",
        margin=dict(l=12, r=12, t=18, b=12),
        legend_title_text="Product tier",
    )
    st.plotly_chart(service_chart, width="stretch")

with activity_col:
    st.subheader("Active users and API calls")
    activity_chart = px.line(
        daily.groupby("usage_date", as_index=False).agg(
            daily_active_users=("daily_active_users", "sum"),
            api_calls=("api_calls", "sum"),
        ),
        x="usage_date",
        y="daily_active_users",
        markers=True,
        labels={"usage_date": "Date", "daily_active_users": "Active users"},
        template="plotly_dark",
    )
    activity_chart.update_layout(margin=dict(l=12, r=12, t=18, b=12))
    st.plotly_chart(activity_chart, width="stretch")
    st.caption(f"API calls in selected period: **{api_calls:,}**")

st.subheader("Monthly unit economics")
if monthly.empty:
    st.info("No monthly data matches the selected date range and tiers.")
else:
    monthly_chart = px.line(
        monthly,
        x="usage_month",
        y="shared_cost_per_active_user_day",
        color="tier",
        markers=True,
        labels={
            "usage_month": "Month",
            "shared_cost_per_active_user_day": "Cost per active user-day",
            "tier": "Tier",
        },
        color_discrete_sequence=px.colors.qualitative.Safe,
        template="plotly_dark",
    )
    monthly_chart.update_layout(
        legend_title_text="Product tier",
        yaxis_tickprefix="$",
        yaxis_tickformat=".4f",
        margin=dict(l=12, r=12, t=18, b=12),
    )
    st.plotly_chart(monthly_chart, width="stretch")

    monthly_display = monthly.rename(columns={
        "usage_month": "Month",
        "tier": "Tier",
        "active_user_days": "Active user-days",
        "api_calls": "API calls",
        "allocated_database_cost": "Database cost",
        "allocated_compute_cost": "Compute cost",
        "allocated_shared_cost": "Allocated shared cost",
        "unallocated_shared_cost": "Unallocated shared cost",
        "shared_cost_per_active_user_day": "Cost per active user-day",
    }).copy()
    monthly_display["Month"] = monthly_display["Month"].dt.strftime("%b %Y")
    st.dataframe(
        monthly_display,
        hide_index=True,
        width="stretch",
        column_config={
            "Database cost": st.column_config.NumberColumn(format="$%.2f"),
            "Compute cost": st.column_config.NumberColumn(format="$%.2f"),
            "Allocated shared cost": st.column_config.NumberColumn(format="$%.2f"),
            "Unallocated shared cost": st.column_config.NumberColumn(format="$%.2f"),
            "Cost per active user-day": st.column_config.NumberColumn(format="$%.4f"),
        },
    )

with st.expander("How to read these metrics"):
    st.markdown(
        """
        - **Active user-days** sums daily active users; a user active on multiple
          days contributes once per active day.
        - **Cost per active user-day** is allocated shared database and compute
          cost divided by active user-days, so the displayed average is weighted.
        - **Unallocated shared cost** is kept separate when a day has no active
          users; it is not divided by zero or included in per-user cost.
        """
    )
