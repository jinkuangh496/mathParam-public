"""Build the offline Chinese handbook from reviewed chapters, live help, templates and local examples."""
from __future__ import annotations

import argparse
from collections import defaultdict
from html import escape, unescape
from pathlib import Path
import re
import sys

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = PROJECT / "docs/mathParam/manual"
SOIL = SOURCE.parent / "examples/constitutive"
OUTPUT = PROJECT / "resources/help/zh_CN/index.html"
MARKDOWN = OUTPUT.with_name("mathParam-建模速查.md")
sys.path.insert(0, str(PROJECT / "src"))

from mathparam import catalog, help_index, keyword_help, presentation_syntax as schema, snippet
from mathparam.context_help_options import OPTION_ALIASES, OPTION_TEXT


def read(name):
    return (SOURCE / name).read_text("utf-8").strip()


def code(source, kind="mp", label="", *, download="", test=""):
    attrs = f' data-file="{escape(download)}"' if download else ""
    if test:
        attrs += f' data-check="{test}"'
    return (f'<div class="sample"{attrs}><div class="sample-head"><span>{escape(label)}</span></div>'
            f'<pre><code class="language-{kind}">{escape(source, quote=False)}</code></pre></div>')


def verification_book(project):
    """Keep every observation, constraint, and reporting block of the two original fits."""
    from mathparam.language import book_blocks
    a, b = [source for _, source in book_blocks(project)[:2]]

    def adjust(source, title, patience, start=None):
        lines = source.strip().splitlines()
        lines[0] = f'question "{title}"'
        lines[1] = ("# 由 λ 分段复核得到的起点，八个参数仍全部放开。"
                    if start else "# 沿用示例原始起点。以达到预算为预期，查看当前最佳可行参数。")
        seen = set()
        controls = {"seed": "23", "patience": str(patience), "min_delta": "0"}
        for i, line in enumerate(lines):
            match = re.fullmatch(r"tune (seed|patience|min_delta) = .+", line)
            if match:
                key = match[1]
                lines[i] = f"tune {key} = {controls[key]}"
                seen.add(key)
            if start and line.startswith("real "):
                name = line.split()[1]
                lines[i], count = re.subn(r"(?<= start )\S+", str(start[name]), line, count=1)
                if count != 1:
                    raise ValueError(f"missing start for {name}")
                seen.add(name)
        if seen != set(controls).union(start or ()):
            raise ValueError("verify the CSUH-Sand declarations")
        return "\n".join(lines)

    guided = dict(crit=1.68, nu=0.28, kap=0.02, lam=0.088,
                  intercept=1.136, zref=0.765, chi=0.39, dilat=1.5)
    return "\n\n".join((
        adjust(a, "复核 A  人造 4CD · 未知剪切初始孔隙比 · 12 万 FE", 100000),
        adjust(b, "复核 B  长河坝 4CD + ISO · 原始起点 · 12 万 FE", 100000),
        adjust(b, "复核 B  长河坝 4CD + ISO · 分段分析后的八参数重估", 180, guided),
    )) + "\n"


def file_samples():
    # Present only the reviewed teaching implementation. No path to a user's files is needed.
    py = (SOIL / "soil.py").read_text("utf-8")
    project = (SOIL / "CSUH-Sand.mp").read_text("utf-8")
    question = unescape(re.search(r'<pre><code class="language-mp">(.*?)</code>', read("constitutive.html"), re.S)[1])
    embedded = question.replace('predict python simulate from "soil.py"',
                                'predict python simulate\n```\n' + py.rstrip("\n") + '\n```')
    return (("soil-embedded", "CSUH-教学-单文件.mp", "mp", embedded, "整题可粘贴，已内嵌 Python。运行前请审阅源码并确认。"),
            ("soil-module", "soil.py", "python", py, "外部模块，包含五个本构计算内核、预测入口和评分函数。"),
            ("soil-book", "CSUH-Sand.mp", "mp", project, "四道完整反演题，需将 soil.py 与代码本保存在同一目录。"),
            ("soil-verify", "CSUH-Sand-复核.mp", "mp", verification_book(project),
             "从原始起点长程复核 A、B 两题，再从分段分析起点重估 B。与 soil.py 放在同一目录，建议每次运行一题。"),
            ("soil-short", "CSUH-教学.mp", "mp", question, "第 4.12 节的 24 行合成观测题，需要同目录的 soil.py。"))


