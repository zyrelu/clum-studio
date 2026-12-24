from pathlib import Path
import numpy as np
import pandas as pd
import xarray as xr
root=Path(__file__).resolve().parents[1]
p=root/'results/aligned'
obs=xr.open_dataset(root.parents[1]/'datasets/urban_plumber_full/UK-KingsCollege/timeseries/UK-KingsCollege_clean_observations_v1.nc')
frames=[]
for name in ['control','roof120']:
    d=xr.open_dataset(p/(name+'.nc'))
    times=d.time_bounds.values
    keep=(times[:,0]>=np.datetime64('2012-07-01')) & (times[:,1]<=np.datetime64('2012-08-01'))
    assert np.all((times[keep,1]-times[keep,0])==np.timedelta64(1,'h'))
    cols=['FSH','EFLX_LH_TOT','TSA','TG','FGR','FSDS','FLDS']
    f=pd.DataFrame({v:d[v].values[keep].ravel() for v in cols},index=times[keep,1])
    assert f.index.equals(pd.date_range('2012-07-01 01:00',periods=744,freq='h')) and np.isfinite(f.values).all()
    frames.append(f)
a,b=frames
assert a[['FSDS','FLDS']].equals(b[['FSDS','FLDS']])
rows=[]
for k,v in [('FSH','Qh'),('EFLX_LH_TOT','Qle')]:
    y=obs[v].where(obs[v+'_qc']==0).squeeze().to_series().resample('1h',closed='right',label='right')
    y=y.mean().where(y.count()==2).reindex(a.index)
    for name,f in zip(['control','roof120'],frames):
        e=f[k]-y
        rows.append([name,v,int(e.count()),e.abs().mean(),np.sqrt((e**2).mean()),e.mean()])
    a[v+'_obs']=y
out=pd.DataFrame(rows,columns=['run','target','n','mae','rmse','bias'])
print(out.to_csv(index=False))
out.to_csv(p/'observed.csv',index=False)
diff=b[cols]-a[cols]
for label,m in [('all',a.FSDS>=-1),('low',a.FSDS<=10),('day',a.FSDS>10)]:
    print(label,m.sum(),diff.loc[m,['FSH','EFLX_LH_TOT','TSA','TG']].mean().to_dict())
pd.concat([a,b,diff],axis=1,keys=['control','roof120','delta']).to_csv(p/'july.csv')
