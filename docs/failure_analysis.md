# 基础 Agent 科研绘图失败模式与对策

本文档归纳通用 Agent / 通用绘图工具在"科研数据图表生成与编辑"上的七类高
频失败，给出本 Skill 的确定性对策，以及 `scripts/selfcheck.py` 中对应的回
归用例。它是"创新增益"的证据基础：每一条对策都是基础 Agent 不具备或难以
稳定实现的能力。

## F1 数值与源数据对不上（"画得像但不准"）

症状：柱高、点位置、误差线长度是模型"凭印象"编的，或与源表错行错列。
对策：规格中每个系列必须声明 `source.file/column/rows`（热图矩阵用
`z_columns`、箱线图原始数据用 `data_column`）；
`chart_validate.py` 直接从源文件重取单元格逐值比对（rel tol 1e-6），不一致
即 error。PDF 来源的数值必须附逐字 `source_quote`，核对器在提取文本中全文
检索。两个配套细节：中文实验室导出的 GBK/GB18030 编码表自动回退读取；
PDF 文本层的连字（ﬁ/ﬂ）与 Unicode 减号（−）在比对前归一化，避免"引文
明明在却判缺失"的假阴性。
回归：selfcheck 用例 detect: spec value != source CSV、detect: source_quote absent、detect: heatmap z cell mismatch；正例 pass: GBK-encoded CSV validates、pass: unicode minus + ligature quote normalized。

## F2 图例与系列错配

症状：系列顺序与图例条目错位、系列重名、图例显示了但系列没名字。
对策：渲染按 spec 顺序取色系并强制 `label=series.name`；核对器检查图例开启
时系列必须命名且不重名。
回归：selfcheck 用例 detect: legend with unnamed series、detect: duplicate series names。

## F3 坐标轴量级或单位错误

症状：nM 画成 µM；线性轴压扁跨数量级数据；轴只有物理量没有单位。
对策：轴标签为必填（缺失判 error）；缺单位提示给 warning；线性轴数值跨度
超过 10^3 给 warning 并建议 log；对数轴必须在 spec 显式声明。
回归：selfcheck 用例 detect: missing y-axis label。

## F4 科学实体名拼错

症状：*TP53* 写成 *Tp53*、物种名错字、化合物名臆造。
对策：SKILL.md 强制实体名从源材料逐字复制；所有标注字符串纳入核对器的字符
级检查；引文逐字核验间接锁定实体名写法。
人工兜底：templates/checklist.md 第 1 类检查点。

## F5 中文标注乱码 / 方框

症状：matplotlib 默认 DejaVu Sans 无 CJK 字形，中文全部变成豆腐块且无任何
报错。
对策：`mpl_fonts.py` 按 Noto CJK → Source Han → WenQuanYi → 雅黑/黑体的
顺序解析可用字体并设置回退链；核对器用 ft2font 对**每一个**非 Latin 字符做
字形覆盖检查，缺字即 error 并列出字符清单。
回归：selfcheck 用例 detect: CJK label without glyph coverage（pin 强制 DejaVu + 中文标签，必须检出）。

## F6 导出不可编辑 / 不满足投稿要求

症状：交位图冒充矢量图；SVG 文字转曲（`<path>` 而非 `<text>`）无法再改；
dpi 不足；PDF 字体未嵌入。
对策：渲染统一 `svg.fonttype='none'`（文字保持可编辑）、`pdf.fonttype=42`
（TrueType 嵌入）；PNG 默认 300 dpi 且可由 task 覆盖；`export_report.json`
记录每个格式的字节数与 sha256，缺失/过小判 error。
回归：selfcheck 用例 pass: CSV-backed bar validates clean 的 artifacts 检查。

## F7 编辑已有图时破坏未授权部分

症状：为改一个标签重画整张图，其余文字/位置被悄悄改动；或直接改 SVG 里的
柱高数值造成图与数据脱节。
对策：`svg_edit.py` 只应用声明的最小操作（replace_text / set_attr /
remove），编辑后逐一比对**非目标文字节点**必须逐字保留，零命中操作报
error；数值层面的改动被禁止走 SVG 路径，必须回到数据驱动的渲染流程。
回归：selfcheck 用例 svg_edit 三个用例（保留性、零命中报错、内联 style 修补）。

## 能力边界声明

- 数值核验覆盖分隔符文本表与 xlsx；PDF 内表格靠逐字引文核验，不做版式级
  表格结构重建（这是与"文献数据提取"方向的分工边界）。
- 遮挡检测依赖 PNG 预览的人工/Agent 目检，未做像素级自动遮挡判定。
- 统计正确性（该用 SD 还是 SEM、检验方法是否恰当）不在本 Skill 范围。