def resources():
    content = ['<section id="files"><h2>附录　配套源码和算例</h2>',
               '<p>只想立即试算，展开第一个文件并复制整段代码。想学习跨文件调试，分别保存 '
               '<a href="#soil-module">soil.py</a> 和 <a href="#soil-short">CSUH-教学.mp</a>。'
               '下载后先核对文件名和扩展名，再从“文件 → 打开”进入对应的 .mp。</p>']
    for key, name, kind, source, label in file_samples():
        content.append(f'<h3 id="{key}">{name}</h3><p>{label}</p><details class="asset">'
                       '<summary>阅读、复制或保存源码</summary>'
                       + code(source, kind, name, download=name, test="asset") + "</details>")
    return "\n".join((*content, "</section>"))


def field_reference():
    fields = (
        ("chart", schema._CHART_SCHEMA), ("series", schema._SERIES_SCHEMA),
        ("style", schema._STYLE_SCHEMA), ("historyPlot", schema._HISTORY_SCHEMA),
        ("curveReport", schema._CURVE_REPORT_SCHEMA), ("sensitivity", schema._SENSITIVITY_SCHEMA),
        *((catalog.OUTPUT_NAMES[k], v) for k, v in schema._OUTPUT_SCHEMAS.items()))
    output_notes = {
        "path": "只填目录。省略时保存到脚本所在目录，也可指定本地子目录或获准的绝对路径。运行时自动创建目录。",
        "onexists": "默认 error 报 E041 并保留原文件。number 在扩展名前加 _1、_2 等。overwrite 更新原文件，内容变化时备份旧版。",
        "scope": "默认 question 只归档本题。run 合并这次实际运行的题目。Excel 和 Word 收录范围内已生成的全部图形，保存时不启动分析。",
        "view": "默认 summary。重绘时用 observed_table 画观测点，用 trajectory_table 画实际记录的完整轨迹。aligned_table 是观测点预测值，residuals 为预测减观测。只能导出已有数据。",
        "table": "按声明顺序从 1 起的原表号。适用于原表观测值、观测点预测值、残差、完整预测轨迹、逐行观测与预测、所有表数据、误差与统计，以及 points、trajectory 诊断。",
        "width": "PNG 宽 155 至 8192 像素，默认 1200。总像素不得超过 1600 万。",
        "height": "PNG 高 85 至 8192 像素，默认 800。宽高只对 PNG 生效。",
        "selected": "仅 TSV。默认 false。true 只写选中点，选区为空会报错。",
        "what": "桌面 F9 复制图片、全部点或选中点，默认 image。",
        "panel": "从 1 开始的面板号。多次声明时沿用上一条选中的面板。",
        "mode": "普通图的点点、点线、线线、XY、残差五种模式。残差需要模型预测。",
        "xcolumn": "普通图的横坐标列，从 1 开始。0 代表行号，XY 对照模式下可用观测值。",
        "ycolumn": "普通图的纵坐标列，从 1 开始。0 表示按模型选择默认系列。",
        "xscale": "普通图横轴。自动、线性、自然对数或常用对数。对数轴只显示正值。",
        "yscale": "普通图纵轴。自定义图请在原图定义中配置坐标轴。",
        "legend": "允许拖动图例。自定义图原来设置 legend=none 时不能启用。",
        "grid": "显示或隐藏网格线。",
        "tool": "改变下一次鼠标左键拖动的工具。pan 平移，select 框选，zoom 框放大。",
        "actions": "按列表顺序执行，可重复。grid 和 legend 切换当前开关。back 或 forward 需要已有的视图记录。",
        "select": "在缩放、平移后框选。相对绘图区左下角的两个对角点，四个值都在 0 至 1 之间。",
        "zoom": "放大矩形，坐标约定与 select 相同。先缩放，再平移、选点，最后执行 actions。",
        "additive": "只与 select 同用。true 保留之前选中的点。默认 false 会换成新的选区。",
        "pan": "相对当前宽高的平移量，取值 −1 至 1，向右和向上为正。",
        "legendposition": "图例在可移动范围的位置。左上角为 [0,0]，右下角为 [1,1]。",
        "legendstart": "较长的图例从第几项开始显示，编号从 1 开始。reset_legend 同时重置位置和起点。",
    }
    names = {
        "directory": "双引号内的本地目录",
        "vector": "数字列表", "bool": "true / false（也可用 on / off，yes / no）", "finite": "有限实数",
        "string": "双引号字符串", "tablelist": "表名列表", "expression": "列名或两列之比",
        "posint": "正整数", "nonnegint": "非负整数", "positive": "正实数",
        "nonnegative": "非负实数", "color": '"#RRGGBB"', "colorlist": "颜色列表",
        "markerlist": "标记列表", "name": "名字", "namelist": "名字列表",
        "include": "all / active / used / fit / test / validation 或表名、表名列表",
        "metriclist": "[mre, r] 或其子集", "range": "例如 10%", "identifier": "标识符",
        "idlist": "列表，可选 ranking、individual、combined、sampleError"}
    label = {"run":"auto / manual", "center":"best", "metric":"mre / objective",
             "trajectory":"预测函数名，例如 simulate", "axis":"对齐坐标列名"}
    special = {
        ("historyPlot","x"):"generation / fe",
        ("historyPlot","y"):"bestObjective / objective"}
    options = ['<h3 id="fields">2.5　绘图、曲线和敏感性的配置字段</h3>',
               '<p>每个字段都写在对应方括号内，用等号赋值。以下列表同时给出位置和允许的值。'
               '例如 <code>style</code> 块里的 <code>predicted</code> 是线型，'
               '<code>series predicted(…)</code> 里则指预测数据。颜色值带双引号，避免把 # 当作注释。</p>']
    for kind, items in fields:
        aliases = {"style":schema._STYLE_ALIASES, "series":schema._SERIES_ALIASES,
                   "historyPlot":schema._HISTORY_ALIASES}.get(kind, {})
        options.append(f'<details class="field-group" id="fields-{kind.lower()}">'
                       f'<summary><code>{kind}</code><span>{len(items)} 个字段</span></summary>'
                       '<table><thead><tr><th>字段</th><th>取值</th><th>含义与限制</th></tr></thead><tbody>')
        groups = defaultdict(list)
        for name, (value_type, values) in items.items():
            syntax = " / ".join(sorted(values)) if values else label.get(name) or names[value_type]
            syntax = special.get((kind, name), syntax)
            key = OPTION_ALIASES.get(name)
            note = (OPTION_TEXT[key][0] if key else
                    "调用声明过的 Python 入口获取含辅助输出的轨迹。与 axis、outputs 配合，单独计入结果分析。")
            if kind.lower() in schema._OUTPUT_SCHEMAS:
                note = output_notes[name]
                if name == "actions":
                    syntax = "[zoom_in, zoom_out, back, forward, home, grid, legend, reset_legend, clear_selection]"
                elif value_type == "vector":
                    syntax = "[x1,y1,x2,y2]" if name in ("select", "zoom") else "[x,y]"
            if name == "samples":
                note = "默认 20，scipysobol 默认 256。SALib Morris 按轨迹计数，Sobol 按基础样本计数，局部方法按每个参数计数。取 2 至 100000，另受维度和分析预算限制。"
            names_here = ["onExists" if name == "onexists" else name, *(alias for alias, canonical in aliases.items() if canonical == name)]
            groups[(syntax, note)].append(" / ".join(names_here))
        for (syntax, note), fields_for_row in groups.items():
            tags = "<br>".join("<code>"+escape(text)+"</code>" for text in fields_for_row)
            options.append(f'<tr><td>{tags}</td><td>{escape(syntax)}</td><td>{escape(note)}</td></tr>')
        options.append("</tbody></table></details>")
    return "\n".join(options)


