from pathlib import Path
import xarray as xr
import matplotlib.pyplot as plt
import pandas as pd

base = Path.home() / "zy/jules/runs/kcl_default"
nc_file = base / "output/kcl_default.hourly_output.nc"
fig_dir = base / "figures"
fig_dir.mkdir(exist_ok=True)
ds = xr.open_dataset(nc_file)

# 常见 JULES 变量候选名
candidates = {
    "Sensible heat flux": ["ftl", "QH", "qh"],
    "Latent heat flux": ["le", "QE", "qe"],
    "Surface temperature": ["tstar", "tsurf"],
    "Net radiation": ["rad_net", "rn", "rnet"],
}

time_dim = next(
    (dim for dim in ds.dims if "time" in dim.lower()),
    None
)

if time_dim is None:
    raise ValueError("Cannot identify time dimension.")

for label, names in candidates.items():
    name = next((n for n in names if n in ds.data_vars), None)

    if name is None:
        print(f"Skipping {label}: variable not found")
        continue

    da = ds[name].squeeze(drop=True)

    # 对多维数据中的非时间维度取平均
    other_dims = [d for d in da.dims if d != time_dim]
    if other_dims:
        da = da.mean(dim=other_dims, skipna=True)

    if label == "Surface temperature":
        units = da.attrs.get("units", "")
        if units.lower() in ("k", "kelvin"):
            da = da - 273.15
            da.attrs["units"] = "°C"

    units = da.attrs.get("units", "")
    series = da.to_series().dropna()

    if series.empty:
        continue

    # 图1：完整时间序列
    fig, ax = plt.subplots(figsize=(12, 4))
    ax.plot(series.index, series.values, linewidth=0.7)
    ax.set_title(label)
    ax.set_xlabel("Time")
    ax.set_ylabel(f"{label} ({units})")
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(fig_dir / f"{name}_timeseries.png", dpi=200)
    plt.close(fig)

    # 图2：平均日变化（需要可解析的时间坐标）
    try:
        dates = pd.to_datetime(series.index)
        hourly = pd.DataFrame({
            "hour": dates.hour,
            "value": series.values
        }).groupby("hour")["value"].mean()

        fig, ax = plt.subplots(figsize=(7, 4))
        ax.plot(hourly.index, hourly.values, marker="o")
        ax.set_xticks(range(0, 24, 3))
        ax.set_xlabel("Hour of day")
        ax.set_ylabel(f"{label} ({units})")
        ax.set_title(f"Mean diurnal cycle — {label}")
        ax.grid(alpha=0.25)
        fig.tight_layout()
        fig.savefig(fig_dir / f"{name}_diurnal.png", dpi=200)
        plt.close(fig)
    except (TypeError, ValueError) as e:
        print(f"Skipping diurnal plot for {name}: {e}")

    print(f"Saved plots for {name}")

ds.close()
print("Figures saved in:", fig_dir)
