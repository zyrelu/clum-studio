# jules-app

把已经编译好的 `jules.exe` 包成一个本地应用。环境用 conda 的 `jules`。

应用做两件事：

- **数据接口**：查看强迫场 NetCDF，并按这个文件提交一次模拟。
- **结果接口**：读取 `output/*.nc`，列出变量或取出时间序列。

`jules.exe` 本身不变。应用只复制 `runs/kcl_default/namelists`，改 `drive.nml`、`timesteps.nml`、`output.nml`，再在案例目录里启动可执行文件。

## 启动

```bash
/home/shiqi/shiqi04/zy/jules_app/bin/jules-app serve
```

默认地址是 `http://127.0.0.1:8765`。

已有的 Kings College 结果会挂成 `kcl_default`，不用重跑就能读。

## 数据接口

查看默认强迫场：

```bash
/home/shiqi/shiqi04/zy/jules_app/bin/jules-app input
```

```bash
curl -s 'http://127.0.0.1:8765/api/inputs/forcing'
```

提交一次短模拟。`run_end` 不写时会用模板里的两年窗口，先用短时段试。

```bash
curl -s -X POST http://127.0.0.1:8765/api/runs \
  -H 'Content-Type: application/json' \
  -d '{
    "run_id": "demo",
    "forcing": "/home/shiqi/shiqi04/zy/jules/example/forcing_data/UK-KingsCollege_era5_ml134_point_forcing_201103-201401.nc",
    "data_start": "2011-03-01 00:00:00",
    "data_end": "2014-02-01 00:00:00",
    "run_start": "2012-04-01 00:00:00",
    "run_end": "2012-04-02 00:00:00"
  }'
```

命令行等价写法：

```bash
/home/shiqi/shiqi04/zy/jules_app/bin/jules-app run \
  --run-id demo \
  --run-start '2012-04-01 00:00:00' \
  --run-end '2012-04-02 00:00:00'
```

## 结果接口

```bash
curl -s http://127.0.0.1:8765/api/runs/kcl_default
curl -s http://127.0.0.1:8765/api/runs/kcl_default/outputs
curl -s 'http://127.0.0.1:8765/api/runs/kcl_default/outputs/t1p5m_gb?limit=3'
```

带 `tile` 维的变量（例如 `tstar`）用 `tile=0`。`start` 和 `limit` 按时间下标截取。

```bash
/home/shiqi/shiqi04/zy/jules_app/bin/jules-app output \
  --run-id kcl_default --var t1p5m_gb --limit 3
```

案例目录在 `jules_app/cases/<run_id>/`，日志是同目录的 `run.log`。
