import duckdb
con = duckdb.connect("warehouse/finops.duckdb")
con.sql("CREATE OR REPLACE VIEW focus_aws AS SELECT * FROM 'data/focus/aws_focus.parquet'")
print(con.sql("""SELECT ServiceCategory, ChargeCategory, COUNT(*) AS rows, ROUND(SUM(EffectiveCost),2) AS cost
                 FROM focus_aws GROUP BY 1,2 ORDER BY 4 DESC"""))
print(con.sql("""SELECT ResourceId, PricingCategory, ConsumedQuantity, ListCost, EffectiveCost
                 FROM focus_aws WHERE ResourceId='i-0a1payments01' ORDER BY ChargePeriodStart LIMIT 1"""))