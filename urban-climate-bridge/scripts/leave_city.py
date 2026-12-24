"""Leave one city out. Hourly means of available QC=0 measurements, no imputation."""
from pathlib import Path
import numpy as np
import pandas as pd
import xarray as xr
from observational_baselines import measured, metrics, FORCING
from sklearn.ensemble import HistGradientBoostingRegressor as HGB
from threadpoolctl import threadpool_limits

root = Path(__file__).resolve().parents[1]
ds = xr.open_dataset(root.parents[1]/'datasets/urban_plumber/obs_in_one/UP_all_clean_observations_UTC_v1.nc')
cities = {'AU-Preston':'Melbourne','AU-SurreyHills':'Melbourne','FI-Kumpula':'Helsinki',
          'FI-Torni':'Helsinki','PL-Lipowa':'Lodz','PL-Narutowicza':'Lodz',
          'US-Minneapolis1':'Minneapolis','US-Minneapolis2':'Minneapolis'}
base = FORCING + ['sin_hour','cos_hour']
history = ['Tair24','SWdown24','Qair24']
tables = []
for i, site in enumerate(ds.station_name.values.astype(str)):
    s = ds.isel(station=i)
    df = pd.DataFrame({k:measured(s,k) for k in FORCING+['Qh','Qle']},index=pd.DatetimeIndex(ds.time.values))
    df = df.dropna(how='all').resample('1h',closed='right',label='right').mean()
    angle = (df.index.hour + float(s.station_utc_offset.item())) * np.pi/12
    df['sin_hour'], df['cos_hour'] = np.sin(angle), np.cos(angle)
    for k in history:
        df[k] = df[k[:-2]].shift(1).rolling(24,min_periods=18).mean()
    df['site'], df['city'] = site, cities.get(site,site)
    tables.append(df.dropna(subset=base+history))
data = pd.concat(tables)
rows = []
with threadpool_limits(limits=3):
    for target in ['Qh','Qle']:
        eligible = data.dropna(subset=[target])
        eligible = eligible.groupby('city').filter(lambda g:len(g)>=300)
        for city,test in eligible.groupby('city'):
            train = eligible[eligible.city!=city]
            assert set(train.site).isdisjoint(test.site)
            for name,cols in [('instant',base),('past24',base+history)]:
                model = HGB(max_iter=80,max_leaf_nodes=15,learning_rate=.08,
                            l2_regularization=1,early_stopping=False,random_state=42)
                model.fit(train[cols],train[target])
                pred = model.predict(test[cols])
                for regime,mask in [('all',np.ones(len(test),bool)),('low_solar',test.SWdown.values<=10)]:
                    if mask.any():
                        rows.append(dict(city=city,target=target,model=name,regime=regime,
                                         **metrics(test[target].values[mask],pred[mask])))
            print(target,city,len(test),flush=True)
pd.DataFrame(rows).to_csv(root/'results/leave_city.csv',index=False)
