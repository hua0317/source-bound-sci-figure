---
name: source-bound-sci-figure
description: 从论文/数据表等科研材料生成或编辑可复核的数据图表（柱状/折线/散点/箱线/热图/多面板），或对已有 SVG 做源保持式编辑。当用户要求依据给定数据或文献科研绘图、制作期刊风格图、校验图表数值与标注、修改已有矢量图、交付可编辑源文件与导出件时使用。关键词：科研绘图、数据图表、scientific figure、chart from paper/data、SVG 编辑、期刊图。
---

# 源绑定科研图表 Skill

唯一目标：每个图元都可回溯到源材料——柱高、点位置、色阶、误差线长度、
显著性标记全部来自明确的数据行/列或逐字引文，并交付**可编辑源文件 +
规范导出件 + 映射与核验证据**。

## 输入与运行环境约定

- 运行目录：`/input`（案例输入）、`/app/work`（中间产物）、
  `/app/output`（交付物）。最终按 `/input/case.json` 的 `output_contract`
  组装 `/app/output/result.json`（原样包含 `case_id` 与契约字段）。
- 本 Skill 自带全部脚本与模板，不依赖环境 `resources.yaml` 中的二进制资产；
  若环境提供 OCR/字体/渲染工具，可在材料缺失时按需选用。
- 路径含空格时加引号；脚本错误输出走 stderr。

## 快速路径（照此执行，细节见下文对应小节）

```bash
SK=/skills/weekly-skill
python $SK/scripts/extract_case.py --input /input --work /app/work --output /app/output
# 读 workorder.md → parsed/summary.json（含 env_advice）→ 数据预览
# 写 /app/work/spec_<figure_id>.json（每个数值绑定来源，见第 2 节）
python $SK/scripts/chart_render.py   --spec /app/work/spec_<id>.json --outdir /app/output
python $SK/scripts/chart_validate.py --spec /app/work/spec_<id>.json --input /input --parsed /app/work/parsed --outdir /app/output
python $SK/scripts/make_repro.py     --input /input --work /app/work --outdir /app/output
python $SK/scripts/build_result.py   --case /input/case.json --answers /app/work/answers.json --outdir /app/output --include /app/work/spec_<id>.json
```

**预算分配**（共 64 次请求 / 900 秒；逼近上限立即降级为 partial 并如实
记录）：读题+extract ≤5；读数据+写 spec ≤6；每图 render+看 PNG+validate
≤6；修复 error 循环 ≤8；编辑型案例 ≤4；repro+build+清单自查 ≤4；
其余预留。一张任务可能要求多张图：每张图各写一份 spec 并独立过门禁。

## 1. 读题与解析

先读 `task.md` 列出：图表类型、数据字段映射、尺寸/样式/导出要求、
交付物清单（对照 case.json 的 output_contract）、是否"编辑而非重画"。
extract_case 输出：`workorder.md`（任务类型与待办清单）、
`parsed/summary.json`（材料清点、数据画像、**env_advice 环境降级建议**）、
`parsed/<论文>.txt`（含页码，逐字引文从这里来）、`parsed/pages/`（页面
PNG 预览，供肉眼比对）、`parsed/figure_captions.json`（原文图注，可参
考其结构与命名约定）、`/app/work/answers.json` 与 `/app/output/result.json`
骨架（已存在则不会被覆盖）。

## 2. 写图型规格 spec（最关键一步）

复制 `templates/chart_spec.example.json` 改写为 `/app/work/spec_<id>.json`。
铁律：

- **每个数值都要绑定来源**，二选一：
  - 表格来源：`"source": {"file": "<表文件名>", "y_column": "wt_mean",
    "yerr_column": "wt_sd", "rows": [1,2,3]}`（rows 为 1 起始数据行号）；
    热图矩阵用 `z_columns`，箱线原始数据用 `data_column`，x 可用 `x_column`；
  - PDF 来源：`"source_quote"`: 包含该组数值的原文句子，**逐字照抄**自
    `parsed/<论文>.txt`（核对器全文检索，查不到即判错）。
