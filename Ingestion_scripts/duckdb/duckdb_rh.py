import duckdb
from sqlalchemy import create_engine, text

df = duckdb.sql("""
select * from read_csv('./data/staging/*.csv',all_varchar=True,filename=True)
""").df()
# select * from read_csv('./data/extract_rh_2026-07-13.csv',all_varchar=True,filename=True)


# 2. SQLAlchemy representa o banco destino
engine = create_engine(
    "duckdb:///db/my-duckdb.duckdb"
)

dataset = 'raw'
table_name='rh'

with engine.connect() as conn:
    conn.execute(text(f"""
        create schema if not exists {dataset}
    """
    ))

    # 3. Pandas faz a carga
    df.to_sql(
        schema=dataset,
        name=table_name,
        con=conn,
        if_exists="replace",
        index=False,
    )

    count = conn.execute(
        text(f'SELECT COUNT(*) FROM "{dataset}"."{table_name}"')
    ).scalar()

    print(f"[SUCCESS] {dataset}.{table_name}")
    print(f"[INFO] Registros inseridos: {count}")
