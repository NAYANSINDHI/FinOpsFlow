import duckdb
con = duckdb.connect("warehouse/finops.duckdb")
con.sql("CREATE OR REPLACE VIEW raw_aws AS SELECT * FROM 'data/raw/aws/*.parquet'")
con.sql("CREATE OR REPLACE VIEW raw_azure AS SELECT * FROM 'data/raw/azure/*.parquet'")
con.sql("CREATE OR REPLACE VIEW raw_dau AS SELECT * FROM 'data/raw/telemetry/*.parquet'")
print(con.sql("""SELECT product_servicecode, ROUND(SUM(line_item_unblended_cost),2) AS cost
FROM raw_aws GROUP BY 1 ORDER BY 2 DESC"""))