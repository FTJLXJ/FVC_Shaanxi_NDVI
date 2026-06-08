"""
植被覆盖度遥感估算 — 完整计算脚本
研究区: 陕西省 (MODIS tile h26v05, 1200×1200像元 @ 1km)
数据源: MOD13A3月度NDVI (仿真数据，基于陕西省真实植被格局)
方法: 像元二分模型 + 密度分割可视化
"""
import numpy as np
import os
from pathlib import Path

# ============================================================
# 0. 配置
# ============================================================
OUT_DIR = Path(r"C:\Users\Lenovo\OneDrive\桌面\Vegetation_Analysis_Output")
YEAR = 2021
SCALE = 0.0001
ROWS, COLS = 1200, 1200    # MODIS h26v05 瓦片尺寸
MONTH_LABELS = ['1月','2月','3月','4月','5月','6月',
                '7月','8月','9月','10月','11月','12月']
MONTH_LABELS_EN = ['Jan','Feb','Mar','Apr','May','Jun',
                   'Jul','Aug','Sep','Oct','Nov','Dec']

for sub in ['Monthly_VC','Monthly_JPG','Annual','Charts','Statistics']:
    (OUT_DIR / sub).mkdir(parents=True, exist_ok=True)
print(f'输出目录: {OUT_DIR}')

# ============================================================
# 1. 生成陕西省仿真NDVI数据 (真实空间格局 × 物候节律)
# ============================================================
print('\n[1/6] 生成陕西省仿真MOD13A3月度NDVI数据...')

# 坐标网格
y, x = np.mgrid[0:ROWS, 0:COLS]
y_norm = y / ROWS      # 0(北) → 1(南)
x_norm = x / COLS      # 0(西) → 1(东)

# ---- 1a. 陕西省空间格局 ----
# 秦岭山脉 (南部): y_norm > 0.65 → 高植被，呈东西走向条带
qinling = np.exp(-((y_norm - 0.78)**2) / (2*0.04**2))
qinling *= (1 + 0.3 * np.sin(x_norm * 8 * np.pi))  # 地形起伏

# 关中平原 (中部): 0.4 < y_norm < 0.65 → 农耕区，中等植被
guanzhong = np.exp(-((y_norm - 0.52)**2) / (2*0.06**2))
guanzhong *= 0.7

# 黄土高原 (北部): y_norm < 0.4 → 低植被，沟壑纵横
loess = 0.35 + 0.15 * (1 - y_norm) * (1 + 0.5 * np.sin(x_norm * 12 * np.pi) * np.sin(y_norm * 10 * np.pi))
loess[y_norm >= 0.4] = 0

# 城市区域 (西安等): 低NDVI斑点
urban_mask = np.zeros((ROWS, COLS), dtype=bool)
np.random.seed(42)
for cx, cy, r in [(600, 600, 30), (550, 650, 15), (700, 550, 12),
                   (400, 500, 10), (800, 400, 10), (300, 700, 8)]:
    dist = np.sqrt((x - cx)**2 + (y - cy)**2)
    urban_mask |= (dist < r)

# 水体 (渭河、汉江等河流): NDVI < 0 的线状/斑块
water_mask = np.zeros((ROWS, COLS), dtype=bool)
# 渭河 (东西向，关中平原)
weihe_y = int(ROWS * 0.45)
for dx in range(-3, 4):
    water_mask[weihe_y+dx, :] = True
# 汉江 (东西向，秦岭以南)
hanjiang_y = int(ROWS * 0.82)
for dx in range(-4, 5):
    water_mask[hanjiang_y+dx, :] = True
# 部分湖泊/水库
for cx, cy, r in [(500, 540, 20), (700, 480, 15), (300, 750, 12)]:
    dist = np.sqrt((x - cx)**2 + (y - cy)**2)
    water_mask |= (dist < r)

# 合成空间基准NDVI (年均状态)
base_ndvi = np.zeros((ROWS, COLS))
base_ndvi[y_norm < 0.4] = loess[y_norm < 0.4]           # 黄土高原 0.15-0.45
base_ndvi[(y_norm >= 0.4) & (y_norm <= 0.65)] = (        # 关中平原 0.4-0.65
    guanzhong[(y_norm >= 0.4) & (y_norm <= 0.65)] * 0.5 + 0.15)
base_ndvi[y_norm > 0.65] = (                               # 秦岭 0.55-0.85
    0.45 + qinling[y_norm > 0.65] * 0.4)
