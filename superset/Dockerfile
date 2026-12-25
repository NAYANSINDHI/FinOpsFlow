FROM apachesuperset/superset:3.1.3

USER root
RUN pip install --no-cache-dir duckdb-engine==0.9.5 psycopg2-binary redis
USER superset
