"""FinOpsFlow dashboard. Run from the project root:  streamlit run app.py"""
import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

DB_PATH = "warehouse/finops_dbt.duckdb"
DAU_PATH = "data/raw/telemetry/daily_active_users.parquet"  # adjust to your real path
PREMIUM_SHARE = 0.72  # temporary allocation rule until your dbt model computes it

st.set_page_config(page_title="FinOpsFlow", layout="wide")


@st.cache_data
def load():
    con = duckdb.connect(DB_PATH, read_only=True)
    cost = con.execute("""
        SELECT CAST(charge_period_start AS DATE) AS day,
               provider_name, service_category,
               SUM(effective_cost) AS cost
        FROM stg_focus
        GROUP BY 1, 2, 3
        ORDER BY 1
    """).df()
    dau = con.execute(f"SELECT * FROM read_parquet('{DAU_PATH}')").df()
    return cost, dau


cost, dau = load()

with st.sidebar:
    st.header("Filters")
    st.caption("DAU columns found: " + ", ".join(dau.columns))
    date_col = st.selectbox("DAU date column", dau.columns)
    prem_col = st.selectbox("Premium users column", dau.columns, index=min(1, len(dau.columns) - 1))
    providers = st.multiselect("Cloud", sorted(cost.provider_name.unique()),
                               default=sorted(cost.provider_name.unique()))

cost = cost[cost.provider_name.isin(providers)]
daily = cost.groupby("day", as_index=False).cost.sum()
daily["day"] = pd.to_datetime(daily["day"]).dt.normalize()
dau["day"] = pd.to_datetime(dau[date_col]).dt.normalize()
daily = daily.merge(dau[["day", prem_col]], on="day", how="left")
daily["cost_per_premium_user"] = daily.cost * PREMIUM_SHARE / daily[prem_col]

st.title("FinOpsFlow: cost per premium user")
last7 = daily.tail(7).cost_per_premium_user.mean()
prev7 = daily.iloc[-14:-7].cost_per_premium_user.mean()
c1, c2, c3 = st.columns(3)
c1.metric("Cost per premium user (7d avg)", f"${last7:,.2f}", f"{(last7 / prev7 - 1) * 100:+.0f}% vs previous 7d", delta_color="inverse")
c2.metric("Total spend", f"${daily.cost.sum():,.0f}")
c3.metric("Avg daily spend", f"${daily.cost.mean():,.0f}")

st.plotly_chart(px.line(daily, x="day", y="cost_per_premium_user"), use_container_width=True)

left, right = st.columns(2)
left.plotly_chart(px.bar(cost.groupby(["day", "provider_name"], as_index=False).cost.sum(),
                         x="day", y="cost", color="provider_name"), use_container_width=True)
right.plotly_chart(px.bar(cost.groupby("service_category", as_index=False).cost.sum(),
                          x="cost", y="service_category", orientation="h"), use_container_width=True)

# Sankey: provider -> service category
flow = cost.groupby(["provider_name", "service_category"], as_index=False).cost.sum()
nodes = list(flow.provider_name.unique()) + list(flow.service_category.unique())
idx = {n: i for i, n in enumerate(nodes)}
import plotly.graph_objects as go
fig = go.Figure(go.Sankey(
    node=dict(label=nodes),
    link=dict(source=flow.provider_name.map(idx), target=flow.service_category.map(idx), value=flow.cost)))
st.subheader("Where the money goes")
st.plotly_chart(fig, use_container_width=True)
print(daily["day"].min(), daily["day"].max())
print(dau["day"].min(), dau["day"].max())