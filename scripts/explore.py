import duckdb

con = duckdb.connect("warehouse/finops.duckdb", read_only=True)

try:
    print("Cost by provider, category, and charge category:")
    for row in con.execute("""
        SELECT ProviderName, ServiceCategory, ChargeCategory,
               COUNT(*) AS rows, ROUND(SUM(EffectiveCost), 2) AS cost
        FROM focus_all
        GROUP BY 1, 2, 3
        ORDER BY 5 DESC
    """).fetchall():
        print(row)

    print("\nDaily provider cost:")
    for row in con.execute("""
        SELECT cost_date, ProviderName, effective_cost
        FROM daily_provider_cost
        ORDER BY cost_date, ProviderName
    """).fetchmany(10):
        print(row)
finally:
    con.close()