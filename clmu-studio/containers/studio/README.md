# Studio container (web service)

One image for the web studio: `serve.py` (CLMU column + globes + JULES point
runs), `jules_app`, the `jules.exe` binary, the JULES overlay data and the
example datasets. No `/case` CLI here — that is `containers/clmu` and
`containers/jules`.

## Build

The JULES binary is not in git; stage it into the build context first (from any
machine that has it):

```bash
# defaults: <repo>/jules/build/bin/jules.exe and <repo>/urban-climate-bridge/.clmu-native/lib
bash clmu-studio/containers/studio/stage-native.sh

cd <repo>
docker build -f clmu-studio/containers/studio/Dockerfile -t clmu-studio:latest .
```

If you mount a prepared JULES tree at `/opt/jules` instead, staging is optional:
the mounted tree must contain `bin/jules.exe`, `lib/`, `runs/kcl_default/namelists`
and `example/{forcing_data,ancillary_data,initial_state}` (the same layout that
`stage-native.sh` + `jules-overlay` produce).

## Mounts

| Container path | Env override | Contents | Read-only? |
|---|---|---|---|
| `/data/library` | `STUDIO_LIBRARY_DIR` | forcing cache, U-Surf surface cache, `index.json`, `secrets.json` | writable |
| `/data/datasets` | `STUDIO_DATA_DIR` | uploaded `.nc`/`.csv`, `surface_sets.json`; seeded on first start from `/opt/clmu/datasets-seed` | writable |
| `/data/usurf` | `USURF_DIR` | `HT_ROOF.tif`, `CANYON_HWR.tif`, `WTLUNIT_ROOF.tif`, `WTROAD_PERV.tif` | read-only ok |
| `/data/cases` | `JULES_APP_CASES` | one directory per JULES run: `namelists/`, `output/`, `status.json`, logs | writable |
| `/opt/jules` | `JULES_ROOT` | full JULES tree; hides the baked copy | read-only ok |

`/data/usurf` is required for every CLMU globe run (`scales.py` raises when no
U-Surf cell is found). `/opt/jules` is optional because the image already bakes
the overlay + staged binary at that path.

## JULES tree on the PVC (citybrain deployment)

`jules.exe` exported on the build machine is linked against conda-forge
`netcdf-fortran 4.6.4` (gfortran 14), _not_ against Ubuntu's `libnetcdff7`
(4.5.4): the Ubuntu library loads but fails reading the spin-up dump with a
garbled variable name. The JULES PVC therefore needs a `lib/` directory with
the conda-forge closure next to `build/bin/jules.exe`:

```text
<JULES_ROOT>/build/bin/jules.exe
<JULES_ROOT>/lib/libnetcdff.so.7, libnetcdf.so.22, libhdf5*.so.320,
              libgfortran.so.5, libstdc++.so.6, libcurl.so.4, ...
<JULES_ROOT>/runs/kcl_default/namelists/*.nml
<JULES_ROOT>/example/forcing_data/UK-KingsCollege_...nc
```

To rebuild that library set:

```bash
micromamba create -y -p /tmp/ncenv -c conda-forge "netcdf-fortran=4.6.4=nompi_*_100"
LD_LIBRARY_PATH=/tmp/ncenv/lib ldd jules.exe   # copy the non-glibc entries into <JULES_ROOT>/lib/
```

The image still keeps the overlay data (`example/ancillary_data`,
`example/initial_state`, template namelists, KCL forcing) under `/opt/jules`;
the Deployment mounts the PVC at `/data/jules`, copies `jules.exe` into an
emptyDir (OSS mounts are not exec-safe) and sets:

```text
JULES_ROOT=/opt/jules
JULES_EXE=/julesbin/jules.exe
JULES_LIB=/data/jules/lib:/opt/jules/lib
```

The same PVC can become `JULES_ROOT` directly once `example/ancillary_data/`
and `example/initial_state/` are copied into it.

## Environment

| Variable | Default | Notes |
|---|---|---|
| `JULES_ROOT` | `/opt/jules` | |
| `JULES_EXE` | `/opt/jules/bin/jules.exe` | |
| `JULES_LIB` | `/opt/jules/lib` | `LD_LIBRARY_PATH` for `jules.exe` |
| `JULES_APP` | `/opt/jules_app` | |
| `JULES_APP_CASES` | `/data/cases` | |
| `STUDIO_LIBRARY_DIR` | `/data/library` | |
| `STUDIO_DATA_DIR` | `/data/datasets` | |
| `USURF_DIR` | `/data/usurf` | |
| `STUDIO_LLM_URL` / `STUDIO_LLM_MODEL` / `STUDIO_LLM_API_KEY` | unset | without a URL, Ask uses the rule parser |
| `OPENMETEO_API_KEY` / `CDSAPI_KEY` / `VISUALCROSSING_API_KEY` | unset | take precedence over `secrets.json` |
| `PORT` | `8765` | |

Probes: `GET /healthz` returns `{"ok": true, "jules_ready": ..., "usurf_ready": ...}`.
`GET /api/meta` also works.

## Example Deployment

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: clmu-studio
spec:
  replicas: 1                      # state lives on the volumes
  strategy:
    type: Recreate
  selector:
    matchLabels: { app: clmu-studio }
  template:
    metadata:
      labels: { app: clmu-studio }
    spec:
      containers:
        - name: studio
          image: clmu-studio:latest
          ports:
            - containerPort: 8765
          env:
            - name: STUDIO_LLM_URL
              value: http://llm.default.svc:8000/v1/chat/completions
            - name: STUDIO_LLM_MODEL
              value: your-model
            - name: STUDIO_LLM_API_KEY
              valueFrom: { secretKeyRef: { name: studio-secrets, key: llm-api-key } }
          readinessProbe:
            httpGet: { path: /healthz, port: 8765 }
            periodSeconds: 10
          livenessProbe:
            httpGet: { path: /healthz, port: 8765 }
            initialDelaySeconds: 15
            periodSeconds: 30
          volumeMounts:
            - { name: library,  mountPath: /data/library }
            - { name: datasets, mountPath: /data/datasets }
            - { name: usurf,    mountPath: /data/usurf, readOnly: true }
            - { name: cases,    mountPath: /data/cases }
            # optional: - { name: jules, mountPath: /opt/jules, readOnly: true }
      volumes:
        - name: library
          persistentVolumeClaim: { claimName: clmu-studio-library }
        - name: datasets
          persistentVolumeClaim: { claimName: clmu-studio-datasets }
        - name: usurf
          persistentVolumeClaim: { claimName: clmu-usurf }
        - name: cases
          persistentVolumeClaim: { claimName: clmu-studio-cases }
```

Ingress notes: `/api/workflow?stream=1` is a long NDJSON stream and country-scale
runs can take minutes, so disable proxy buffering and raise the read timeout;
raise `client_max_body_size` above the 80 MB upload cap.

```nginx
proxy_buffering off;
proxy_read_timeout 900s;
client_max_body_size 100m;
```
