"""Convert complete Urban-PLUMBER forcing to the pyclmuapp 1.1 input schema.

Preserves source UTC period-ending timestamps. DATM stream/taxmode alignment,
site-specific surface data and spin-up must be validated before scientific use.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import xarray as xr

EXPECTED = {'Tair': 'K', 'Qair': 'kg/kg', 'PSurf': 'Pa', 'SWdown': 'W/m2',
            'LWdown': 'W/m2', 'Rainf': 'kg/m2/s', 'Snowf': 'kg/m2/s',
            'Wind_N': 'm/s', 'Wind_E': 'm/s'}


def convert(source, destination):
    with xr.open_dataset(source) as opened:
        d = opened.load()
    if d.attrs.get('time_shown_in') != 'UTC':
        raise ValueError('UTC forcing required')
    for v, unit in EXPECTED.items():
        if d[v].attrs.get('units') != unit:
            raise ValueError(f'{v}: expected {unit}, found {d[v].attrs.get("units")}')
        if d[v].dims != ('time', 'y', 'x') or d.sizes['y'] != 1 or d.sizes['x'] != 1:
            raise ValueError('Expected single-point time,y,x data')
        if not np.isfinite(d[v].values).all():
            raise ValueError(f'{v}: missing forcing; use metforcing product, not observations-only')
    steps = np.diff(d.time.values).astype('timedelta64[s]').astype(int)
    if len(steps) == 0 or not (steps == steps[0]).all() or steps[0] <= 0:
        raise ValueError('Nonuniform or nonpositive time steps')
    if (d.PSurf <= 0).any() or (d.Qair < 0).any() or (d.Rainf < 0).any() or (d.Snowf < 0).any():
        raise ValueError('Nonphysical pressure, moisture or precipitation')
    height = float(d.measurement_height_above_ground.values.item())
    if not np.isfinite(height) or height <= 0:
        raise ValueError('Missing measurement height')
    d['Wind'] = np.hypot(d.Wind_E, d.Wind_N).astype('float32')
    d.Wind.attrs = {'long_name': 'Wind speed at measurement height', 'units': 'm/s'}
    d['Prectmms'] = (d.Rainf + d.Snowf).astype('float32')
    d.Prectmms.attrs = {'long_name': 'Total precipitation mass flux (rain plus snow)', 'units': 'kg/m2/s'}
    d['Zbot'] = xr.full_like(d.Tair, height, dtype='float32')
    d.Zbot.attrs = {'long_name': 'Atmospheric forcing measurement height above ground', 'units': 'm'}
    d.attrs['bridge_processing'] = 'Added Wind=hypot(E,N), Prectmms=Rainf+Snowf, Zbot=measurement height; no timestamp shift'
    d.attrs['bridge_status'] = 'Candidate input; DATM alignment, surface data and spinup require verification'
    for v in d.variables:
        d[v].encoding = {}
    origin = np.datetime_as_string(d.time.values[0], unit='s').replace('T', ' ')
    destination.parent.mkdir(parents=True, exist_ok=True)
    d.to_netcdf(destination, encoding={'time': {'units': f'seconds since {origin}', 'calendar': 'gregorian', 'dtype': 'float64'}})
    audit = {'source': str(source.resolve()), 'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
             'output': str(destination.resolve()), 'output_sha256': hashlib.sha256(destination.read_bytes()).hexdigest(),
             'site': d.attrs['sitename'], 'n_steps': d.sizes['time'], 'step_seconds': int(steps[0]),
             'start': str(d.time.values[0]), 'end': str(d.time.values[-1]),
             'analysis_start': d.attrs.get('time_analysis_start'), 'height_m': height,
             'latitude': float(d.latitude.item()), 'longitude': float(d.longitude.item()),
             'missing_values': 0, 'timestamp_shift_seconds': 0,
             'ready_for_science': False,
             'remaining_checks': ['DATM time convention', 'site surface parameter mapping', 'spin-up convergence']}
    destination.with_suffix('.json').write_text(json.dumps(audit, indent=2))
    print(json.dumps(audit), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    convert(a.source, a.output)