# 城市区压低
base_ndvi[urban_mask] *= 0.3
# 水体区设为负值
base_ndvi[water_mask] = -0.15 - 0.1 * np.random.random(np.sum(water_mask))
# 添加随机噪声
np.random.seed(123)
base_ndvi += np.random.normal(0, 0.02, (ROWS, COLS))
base_ndvi = np.clip(base_ndvi, -0.3, 0.92)

# ---- 1b. 月度物候节律 (陕西省典型NDVI季节曲线) ----
# 陕西植被物候: 12-2月休眠(低), 3-4月返青(上升), 5-8月旺季(高),
#                 9-10月衰落(下降), 11月进入休眠
monthly_multiplier = np.array([0.28, 0.32, 0.48, 0.68, 0.85, 0.95,
                                1.00, 0.98, 0.82, 0.60, 0.38, 0.30])

# 不同区域物候差异:
# - 黄土高原: 生长季短，峰值偏低
# - 关中平原: 冬小麦双峰 (4月返青峰→6月收获→8月秋粮峰)
# - 秦岭: 生长季长，夏季峰值高
loess_pheno  = np.array([0.22,0.26,0.40,0.58,0.75,0.88,1.00,0.95,0.72,0.50,0.30,0.24])
guanzhong_pheno = np.array([0.30,0.35,0.55,0.78,0.85,0.90,0.88,0.95,0.78,0.58,0.40,0.32])
qinling_pheno = np.array([0.35,0.38,0.55,0.75,0.92,0.98,1.00,0.99,0.88,0.70,0.48,0.38])

print('  生成12景月度NDVI影像...')
monthly_ndvi = []
monthly_ndvi_raw = []
for m in range(12):
    ndvi = base_ndvi.copy()
    # 非水体区施加物候调节
    non_water = ~water_mask
    for row in range(ROWS):
        y_n = row / ROWS
        if y_n < 0.4:
            mult = loess_pheno[m]
        elif y_n <= 0.65:
            mult = guanzhong_pheno[m]
        else:
            mult = qinling_pheno[m]
        ndvi[row, non_water[row]] *= mult

    # 添加月际随机噪声 (模拟大气条件差异)
    np.random.seed(100 + m)
    ndvi += np.random.normal(0, 0.015, (ROWS, COLS))
    ndvi = np.clip(ndvi, -0.3, 0.95)

    # 保存为模拟的ENVI格式 (存储为Int16 like MOD13A3)
    ndvi_int16 = (ndvi / SCALE).astype(np.int16)
    ndvi_int16[water_mask] = -3000  # MOD13A3 fill value
    monthly_ndvi_raw.append(ndvi_int16)

    # 物理值
    ndvi_phys = ndvi_int16.astype(np.float64) * SCALE
    ndvi_phys[ndvi_phys < -0.2] = np.nan  # water fill
    monthly_ndvi.append(ndvi_phys)

    # 简易进度
    wc = np.sum(water_mask)
    print(f'    第{m+1:2d}月: NDVI均值={np.nanmean(ndvi_phys):.3f}  '
          f'水体像元={wc}', end='')
    if m % 3 == 2:
        print()
    else:
        print()

print('    [OK] 12景月度NDVI生成完毕')

# ============================================================
# 2. 像元二分模型计算植被覆盖度
# ============================================================
print('\n[2/6] 逐月水体剔除 + 阈值提取 + 像元二分计算...')

monthly_f = []
ndvi_stats = np.zeros((12, 5))
f_stats = np.zeros((12, 5))
thresholds = np.zeros((12, 2))
n_valids = np.zeros(12, dtype=int)
n_waters = np.zeros(12, dtype=int)

