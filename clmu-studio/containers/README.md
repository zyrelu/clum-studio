# CLMU and JULES container images

Two engines, one I/O contract: mount a case directory at `/case`, change
surface / namelist / forcing there, collect results from `/case/output`.
Each image also speaks **MCP over stdin/stdout**, so an agent can wrap
`docker run -i ... mcp` as a tool server after the image is pulled.

| Image | What it is | Forcing | Surface |
|---|---|---|---|
| `clmu-column:latest` | Python CLMU canyon (TN 2.16, not Fortran CLM) | hourly CSV | JSON + optional `&clmu_inparm` |
| `jules-point:latest` | `jules.exe` point urban (KCL template) | NetCDF | `urban.nml` or `surface.json` |

This account is not in the `docker` group, so `docker build` needs a user
who can talk to `/var/run/docker.sock` (or `sudo docker`).

## Build

```bash
# CLMU (context is clmu-studio)
cd /datadisk1/zhangyu/code/clmu-studio
docker build -f containers/clmu/Dockerfile -t clmu-column:latest .

# JULES (stage native libs + jules.exe, then build)
bash containers/jules/stage.sh
docker build -t jules-point:latest containers/jules/context
```

## Run a case

```bash
# CLMU
mkdir -p /tmp/clmu-case
cp -a containers/clmu/example/. /tmp/clmu-case/
docker run --rm -v /tmp/clmu-case:/case clmu-column:latest run
# → /tmp/clmu-case/output/result.json, hours.csv, namelist.nml

# JULES (1-day KCL ERA5; forcing is baked in if /case/forcing.nc is absent)
mkdir -p /tmp/jules-case
cp -a containers/jules/example/. /tmp/jules-case/
docker run --rm -v /tmp/jules-case:/case jules-point:latest run
# → /tmp/jules-case/output/*.hourly_output.nc, status.json, namelists/
```

Edit `/case/config.json`, `/case/surface.json`, `/case/forcing.csv` or
`/case/forcing.nc`, and for JULES any file under `/case/namelists/` then
run again. JULES keeps existing namelists on the second run; pass
`"reset_namelists": true` in `config.json` to recopy the template.

```bash
docker run --rm -v /tmp/jules-case:/case jules-point:latest \
  patch-namelist urban.nml hwr 1.6
```

## MCP (for an agent)

```bash
docker run --rm -i -v /tmp/clmu-case:/case clmu-column:latest mcp
docker run --rm -i -v /tmp/jules-case:/case jules-point:latest mcp
```

CLMU tools: `clmu_schema`, `clmu_inspect`, `clmu_run`.

JULES tools: `jules_schema`, `jules_inspect_forcing`, `jules_run`,
`jules_patch_namelist`, `jules_read_output`.

Cursor / Claude Desktop can register the image as an MCP server:

```json
{
  "mcpServers": {
    "clmu": {
      "command": "docker",
      "args": ["run", "--rm", "-i", "-v", "/abs/path/to/case:/case", "clmu-column:latest", "mcp"]
    },
    "jules": {
      "command": "docker",
      "args": ["run", "--rm", "-i", "-v", "/abs/path/to/case:/case", "jules-point:latest", "mcp"]
    }
  }
}
```

## Forcing units

CLMU CSV: `tair_c` in °C, `sw_down` in W m⁻², `rh` as 0–1 or percent.

JULES NetCDF: `Tair` K, `Qair` kg kg⁻¹, `Precip` kg m⁻² s⁻¹, `Pstar` Pa,
radiation W m⁻². The time window in `config.json` must match the file:
JULES does not read the NetCDF time axis.
