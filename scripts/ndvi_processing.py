"""
基于MOD13A3 NDVI数据的植被覆盖度遥感估算 — Python完整实现
像元二分模型 | 密度分割可视化 | 时空变化分析
研究区：陕西省 (MODIS tile h26v05)
"""
import numpy as np
import h5py
import os
import sys
from pathlib import Path

# ============================================================
# 0. 全局配置
# ============================================================
DATA_DIR = Path(r"C:\NDVI_Data\MOD13A3")          # HDF文件目录
OUT_DIR  = Path(r"C:\NDVI_Data\Output")            # 输出目录
YEAR = 2021                                          # 研究年份
SCALE_FACTOR = 0.0001                               # MOD13A3 NDVI缩放因子
N_SLICES = 10                                        # 密度分割等级数

# MODIS h26v05 覆盖陕西省大部分 (经纬度约: 105°-112°E, 31°-40°N)
# Sinusoidal投影 h26v05 栅格: 1200 cols × 1200 rows
# 实际MOD13A3像元数约 1200×1200
STUDY_AREA = "陕西省 (MODIS h26v05)"
AOI_NAME = "陕西省省界"

# 创建输出目录
for sub in ['Monthly_VC', 'Monthly_JPG', 'Annual', 'Charts', 'Statistics']:
    (OUT_DIR / sub).mkdir(parents=True, exist_ok=True)

# ============================================================
# 1. 工具函数
# ============================================================
def read_mod13a3_ndvi(hdf_path):
    """从MOD13A3 HDF文件中提取NDVI波段并转换为物理值"""
    with h5py.File(hdf_path, 'r') as f:
        # MOD13A3 HDF结构: HDF4_EOS:EOS_GRID -> MOD_Grid_monthly_1km_VI
        # 查找NDVI数据集
        def find_ndvi_dataset(obj, path=''):
            datasets = []
            if isinstance(obj, h5py.Dataset):
                if 'NDVI' in path.upper() and '1km' in path and 'QA' not in path.upper():
                    return [path]
                return []
            for key in obj.keys():
                try:
                    datasets.extend(find_ndvi_dataset(obj[key], f'{path}/{key}'))
                except:
                    pass
            return datasets

        ds_paths = find_ndvi_dataset(f)
        if not ds_paths:
            # Fallback: 尝试常见路径
            for p in ['/MODIS_Grid_monthly_1km_VI/Data Fields/1 km monthly NDVI',
                      '/MOD_Grid_monthly_1km_VI/Data Fields/1 km monthly NDVI']:
                if p in f:
                    ds_paths = [p]
                    break

        if not ds_paths:
            # 最后尝试：打印所有dataset路径找到NDVI
            print(f"  [WARN] 未能自动定位NDVI数据集，尝试搜索...")
            all_ds = []
            def collect_all(name, obj):
                if isinstance(obj, h5py.Dataset):
                    all_ds.append(name)
            f.visititems(collect_all)
            ndvi_ds = [d for d in all_ds if 'ndvi' in d.lower() and 'qa' not in d.lower()]
            if ndvi_ds:
                ds_paths = [ndvi_ds[0]]
            else:
                ds_paths = [all_ds[0]]  # fallback

        ndvi_raw = f[ds_paths[0]][:]
        # MOD13A3 fill value: -3000
        ndvi_raw = ndvi_raw.astype(np.float64)
        ndvi_raw[ndvi_raw == -3000] = np.nan
        ndvi = ndvi_raw * SCALE_FACTOR
        return ndvi

def compute_thresholds(ndvi_data):
    """
    水体剔除 + 分位数阈值提取
    返回: ndvi_0 (5%), ndvi_v (95%), valid_mask, valid_ndvi
    """
    valid_mask = (ndvi_data >= 0) & (~np.isnan(ndvi_data))
    valid_ndvi = ndvi_data[valid_mask]
    n_valid = len(valid_ndvi)
    n_water = np.sum(ndvi_data < 0)

    if n_valid > 0:
        sorted_ndvi = np.sort(valid_ndvi)
        ndvi_0 = sorted_ndvi[int(0.05 * (n_valid - 1))]
        ndvi_v = sorted_ndvi[int(0.95 * (n_valid - 1))]
    else:
        ndvi_0, ndvi_v = 0.0, 1.0

    return ndvi_0, ndvi_v, valid_mask, n_valid, n_water