def snippets():
    choices = snippet.catalog("zh_CN")
    out = ['<h3 id="patterns">2.6　可以插入的常用代码块</h3>',
           f'<p>下列 {len(choices)} 种补全直接来自编辑器。在空行打完提示词，按方向键选择，按 Tab 接受。'
           '提示词只用于触发建议，例如 <code>predict soil</code>，最终插入的是展开后的真实声明。'
           '标为“片段”的代码需放到相应的题里，换掉列名、表名、变量名和路径。'
           '空题可插入独立示例。在已有语句的题目中，given、fit 等会优先插入对应语句，避免重复加入整题。已存在表头时，chart 和 series 会尽量套用表名和列名，请确认选中了所需的列。'
           '在图内输入 series，在顶层输入 show 可选择求导、积分或区间求根示例。</p>']
    for item in choices:
        label = {"predict_soil":"需要同目录 soil.py，已附一张 CD 教学表，512 FE 仅供短试算",
                 "predict_inline":"独立示例，含 Python", "fit":"独立示例", "series":"仅在 chart 块内使用"}.get(
                     item.id, "独立示例" if item.id in snippet._REFERENCE else "声明或语句片段")
        out.append(f'<details class="pattern" id="pattern-{item.id}"><summary>'
                   f'<code>{escape(item.trigger)}</code><span>{escape(item.title)}</span></summary>'
                   f'<p>{escape(item.summary)}</p>{code(item.text,label=label,test="snippet")}</details>')
    return "\n".join(out)


