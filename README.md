# Urban land-surface studio

CLMU canyon column + JULES point urban, with a web studio, Docker/MCP
entrypoints, and Kings College case files.

## Layout

| Path | What |
|---|---|
| `clmu-studio/` | Python CLMU column, globe UI, forcing library, Docker/MCP |
| `jules_app/` | Wrapper that copies namelists and launches `jules.exe` |
| `jules-overlay/` | Local KCL namelists, ERA5 point forcing, spin-up dumps, and `custom.cfg` to copy onto a [MetOffice/jules](https://github.com/MetOffice/jules) checkout |
| `urban-climate-bridge/src`, `scripts`, `docs`, `tests`, `configs` | Small helper code used around U-Surf / CLMU prep |

## Not in this repo

These stay on the machine that runs the models:

- `jules/build/bin/jules.exe` and NetCDF/gfortran libraries (`.clmu-native`)
- U-Surf 1 km GeoTIFFs under `urban-climate-bridge/results/network21/`
- `clmu-studio/library/secrets.json` (API keys)
- conda / `.venv` trees

JULES source is the official Met Office tree. Clone it next to this repo if
the `jules/` directory is missing:

```bash
git clone https://github.com/MetOffice/jules.git
```

## Run the studio

```bash
cd clmu-studio
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
export JULES_ROOT=../jules
export JULES_APP=../jules_app
.venv/bin/python serve.py
```

Optional LLM for the Ask box:

```bash
export STUDIO_LLM_URL=...
export STUDIO_LLM_MODEL=...
export STUDIO_LLM_API_KEY=...
```

## Containers / MCP

See `clmu-studio/containers/README.md`.