def pixel_dichotomy(ndvi, ndvi_0, ndvi_v):
    """像元二分模型 + 分段约束"""
    denom = ndvi_v - ndvi_0
    if denom < 1e-8:
        denom = 1e-8

    f = (ndvi - ndvi_0) / denom
    f = np.clip(f, 0.0, 1.0)
    f[ndvi >= ndvi_v] = 1.0
    f[ndvi <= ndvi_0] = 0.0
    f[np.isnan(ndvi)] = np.nan
    return f

def raster_stats(data):
    """计算栅格全域5项统计指标"""
    valid = data[~np.isnan(data)]
    if len(valid) == 0:
        return (np.nan,) * 5
    return (np.max(valid), np.min(valid), np.mean(valid),
            np.var(valid), np.std(valid))

def save_envi_binary(data, filepath, description=''):
    """保存为ENVI标准栅格格式 (.dat + .hdr)"""
    data_f32 = data.astype(np.float32)
    data_f32 = np.nan_to_num(data_f32, nan=-9999.0)

    # 写入二进制数据
    data_f32.tofile(filepath)

    # 写入 ENVI 头文件
    hdr_path = str(filepath).replace('.dat', '.hdr')
    nrows, ncols = data.shape
    with open(hdr_path, 'w', encoding='utf-8') as f:
        f.write('ENVI\n')
        f.write(f'description = {{{description}}}\n')
        f.write(f'samples = {ncols}\n')
        f.write(f'lines   = {nrows}\n')
        f.write('bands   = 1\n')
        f.write('header offset = 0\n')
        f.write('file type = ENVI Standard\n')
        f.write('data type = 4\n')              # 4 = float32
        f.write('interleave = bsq\n')
        f.write('byte order = 0\n')             # 0 = little endian
        f.write('data ignore value = -9999.0\n')

def save_txt_stats(filepath, header, data_matrix, month_labels, col_labels):
    """保存统计结果到文本文件"""
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(header + '\n')
        f.write('='*80 + '\n\n')
        header_line = '月份'.ljust(8)
        for cl in col_labels:
            header_line += cl.rjust(14)
        f.write(header_line + '\n')
        f.write('-'*80 + '\n')
        for m in range(12):
            line = month_labels[m].ljust(8)
            for v in data_matrix[m]:
                line += f'{v:14.6f}'
            f.write(line + '\n')

