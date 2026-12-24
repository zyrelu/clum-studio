"""Render descriptive pilot results; uncertainty/transfer claims require more runs."""
from pathlib import Path
import json
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

root = Path('results/baselines')
metrics = pd.read_csv(root/'metrics.csv')
data = metrics.query("regime == 'all'")
summary = data.groupby(['target', 'model']).agg(mae=('mae','mean'), rmse=('rmse','mean'), sites=('site','nunique')).reset_index()
summary.to_csv(root/'macro_metrics.csv', index=False)
names = ['mean', 'month_hour_climatology', 'ridge', 'hgb']
labels = ['Mean', 'Month/hour', 'Ridge', 'Gradient boosting']
fig, axes = plt.subplots(1, 2, figsize=(10, 4), layout='constrained')
for ax, target, title in zip(axes, ['Qh','Qle'], ['Sensible heat (Qh)', 'Latent heat (Qle)']):
    s = summary.query('target == @target').set_index('model').loc[names]
    ax.bar(labels, s.rmse, color=['#b8c4cf','#8eabc0','#4a839e','#145d65'])
    for i, value in enumerate(s.rmse):
        ax.text(i, value+1, f'{value:.1f}', ha='center', fontsize=10)
    ax.set(title=f'{title} | {int(s.sites.iloc[0])} sites', ylabel='Macro RMSE (W m$^{-2}$)')
    ax.set_ylim(0, s.rmse.max()*1.2)
    ax.tick_params(axis='x', labelsize=9, rotation=15)
    ax.spines[['top','right']].set_visible(False)
fig.suptitle('Observed-forcing reconstruction pilot — temporal holdout', fontsize=13)
fig.savefig(root/'pilot_rmse.png', dpi=180)
fig.savefig(root/'pilot_rmse.pdf')
splits=json.loads((root/'split_manifest.json').read_text())
lines=['# 首轮观测基线结果', '',
       '本结果来自真实 Urban-PLUMBER 观测；模型使用同期实测气象驱动。它检验数据与基线流程，不证明 Aurora、Prithvi 或 CLMU 的能力。', '',
       '| 目标 | 模型 | 站点数 | 宏平均 MAE (W/m²) | 宏平均 RMSE (W/m²) |',
       '|---|---|---:|---:|---:|']
for row in summary.itertuples():
    lines.append(f'| {row.target} | {row.model} | {row.sites} | {row.mae:.2f} | {row.rmse:.2f} |')
lines += ['', f'共完成 {sum(s["status"]=="completed" for s in splits)} 个站点—目标组合；其余 {sum(s["status"]!="completed" for s in splits)} 个完整实测样本不足。', '',
          '采用站内连续日历时间 70/15/15 切分，间隔 48 小时；HGB 叶节点数只用验证集选择，测试集不用于调参。每站训练最多 20,000 条样本，各模型使用相同样本。', '',
          '这是单种子、完整案例子集上的描述性结果，尚无置信区间；时间分段可能混合季节变化，未做跨城验证。Qle 的提升较小，正式实验需要强基线和事件分层，不宜预设大模型必然更好。', '',
          '详细指标、时间切分、数据校验和分别见 metrics.csv、split_manifest.json、provenance.json。', '',
          '![基线宏平均 RMSE](pilot_rmse.png)']
(root/'report_zh.md').write_text('\n'.join(lines)+'\n')
