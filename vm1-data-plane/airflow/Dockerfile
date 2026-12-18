FROM apache/airflow:2.9.3-python3.11

USER root
RUN mkdir -p /opt/airflow/data && chown -R 50000:0 /opt/airflow/data

USER airflow

RUN pip install --no-cache-dir \
    psycopg2-binary==2.9.9 \
    apache-airflow-providers-postgres==5.11.2 \
    apache-airflow-providers-http==4.12.0 \
    duckdb==1.1.3
