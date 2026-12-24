FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive \
    CASE_DIR=/case \
    JULES_ROOT=/opt/jules \
    JULES_EXE=/opt/jules/bin/jules.exe \
    JULES_LIB=/opt/jules/lib \
    JULES_APP=/opt/jules_app \
    JULES_APP_CASES=/tmp/jules-cases \
    PYTHONPATH=/opt/jules_app \
    JULES_DEFAULT_FORCING=/opt/jules/example/forcing_data/UK-KingsCollege_era5_ml134_point_forcing_201103-201401.nc \
    LD_LIBRARY_PATH=/opt/jules/lib \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip python3-venv patchelf ca-certificates \
    && pip3 install --no-cache-dir numpy netCDF4 xarray \
    && rm -rf /var/lib/apt/lists/*

COPY jules /opt/jules
COPY jules_app /opt/jules_app
COPY engine /opt/engine

RUN patchelf --set-rpath /opt/jules/lib /opt/jules/bin/jules.exe \
    && chmod +x /opt/jules/bin/jules.exe \
    && mkdir -p /case/output /tmp/jules-cases
WORKDIR /case
VOLUME ["/case"]
ENTRYPOINT ["python3", "/opt/engine/run.py"]
CMD ["run"]
