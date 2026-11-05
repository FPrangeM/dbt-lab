import duckdb

query_str = """
DROP SCHEMA IF EXISTS "dbt_test__audit" CASCADE;
DROP SCHEMA IF EXISTS "raw" CASCADE;
DROP SCHEMA IF EXISTS "trusted" CASCADE;
"""

with duckdb.connect("./db/my-duckdb.duckdb") as conn:
    conn.execute(query_str)
