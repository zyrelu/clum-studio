# syntax=docker/dockerfile:1
#
# Urban land-surface studio (CLMU column + JULES point) web service.
#
# Build from the repository root:
#   bash clmu-studio/containers/studio/stage-native.sh   # copy jules.exe + libs into context
#   docker build -f clmu-studio/containers/studio/Dockerfile -t clmu-studio:latest .
#
# Mount points (all optional, see README.md in this folder):
#   /data/library   forcing + surface cache, secrets.json   STUDIO_LIBRARY_DIR
#   /data/datasets  uploaded forcing, seeded examples       STUDIO_DATA_DIR
#   /data/usurf     U-Surf 1 km GeoTIFFs                    USURF_DIR
#   /data/cases     JULES case dirs, output, status.json     JULES_APP_CASES
#   /opt/jules      full JULES tree, replaces the baked copy JULES_ROOT

FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=UTC \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    JULES_ROOT=/opt/jules \
    JULES_EXE=/opt/jules/bin/jules.exe \
    JULES_LIB=/opt/jules/lib \
    JULES_APP=/opt/jules_app \
    PYTHONPATH=/opt/jules_app \
    LD_LIBRARY_PATH=/opt/jules/lib \
    STUDIO_LIBRARY_DIR=/data/library \
    STUDIO_DATA_DIR=/data/datasets \
    USURF_DIR=/data/usurf \
    JULES_APP_CASES=/data/cases \
    STUDIO_DATASETS_SEED=/opt/clmu/datasets-seed \
    PORT=8765

# jules.exe links against the NetCDF / gfortran runtime; patchelf sets its rpath.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates python3 python3-pip patchelf \
        libgfortran5 libnetcdf19 libhdf5-103-1 libhdf5-hl-100 \
    && rm -rf /var/lib/apt/lists/*

# Mirrors clmu-studio/requirements.txt plus jules_app's reading deps.
# camel-ai is only used by the Ask planner; without it the rules parser takes over.
RUN pip3 install --no-cache-dir numpy netCDF4 xarray pandas tifffile "mcp>=1.9,<2"
RUN pip3 install --no-cache-dir "camel-ai==0.2.78" \
    || echo "[build] camel-ai not installed; Ask will fall back to the rule parser"

# Studio web app (serve.py + modules + static assets).
COPY clmu-studio/*.py /opt/clmu/
COPY clmu-studio/static /opt/clmu/static
COPY clmu-studio/VERSION.json /opt/clmu/VERSION.json
COPY clmu-studio/datasets /opt/clmu/datasets-seed

# JULES app wrapper + baked JULES tree (overlay data + staged native binary).
COPY jules_app/jules_app /opt/jules_app/jules_app
COPY jules-overlay/runs/kcl_default/namelists /opt/jules/runs/kcl_default/namelists
COPY jules-overlay/example/forcing_data /opt/jules/example/forcing_data
COPY jules-overlay/example/ancillary_data /opt/jules/example/ancillary_data
COPY jules-overlay/example/initial_state /opt/jules/example/initial_state
COPY clmu-studio/containers/studio/native/bin /opt/jules/bin
COPY clmu-studio/containers/studio/native/lib /opt/jules/lib
COPY clmu-studio/containers/studio/entrypoint.sh /usr/local/bin/studio-entrypoint

RUN chmod +x /usr/local/bin/studio-entrypoint \
    && mkdir -p /data/library /data/datasets /data/usurf /data/cases \
    && if [ -f /opt/jules/bin/jules.exe ]; then \
         chmod +x /opt/jules/bin/jules.exe; \
         patchelf --set-rpath /opt/jules/lib /opt/jules/bin/jules.exe; \
       fi \
    && rm -rf /opt/clmu/__pycache__

EXPOSE 8765
WORKDIR /opt/clmu
VOLUME ["/data"]
ENTRYPOINT ["/usr/local/bin/studio-entrypoint"]
CMD ["serve.py"]