- **大表（>30 个数值）禁止手抄**：写一次性 Python 片段从源 CSV 直接生成
  spec 数值数组（rows 覆盖整列）；手抄只适合小表与 PDF 来源。
- x 轴 JSON 字符串（如 `"12"`）按类别、数字按连续轴；需覆盖时用
  `x.type: "category"|"number"` 显式声明。
- 轴标签写全"物理量 (单位)"；误差线给 `error_meaning`（如 "SD, n=3"）；
  显著性标 `mark` + `p` 或 `source_quote`；显著性括号引用的类别名必须
  存在于 x 值中。
- 科学实体名（基因/蛋白/物种/化合物）从源材料**逐字复制并保持大小写**
  （核对器会在源材料中检索，查不到会告警）。
- 图型/面板/尺寸/样式/导出以 task.md 为准；未指定时单栏 89 mm、300 dpi、
  Okabe-Ito 色盲安全配色、`style: default`。中文标注保留默认
  `"font": {"cjk": true}`，**不要**为回避乱码改用英文。

**论文图重画配方**（材料为论文、任务是重画某图时）：① 从
`figure_captions.json` 定位目标图及其图注；② 在 `parsed/<论文>.txt`
按图注关键词（实体名、条件、数值）检索数据出处；③ 数值逐字转写并给
`source_quote`；④ 图注中出现的样本量、误差线含义、显著性原样沿用。

## 3. 渲染导出

```bash
python $SK/scripts/chart_render.py --spec /app/work/spec_<id>.json --outdir /app/output
```

产出 `<id>.svg`（文字不转曲、可编辑；柱/系列带语义 gid 如 `p0-s1-b2`）、
`.pdf`（矢量、嵌入 TrueType）、`.png`（300 dpi RGB）、`.mapping.json`
（图元→数值→源文件/列/行/引文）、`.export_report.json`（尺寸/dpi/字体/
sha256/耗时）、`.caption.md`（图注草稿，与所绘内容强制一致，修订后即用）。
**看一眼 PNG** 确认无遮挡、无乱码再进核对；布局问题改 spec 重渲。

## 4. 机器核对（硬性门禁）

```bash
python $SK/scripts/chart_validate.py --spec /app/work/spec_<id>.json \
    --input /input --parsed /app/work/parsed --outdir /app/output
```

error 级（任一失败退出码 1）：数值与源文件逐格一致、引文逐字命中、轴
标签齐全、图例-系列一一对应且无重名、显著性标记有依据且引用类别存在、
显式坐标限不裁剪数据、x 类别不重复、标注字符被实际字体覆盖、导出件
齐备、映射一致。warning 级（单位/误差线含义缺失、数量级跨度大、NaN
空值、实体名源外出现等）逐条处理，无法消除的写入 `uncertainties`。

**门禁规则：`status=pass`（退出码 0）才允许写进 result.json。** 未通过
就修 spec 重跑；预算耗尽仍未通过时 result.json 保持 partial 并如实列出
剩余 errors。

## 5. 编辑型任务（源保持式 SVG 编辑）

输入含待编辑 SVG 且 task.md 要求修改而非重画时：先读源 SVG 定位
`<text>`/元素 id，只列**最小必要改动**到 `/app/work/edits.json`
（schema 见 `templates/edits.example.json`），然后：

```bash
python $SK/scripts/svg_edit.py --source /input/<figure>.svg \
    --edits /app/work/edits.json --outdir /app/output
```

读 `<name>.edit_report.json`：`non_target_text_preserved` 必须为 true；
`edits_applied[].nodes_touched` 不得为 0；`preview.tool` 为 null 说明环境
无 SVG 栅格化工具——如实记录，不假装已预览。数值层面改动（如改柱高）
不得在 SVG 上直接改，回到第 2-4 步数据驱动重渲。待编辑对象是 PDF 某页
时，先用 `pdftocairo -svg -f <页> -l <页> in.pdf out.svg` 转换再走本流程。