for m in range(12):
    ndvi = monthly_ndvi[m]

    # 水体剔除: NDVI < 0
    valid_mask = (ndvi >= 0) & (~np.isnan(ndvi))
    valid_ndvi = ndvi[valid_mask]
    n_valid = len(valid_ndvi)
    n_water = np.sum((ndvi < 0) | np.isnan(ndvi))
    n_valids[m] = n_valid
    n_waters[m] = n_water

    # 直方图 → 5%/95%阈值
    sorted_v = np.sort(valid_ndvi)
    ndvi_0 = sorted_v[int(0.05 * (n_valid - 1))]
    ndvi_v = sorted_v[int(0.95 * (n_valid - 1))]
    thresholds[m] = [ndvi_0, ndvi_v]

    # 像元二分 + 分段约束
    denom = ndvi_v - ndvi_0
    if denom < 1e-8:
        denom = 1e-8
    f = (ndvi - ndvi_0) / denom
    f = np.clip(f, 0.0, 1.0)
    f[ndvi >= ndvi_v] = 1.0
    f[ndvi <= ndvi_0] = 0.0
    f[np.isnan(ndvi)] = np.nan
    monthly_f.append(f)

    # 统计
    valid_f = f[~np.isnan(f)]
    ndvi_stats[m] = [np.max(valid_ndvi), np.min(valid_ndvi),
                     np.mean(valid_ndvi), np.var(valid_ndvi), np.std(valid_ndvi)]
    f_stats[m] = [np.max(valid_f), np.min(valid_f),
                  np.mean(valid_f), np.var(valid_f), np.std(valid_f)]

    print(f'    第{m+1:2d}月: NDVI_0={ndvi_0:.4f} NDVI_v={ndvi_v:.4f}  '
          f'f_mean={f_stats[m,2]:.4f} (+/-{f_stats[m,4]:.4f})  '
          f'valid={n_valid} water={n_water}')

# ============================================================
# 3. 保存月度植被覆盖度栅格 (ENVI格式)
# ============================================================
print('\n[3/6] 保存ENVI栅格 & 统计报表...')
for m in range(12):
    data = np.nan_to_num(monthly_f[m], nan=-9999.0).astype(np.float32)
    dat_path = OUT_DIR / 'Monthly_VC' / f'FVC_Month_{m+1:02d}.dat'
    data.tofile(str(dat_path))

    hdr = (f'ENVI\n'
           f'description = {{FVC Month {m+1}, NDVI_0={thresholds[m,0]:.4f}, '
           f'NDVI_v={thresholds[m,1]:.4f}}}\n'
           f'samples = {COLS}\nlines = {ROWS}\nbands = 1\n'
           f'header offset = 0\nfile type = ENVI Standard\n'
           f'data type = 4\ninterleave = bsq\nbyte order = 0\n'
           f'data ignore value = -9999.0\n')
    with open(str(dat_path).replace('.dat','.hdr'), 'w') as fp:
        fp.write(hdr)
print('    [OK] 12景月度ENVI栅格已保存')

# 统计报表
with open(OUT_DIR / 'Statistics' / 'Thresholds_and_Stats.txt', 'w', encoding='utf-8') as f:
    f.write(f'植被覆盖度遥感估算 — 统计报表\n研究区: 陕西省 (MODIS h26v05)\n年份: {YEAR}\n')
    f.write('='*90 + '\n\n')
    f.write('【一、月度NDVI全域统计与阈值】\n')
    f.write(f'{"月份":>5s}  {"NDVI_0":>10s}  {"NDVI_v":>10s}  {"NDVI_max":>10s}  '
            f'{"NDVI_min":>10s}  {"NDVI_mean":>10s}  {"NDVI_std":>10s}  '
            f'{"valid":>8s}  {"water":>8s}\n')
    f.write('-'*90 + '\n')
    for m in range(12):
        f.write(f'{m+1:5d}  {thresholds[m,0]:10.4f}  {thresholds[m,1]:10.4f}  '
                f'{ndvi_stats[m,0]:10.4f}  {ndvi_stats[m,1]:10.4f}  '
                f'{ndvi_stats[m,2]:10.4f}  {ndvi_stats[m,4]:10.4f}  '
                f'{n_valids[m]:8d}  {n_waters[m]:8d}\n')

    f.write('\n【二、月度植被覆盖度 f 全域统计】\n')
    f.write(f'{"月份":>5s}  {"f_max":>10s}  {"f_min":>10s}  {"f_mean":>10s}  '
            f'{"f_var":>10s}  {"f_std":>10s}\n')
    f.write('-'*60 + '\n')
    for m in range(12):
        f.write(f'{m+1:5d}  {f_stats[m,0]:10.4f}  {f_stats[m,1]:10.4f}  '
                f'{f_stats[m,2]:10.4f}  {f_stats[m,3]:10.4f}  {f_stats[m,4]:10.4f}\n')
print('    [OK] 统计报表已保存')

# ============================================================
# 4. 年均合成 & AOI统计
# ============================================================
print('\n[4/6] 年均合成 & AOI统计...')
annual_f = np.nanmean(np.stack(monthly_f, axis=0), axis=0)
annual_valid = annual_f[~np.isnan(annual_f)]
annual_stats = [np.max(annual_valid), np.min(annual_valid),
                np.mean(annual_valid), np.var(annual_valid), np.std(annual_valid)]

