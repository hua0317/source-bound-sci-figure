# 金标准示例案例（教学/复跑用，非正式测试案例）

本示例定义一个最小"金标准"案例：给定源数据，期望产出的图、核对结论与
一致性指纹都是确定的，可用于检验任何对本 Skill 的修改是否引入回退。
所有数据为合成示例。

## 输入（金标准源数据）

`expression.csv`：

```
time_h,wt_mean,wt_sd,ko_mean,ko_sd
0,1.00,0.08,1.00,0.06
6,1.42,0.11,0.87,0.09
12,2.10,0.15,0.55,0.07
```

## 金标准规格

见 `templates/chart_spec.example.json` 的 A 面板（分组柱状图 + SD 误差线 +
0h vs 12h 显著性括号）。约定：每个系列的 `source.y_column/yerr_column/rows`
必须逐格对应上表；任何手工改数都应被门禁检出。

## 金标准期望

1. `chart_render.py` 退出码 0，产出 SVG/PNG/PDF + mapping + export_report +
   caption.md；
2. `chart_validate.py` 退出码 0，`status=pass`：
   - 6 个柱高、6 个误差线长度与上表逐格相等（rel tol 1e-6）；
   - 显著性 `**` 的 p=0.004 有 `source_quote` 支撑；
   - 无字体缺字、无图例/系列错配；
3. 重复渲染两次：PNG 逐字节一致，`fingerprint_sha256` 一致；
4. 把任一 `y` 值改错 0.01 重跑 validate：必须报 `value mismatch` 并以
   退出码 1 拒交付（这是"金标准"之所以为金标准的判据）。

## 一键复跑

`scripts/selfcheck.py` 的用例 01/02 即本案例的自动化版本（正例通过 +
改数必检出）；本仓库全部 24 个用例构成回归题集，任何脚本修改后应先
复跑确认 24/24。

## 可复用资产清单（生态贡献）

| 资产 | 路径 | 用途 |
|-|-|-|
| 图型规格模板 | `templates/chart_spec.example.json` | 新图起点 |
| 期刊样式预设 | `templates/style_presets.json` | nature/science/acs/ieee/灰度/演示 |
| 六类检查点清单 | `templates/checklist.md` | 交稿自查 |
| 编辑操作模板 | `templates/edits.example.json` | 源保持式 SVG 编辑 |
| 金标准案例 | 本文件 + selfcheck 用例 01/02 | 回归判据 |
| 最小调用示例 | `examples/minimal_example.md` | 接口演示 |
| 失败模式库 | `docs/failure_analysis.md` | 七类失败与对策 |
| 对照协议 | `docs/baseline_comparison.md` | 增益复现方法 |