def _syntax(name, sample, group):
    if group or sample.casefold().startswith(name.casefold()+" "):
        return sample
    if name in ("mp","mp.curve","loss python"):
        return sample
    return {
        "series": 'series observed("CD_1", axial, q) [ marker = square ]',
        "python": 'predict python signal from "signal.py"',
        "from": 'predict python signal from "soil.py"  /  table (x,y) from (xs,ys)',
        "align": "fit y = signal() align x linear",
        "linear": "align x linear", "nearest": "align x nearest", "previous":"align x previous",
        "pchip":"align x pchip", "exact":"align x exact",
        "calibration":"toolbox calibration(1)",
        "integer":"integer k in [-3,3]", "group":"group real k by g",
        "as":"given xs as [1,2]", "at":"show derivative(u^2,u) at u=3",
        "mask_response":"missing mask_response", "drop_row":"missing drop_row",
        "pi":"show pi", "rows":'table (x,y) rows [2,3] [ … ]',
        **{n:"tune "+n+" "+catalog.FORMS.get(n,"= round") for n in
           ("max_fe","fast_fit","fast_refine","max_rhs","max_analysis","seed","patience","min_delta","eq_atol","eq_rtol","target","rounding")},
        **{n:"loss "+n.lower() for n in ("MAE","MSE","SSE","RMSE","range_sse","std_sse","rms_sse")},
    }.get(name, name+" "+sample if sample.casefold()!=name.casefold() else name)


def word_reference():
    keyword_help.verify_help()
    chapters = (("words","语句、常量和选项"), ("functions","数学函数与统计函数"),
                ("methods","算法选择"), ("operators","运算符与标点"))
    out = []
    covered = set()
    for group, ((anchor, title), entries) in enumerate(zip(chapters, help_index.all_index_rows("zh_CN"), strict=True)):
        out.append(f'<h3 id="{anchor}">2.{group+7}　{title}（{len(entries)}）</h3>')
        if group == 0:
            out.append('<p>先看每个词的常见写法，再展开读限制和完整例子。检索词包含中文解释、同义拼法和内部计划名称，'
                       '并非每个检索词都能替换脚本。请按示例中的语法输入。'
                       '需要外部表时，在同一目录准备表头为 x、y 的 data.csv，或把相同的两列放在 data.xlsx 的 Sheet1 工作表中，按实际行数调整 range。</p>')
        if group == 2:
            out.append('<p><b>先辨任务再选算法。</b>默认省略 using，由程序在检查时规划。'
                       '<code>using mpde</code> 中 mp 指 mathParam，DE 是差分进化。'
                       '它采用自适应变异、分尺度搜索、停滞重启和局部精修。'
                       '与同样支持开放参数域的其他算法区分时，名称强调算法家族。'
                       '计划显示 <code>mathparam.mpde</code>。不要把计划名称当作 using 后面的短名。'
                       '模型可写 <code>tune max_fe = 4096</code> 调低上限。MPDE 的 400 万是上限，不能据此推断运行一定耗尽预算。</p>')
        links, articles = [], []
        for i,(name, syntax, summary) in enumerate(entries):
            term = keyword_help.lookup(name)
            if term is None:
                raise ValueError(f"Missing lookup for {name}")
            covered.add(term.key)
            slug = re.sub("[^a-z0-9_.-]+", "-", name.casefold()).strip("-") if group != 3 else str(i+1)
            key = anchor+"-"+slug
            links.append(f'<a href="#{key}">{escape(name)}</a>')
            syntax = _syntax(name, syntax, group)
            aliases = [a for a in term.aliases if a.casefold()!=name.casefold()]
            alias_html = ('<p class="aliases">检索词　'+"　".join(map(escape,aliases))+'</p>') if aliases else ""
            details = "".join(f'<li>{escape(line.lstrip("• "))}</li>' for line in term.description.splitlines() if line.strip("• "))
            if term.key in ("tune", "fast_fit", "max_fe", "fitrows", "fitwhere"):
                details += '<li><a href="#grammar-fast-fit">快速拟合的抽样、预算与局部精修示例</a></li>'
            if term.key in ("tune", "fast_fit", "fast_refine"):
                details += '<li><a href="#grammar-fast-refine">选择局部精修或继承种群</a></li>'
            if term.key in ("table", "tablefile", "range", "detect", "fitrows", "fitwhere", "savetable"):
                details += '<li><a href="#grammar-fit-selection">动态区域、分响应选行与拟合和验证统计</a></li>'
            elif term.key in ("mp", "predict", "loss", "loss python"):
                details += '<li><a href="#grammar-fit-mask">用 t.fit_mask 核对自定义评分的输入顺序</a></li>'
            tag = "model"
            label = "模型示例"
            if "tablefile " in term.example:
                label = ("列名已写在 tablefile 后面，data.csv 从第一行起只放数值" if "tablefile (" in term.example
                         else "外部表格示例，先准备有 x、y 表头的 CSV 或 XLSX")
                tag = "file"
            elif name in ("input","note"):
                label, tag = "占位或说明页，无求解结果", "page"
            elif "```" in term.example:
                label,tag = "含 Python。审阅源码后再授权。","python"
            articles.append(
                f'<details class="term" id="{key}" data-term="{escape(name)}"><summary>'
                f'<code>{escape(name)}</code><span>{escape(summary)}</span></summary>'
                f'<div class="entry"><p class="syntax"><code>{escape(syntax)}</code></p>'
                f'{alias_html}<ul>{details}</ul>{code(term.example, label=label, test=tag)}</div></details>')
        out.extend(('<div class="chips">'+''.join(links)+'</div>',*articles))
    missing = set(keyword_help.ENTRIES)-covered
    if missing:
        raise ValueError(f"Missing help entries: {sorted(missing)}")
    return "\n".join(out)


