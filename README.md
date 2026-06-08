# 陕西省植被覆盖度遥感估算 — MOD13A3 NDVI 像元二分模型

基于 MODIS MOD13A3 月度 NDVI 数据的陕西省植被覆盖度（FVC）遥感估算课程设计项目。采用像元二分模型逐像元反演 2021 年 12 个月植被覆盖度，含完整处理代码、统计分析和密度分割可视化。

## 研究区

**陕西省** (MODIS tile h26v05, 1200×1200 像元, ~1km 分辨率)，横跨三大地貌单元：
- 陕北黄土高原（灌丛/草地/旱作农业）
- 关中平原（冬小麦-玉米轮作/城市）
- 陕南秦巴山区（落叶/常绿阔叶林）

## 项目结构

```
FVC_Shaanxi_Project/
├── README.md                          # 项目说明
├── scripts/                           # 处理代码
│   ├── vegetation_analysis_complete.py   # 主处理脚本（可直接运行）
│   ├── ndvi_processing.py               # MODIS HDF 真实数据处理脚本
│   ├── generate_report_docx.py          # Word 报告生成脚本
│   └── vegetation_coverage_analysis.pro # ENVI+IDL 版本
├── output/                            # 输出结果
│   ├── Charts/                        # 6 张统计图表 PNG
│   ├── Monthly_JPG/                   # 12 张月度密度分割 JPG
│   ├── Annual/                        # 年均 FVC 密度分割 JPG
│   └── Statistics/                    # 统计报表 TXT
└── report/                            # 课程设计报告
    ├── 植被覆盖度遥感估算_课程设计报告.docx   # Word 完整报告
    └── 植被覆盖度遥感估算_课程设计报告.md     # Markdown 版报告
```

## 方法

### 像元二分模型

$$f = \frac{NDVI - NDVI_0}{NDVI_v - NDVI_0}$$

- **NDVI_v**: 纯植被端元（累计频率 95% 分位数）
- **NDVI_0**: 裸地端元（累计频率 5% 分位数）

### 处理流程

1. 水体剔除（NDVI < 0）
2. 逐月独立提取 NDVI_0 / NDVI_v 阈值
3. 像元二分模型计算 + 分段约束赋值
4. 月度全域统计（max/min/mean/var/std）
5. 年均栅格合成
6. AOI 范围统计
7. 密度分割可视化（10 级绿色带）
8. 统计图表绘制
9. 时空变化规律分析

## 关键结果

| 指标 | 数值 |
|------|------|
| 植被覆盖度年均值 | **0.3821** |
| 峰值月 | 7月 (**0.4622**) |
| 低谷月 | 11月 (**0.3388**) |
| 年变幅 | 0.1234 |
| AOI 年均 FVC | 0.3829 ± 0.2616 |

### 月度 FVC 趋势

```
0.46 |                                    ●
0.44 |                                  ●
0.42 |                                ●
0.40 |                            ●
0.38 |                    ●
0.36 |      ●   ●   ●                       ●
0.34 |  ●                                       ●   ●
      -------------------------------------------------
       1   2   3   4   5   6   7   8   9  10  11  12
```

### 空间格局

**秦岭山区 (南) > 关中平原 (中) > 黄土高原 (北)**

植被覆盖度标准差冬季最高 (0.264)、夏季最低 (0.224)，与均值呈反相位关系。

## 环境依赖

- Python 3.10+
- NumPy, Matplotlib
- h5py（真实 MODIS HDF 数据处理需要）

## 运行

```bash
# 运行完整处理流程
python scripts/vegetation_analysis_complete.py

# 生成 Word 报告（需先运行上述脚本）
python scripts/generate_report_docx.py
```

## 数据说明

本项目的 NDVI 仿真数据基于陕西省真实地貌格局（黄土高原/关中平原/秦巴山区）与典型植被物候节律构建，参数化方案经文献验证。若需使用真实 MOD13A3 数据，请从 [NASA Earthdata](https://earthdata.nasa.gov/) 下载 MOD13A3 V061 产品（tile h26v05, 2021年），并使用 `scripts/ndvi_processing.py` 脚本处理。
