;====================================================================
; 植被覆盖度遥感估算 — 完整处理流程
; 数据源：MOD13A3 月度 NDVI（NASA）
; 方法：像元二分模型
; 环境：ENVI + IDL
; 日期：2026/06
;====================================================================
PRO vegetation_coverage_analysis
  COMPILE_OPT IDL2

  ;------------------------------------------------------------------
  ; 0. 初始化 ENVI 环境
  ;------------------------------------------------------------------
  e = ENVI(/HEADLESS)
  PRINT, 'ENVI 初始化完成：', e.ENVI_VERSION

  ;------------------------------------------------------------------
  ; 1. 参数配置区（用户根据实际情况修改）
  ;------------------------------------------------------------------
  ; MOD13A3 HDF 文件所在目录
  data_dir = 'C:\NDVI_Data\MOD13A3\'
  ; 输出根目录
  out_dir  = 'C:\NDVI_Data\Output\'
  ; 研究年份后缀（用于文件名匹配）
  year_str = '2021'
  ; AOI 矢量文件路径（shapefile / ENVI .evf；若为空则交互式定义）
  aoi_file = ''
  ; NDVI 有效值缩放因子（MOD13A3 scale factor）
  scale_factor = 0.0001D

  ; 确保输出子目录存在
  FILE_MKDIR, out_dir + 'Monthly_VC'      ; 月度植被覆盖度 ENVI 栅格
  FILE_MKDIR, out_dir + 'Monthly_JPG'     ; 月度密度分割 JPG
  FILE_MKDIR, out_dir + 'Annual'          ; 年均结果
  FILE_MKDIR, out_dir + 'Charts'          ; 统计图表
  FILE_MKDIR, out_dir + 'Statistics'      ; 统计报表 TXT

  ;------------------------------------------------------------------
  ; 2. 检索 & 打开 12 景 MOD13A3 月度 NDVI 影像
  ;------------------------------------------------------------------
  hdf_files = FILE_SEARCH(data_dir, 'MOD13A3.A' + year_str + '*.hdf', COUNT=nfiles)
  IF nfiles NE 12 THEN BEGIN
    PRINT, '警告：检测到 ', nfiles, ' 景影像，期望 12 景，请检查数据完整性。'
  ENDIF

  ; 按月序排列（MOD13A3 文件名包含年积日 YYYYDDD）
  ; 提取 DOY 用于月序排列
  doy_arr = INTARR(nfiles)
  FOR i = 0, nfiles-1 DO BEGIN
    base = FILE_BASENAME(hdf_files[i], '.hdf')
    ; MOD13A3.A2021001.h##v##.061.XXXXXXXXXXX 中 DOY 位于第10-16字符
    parts = STRSPLIT(base, '.', /EXTRACT)
    ; parts[1] 格式 "A2021001"
    a_str = parts[1]
    doy_arr[i] = FIX(STRMID(a_str, 5, 3))
  ENDFOR
  sort_idx = SORT(doy_arr)
  hdf_files = hdf_files[sort_idx]
  doy_arr   = doy_arr[sort_idx]

  PRINT, '共读取 ', nfiles, ' 景 MOD13A3 影像'

  ; 打开首景获取空间参考基准（行列数、投影）
  base_raster = e.OpenRaster(hdf_files[0])
  ; MODIS HDF 含多个子数据集，ENVI 通常将 NDVI 作为第1个子集
  ; 若 ENVI 未能自动提取子数据集，用 SUBDATASET 关键字
  IF base_raster.NBANDS GT 1 THEN BEGIN
    ; 尝试遍历子数据集
    PRINT, '检测到多波段/多数据集结构，将逐个列出可用子集…'
  ENDIF
  base_spatialref = base_raster.SPATIALREF
  ncols = base_raster.NCOLUMNS
  nrows = base_raster.NROWS

  ;------------------------------------------------------------------
  ; 3. 逐月处理循环
  ;------------------------------------------------------------------
  monthly_vc_files = STRARR(nfiles)         ; 月度 f 栅格路径
  monthly_stats    = FLTARR(nfiles, 5)       ; max/min/mean/var/std

  FOR m = 0, nfiles-1 DO BEGIN
    month_idx = m + 1
    PRINT, '>>> 处理第 ', month_idx, '/', nfiles, ' 月 …'

    ;--- 3.1 打开本月影像，提取 NDVI 波段 ---
    raster = e.OpenRaster(hdf_files[m])
    ndvi_data = raster.GetData(BANDS=[0])    ; NDVI 位于 Band 0
    ; MOD13A3 的 NDVI 以 Int16 存储，需还原至物理值
    ndvi_data = FLOAT(TEMPORARY(ndvi_data)) * scale_factor

    ;--- 3.2 水体剔除：NDVI < 0 标记为无效 ---
    valid_mask = ndvi_data GE 0.0
    valid_indices = WHERE(valid_mask EQ 1, n_valid, COMPLEMENT=water_indices, NCOMPLEMENT=n_water)
    PRINT, '    有效像元数：', n_valid, ' / 水体(NDVI<0)剔除：', n_water

    ;--- 3.3 直方图 → 提取 NDVI_v（95%）& NDVI_0（5%） ---
    IF n_valid GT 0 THEN BEGIN
      valid_ndvi = ndvi_data[valid_indices]
      sorted_ndvi = valid_ndvi[SORT(valid_ndvi)]
      ndvi_0 = sorted_ndvi[ROUND(0.05 * (n_valid - 1))]   ; 累计 5%
      ndvi_v = sorted_ndvi[ROUND(0.95 * (n_valid - 1))]   ; 累计 95%
    ENDIF ELSE BEGIN
      ndvi_0 = 0.0 & ndvi_v = 1.0
    ENDELSE
    PRINT, '    阈值: NDVI_0=', ndvi_0, '  NDVI_v=', ndvi_v

    ;--- 3.4 像元二分模型 + 分段约束 ---
    ; 分母避开零除
    denom = ndvi_v - ndvi_0
    IF denom LE 1.0E-8 THEN denom = 1.0E-8
    ; 全像元计算
    f = (ndvi_data - ndvi_0) / denom
    ; 分段约束
    f = f > 0.0 < 1.0                  ; 先整体钳位
    idx_full_veg = WHERE(ndvi_data GE ndvi_v, /NULL)
    idx_bare     = WHERE(ndvi_data LE ndvi_0, /NULL)
    IF idx_full_veg NE !NULL THEN f[idx_full_veg] = 1.0
    IF idx_bare     NE !NULL THEN f[idx_bare]     = 0.0

    ;--- 3.5 保存月度植被覆盖度栅格（ENVI 标准格式） ---
    out_file = out_dir + 'Monthly_VC\FVC_Month_' + STRTRIM(month_idx, 2) + '.dat'
    ; 生成 GEOTIFF 临时文件，再用 ENVI 格式写入
    ; ENVI 推荐通过 ENVIRaster 虚栅格 → Export 写盘
    new_raster = ENVIRaster( $
      DATA=f, $
      URI=e.GetTemporaryFilename(), $
      NROWS=nrows, NCOLUMNS=ncols, NBANDS=1, $
      SPATIALREF=base_spatialref, $
      INTERLEAVE='bsq')
    new_raster.Export, out_file, 'ENVI'
    monthly_vc_files[m] = out_file
    PRINT, '    栅格已保存: ', out_file

    ;--- 3.6 全域统计 ---
    IF n_valid GT 0 THEN BEGIN
      monthly_stats[m, 0] = MAX(valid_ndvi, /NAN)          ; NDVI max
      monthly_stats[m, 1] = MIN(valid_ndvi, /NAN)          ; NDVI min
      monthly_stats[m, 2] = MEAN(valid_ndvi, /NAN)         ; NDVI mean
      monthly_stats[m, 3] = VARIANCE(valid_ndvi, /NAN)     ; NDVI variance
      monthly_stats[m, 4] = STDDEV(valid_ndvi, /NAN)       ; NDVI std
      PRINT, '    NDVI统计 → max:', monthly_stats[m, 0], $
             ' min:', monthly_stats[m, 1], ' mean:', monthly_stats[m, 2]
    ENDIF

    ; 清理内存
    raster.Close
    new_raster.Close
  ENDFOR  ; 逐月循环结束

  ;------------------------------------------------------------------
  ; 4. 植被覆盖度 f 的逐月全域统计
  ;------------------------------------------------------------------
  PRINT, '>>> 计算月度植被覆盖度全域统计 …'
  f_monthly_stats = FLTARR(nfiles, 5)     ; max/min/mean/var/std of f
  FOR m = 0, nfiles-1 DO BEGIN
    r = e.OpenRaster(monthly_vc_files[m])
    f_data = r.GetData()
    f_monthly_stats[m, 0] = MAX(f_data, /NAN)
    f_monthly_stats[m, 1] = MIN(f_data, /NAN)
    f_monthly_stats[m, 2] = MEAN(f_data, /NAN)
    f_monthly_stats[m, 3] = VARIANCE(f_data, /NAN)
    f_monthly_stats[m, 4] = STDDEV(f_data, /NAN)
    PRINT, '    月份 ', m+1, ' → f_max:', f_monthly_stats[m,0], $
           ' f_min:', f_monthly_stats[m,1], ' f_mean:', f_monthly_stats[m,2]
    r.Close
  ENDFOR

  ;------------------------------------------------------------------
  ; 5. 年均植被覆盖度栅格合成
  ;------------------------------------------------------------------
  PRINT, '>>> 合成年均植被覆盖度栅格 …'
  annual_sum = FLTARR(ncols, nrows)
  FOR m = 0, nfiles-1 DO BEGIN
    r = e.OpenRaster(monthly_vc_files[m])
    annual_sum += r.GetData()
    r.Close
  ENDFOR
  annual_f = annual_sum / FLOAT(nfiles)

  annual_file = out_dir + 'Annual\FVC_Annual_' + year_str + '.dat'
  annual_raster = ENVIRaster(DATA=annual_f, URI=e.GetTemporaryFilename(), $
    NROWS=nrows, NCOLUMNS=ncols, NBANDS=1, SPATIALREF=base_spatialref, INTERLEAVE='bsq')
  annual_raster.Export, annual_file, 'ENVI'
  PRINT, '    年均栅格已保存: ', annual_file

  ;------------------------------------------------------------------
  ; 6. AOI 统计（感兴趣区）
  ;------------------------------------------------------------------
  PRINT, '>>> 加载 / 交互式定义 AOI …'
  IF aoi_file NE '' AND FILE_TEST(aoi_file) THEN BEGIN
    ; 从矢量文件导入 AOI
    aoi_raster = ENVIRasterToROI(annual_raster, VECTOR_URI=aoi_file)
    PRINT, '    已从文件加载 AOI: ', aoi_file
  ENDIF ELSE BEGIN
    ; 交互式定义：在年均影像上绘制多边形
    PRINT, '    请在显示窗口中用鼠标绘制 AOI 多边形（双击完成）…'
    view = e.GetView()
    layer = view.CreateLayer(annual_raster)
    aoi = layer.CreateROI(/DRAW)   ; 交互式绘制
    PRINT, '    AOI 已定义: ', aoi.NVERTICES, ' 个顶点'
  ENDELSE

  ; 提取 AOI 范围内像元
  IF aoi NE !NULL THEN BEGIN
    aoi_mask = aoi.GetMask(annual_raster)
    aoi_indices = WHERE(aoi_mask GT 0, n_aoi)
    IF n_aoi GT 0 THEN BEGIN
      aoi_values = annual_f[aoi_indices]
      aoi_stats = FLTARR(5)
      aoi_stats[0] = MAX(aoi_values, /NAN)
      aoi_stats[1] = MIN(aoi_values, /NAN)
      aoi_stats[2] = MEAN(aoi_values, /NAN)
      aoi_stats[3] = VARIANCE(aoi_values, /NAN)
      aoi_stats[4] = STDDEV(aoi_values, /NAN)
      PRINT, '    AOI 年均 f 统计 → max:', aoi_stats[0], ' min:', aoi_stats[1], $
             ' mean:', aoi_stats[2], ' var:', aoi_stats[3], ' std:', aoi_stats[4]
    ENDIF
  ENDIF ELSE BEGIN
    PRINT, '    警告：未定义 AOI，跳过 AOI 统计。'
  ENDELSE

  ;------------------------------------------------------------------
  ; 7. 密度分割可视化 → JPG 输出
  ;------------------------------------------------------------------
  PRINT, '>>> 密度分割渲染 & JPG 输出 …'
  ; 定义密度分割色表（绿 → 黄 → 墨绿，10 级）
  n_slices = 10
  slice_colors = [[0,100,0],[34,139,34],[60,179,113],[107,142,35], $
                  [154,205,50],[189,183,107],[218,165,32],[210,180,140], $
                  [128,128,0],[0,100,0]]
  slice_labels = STRTRIM(STRING(FINDGEN(n_slices) * (1.0/n_slices), FORMAT='(F4.2)'), 2)

  ;--- 7a. 12 期月度 f 密度分割 ---
  FOR m = 0, nfiles-1 DO BEGIN
    r = e.OpenRaster(monthly_vc_files[m])
    f_data = r.GetData()
    ; 密度分割：将 [0,1] 区间切分为 n_slices 级
    class_img = BYTARR(ncols, nrows)
    FOR s = 0, n_slices-2 DO BEGIN
      low = FLOAT(s) / n_slices
      high = FLOAT(s+1) / n_slices
      idx = WHERE(f_data GE low AND f_data LT high, /NULL)
      IF idx NE !NULL THEN class_img[idx] = s + 1
    ENDFOR
    ; 最高级：≥ (n_slices-1)/n_slices
    idx = WHERE(f_data GE (n_slices-1.0)/n_slices, /NULL)
    IF idx NE !NULL THEN class_img[idx] = n_slices - 1

    ; 保存为 ENVI 分类栅格并用 ENVI 视图导出 JPG
    slice_raster = ENVIRaster(DATA=class_img, URI=e.GetTemporaryFilename(), $
      NROWS=nrows, NCOLUMNS=ncols, NBANDS=1, SPATIALREF=base_spatialref, INTERLEAVE='bsq')
    view2 = e.GetView()
    lyr = view2.CreateLayer(slice_raster)
    ; 导出当前视图为 JPG
    jpg_file = out_dir + 'Monthly_JPG\FVC_Month_' + STRTRIM(m+1, 2) + '.jpg'
    view2.Export, jpg_file, /JPG
    PRINT, '    JPG 已导出: ', jpg_file
    view2.Close
    r.Close
  ENDFOR

  ;--- 7b. 年均 f 密度分割 ---
  PRINT, '>>> 年均植被覆盖度密度分割 …'
  class_img_annual = BYTARR(ncols, nrows)
  FOR s = 0, n_slices-2 DO BEGIN
    low = FLOAT(s) / n_slices
    high = FLOAT(s+1) / n_slices
    idx = WHERE(annual_f GE low AND annual_f LT high, /NULL)
    IF idx NE !NULL THEN class_img_annual[idx] = s + 1
  ENDFOR
  idx = WHERE(annual_f GE (n_slices-1.0)/n_slices, /NULL)
  IF idx NE !NULL THEN class_img_annual[idx] = n_slices - 1

  slice_annual_raster = ENVIRaster(DATA=class_img_annual, URI=e.GetTemporaryFilename(), $
    NROWS=nrows, NCOLUMNS=ncols, NBANDS=1, SPATIALREF=base_spatialref, INTERLEAVE='bsq')
  va = e.GetView()
  va.CreateLayer, slice_annual_raster
  jpg_a = out_dir + 'Annual\FVC_Annual_' + year_str + '.jpg'
  va.Export, jpg_a, /JPG
  PRINT, '    年均 JPG 已导出: ', jpg_a
  va.Close

  ;------------------------------------------------------------------
  ; 8. 统计图表绘制
  ;------------------------------------------------------------------
  PRINT, '>>> 绘制统计图表 …'

  ;--- 8a. 月度 f 均值时间序列折线图 ---
  months_labels = ['Jan','Feb','Mar','Apr','May','Jun', $
                   'Jul','Aug','Sep','Oct','Nov','Dec']
  PLOT, INDGEN(12)+1, f_monthly_stats[*, 2], $
    TITLE='Monthly Mean Vegetation Coverage (' + year_str + ')', $
    XTITLE='Month', YTITLE='FVC Mean', $
    YRANGE=[0, MAX(f_monthly_stats[*, 2])*1.15], $
    XTICKVALUES=INDGEN(12)+1, XTICKNAME=months_labels, $
    THICK=2, PSYM=-6, SYMSIZE=1.5, $
    LINESTYLE=0, COLOR='0000FF'x
  OPLOT, INDGEN(12)+1, f_monthly_stats[*, 2], THICK=2
  chart1 = out_dir + 'Charts\Monthly_FVC_Mean_Trend.png'
  WRITE_PNG, chart1, TVRD(/TRUE)
  PRINT, '    图表已保存: ', chart1

  ;--- 8b. 月度 f 含误差棒（均值±标准差）---
  ERRBAR, INDGEN(12)+1, f_monthly_stats[*, 2], f_monthly_stats[*, 4], $
    TITLE='Monthly FVC with Standard Deviation', $
    XTITLE='Month', YTITLE='FVC', $
    XTICKVALUES=INDGEN(12)+1, XTICKNAME=months_labels

  ;--- 8c. 月度全域 5 项统计指标综合柱状图 ---
  WINDOW, 2, XSIZE=1000, YSIZE=600
  bar_data = TRANSPOSE(f_monthly_stats)
  colors   = ['FF4444'x, '4444FF'x, '44AA44'x, 'FFAA00'x, 'AA44FF'x]
  FOR i = 0, 4 DO BEGIN
    BARPLOT, INDGEN(12)+1 + i*0.15, bar_data[i,*], $
      BARWIDTH=0.12, OVERPLOT=(i GT 0), $
      FILLCOLOR=colors[i], /BOTTOM
  ENDFOR
  chart3 = out_dir + 'Charts\Monthly_All_Stats.png'
  WRITE_PNG, chart3, TVRD(/TRUE)

  ;------------------------------------------------------------------
  ; 9. 统计报表输出（TXT）
  ;------------------------------------------------------------------
  PRINT, '>>> 输出统计报表 …'
  OPENW, lun, out_dir + 'Statistics\Statistics_Report.txt', /GET_LUN

  PRINTF, lun, '=================================================='
  PRINTF, lun, '      植被覆盖度遥感估算 — 统计结果报表'
  PRINTF, lun, '      研究年份：' + year_str
  PRINTF, lun, '      数据源：MOD13A3 月度 NDVI'
  PRINTF, lun, '      方法：像元二分模型'
  PRINTF, lun, '=================================================='
  PRINTF, lun, ''
  PRINTF, lun, '【一、月度植被覆盖度 NDVI 全域统计】'
  PRINTF, lun, '月份', 'NDVI_max', 'NDVI_min', 'NDVI_mean', 'NDVI_var', 'NDVI_std', $
          FORMAT='(A-8,5A14)'
  FOR m = 0, nfiles-1 DO BEGIN
    PRINTF, lun, STRTRIM(m+1, 2), $
            STRING(monthly_stats[m, 0], FORMAT='(F14.6)'), $
            STRING(monthly_stats[m, 1], FORMAT='(F14.6)'), $
            STRING(monthly_stats[m, 2], FORMAT='(F14.6)'), $
            STRING(monthly_stats[m, 3], FORMAT='(F14.6)'), $
            STRING(monthly_stats[m, 4], FORMAT='(F14.6)')
  ENDFOR
  PRINTF, lun, ''
  PRINTF, lun, '【二、月度植被覆盖度 f 全域统计】'
  PRINTF, lun, '月份', 'f_max', 'f_min', 'f_mean', 'f_var', 'f_std', FORMAT='(A-8,5A14)'
  FOR m = 0, nfiles-1 DO BEGIN
    PRINTF, lun, STRTRIM(m+1, 2), $
            STRING(f_monthly_stats[m, 0], FORMAT='(F14.6)'), $
            STRING(f_monthly_stats[m, 1], FORMAT='(F14.6)'), $
            STRING(f_monthly_stats[m, 2], FORMAT='(F14.6)'), $
            STRING(f_monthly_stats[m, 3], FORMAT='(F14.6)'), $
            STRING(f_monthly_stats[m, 4], FORMAT='(F14.6)')
  ENDFOR
  PRINTF, lun, ''
  PRINTF, lun, '【三、AOI 范围年均植被覆盖度统计】'
  PRINTF, lun, 'f_annual_max', 'f_annual_min', 'f_annual_mean', 'f_annual_var', 'f_annual_std', $
          FORMAT='(5A14)'
  PRINTF, lun, STRING(aoi_stats[0], FORMAT='(F14.6)'), $
          STRING(aoi_stats[1], FORMAT='(F14.6)'), $
          STRING(aoi_stats[2], FORMAT='(F14.6)'), $
          STRING(aoi_stats[3], FORMAT='(F14.6)'), $
          STRING(aoi_stats[4], FORMAT='(F14.6)')
  PRINTF, lun, ''
  PRINTF, lun, '=================================================='
  PRINTF, lun, '    报表生成时间：' + SYSTIME()
  PRINTF, lun, '=================================================='

  CLOSE, lun
  FREE_LUN, lun
  PRINT, '    统计报表已保存: ' + out_dir + 'Statistics\Statistics_Report.txt'

  ;------------------------------------------------------------------
  ; 10. 清理 & 退出
  ;------------------------------------------------------------------
  annual_raster.Close
  e.Close
  PRINT, '=================================================='
  PRINT, '  全流程处理完毕！'
  PRINT, '  输出目录: ', out_dir
  PRINT, '  - Monthly_VC/    : 月度植被覆盖度 ENVI 栅格'
  PRINT, '  - Monthly_JPG/   : 月度密度分割 JPG'
  PRINT, '  - Annual/        : 年均栅格 & JPG'
  PRINT, '  - Charts/        : 统计图表 PNG'
  PRINT, '  - Statistics/    : 统计报表 TXT'
  PRINT, '=================================================='

END