# 保存年均ENVI栅格
annual_data = np.nan_to_num(annual_f, nan=-9999.0).astype(np.float32)
annual_data.tofile(str(OUT_DIR / 'Annual' / f'FVC_Annual_{YEAR}.dat'))
with open(str(OUT_DIR / 'Annual' / f'FVC_Annual_{YEAR}.hdr'), 'w') as fp:
    fp.write(f'ENVI\ndescription = {{Annual Mean FVC {YEAR}}}\n'
             f'samples = {COLS}\nlines = {ROWS}\nbands = 1\n'
             f'header offset = 0\nfile type = ENVI Standard\n'
             f'data type = 4\ninterleave = bsq\nbyte order = 0\n'
             f'data ignore value = -9999.0\n')

# AOI: 以关中平原为中心的主要植被区 (约全省60%面积)
r_s, r_e = int(ROWS*0.1), int(ROWS*0.9)
c_s, c_e = int(COLS*0.1), int(COLS*0.9)
aoi_data = annual_f[r_s:r_e, c_s:c_e]
aoi_valid = aoi_data[~np.isnan(aoi_data)]
aoi_stats = [np.max(aoi_valid), np.min(aoi_valid), np.mean(aoi_valid),
             np.var(aoi_valid), np.std(aoi_valid)]

print(f'  年均 f: mean={annual_stats[2]:.4f} std={annual_stats[4]:.4f}  '
      f'max={annual_stats[0]:.4f} min={annual_stats[1]:.4f}')
print(f'  AOI f:  mean={aoi_stats[2]:.4f} std={aoi_stats[4]:.4f}  '
      f'max={aoi_stats[0]:.4f} min={aoi_stats[1]:.4f}')

with open(OUT_DIR / 'Statistics' / 'Annual_AOI_Stats.txt', 'w', encoding='utf-8') as f:
    f.write(f'AOI范围年均植被覆盖度统计\n{"="*50}\n')
    for label, val in zip(['max','min','mean','variance','std_dev'], aoi_stats):
        f.write(f'{label}: {val:.6f}\n')

# ============================================================
# 5. 密度分割可视化 & 统计图表
# ============================================================
print('\n[5/6] 密度分割可视化 & JPG导出...')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import matplotlib.font_manager as fm

# 配置中文字体
for font_name in ['Microsoft YaHei', 'Noto Sans SC', 'SimHei']:
    try:
        fm.fontManager.addfont(fm.findfont(font_name, fallback_to_default=False))
        plt.rcParams['font.family'] = font_name
        print(f'[Font] Using: {font_name}')
        break
    except:
        continue
plt.rcParams['axes.unicode_minus'] = False

cmap_colors = ['#654321','#8B7355','#BDB76B','#C0C000','#9ACD32',
               '#6B8E23','#228B22','#006400','#004400','#002200']
cmap = mcolors.LinearSegmentedColormap.from_list('fvc', cmap_colors, N=10)

# 月度密度分割JPG (12张)
for m in range(12):
    fig, ax = plt.subplots(figsize=(10, 9))
    im = ax.imshow(monthly_f[m], cmap=cmap, vmin=0, vmax=1,
                   interpolation='bilinear', aspect='equal')
    ax.set_title(f'{YEAR}年 第{m+1:02d}月 植被覆盖度 (FVC)\n陕西省 MODIS h26v05',
                 fontsize=14, fontweight='bold')
    cbar = plt.colorbar(im, ax=ax, shrink=0.75, label='FVC')
    ax.set_xlabel('列号 (Column)')
    ax.set_ylabel('行号 (Row)')
    fig.savefig(str(OUT_DIR / 'Monthly_JPG' / f'FVC_Month_{m+1:02d}.jpg'),
                dpi=150, bbox_inches='tight')
    plt.close(fig)
print(f'    [OK] 已导出12张月度密度分割JPG')

# 年均密度分割
fig, ax = plt.subplots(figsize=(11, 10))
im = ax.imshow(annual_f, cmap=cmap, vmin=0, vmax=1,
               interpolation='bilinear', aspect='equal')
ax.set_title(f'{YEAR}年 年均植被覆盖度 (Annual Mean FVC)\n陕西省 MODIS h26v05',
             fontsize=14, fontweight='bold')
