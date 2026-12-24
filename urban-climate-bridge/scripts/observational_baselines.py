"""Observed-forcing flux reconstruction pilot; NOT a weather forecast or FM result.

Only measured (QC=0) targets and predictors are used. Splits are contiguous in
calendar time with a 48-hour embargo. Validation selects HGB complexity. Tests
are evaluated once, without refitting on validation. Missingness is reported.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
import xarray as xr

FORCING = ['SWdown', 'LWdown', 'Tair', 'Qair', 'PSurf', 'Wind_N', 'Wind_E']


def measured(ds, variable):
    values = np.asarray(ds[variable].values, dtype=float)
    return np.where(np.asarray(ds[variable + '_qc'].values) == 0, values, np.nan)


def split_masks(index, gap_hours=48):
    """Calendar-time partitions, not random samples or fractions of valid labels."""
    start, end = index.min(), index.max()
    c1 = start + (end - start) * .70
    c2 = start + (end - start) * .85
    gap = pd.Timedelta(hours=gap_hours)
    return (index < c1, (index >= c1 + gap) & (index < c2), index >= c2 + gap), (c1, c2)


def metrics(y, pred):
    e = np.asarray(pred) - np.asarray(y)
    return {'n': len(e), 'mae': float(np.mean(abs(e))),
            'rmse': float(np.sqrt(np.mean(e ** 2))), 'bias': float(np.mean(e))}


def load_station(ds, i):
    s = ds.isel(station=i)
    index = pd.DatetimeIndex(s.time.values)
    f = pd.DataFrame({v: measured(s, v) for v in FORCING + ['Qh', 'Qle']}, index=index)
    f = f.loc[f[['Qh', 'Qle']].notna().any(axis=1)]
    if f.empty:
        return f
    # Retain all timestamps between first and last available targets. No filling.
    f = pd.DataFrame({v: measured(s, v) for v in FORCING + ['Qh', 'Qle']}, index=index).loc[f.index.min():f.index.max()]
    local = f.index + pd.Timedelta(hours=float(s.station_utc_offset.values))
    f['local_hour'] = local.hour + local.minute / 60
    f['local_month'] = local.month
    f['hour_sin'] = np.sin(2 * np.pi * f.local_hour / 24)
    f['hour_cos'] = np.cos(2 * np.pi * f.local_hour / 24)
    f['year_sin'] = np.sin(2 * np.pi * (local.dayofyear - 1) / 365.2425)
    f['year_cos'] = np.cos(2 * np.pi * (local.dayofyear - 1) / 365.2425)
    return f


def climatology(train, test, target):
    means = train.groupby(['local_month', 'local_hour'])[target].mean()
    hour = train.groupby('local_hour')[target].mean()
    return np.array([means.get((m, h), hour.get(h, train[target].mean()))
                     for m, h in zip(test.local_month, test.local_hour)])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input', type=Path, required=True)
    ap.add_argument('--output', type=Path, default=Path('results/baselines'))
    ap.add_argument('--sites', nargs='*')
    ap.add_argument('--max-train', type=int, default=20000)
    a = ap.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    ds = xr.open_dataset(a.input)
    if ds.attrs.get('time_shown_in') != 'UTC':
        raise ValueError('Use UTC observations, not the localstandardtime file')
    inventory, rows, splits = [], [], []
    features = FORCING + ['hour_sin', 'hour_cos', 'year_sin', 'year_cos']
    for i, site in enumerate(ds.station_name.values.astype(str)):
        f = load_station(ds, i)
        entry = {'site': site, 'start': str(f.index.min()), 'end': str(f.index.max()),
                 'Qh_measured': int(f.Qh.notna().sum()), 'Qle_measured': int(f.Qle.notna().sum()),
                 'after_2017_Qh': int(f.loc['2017':, 'Qh'].notna().sum()),
                 'complete_forcing': int(f[FORCING].notna().all(axis=1).sum())}
        inventory.append(entry)
        if a.sites and site not in a.sites:
            continue
        if f.empty:
            continue
        masks, boundaries = split_masks(f.index)
        for target in ['Qh', 'Qle']:
            valid = np.isfinite(f[features + [target]]).all(axis=1)
            train, val, test = [f.loc[m & valid] for m in masks]
            info = {'site': site, 'target': target, 'cutoff_train': str(boundaries[0]),
                    'cutoff_validation': str(boundaries[1]), 'gap_hours': 48,
                    'n_train_full': len(train), 'n_val': len(val), 'n_test': len(test)}
            if min(len(train), len(val), len(test)) < 100:
                info['status'] = 'insufficient_complete_cases'
                splits.append(info)
                continue
            if len(train) > a.max_train:
                train = train.iloc[np.linspace(0, len(train)-1, a.max_train).astype(int)]
            info['n_train_used'] = len(train)
            info['status'] = 'completed'
            predictions = {'mean': np.full(len(test), train[target].mean()),
                           'month_hour_climatology': climatology(train, test, target)}
            ridge = make_pipeline(StandardScaler(), Ridge(alpha=10.0))
            ridge.fit(train[features], train[target])
            predictions['ridge'] = ridge.predict(test[features])
            choices = []
            for leaves in [15, 31]:
                model = HistGradientBoostingRegressor(max_iter=100, max_leaf_nodes=leaves,
                          learning_rate=.08, l2_regularization=1, early_stopping=False, random_state=42)
                model.fit(train[features], train[target])
                score = metrics(val[target], model.predict(val[features]))['rmse']
                choices.append((score, leaves, model))
            score, leaves, best = min(choices, key=lambda x: x[0])
            info.update({'hgb_leaves': leaves, 'hgb_validation_rmse': score})
            predictions['hgb'] = best.predict(test[features])
            # Night proxy is observed SWdown <=10 W/m2, not an astronomical classification.
            groups = {'all': np.ones(len(test), dtype=bool),
                      'low_solar': test.SWdown.values <= 10,
                      'daylight': test.SWdown.values > 10}
            for model_name, pred in predictions.items():
                for group, mask in groups.items():
                    if mask.sum():
                        rows.append({'site': site, 'target': target, 'model': model_name,
                                     'regime': group, 'unit': 'W/m2',
                                     **metrics(test[target].values[mask], pred[mask])})
            out = pd.DataFrame({'observed': test[target], **predictions})
            out.index.name = 'time_utc'
            out.to_csv(a.output / f'{site}_{target}_test.csv.gz')
            splits.append(info)
            print(json.dumps(info), flush=True)
    ds.close()
    pd.DataFrame(inventory).to_csv(a.output / 'station_inventory.csv', index=False)
    pd.DataFrame(rows).to_csv(a.output / 'metrics.csv', index=False)
    (a.output / 'split_manifest.json').write_text(json.dumps(splits, indent=2))
    (a.output / 'provenance.json').write_text(json.dumps({
        'task': 'observed-forcing instantaneous flux reconstruction pilot',
        'not_demonstrated': ['weather foundation model skill', 'forecast skill', 'cross-city transfer', 'CLMU skill'],
        'input': str(a.input.resolve()), 'sha256': hashlib.sha256(a.input.read_bytes()).hexdigest(),
        'python': platform.python_version(), 'numpy': np.__version__, 'pandas': pd.__version__,
        'sklearn': sklearn.__version__, 'xarray': xr.__version__, 'features': features,
        'seed': 42, 'max_train_per_site': a.max_train,
        'selection': 'target and all forcing features QC=0; complete-case subset; no imputation',
        'limitations': '70/15/15 within-site calendar split can confound season; no claim of annual or city transfer',
    }, indent=2))
    if not rows:
        raise RuntimeError('No eligible experiment produced metrics')


if __name__ == '__main__':
    with threadpool_limits(limits=4):
        main()