def contents(chapters):
    items = []
    for i, (key, title, fragment) in enumerate(chapters):
        links = []
        for anchor, heading in re.findall('<h3 id="([^"]+)">(.*?)</h3>', fragment):
            links.append(f'<a href="#{anchor}">{heading}</a>')
        num = f"{i+1:02d}" if i < 4 else "附"
        items.append(f'<div class="toc-set"><a class="chapter" href="#{key}"><span>{num}</span>{title}</a>'
                     f'<div class="sub">{"".join(links)}</div></div>')
    return "\n".join(items)


def model_reference():
    """Plain Markdown for retrieval, including syntax and short self-contained examples."""
    out=[read("model-guide.md")]
    for group, (title, entries) in enumerate(zip(("语句、常量和选项","函数","方法","符号"),
                                          help_index.all_index_rows("zh_CN"),strict=True)):
        out.extend(("",f"## {title}",""))
        for name,syntax,description in entries:
            syntax = _syntax(name, syntax, group)
            out.append(f"- `{name}`　{description}　`{syntax}`")
    out.extend(("", "## 五道可运行示例", ""))
    for doc in ("start.html","reference.html"):
        for code_text in re.findall('<pre><code class="language-mp">(.*?)</code>',read(doc),re.S):
            if "```" not in code_text:
                out.extend(("```text",unescape(code_text),"```",""))
    return "\n".join(out).rstrip()+"\n"


def build():
    reference = (read("reference.html").replace("<!-- OPTIONS -->", field_reference())
                 .replace("<!-- WORDS -->", word_reference()).replace("<!-- SNIPPETS -->", snippets()))
    soil = (read("constitutive.html").replace("../examples/constitutive/soil.py","#soil-module")
            .replace("../examples/constitutive/CSUH-Sand.mp","#soil-book")
            .replace('<code>CSUH-Sand-复核.mp</code>', '<a href="#soil-verify">CSUH-Sand-复核.mp</a>'))
    soil = soil.replace(
        '<p>下面是一道完整的 CSUH-Sand 标定题。',
        '<aside>新手可先复制<a href="#soil-embedded">单文件教学版</a>到空代码本。'
        '学会调试后再用下面的外部文件版。</aside><p>下面是一道完整的 CSUH-Sand 标定题。')
    chapters = [("start","从零开始",read("start.html")), ("reference","关键字与用法",reference),
                ("grammar","语法与竞赛",read("grammar.html")), ("soil","本构模型标定",soil),
                ("files","配套源码",resources())]
    result = read("shell.html").replace("<!-- REFERENCE -->",escape(model_reference(),quote=False))
    for marker, value in [("STYLE",read("manual.css")),("TOC",contents(chapters)),
                          ("CHAPTERS","\n".join(c[2] for c in chapters)),("SCRIPT",read("manual.js"))]:
        result = result.replace("<!-- "+marker+" -->",value)
    return result+"\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    html = build()
    if args.check:
        if (not OUTPUT.exists() or OUTPUT.read_text("utf-8") != html or
                not MARKDOWN.exists() or MARKDOWN.read_text("utf-8") != model_reference()):
            raise SystemExit("Please regenerate the offline Chinese help.")
    else:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(html,encoding="utf-8",newline="\n")
        MARKDOWN.write_text(model_reference(),encoding="utf-8",newline="\n")
    print(f"{OUTPUT.relative_to(PROJECT)} · {len(html)} chars · {html.count('data-term=')} entries")


if __name__ == "__main__":
    main()