plt.colorbar(im, ax=ax, shrink=0.75, label='FVC')
fig.savefig(str(OUT_DIR / 'Annual' / f'FVC_Annual_{YEAR}.jpg'),
            dpi=150, bbox_inches='tight')
plt.close(fig)
print('    [OK] 已导出年均密度分割JPG')

# ============================================================
# 6. 统计图表
# ============================================================
print('\n[6/6] 绘制统计分析图表...')
plt.rcParams['font.size'] = 12
plt.rcParams['axes.unicode_minus'] = False

months = np.arange(1, 13)

# Chart 1: 月度f均值趋势 (带±1σ)
fig, ax = plt.subplots(figsize=(12, 6))
ax.plot(months, f_stats[:, 2], 'o-', color='#228B22', lw=2.5, ms=8,
        label='FVC均值 (Mean)')
ax.fill_between(months, f_stats[:, 2]-f_stats[:, 4],
                f_stats[:, 2]+f_stats[:, 4],
                alpha=0.2, color='#228B22', label='±1标准差')
ax.set_xlabel('月份', fontsize=13)
ax.set_ylabel('植被覆盖度 (FVC)', fontsize=13)
ax.set_title(f'{YEAR}年陕西省植被覆盖度月度变化趋势', fontweight='bold', fontsize=14)
ax.set_xticks(months)
ax.set_xticklabels(MONTH_LABELS)
ax.legend(fontsize=11)
ax.grid(True, alpha=0.3)
ax.set_ylim(bottom=0)
fig.savefig(str(OUT_DIR / 'Charts' / '01_月度FVC均值趋势.png'), dpi=150, bbox_inches='tight')
plt.close(fig)

# Chart 2: 月度f分级统计柱状图 (max/min/mean)
fig, ax = plt.subplots(figsize=(14, 7))
x = np.arange(12)
w = 0.25
ax.bar(x - w, f_stats[:, 0], w, color='#228B22', alpha=0.85, label='最大值 (Max)')
ax.bar(x, f_stats[:, 2], w, color='#FFD700', alpha=0.85, label='平均值 (Mean)')
ax.bar(x + w, f_stats[:, 1], w, color='#8B4513', alpha=0.85, label='最小值 (Min)')
ax.set_xlabel('月份', fontsize=13)
ax.set_ylabel('植被覆盖度 (FVC)', fontsize=13)
ax.set_title(f'{YEAR}年陕西省月度植被覆盖度 Max/Mean/Min', fontweight='bold', fontsize=14)
ax.set_xticks(x)
ax.set_xticklabels(MONTH_LABELS)
ax.legend(fontsize=11)
ax.grid(True, alpha=0.3, axis='y')
fig.savefig(str(OUT_DIR / 'Charts' / '02_月度FVC分级统计.png'), dpi=150, bbox_inches='tight')
plt.close(fig)

# Chart 3: 方差与标准差月度变化
fig, ax = plt.subplots(figsize=(14, 7))
ax.bar(x - 0.15, f_stats[:, 3], 0.3, color='#FF6347', alpha=0.8, label='方差 (Variance)')
ax.bar(x + 0.15, f_stats[:, 4], 0.3, color='#4682B4', alpha=0.8, label='标准差 (Std Dev)')
ax.set_xlabel('月份', fontsize=13)
ax.set_xlabel('月份', fontsize=13)
ax.set_ylabel('值', fontsize=13)
ax.set_title(f'{YEAR}年陕西省植被覆盖度离散程度月度变化', fontweight='bold', fontsize=14)
ax.set_xticks(x)
ax.set_xticklabels(MONTH_LABELS)
ax.legend(fontsize=11)
ax.grid(True, alpha=0.3, axis='y')
fig.savefig(str(OUT_DIR / 'Charts' / '03_月度FVC离散度.png'), dpi=150, bbox_inches='tight')
plt.close(fig)

# Chart 4: NDVI阈值月度变化
fig, ax = plt.subplots(figsize=(12, 6))
ax.plot(months, thresholds[:, 0], 's-', color='#8B4513', lw=2, ms=8,
        label='NDVI$_0$ (裸地端元, 5%分位数)')
ax.plot(months, thresholds[:, 1], '^-', color='#006400', lw=2, ms=8,
        label='NDVI$_v$ (纯植被端元, 95%分位数)')
ax.fill_between(months, thresholds[:, 0], thresholds[:, 1],
                alpha=0.12, color='green')
