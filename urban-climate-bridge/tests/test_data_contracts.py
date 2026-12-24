"""Check leakage boundaries and observed-only masks, not predictive performance."""
import importlib.util
from pathlib import Path
import unittest
import numpy as np
import pandas as pd
import xarray as xr

spec = importlib.util.spec_from_file_location('baselines', Path(__file__).parents[1] / 'scripts/observational_baselines.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


class DataContracts(unittest.TestCase):
    def test_gap_and_disjoint_splits(self):
        t = pd.date_range('2020-01-01', periods=24*100, freq='h')
        (tr, va, te), _ = b.split_masks(t)
        self.assertFalse(np.any(tr & va | va & te | tr & te))
        self.assertGreaterEqual(t[va].min()-t[tr].max(), pd.Timedelta(hours=48))
        self.assertGreaterEqual(t[te].min()-t[va].max(), pd.Timedelta(hours=48))

    def test_only_measured_targets(self):
        ds = xr.Dataset({'Qh': ('t', [1., 2., 3., 4.]), 'Qh_qc': ('t', [0, 1, 2, 3])})
        y = b.measured(ds, 'Qh')
        self.assertEqual(y[0], 1)
        self.assertTrue(np.isnan(y[1:]).all())

    def test_metrics_preserve_negative_flux(self):
        self.assertEqual(b.metrics([-10, 10], [-10, 10])['rmse'], 0)


if __name__ == '__main__':
    unittest.main()
