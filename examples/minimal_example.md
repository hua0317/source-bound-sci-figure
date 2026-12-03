# 最小调用示例（示意输出，非正式案例结果）

本示例演示从一份源数据表到可交付图稿的完整链路。所有数值均为**合成示例**，
输出图为示意，不代表任何正式测试案例。

## 输入

`/input/expression.csv`（示例数据）：

```
time_h,wt_mean,wt_sd,ko_mean,ko_sd
0,1.00,0.08,1.00,0.06
6,1.42,0.11,0.87,0.09
12,2.10,0.15,0.55,0.07
```

`/input/case.json`（节选）：`{"case_id": "demo", "output_contract": {"figure_svg": "...", "figure_png": "...", "mapping": "...", "summary": "..."}}`

## 调用

```bash
SK=/skills/weekly-skill
python $SK/scripts/extract_case.py --input /input --work /app/work --output /app/output
# → /app/work/parsed/data_profile.json 显示 3 行 × 5 列，4 个数值列

# 编写 /app/work/spec_fig_expression.json（参考 templates/chart_spec.example.json）：
#   series[0]: name=WT, y=[1.00,1.42,2.10], yerr=[0.08,0.11,0.15],
#              source={file: expression.csv, y_column: wt_mean,
#                      yerr_column: wt_sd, rows: [1,2,3]}
#   series[1]: name=KO, y=[1.00,0.87,0.55], yerr=[0.06,0.09,0.07],
#              source={file: expression.csv, y_column: ko_mean,
#                      yerr_column: ko_sd, rows: [1,2,3]}
#   x.label="Time (h)", y.label="mRNA level (fold change)",
#   error_meaning="SD, n=3", style="nature", dpi=300

python $SK/scripts/chart_render.py \
    --spec /app/work/spec_fig_expression.json --outdir /app/output
python $SK/scripts/chart_validate.py \
    --spec /app/work/spec_fig_expression.json \
    --input /input --parsed /app/work/parsed --outdir /app/output
# → [validate] fig_expression: pass (0 errors, 0 warnings)，退出码 0

python $SK/scripts/build_result.py --case /input/case.json \
    --answers /app/work/answers.json --outdir /app/output \
    --include /app/work/spec_fig_expression.json \
    --include /app/output/fig_expression.mapping.json \
    --include /app/output/fig_expression.check_report.json \
    --include /app/output/fig_expression.export_report.json
```

## 示意输出（示例，非正式结果）

`/app/output/` 下生成：

- `fig_expression.svg` — 可编辑矢量图（文字为真 `<text>`，柱体带 gid
  `p0-s0-b0` 等）；
- `fig_expression.png` — 300 dpi RGB 位图；
- `fig_expression.pdf` — 矢量 PDF；
- `fig_expression.mapping.json` — 节选：

```json
{"glyphs": [{"gid": "p0-s0-b2", "series_name": "WT", "index": 2,
             "x": "12", "y": 2.1, "yerr": 0.15,
             "source": {"file": "expression.csv", "y_column": "wt_mean",
                        "rows": [1, 2, 3]}}]}
```

- `fig_expression.check_report.json` — `{"status": "pass", "errors": [], ...}`；
- `result.json` — 含 `case_id="demo"`、全部契约字段、`status="success"`。

## 这个示例说明了什么

1. 接口：一条 extract → 一份 spec → 一条 render → 一条 validate → 一条
   build_result；
2. 数值链：柱高 2.10 可回溯到 `expression.csv` 第 3 数据行 `wt_mean` 列；
3. 若把 spec 中 2.10 改成 2.20 再跑 validate，会报
   `value mismatch: spec=2.2 vs source expression.csv!wt_mean row 3 = '2.10'`
   并以退出码 1 拒绝交付——这是本 Skill 与一般绘图脚本的分界线。