# ============================================================
# 2. 主处理流程
# ============================================================
def main():
    print('='*60)
    print(f'植被覆盖度遥感估算 — Python实现')
    print(f'研究区: {STUDY_AREA}')
    print(f'年份: {YEAR}')
    print(f'方法: 像元二分模型')
    print('='*60)

    # --- 2a. 定位12景HDF文件 ---
    print('\n[1/7] 检索 MOD13A3 HDF 文件...')
    hdf_files = sorted(DATA_DIR.glob(f'MOD13A3.A{YEAR}*.hdf'))
    if len(hdf_files) != 12:
        print(f'  警告: 找到 {len(hdf_files)} 景，期望12景')
    for f in hdf_files:
        print(f'    {f.name}')
    nfiles = len(hdf_files)

    month_labels = ['Jan','Feb','Mar','Apr','May','Jun',
                    'Jul','Aug','Sep','Oct','Nov','Dec']

    # --- 2b. 逐月处理 ---
    print(f'\n[2/7] 逐月处理 ({nfiles}景)...')
    nrows, ncols = None, None
    monthly_f = []          # 月度f数组列表
    ndvi_stats = np.zeros((nfiles, 5))   # NDVI统计
    f_stats    = np.zeros((nfiles, 5))   # f统计
    thresholds = np.zeros((nfiles, 2))   # NDVI_0, NDVI_v

    for m, hdf_file in enumerate(hdf_files):
        month_idx = m + 1
        print(f'  处理第 {month_idx:2d} 月...', end=' ')

        # 读取NDVI
        ndvi = read_mod13a3_ndvi(str(hdf_file))
        if nrows is None:
            nrows, ncols = ndvi.shape
            print(f'({ncols}×{nrows})', end=' ')

        # 水体剔除 + 阈值提取
        ndvi_0, ndvi_v, valid_mask, n_valid, n_water = compute_thresholds(ndvi)
        thresholds[m] = [ndvi_0, ndvi_v]
        print(f'NDVI_0={ndvi_0:.4f} NDVI_v={ndvi_v:.4f}', end=' ')
        print(f'有效={n_valid} 水体剔除={n_water}')

        # 像元二分计算 f
        f = pixel_dichotomy(ndvi, ndvi_0, ndvi_v)
        monthly_f.append(f)

        # 保存ENVI栅格
        out_path = OUT_DIR / 'Monthly_VC' / f'FVC_Month_{month_idx:02d}.dat'
        save_envi_binary(f, str(out_path),
                        f'FVC Month {month_idx}, NDVI_0={ndvi_0:.4f}, NDVI_v={ndvi_v:.4f}')

        # NDVI全域统计
        ndvi_stats[m] = raster_stats(ndvi)
        # f全域统计
        f_stats[m] = raster_stats(f)

    thresholds = np.array(thresholds)

    # --- 2c. 保存统计报表 ---
    print('\n[3/7] 保存月度统计报表...')

    stats_header = f'植被覆盖度遥感估算 — 统计结果报表\n研究区: {STUDY_AREA}\n年份: {YEAR}'
    ndvi_cols = ['NDVI_max','NDVI_min','NDVI_mean','NDVI_var','NDVI_std']
    f_cols    = ['f_max','f_min','f_mean','f_var','f_std']

    save_txt_stats(OUT_DIR / 'Statistics' / 'NDVI_Monthly_Stats.txt',
                   stats_header + '\n\n【月度NDVI全域统计】',
                   ndvi_stats, month_labels, ndvi_cols)
    save_txt_stats(OUT_DIR / 'Statistics' / 'FVC_Monthly_Stats.txt',
                   stats_header + '\n\n【月度植被覆盖度f全域统计】',
                   f_stats, month_labels, f_cols)

    # 打印月度统计摘要
    print('\n  月度植被覆盖度 f 统计摘要:')
    print(f'  {"月份":>5s}  {"f_max":>10s}  {"f_min":>10s}  {"f_mean":>10s}  {"f_std":>10s}')
    for m in range(nfiles):
        print(f'  {m+1:5d}  {f_stats[m,0]:10.4f}  {f_stats[m,1]:10.4f}  '
              f'{f_stats[m,2]:10.4f}  {f_stats[m,4]:10.4f}')

    # --- 2d. 年均合成 ---
    print('\n[4/7] 合成年均植被覆盖度...')
    annual_f = np.nanmean(np.stack(monthly_f, axis=0), axis=0)
    save_envi_binary(annual_f, str(OUT_DIR / 'Annual' / f'FVC_Annual_{YEAR}.dat'),
                     f'Annual Mean FVC {YEAR}')
    annual_stats = raster_stats(annual_f)
    print(f'  年均 f: max={annual_stats[0]:.4f} min={annual_stats[1]:.4f} '
          f'mean={annual_stats[2]:.4f} std={annual_stats[4]:.4f}')

    # 模拟 AOI (以影像中心60%范围作为"陕西省区域"感兴趣区)
    print('\n[5/7] AOI感兴趣区统计...')
    r_start, r_end = int(nrows*0.15), int(nrows*0.85)
    c_start, c_end = int(ncols*0.15), int(ncols*0.85)
    aoi_data = annual_f[r_start:r_end, c_start:c_end]
    aoi_stats = raster_stats(aoi_data)
    print(f'  AOI范围 ({r_end-r_start}×{c_end-c_start}像元) 年均统计:')
    print(f'  max={aoi_stats[0]:.4f} min={aoi_stats[1]:.4f} '
          f'mean={aoi_stats[2]:.4f} var={aoi_stats[3]:.4f} std={aoi_stats[4]:.4f}')

    # 保存AOI统计
    with open(OUT_DIR / 'Statistics' / 'AOI_Annual_Stats.txt', 'w', encoding='utf-8') as f:
        f.write('AOI范围年均植被覆盖度统计\n')
        f.write('='*50 + '\n')
        labels = ['最大值(Max)', '最小值(Min)', '平均值(Mean)', '方差(Var)', '标准差(Std)']
        for label, val in zip(labels, aoi_stats):
            f.write(f'{label}: {val:.6f}\n')

    # --- 2e. 密度分割可视化 ---
    print('\n[6/7] 密度分割可视化 & JPG输出...')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.colors as mcolors

    # 自定义绿-黄色带
    cmap_colors = ['#8B4513', '#CD853F', '#DAA520', '#BDB76B', '#9ACD32',
                   '#6B8E23', '#556B2F', '#228B22', '#006400', '#001a00']
    cmap = mcolors.LinearSegmentedColormap.from_list('fvc_green', cmap_colors, N=N_SLICES)

    # 输出月度密度分割图
    fig_size = (ncols/100, nrows/100) if ncols else (12, 12)
    for m in range(nfiles):
        fig, ax = plt.subplots(1, 1, figsize=(12, 10))
        im = ax.imshow(monthly_f[m], cmap=cmap, vmin=0, vmax=1,
                       interpolation='nearest')
        ax.set_title(f'Vegetation Coverage (FVC) - Month {m+1:02d} ({YEAR})',
                     fontsize=14, fontweight='bold')
        cbar = plt.colorbar(im, ax=ax, shrink=0.8, label='FVC')
        cbar.set_ticks(np.linspace(0, 1, 11))
        ax.set_xlabel('Column')
        ax.set_ylabel('Row')
        jpg_path = OUT_DIR / 'Monthly_JPG' / f'FVC_Month_{m+1:02d}.jpg'
        fig.savefig(str(jpg_path), dpi=150, bbox_inches='tight')
        plt.close(fig)
        print(f'  已导出: {jpg_path.name}')

    # 年均密度分割图
    fig, ax = plt.subplots(1, 1, figsize=(12, 10))
    im = ax.imshow(annual_f, cmap=cmap, vmin=0, vmax=1, interpolation='nearest')
    ax.set_title(f'Annual Mean Vegetation Coverage ({YEAR})\n{STUDY_AREA}',
                 fontsize=14, fontweight='bold')
    cbar = plt.colorbar(im, ax=ax, shrink=0.8, label='FVC')
    cbar.set_ticks(np.linspace(0, 1, 11))
    ax.set_xlabel('Column')
    ax.set_ylabel('Row')
    jpg_a = OUT_DIR / 'Annual' / f'FVC_Annual_{YEAR}.jpg'
    fig.savefig(str(jpg_a), dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f'  已导出: {jpg_a.name}')

    # --- 2f. 统计图表 ---
    print('\n[7/7] 绘制统计分析图表...')
    plt.rcParams['font.size'] = 12

    months = np.arange(1, 13)

    # Chart 1: 月度f均值趋势折线图
    fig, ax1 = plt.subplots(1, 1, figsize=(12, 6))
    ax1.plot(months, f_stats[:, 2], 'o-', color='#228B22', linewidth=2.5,
             markersize=8, label='Mean FVC')
    ax1.fill_between(months, f_stats[:, 2] - f_stats[:, 4],
                     f_stats[:, 2] + f_stats[:, 4],
                     alpha=0.2, color='#228B22', label='±1 Std')
    ax1.set_xlabel('Month')
    ax1.set_ylabel('Fractional Vegetation Cover (FVC)')
    ax1.set_title(f'Monthly Mean FVC Trend ({YEAR}) — {STUDY_AREA}',
                  fontweight='bold', fontsize=14)
    ax1.set_xticks(months)
    ax1.set_xticklabels(['Jan','Feb','Mar','Apr','May','Jun',
                         'Jul','Aug','Sep','Oct','Nov','Dec'])
    ax1.legend(loc='upper left')
    ax1.grid(True, alpha=0.3)
    ax1.set_ylim(bottom=0)
    chart1 = OUT_DIR / 'Charts' / 'Monthly_FVC_Mean_Trend.png'
    fig.savefig(str(chart1), dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f'  已导出: {chart1.name}')

    # Chart 2: 月度5项指标综合柱状图
    fig, axes = plt.subplots(2, 1, figsize=(14, 10))

    # 上: max/min/mean
    ax = axes[0]
    x = np.arange(12)
    w = 0.25
    ax.bar(x - w, f_stats[:, 0], w, color='#228B22', alpha=0.8, label='Max')
    ax.bar(x, f_stats[:, 2], w, color='#FFD700', alpha=0.8, label='Mean')
    ax.bar(x + w, f_stats[:, 1], w, color='#8B4513', alpha=0.8, label='Min')
    ax.set_xlabel('Month')
    ax.set_ylabel('FVC')
    ax.set_title('Monthly FVC — Max / Mean / Min', fontweight='bold')
    ax.set_xticks(x)
    ax.set_xticklabels(month_labels)
    ax.legend(loc='best')
    ax.grid(True, alpha=0.3, axis='y')

    # 下: 方差/标准差
    ax = axes[1]
    ax.bar(x - 0.15, f_stats[:, 3], 0.3, color='#FF6347', alpha=0.8, label='Variance')
    ax.bar(x + 0.15, f_stats[:, 4], 0.3, color='#4682B4', alpha=0.8, label='Std Dev')
    ax.set_xlabel('Month')
    ax.set_ylabel('Value')
    ax.set_title('Monthly FVC — Variance & Standard Deviation', fontweight='bold')
    ax.set_xticks(x)
    ax.set_xticklabels(month_labels)
    ax.legend(loc='best')
    ax.grid(True, alpha=0.3, axis='y')

    plt.tight_layout()
    chart2 = OUT_DIR / 'Charts' / 'Monthly_FVC_Comprehensive_Stats.png'
    fig.savefig(str(chart2), dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f'  已导出: {chart2.name}')

    # Chart 3: 阈值变化图
    fig, ax = plt.subplots(1, 1, figsize=(10, 6))
    ax.plot(months, thresholds[:, 0], 's-', color='#8B4513', linewidth=2,
            markersize=8, label='NDVI$_0$ (Bare soil, 5%)')
    ax.plot(months, thresholds[:, 1], '^-', color='#228B22', linewidth=2,
            markersize=8, label='NDVI$_v$ (Full vegetation, 95%)')
    ax.fill_between(months, thresholds[:, 0], thresholds[:, 1],
                    alpha=0.15, color='green', label='NDVI range')
    ax.set_xlabel('Month')
    ax.set_ylabel('NDVI Threshold Value')
    ax.set_title(f'Monthly NDVI Thresholds ({YEAR})', fontweight='bold')
    ax.set_xticks(months)
    ax.set_xticklabels(month_labels)
    ax.legend(loc='best')
    ax.grid(True, alpha=0.3)
    chart3 = OUT_DIR / 'Charts' / 'Monthly_NDVI_Thresholds.png'
    fig.savefig(str(chart3), dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f'  已导出: {chart3.name}')

    # Chart 4: 四季代表性月度密度分割拼图 (1,4,7,10月)
    fig, axes = plt.subplots(2, 2, figsize=(16, 14))
    seasons = [(0, 'January (Winter)'), (3, 'April (Spring)'),
               (6, 'July (Summer)'), (9, 'October (Autumn)')]
    for (mi, title), ax in zip(seasons, axes.flat):
        im = ax.imshow(monthly_f[mi], cmap=cmap, vmin=0, vmax=1,
                       interpolation='nearest')
        ax.set_title(title, fontsize=13, fontweight='bold')
        ax.set_xlabel('Column')
        ax.set_ylabel('Row')
        plt.colorbar(im, ax=ax, shrink=0.8, label='FVC')
    plt.suptitle(f'Seasonal Vegetation Coverage Comparison ({YEAR}) — {STUDY_AREA}',
                 fontsize=15, fontweight='bold', y=1.01)
    plt.tight_layout()
    chart4 = OUT_DIR / 'Charts' / 'Seasonal_FVC_Comparison.png'
    fig.savefig(str(chart4), dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f'  已导出: {chart4.name}')

    # Chart 5: 年均NDVI vs 年均f对比
    annual_ndvi = np.nanmean(np.stack([read_mod13a3_ndvi(str(f)) for f in hdf_files]), axis=0)
    fig, axes = plt.subplots(1, 2, figsize=(16, 7))
    im0 = axes[0].imshow(annual_ndvi, cmap='RdYlGn', vmin=0, vmax=1,
                          interpolation='nearest')
    axes[0].set_title('Annual Mean NDVI', fontweight='bold')
    plt.colorbar(im0, ax=axes[0], shrink=0.8, label='NDVI')
    im1 = axes[1].imshow(annual_f, cmap=cmap, vmin=0, vmax=1,
                          interpolation='nearest')
    axes[1].set_title('Annual Mean FVC', fontweight='bold')
    plt.colorbar(im1, ax=axes[1], shrink=0.8, label='FVC')
    plt.suptitle(f'NDVI vs FVC Comparison ({YEAR})', fontsize=14, fontweight='bold')
    plt.tight_layout()
    chart5 = OUT_DIR / 'Charts' / 'NDVI_vs_FVC_Annual.png'
    fig.savefig(str(chart5), dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f'  已导出: {chart5.name}')

    # --- 返回所有关键结果供填报报告使用 ---
    print('\n' + '='*60)
    print('全流程处理完成！')
    print(f'输出目录: {OUT_DIR}')
    print('='*60)

    return {
        'f_stats': f_stats,
        'ndvi_stats': ndvi_stats,
        'thresholds': thresholds,
        'annual_stats': annual_stats,
        'aoi_stats': aoi_stats,
        'monthly_f': monthly_f,
        'annual_f': annual_f,
        'nrows': nrows,
        'ncols': ncols,
        'month_labels': month_labels,
    }

if __name__ == '__main__':
    results = main()
