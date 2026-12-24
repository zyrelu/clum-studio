FROM python:3.11-slim-bookworm

WORKDIR /opt/clmu
COPY clmu_column.py datasets.py /opt/clmu/
COPY containers/clmu/run.py containers/mcp_stdio.py containers/clmu/schema.json /opt/clmu/
COPY containers/clmu/example /opt/clmu/example

ENV CASE_DIR=/case \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN mkdir -p /case/output
WORKDIR /case
VOLUME ["/case"]
ENTRYPOINT ["python", "/opt/clmu/run.py"]
CMD ["run"]