## 6. 复现清单与结果组装

```bash
python $SK/scripts/make_repro.py --input /input --work /app/work --outdir /app/output
python $SK/scripts/build_result.py --case /input/case.json \
    --answers /app/work/answers.json --outdir /app/output \
    --include /app/work/spec_<id>.json \
    --include /app/output/<id>.mapping.json \
    --include /app/output/<id>.check_report.json \
    --include /app/output/<id>.export_report.json
```

`reproducibility.json` 冻结：输入文件 sha256（源数据版本）、spec 哈希、
命令序列、环境摘要、产物哈希与内容指纹。手工改过渲染产物先在
`/app/work/manual_edits.json` 登记（`[{"file","change","reason"}]`），
自动并入清单。answers.json（骨架已预生成）中：`result` 文件型字段填
**相对 /app/output 的路径字符串**，不要内联二进制；build_result 会核验
这些引用真实存在（悬空引用记入 `delivery_check.missing` 并告警，交付前
必须消除）。`evidence` 填关键数据来源定位；`uncertainties`/
`human_confirm`/`change_log` 如实填写。最后按 `templates/checklist.md`
过六类检查点。

## 异常处置（一行一条）

- 数据缺列/空值：改用实际存在的列；空值如实保留为图中缺口，不补造。
- 扫描件 PDF 无文字层：用环境 OCR 工具识别后转写，引文注明不确定性。
- 量级异常：核对器 warning 后改 `y.scale: "log"` 并在轴标签声明。
- 标签过长：用简短类别名或旋转（渲染器对长标签自动旋转 30°）。
- 字体缺字：核对器列出具体字符；脚本自动回退 CJK 字体链，仍缺字时
  改标注用字并在 `uncertainties` 说明。
- 标注遮挡：看 PNG 预览，调 `legend.loc`、面板尺寸或显著性括号 `y`。
- 材料缺失/依赖不可用：result.json 记 `status: partial/failed` 并说明
  缺什么、卡在何处——允许部分交付，禁止编造。

## 本 Skill 不做什么

不选择统计方法、不计算显著性（p 值/误差线照画并注明来源）；不生成
材料之外的数值、实体名或结论；不含预制答案，每次运行只处理当次输入。

## 重复运行一致性

同一案例重复运行必须产出相同数值集合与图元-来源映射：
`check_report.json` 的 `fingerprint_sha256` 与 PNG 字节必须跨运行一致。
修改脚本后复跑 `python $SK/scripts/selfcheck.py`（24 用例回归题集）。

## 文件清单

- `scripts/extract_case.py`：材料清点、PDF 文本/页面预览、数据表画像、
  环境探测（env.json）、workorder、result.json 桩。
- `scripts/chart_render.py`：声明式 spec → 可编辑 SVG/矢量 PDF/300dpi PNG
  + 映射 + 导出报告 + 图注草稿（bar/line/scatter/box/heatmap/多面板/
  显著性括号）。
- `scripts/chart_validate.py`：数值/引文/轴/图例/显著性/字体/导出件/映射
  核对门禁；error 退出码 1。
- `scripts/svg_edit.py`：最小改动、源保持式 SVG 编辑 + 编辑报告。
- `scripts/make_repro.py`：可复现清单（源数据版本+命令+环境+产物哈希）。
- `scripts/build_result.py`：按 output_contract 组装 result.json。
- `scripts/selfcheck.py`：24 用例回归题集（正例/十类负例/SVG 编辑）。
- `scripts/env_probe.py`：独立环境探测（extract_case 已内置，一般无需
  单独运行）。
- `templates/`：spec 模板、期刊样式预设（nature/science/acs/ieee/演示）、
  编辑模板、六类检查点清单。
- `docs/`：失败模式库、对照协议；`examples/`：最小示例与金标准案例。