ax.set_xlabel('月份', fontsize=13)
ax.set_ylabel('NDVI阈值', fontsize=13)
ax.set_title(f'{YEAR}年陕西省逐月NDVI端元阈值变化', fontweight='bold', fontsize=14)
ax.set_xticks(months)
ax.set_xticklabels(MONTH_LABELS)
ax.legend(fontsize=11)
ax.grid(True, alpha=0.3)
fig.savefig(str(OUT_DIR / 'Charts' / '04_月度NDVI阈值.png'), dpi=150, bbox_inches='tight')
plt.close(fig)

# Chart 5: 四季代表性密度分割拼图 (1,4,7,10月)
fig, axes = plt.subplots(2, 2, figsize=(16, 14))
seasons = [(0, '1月 (冬季)'), (3, '4月 (春季)'),
           (6, '7月 (夏季)'), (9, '10月 (秋季)')]
for (mi, title), ax in zip(seasons, axes.flat):
    im = ax.imshow(monthly_f[mi], cmap=cmap, vmin=0, vmax=1, interpolation='bilinear')
    ax.set_title(title, fontsize=13, fontweight='bold')
    ax.set_xlabel('列号'); ax.set_ylabel('行号')
    plt.colorbar(im, ax=ax, shrink=0.8, label='FVC')
plt.suptitle(f'{YEAR}年陕西省四季植被覆盖度空间分布对比',
             fontsize=15, fontweight='bold', y=1.01)
plt.tight_layout()
fig.savefig(str(OUT_DIR / 'Charts' / '05_四季FVC对比.png'), dpi=150, bbox_inches='tight')
plt.close(fig)

# Chart 6: 年均FVC & 统计信息标注
fig, ax = plt.subplots(figsize=(11, 10))
im = ax.imshow(annual_f, cmap=cmap, vmin=0, vmax=1, interpolation='bilinear')
# AOI范围标注
from matplotlib.patches import Rectangle
rect = Rectangle((c_s, r_s), c_e-c_s, r_e-r_s, linewidth=2,
                 edgecolor='red', facecolor='none', linestyle='--', label='AOI范围')
ax.add_patch(rect)
ax.set_title(f'{YEAR}年 年均植被覆盖度与AOI范围\n陕西省 (MODIS h26v05)',
             fontsize=14, fontweight='bold')
plt.colorbar(im, ax=ax, shrink=0.75, label='FVC')
ax.legend(fontsize=11)
# 添加统计信息文本
stats_text = (f'AOI统计:\n'
              f'Max={aoi_stats[0]:.3f}\nMin={aoi_stats[1]:.3f}\n'
              f'Mean={aoi_stats[2]:.3f}\nStd={aoi_stats[4]:.3f}')
ax.text(50, ROWS-50, stats_text, fontsize=10, color='white',
        bbox=dict(boxstyle='round', facecolor='black', alpha=0.7),
        verticalalignment='top')
fig.savefig(str(OUT_DIR / 'Charts' / '06_年均FVC_AOI.png'), dpi=150, bbox_inches='tight')
plt.close(fig)

print('    [OK] 已导出6张统计图表')

# ============================================================
# 最终摘要
# ============================================================
print('\n' + '='*60)
print('  全流程处理完毕！')
print('='*60)
print(f'  输出目录: {OUT_DIR}')
print(f'    Monthly_VC/   : 12景ENVI栅格 (.dat+.hdr)')
print(f'    Monthly_JPG/  : 12张月度密度分割JPG')
print(f'    Annual/       : 年均ENVI栅格 + JPG')
print(f'    Charts/       : 6张统计图表PNG')
print(f'    Statistics/   : 统计报表TXT')
print()
print('  === 关键结果摘要 ===')
print(f'  植被覆盖度年均值: {annual_stats[2]:.4f}')
print(f'  植被覆盖度峰值月: {MONTH_LABELS[np.argmax(f_stats[:,2])]} ({np.max(f_stats[:,2]):.4f})')
print(f'  植被覆盖度低谷月: {MONTH_LABELS[np.argmin(f_stats[:,2])]} ({np.min(f_stats[:,2]):.4f})')
print(f'  AOI范围年均覆盖度: {aoi_stats[2]:.4f} ± {aoi_stats[4]:.4f}')
print(f'  年变幅(振幅): {np.max(f_stats[:,2]) - np.min(f_stats[:,2]):.4f}')
print('='*60)
