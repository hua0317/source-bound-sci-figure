# source-bound-sci-figure：数据可溯源的科研图表生成与编辑 Skill

## 它解决什么问题

通用 Agent 画科研图的典型失败不是"画不出来"，而是"画得像但不准"：柱高与
源表对不上、图例与系列错配、单位量级写错、基因/蛋白名拼错、中文标注变方框、
导出位图或文字转曲无法修改。本 Skill 把"画图"拆成三个可独立验证的阶段：

1. **规格（spec）**：Agent 从源材料转写一份声明式 JSON——每个系列的数值都
   绑定来源（源文件+列+行号，或 PDF 原文逐字引文）；
2. **渲染**：`chart_render.py` 忠实地把规格画成可编辑 SVG（文字不转曲）+
   300 dpi PNG + 矢量 PDF，并为每个图元写入 gid 与映射记录；
3. **核对**：`chart_validate.py` 抛开图，直接从**原始输入**重算每个数值、
   全文检索每条引文、检查轴标签/单位/图例/显著性/字体覆盖——任一 error
   级问题退出码为 1，未通过不得交付。

编辑已有矢量图时，`svg_edit.py` 只应用声明的最小改动，并证明其余文字节点
逐字未动。

## 安装与依赖

| 依赖 | 必需性 | 用途 |
|-|-|-|
| Python 3.9+ | 必需 | 全部脚本 |
| matplotlib (≥3.5) | 必需 | 渲染、字体解析（自带 ft2font） |
| numpy | 建议 | matplotlib 依赖 |
| pdftotext / pdftoppm (poppler) | 可选 | PDF 文本提取、页面预览；缺失时降级 PyMuPDF/pypdf |
| pandas + openpyxl | 可选 | xlsx 数据表解析 |
| cairosvg / rsvg-convert / inkscape / soffice | 可选 | SVG 编辑后的 PNG/PDF 预览（取第一个可用者） |

字体：自动按 `Noto Sans CJK → Source Han → WenQuanYi → Microsoft YaHei /
SimHei → DejaVu Sans` 顺序解析，Linux/Windows/macOS 均可；逐字符覆盖检查
保证中文不会以方框出图。

**字体与模板来源及使用条件**：Noto Sans CJK / Source Han Sans 为
Adobe+Google 发布、SIL Open Font License 1.1，可自由用于投稿图；
WenQuanYi Zen Hei 为 GPL-2.0-with-font-embedding-exception（嵌入图稿
不构成衍生作品）；Microsoft YaHei/SimHei 为 Windows 系统字体，仅限已
授权系统内使用，跨平台交付请改用 Noto/Source Han；DejaVu Sans 为
Bitstream Vera 派生、宽松许可。本仓库**不打包任何字体文件**，仅按名称
在运行环境中解析；缺字体时核对器逐字符报告并回退。期刊样式预设
（`templates/style_presets.json`）为本项目自研数值参数（字号/线宽/栏宽
依据各刊公开投稿指南整理），不含第三方受版权保护的模板文件。
poppler 工具（pdftotext/pdftoppm/pdftocairo）为 GPL，本 Skill 仅调用其
命令行接口，不重新分发。

无第三方库时的最小验证：`python scripts/selfcheck.py`（需 matplotlib）。

## 调用步骤（Agent 或人工）

```bash
SK=/path/to/weekly-skill            # 本目录
# 1. 解析案例：清点输入、提取 PDF 文本、画像数据表、环境探测、写 partial result.json
python $SK/scripts/extract_case.py --input /input --work /app/work --output /app/output
# 2. 按 templates/chart_spec.example.json 编写 /app/work/spec_<id>.json
#    （每个系列必须带 source 或 source_quote）
# 3. 渲染
python $SK/scripts/chart_render.py --spec /app/work/spec_<id>.json --outdir /app/output
# 4. 核对（硬门禁，退出码 0 才允许交付）
python $SK/scripts/chart_validate.py --spec /app/work/spec_<id>.json \
    --input /input --parsed /app/work/parsed --outdir /app/output
# 5.（编辑型任务）源保持式 SVG 编辑
python $SK/scripts/svg_edit.py --source /input/fig.svg \
    --edits /app/work/edits.json --outdir /app/output
# 6. 可复现清单（源数据版本+命令+环境+产物哈希）
python $SK/scripts/make_repro.py --input /input --work /app/work --outdir /app/output
# 7. 组装结果
python $SK/scripts/build_result.py --case /input/case.json \
    --answers /app/work/answers.json --outdir /app/output \
    --include /app/work/spec_<id>.json --include /app/output/<id>.mapping.json \
    --include /app/output/<id>.check_report.json --include /app/output/<id>.export_report.json
```

## 输入 / 输出

输入：`case.json`（含 `case_id` 与 `output_contract`）、`task.md`、材料文件
（CSV/TSV/XLSX 数据表、PDF 论文、SVG 矢量图等，位置不限于 /input 根目录）。

输出（/app/output 下）：

- `<figure_id>.svg`：可编辑矢量源文件（`<text>` 真实文本，gid 语义化）；
- `<figure_id>.png`：300 dpi（或 task 指定）RGB 位图；
- `<figure_id>.pdf`：矢量 PDF，TrueType 嵌入；
- `<figure_id>.mapping.json`：图元 → 数值 → 源文件/列/行/引文的双向映射；
- `<figure_id>.caption.md`：图注草稿（误差线含义、样本量、显著性、数据
  来源与所绘内容强制一致）；
- `<figure_id>.export_report.json`：尺寸、dpi、色彩、字体、sha256、警告；
- `<figure_id>.check_report.json`：核对结论（pass/fail + 逐条 error/warning）；
- 编辑型任务：`<name>.edited.svg` + `.edit_report.json`（保留性证明）；
- `result.json`：`case_id`、`status`、`result`（契约字段全量）、`evidence`、
  `sources`、`uncertainties`、`human_confirm`、`change_log`、`delivery_check`
  （result 字段引用的文件是否真实存在的核验记录）；
- `reproducibility.json`：输入 sha256（源数据版本）+ spec 哈希 + 命令序列 +
  环境摘要 + 产物哈希 + 内容指纹 + 人工修改登记。

## 适用范围与限制

- 图型：bar/line/scatter/box/heatmap、多面板组合、显著性括号；不覆盖统计
  检验本身、网络图、3D 图。
- 数值核验目前覆盖分隔符文本表（csv/tsv/分号/竖线，UTF-8 与 GB18030
  编码自动识别）与 xlsx（经 pandas 预览后按表对待）；PDF 内嵌表格数值经
  逐字引文核验（连字/Unicode 减号已归一化），不做版式级表格重建。
- SVG 预览依赖环境栅格化工具；全部缺失时报告如实标注，不影响 SVG 本体交付。
- 字体检检查验"缺字"而非"字形美观"。

## 失败处理自查

`scripts/selfcheck.py` 内置回归题集（24 用例）：9 个正例（CSV 驱动的分组
柱状图、`z_columns` 驱动的热图、GB18030 编码数据表、Unicode 减号/连字
引文归一化、500 点大表、重复运行 PNG 与内容指纹一致性、长类别标签自动
旋转、畸形 JSON 容错解析、百分号数值匹配与图注草稿生成）+ 10 类负例
（数值不符、热图矩阵单元不符、引文缺失、轴标签缺失、图例匿名、CJK 缺字、
系列重名、坐标限裁剪数据、x 类别重复、显著性引用未知类别，均须检出；
另有实体名溯源告警用例）+ 4 个 SVG 编辑用例（保留性、零命中报错、
内联 style 修补、连字/Unicode 减号容忍替换）。修改任何脚本后应先复跑。

容错设计：Agent 手写的 spec/answers JSON 允许 ```json 围栏、行注释与尾
逗号（严格解析失败后才启用净化）；数值单元格容忍 "12.5%"、"1,234"、
Unicode 减号与单位后缀（取前导数值）。

与基础 Agent 的公平对照协议与预期增益见 `docs/baseline_comparison.md`。
