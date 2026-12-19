"""Short, original mathParam examples and lookup spellings. Never execute a snippet here."""
from types import MappingProxyType

from . import math_functions_help as math_help
from . import mp_guide
from .catalog import OUTPUT_ZH
from .keyword_help_advanced import OPEN_FIT
from .language._lex import FUNCTION_OPS, LOOP_ALIASES

_LINE = "fit y = a*x + b\ntable (x,y) [\n  0 1\n  1 3\n  2 5\n]"
_MIN = "real x in [-3,3]\nminimize (x-1)^2"
_SOLVE = "real x start 1\nsolve x^2 = 2"
_ODE = "timeline t = 0..2 step 0.1\nflow q' = -q\ninitial q(0) = 4"
_OBSERVE = ("real k start 0.5\ntimeline t = 0..2 step 0.1\nflow q' = -k*q\ninitial q(0) = 4\n"
            "observe q\ntable (t,q) [\n  0 4\n  1 2.5\n  2 1.5\n]")
_TWO = ('fit y = a*x\ntable "first" (x,y) [\n  1 2\n  2 4\n]\n'
        'table "second" (x,y) [\n  1 2.1\n  2 4.2\n]')
_RESULT_BASE = ('question "CD curves"\n'
                'real a, b in [0, 5] start 1\n'
                'fit q = a*axial + b\n'
                'table "CD_1" (axial, q, p) [\n  0 1 2\n  1 3 3\n  2 5 4\n]\n'
                'table "CD_2" (axial, q, p) [\n  0 2 2\n  1 4 3\n  2 6 4\n]')
_RESULT_STYLE_BLOCK = ('style "Triaxial" [\n'
                       '  colors = ["#C00000", "#0070C0"]\n'
                       '  markers = [square, circle]\n'
                       '  observed = dotted\n  predicted = solid\n'
                       '  aligned = dashed\n  residual = dotted\n'
                       '  markerSize = 3\n  markerFill = none\n  lineWidth = 0.75\n'
                       '  observedWidth = 1\n  predictedWidth = 0.75\n'
                       '  observedColor = "#C00000"\n  predictedColor = "#0070C0"\n'
                       '  alignedColor = "#0070C0"\n  residualColor = "#7F7F7F"\n'
                       '  label = "{p0} kPa"\n  observedLabel = "Observed"\n'
                       '  predictedLabel = "Predicted"\n  smooth = on\n]')
_RESULT_CHART = (_RESULT_BASE + '\n' + _RESULT_STYLE_BLOCK + '\n'
                 'chart "Triaxial curves" [\n'
                 '  tables = ["CD_1", "CD_2"]\n  x = axial\n  y = q / p\n'
                 '  style = "Triaxial"\n  label = "{p0} kPa"\n'
                 '  legend = right\n  grid = on\n  xscale = linear\n  yscale = linear\n'
                 '  xreverse = off\n  yreverse = off\n  xmin = 0\n  xmax = 2\n'
                 '  xlabel = "Axial strain"\n  ylabel = "Stress ratio"\n]')
_RESULT_SERIES = (_RESULT_BASE + '\n' + _RESULT_STYLE_BLOCK + '\n'
                  'chart "Series curves" [\n'
                  '  style = "Triaxial"\n  legend = top\n  grid = on\n'
                  '  xlabel = "Axial strain"\n  ylabel = "Deviator stress"\n'
                  '  series observed("CD_1", axial, q) [\n'
                  '    label = "CD_1 observed"\n    color = "#C00000"\n'
                  '    marker = square\n    fill = none\n    size = 3\n'
                  '    line = dotted\n    width = 0.75\n    smooth = off\n  ]\n'
                  '  series predicted("CD_2", axial, q) [\n'
                  '    label = "CD_2 predicted"\n    color = "#0070C0"\n'
                  '    marker = circle\n    fill = solid\n    size = 3\n'
                  '    line = solid\n    width = 0.75\n    smooth = on\n  ]\n]')
_RESULT_STYLE = (_RESULT_BASE + '\n' + _RESULT_STYLE_BLOCK + '\n'
                 'chart "Styled curves" [\n'
                 '  tables = ["CD_1", "CD_2"]\n  x = axial\n  y = q\n'
                 '  style = "Triaxial"\n]')
_RESULT_CURVE_REPORT = (_RESULT_BASE + '\n' + _RESULT_STYLE_BLOCK + '\n'
                        'chart "Curves" [\n'
                        '  tables = ["CD_1", "CD_2"]\n  x = axial\n  y = q\n'
                        '  style = "Triaxial"\n]\n'
                        'curveReport "Curve evaluation" [\n'
                        '  metrics = [mre, r]\n  include = all\n  excelReference = true\n]')
_RESULT_HISTORY = ('question "Optimization history"\n'
                   'real x in [0, 5] start 1\n'
                   'minimize (x-2)^2\n'
                   'using mpde\n'
                   'tune max_fe = 2048\n'
                   'historyPlot "Best objective" [\n'
                   '  x = generation\n  y = bestObjective\n'
                   '  legend = none\n  grid = on\n'
                   '  xlabel = "Generation"\n  ylabel = "Best objective"\n]')
_OUTPUT_FIT = "real a, b in [0,5] start 1\n" + _LINE + "\n"
_OUTPUT = {
    "plotview": (
        "plotView [\n"
        "  panel=1 mode=point_line xcolumn=1 ycolumn=2\n"
        "  xscale=linear yscale=linear legend=true grid=true\n"
        "  tool=zoom actions=[zoom_in,back,forward]\n"
        "  select=[0,0,1,1] pan=[0.1,0]\n"
        "]\n"
        "plotView [tool=select]  # Switch tools on the same plot"
    ),
    "saveresult": 'saveResult "result.xlsx" [scope=question path="results" onExists=number]\n'
                  '# saveResult "report.docx" [scope=run path="results/reports" onExists=error]',
    "saveplot": 'savePlot "plot.png" [width=1200 height=800 path="results" onExists=number]\n'
                '# savePlot "points.tsv" [selected=true path="results/data" onExists=error]',
    "savetable": 'saveTable "fit.csv" [view=output_fit_rows table=1 path="results" onExists=number]\n'
                 '# saveTable "summary.tsv"',
    "copyplot": 'copyPlot [what=image]  # Press F9 on this line after running the fit',
}
_RESULT_SENSITIVITY = ('question "Parameter sensitivity"\n'
                       'real a, b in [0, 5] start 1\n'
                       'fit q = a*axial + b\n'
                       'table "CD_1" (axial, q) [\n  0 1\n  1 3\n  2 5\n]\n'
                       'sensitivity "Parameter sensitivity" [\n'
                       '  method = css\n  range = 10%\n  samples = 20\n'
                       '  sampling = continuous\n  metric = mre\n  penalty = false\n'
                       '  run = manual\n  plots = [ranking, individual, combined, sampleError]\n]')
_EXTERNAL = 'fit y = a*x + b\ntablefile "data.xlsx" sheet "Sheet1" range "A1:B10"'
_POLISH = (
    "real x, y in [-5,5] start 0  # Set bounds and a common starting value\n"
    "minimize (x-2)^2 + (y+1)^2  # The minimum is zero at x=2 and y=-1\n"
    "using jso  # Search globally before local refinement\n"
    "tune seed = 23  # Keep the random sequence reproducible\n"
    "tune max_fe = 4096  # Share the budget between search and refinement\n"
    "tune polish = on  # Default for global search, change on to off to skip final refinement"
)
_FAST_FIT = (
    "real k in [0,5] start 1  # Estimate the slope\n"
    "fit y = k*x  # Fit a line through the origin\n"
    "table (x,y) fitRows [1:6] [  # Only the first six points may enter any stage\n"
    "  1 2  # First eligible point, used throughout\n"
    "  2 4  # Used in the full fit\n"
    "  3 6  # Used in the full fit\n"
    "  4 8  # Used in the full fit\n"
    "  5 10  # Used in the full fit\n"
    "  6 12  # Sixth eligible point, used throughout\n"
    "  7 15  # Validation only, predicted value 14\n"
    "]  # Expected slope 2\n"
    "tune max_fe = 4096  # One limit for sampling and full-data search\n"
    "tune fast_fit = 5  # Default hybrid mode samples points 1 and 6, then uses all six eligible points"
)
_FAST_REFINE = (
    "real a, b in [0,5] start 1  # Estimate slope and intercept\n"
    "fit y = a*x + b  # Expect a=2 and b=1\n"
    "table (x,y) fitRows [1:6] [  # Allow six points for fitting\n"
    "  0 1  # First sampled point\n"
    "  1 3  # Included when the population is rescored\n"
    "  2 5  # Full fit only\n"
    "  3 7  # Full fit only\n"
    "  4 9  # Full fit only\n"
    "  5 11  # Second sampled point\n"
    "  6 14  # Validation only, expected prediction 13\n"
    "]  # Keep the original row order\n"
    "tune seed = 23  # Repeat the same random sequence\n"
    "tune max_fe = 4096  # Share one budget across all stages\n"
    "tune fast_fit = 5  # First fit eligible points 1 and 6\n"
    "# tune fast_refine = hybrid  # Replace the next line to add local refinement after the full population search\n"
    "tune fast_refine = population  # Rescore and rank the inherited population on all six points"
)
_SELECT_ROWS = (
    "fit y = a*x + b  # Fit a line to rows 1 and 3\n"
    "table (x,y) fitRows [1:5:2] fitWhere (x <= 2) [  # Keep the full series for prediction\n"
    "  0 1  # Fit\n"
    "  1 4  # Skipped by the stride\n"
    "  2 5  # Fit\n"
    "  3 7  # Skipped by the stride\n"
    "  4 8  # Outside the x interval\n"
    "]  # Predict 1, 3, 5, 7, 9"
)
_MISSING = "fit y = a*x\nfit z = b*x\ntable (x,y,z) [\n  1,2,3\n  2,,6\n  3,6,9\n]"
_TOOL = "toolbox calibration(1)\nshow drift_reading(10,2,1.1,0.3,-0.1)"
_FIT_GRID = "real a\nwhole n in [1,4]\nfit y = a*x^n\ntable (x,y) [\n  1 2\n  2 8\n  3 18\n]"
_WEIGHT = "fit y = a*x weight w\ntable (x,y,w) [\n  1 2 1\n  2 5 2\n]"
_DERIVATIVE = "show derivative(x^3, x) at x=2"
_EACH = "show total(i^2 each i in 1..4)"
_ORDERING = "permutation p of [2,5,9]\nminimize p[1]+2*p[2]+3*p[3]"
_BATCH = ("paramNames as [p1, p2]\nreal paramUpper as [5, 5]\n"
          "real paramLower as [-5, -5]\nreal paramStart as [0, 0]\nminimize p1^2 + p2^2")
_BATCH_INITIAL = ("paramNames as [p1, p2]\nreal paramUpper as [5, 5]\n"
                  "real paramLower as [-5, -5]\nwhole paramInitial as [0, 0]\nminimize p1^2 + p2^2")
_BATCH_DECIMALS = (_BATCH.replace("minimize", "whole paramDecimals as [8, 8]\nminimize"))
_PY_LINE = ("predict python line\n```\n"
            "def line(x, a, b):\n"
            "    return [a*v + b for v in x]\n"
            "```\n"
            "real a, b in [-5, 5] start 0\n"
            "fit y = line(x, a, b)\n"
            "table (x, y) [\n"
            "  0 1\n"
            "  1 3\n"
            "]")


def _curve_example(method, exact=False):
    rows = "  0.25 0.0625\n  0.75 0.5625" if exact else "  0.125 0.015625\n  0.750 0.5625"
    return ("predict python curve\n```\n"
            "def curve(x, a):\n"
            "    axis = [0.25*i for i in range(5)]\n"
            "    return {\"axis\": axis, \"values\": {\"y\": [a*v*v for v in axis]}}\n"
            "```\n"
            "real a in [0, 5] start 1\n"
            "fit y = curve(x, a) align x " + method + "\n"
            "table (x, y) [\n" + rows + "\n]")


_ALIGNED_LINEAR = _curve_example("linear")
_ON_ROWS = ("predict python line\n```\n"
            "def line(x, a, b):\n"
            "    return [a*v + b for v in x]\n"
            "```\n"
            "real a, b in [-5, 5] start 0\n"
            "fit y = line(x, a, b) on table[\"Short\"][1:2]\n"
            "table \"Short\" (x, y) [\n"
            "  0   1\n"
            "  1   3\n"
            "  2 100\n"
            "]")

# The first spelling is always the script key. Chinese names also support conceptual searches.
_STATEMENTS = {
    "question": ('question "Line"\n' + _LINE, "问题", "model", "模型"),
    "real": ("real x in [0,10] start 1\nminimize (x-3)^2", "实数"),
    "whole": ("whole n in [0,5]\nmaximize 3*n\nrequire 2*n <= 7", "整数"),
    "integer": ("integer k in [-3,3] start 0\nminimize (k-1)^2", "带符号整数"),
    "binary": ("binary a,b\nmaximize 2*a+b\nrequire a+b <= 1", "二元", "二进制"),
    "choice": ("choice x in [1,4,9]\nminimize (x-5)^2", "候选"),
    "permutation": (_ORDERING, "排列"),
    "given": ("given c = 2\nshow c^3", "已知"),
    "let": ("real x\nlet z = x-3\nminimize z^2", "定义"),
    "fit": (_LINE, "拟合"),
    "predict": (_PY_LINE, "预测入口", "预测", "外部预测"),
    "align": (_ALIGNED_LINEAR, "对齐"),
    "with": (mp_guide.INLINE, "工况", "条件"),
    "on": (_ON_ROWS, "选表", "范围选择"),
    "minimize": (_MIN, "最小化"),
    "maximize": ("real x in [-2,2]\nmaximize 4-x^2", "最大化"),
    "solve": (_SOLVE, "求解"),
    "require": ("real x,y\nminimize x^2+y^2\nrequire x+y >= 2", "约束"),
    "param require": ("real p1, p2 in [-5, 5]\nparam require p1 + p2 <= 4\nminimize (p1-3)^2 + (p2-3)^2",
                      "参数域约束", "参数 约束", "param"),
    "show": ("show sqrt(9) + 2^3", "显示"),
    "table": (_LINE, "表格", "数表"),
    "tablefile": ('fit y = a*x + b\ntablefile "data.csv"', "文件表"),
    "timeline": (_ODE, "时轴"),
    "flow": (_ODE, "微分"),
    "initial": (_ODE, "初态"),
    "boundary": ("timeline t = 0..1 step 0.1\nflow q'' = -q\nboundary q(0)=1\nboundary q(1)=0", "边界"),
    "observe": (_OBSERVE, "观测"),
    "using": (_MIN+"\nusing powell", "选用"),
    "tune": (_MIN+"\ntune max_fe = 256", "设置"),
    "chain": (_MIN+"\nchain de(96,17), powell(256,9)", "串联"),
    "toolbox": (_TOOL, "工具箱"),
    "sweep": ("sweep k in [1,2,3]\nshow k^2", "扫描"),
    "missing": ("missing mask_response\n"+_MISSING, "缺测"),
    "readout": (_LINE+"\nreadout atFive = 5*a+b", "读出"),
    "input": ('question "Fill the table"\ninput "Enter observations"', "待补"),
    "note": ('question "Notes"\nnote "Read the table headings"', "说明"),
    "loss": (mp_guide.CUSTOM, "损失"),
    "error": (_LINE+"\nerror = rmse", "误差"),
    "groupplot": (_TWO+"\ngroupPlot(1,2)", "分表图"),
    "slotplot": (_TWO+"\nslotPlot(1,2)", "跨表图"),
    "chart": (_RESULT_CHART, "图表"),
    "series": (_RESULT_SERIES, "系列"),
    "style": (_RESULT_STYLE, "图样"),
    "curvereport": (_RESULT_CURVE_REPORT, "曲线评价"),
    "historyplot": (_RESULT_HISTORY, "优化过程图"),
    **{key: (_OUTPUT_FIT + code, OUTPUT_ZH[key]) for key, code in _OUTPUT.items()},
    "sensitivity": (_RESULT_SENSITIVITY, "参数敏感性"),
}
_OPTIONS = {
    "in": ("real x,y in [-4,4]\nminimize (x-7)^2 + (y+6)^2", "在"),
    "of": (_ORDERING, "取自"),
    "at": (_DERIVATIVE, "取点"),
    "each": (math_help.ROW_CAP,),
    "start": (_SOLVE, "初猜"),
    "search": ("real x,y search [-4,4]\nminimize (x-7)^2 + (y+6)^2", "起始区间"),
    "row": ("row real a\nfit y=a*x\ntable (x,y) [\n  1 2\n  2 7\n]", "逐行"),
    "group": ("group real a by g\nfit y=a*x\ntable (g,x,y) [\n  1 1 2\n  2 1 4\n  1 2 4\n]", "分组"),
    "weight": (_WEIGHT, "权重"),
    "from": ("given xs=[1,2,3]\ngiven ys=[2,4,6]\nfit y=a*x\ntable (x,y) from (xs,ys)", "来自"),
    "sheet": (_EXTERNAL, "工作表"),
    "range": (_EXTERNAL, "区域"),
    "detect": ('fit y = a*x + b  # Use x and y from the header\n'
               'tablefile "data.csv" range "A1:B" detect block  # Stop at the first empty row in A:B', "探测"),
    "fitrows": (_SELECT_ROWS, "拟合行"),
    "fitwhere": (_SELECT_ROWS, "拟合条件"),
    "name": ('fit y = a*x\ntablefile (x,y) "data.csv" name "Trial A"', "名称"),
    "source": ('fit y=a*x\ntable (x,y) source "data.csv" [\n  1 2\n  2 4\n]', "来源"),
    "rows": ("fit y=a*x\ntable (x,y) rows [2,4] [\n  1 2\n  2 4\n]", "行号"),
    "step": (_ODE, "步长"),
    "seed": (_MIN+"\nusing de\ntune seed = 17", "种子"),
    "eq_atol": ("real x in [0,2]\nsolve x^2 = 2\ntune eq_atol = 1e-8\ntune eq_rtol = 0", "等式绝对容差"),
    "eq_rtol": ("real x in [0,1000]\nsolve x = 500\ntune eq_atol = 0\ntune eq_rtol = 1e-9", "等式相对容差"),
    "min_delta": (_MIN+"\nusing jso\ntune patience = 100\ntune min_delta = 1e-9", "最小改进量"),
    "patience": (mp_guide.PATIENCE, "停滞轮数"),
    "target": (_MIN+"\nusing mpde\ntune target = 1e-8", "目标阈值"),
    "rounding": ("real x in [-5, 5] start 0 decimals 2\ntune rounding = trunc\nminimize (x-1.27)^2", "舍入模式"),
    "max_fe": (_MIN+"\ntune max_fe = 512", "求值上限", "fe"),
    "fast_fit": (_FAST_FIT, "快速拟合", "fastFit"),
    "fast_refine": (_FAST_REFINE, "精修方式", "fastRefine"),
    "polish": (_POLISH, "局部精修"),
    "max_rhs": (_ODE+"\ntune max_rhs = 10000", "右端上限"),
    "max_analysis": ("show integral(t^2, t in 0..2)\ntune max_analysis = 2000", "分析上限"),
    "mask_response": ("missing mask_response\n"+_MISSING, "屏蔽响应", "忽略缺失响应"),
    "drop_row": ("missing drop_row\n"+_MISSING, "丢弃整行", "删除缺失行"),
    "calibration": (_TOOL, "漂移校准"),
    "as": ("given c as 2\nshow c^3", "绑定", "作为"),
    "decimals": ("real x in [-5, 5] start 0 decimals 8\nminimize (x-1.25)^2", "小数位数"),
    "paramNames": (_BATCH, "参数名列表"),
    "paramUpper": (_BATCH, "参数上限数组"),
    "paramLower": (_BATCH, "参数下限数组"),
    "paramStart": (_BATCH, "参数初值数组"),
    "paramInitial": (_BATCH_INITIAL, "参数初值别名"),
    "paramDecimals": (_BATCH_DECIMALS, "小数位数组"),
    "python": (mp_guide.LINE, "Python"),
    "mp": (mp_guide.INLINE, "import mp", "mp.current", "mp.table", "mp.params",
           "mp.given", "mp.derived", "mp.meta", "mp.obs", "mp.names", "mp.grid"),
    "mp.curve": (mp_guide.CUSTOM,),
    "loss python": (mp_guide.CUSTOM, "自定义损失", "loss python score"),
    "linear": (_ALIGNED_LINEAR, "线性", "线性插值"),
    "pchip": (_curve_example("pchip"), "保形三次", "保形插值"),
    "nearest": (_curve_example("nearest"), "最近邻"),
    "previous": (_curve_example("previous"), "前值保持", "阶梯保持"),
    "exact": (_curve_example("exact", exact=True), "仅命中", "节点命中"),
}
_OPTIONS["by"] = (_OPTIONS["group"][0], "按")
_LOSSES = {
    "sse": "平方和", "mse": "均方误差", "rmse": "均方根误差", "mae": "平均绝对误差",
    "std_sse": "标准差平方和", "range_sse": "极差平方和", "rms_sse": "均方根平方和",
}
_FUNCTIONS = {
    "sin": ("sin(pi/2)", "正弦"), "cos": ("cos(pi)", "余弦"), "tan": ("tan(pi/4)", "正切"),
    "asin": ("asin(0.5)", "反正弦"), "acos": ("acos(0)", "反余弦"),
    "atan": ("atan(1)", "反正切"), "atan2": ("atan2(1,-1)", "四象限反正切"),
    "sinh": ("sinh(1)", "双曲正弦"), "cosh": ("cosh(0)", "双曲余弦"), "tanh": ("tanh(1)", "双曲正切"),
    "exp": ("exp(1)", "指数"), "log": ("log(exp(2))", "自然对数", "对数"),
    "log10": ("log10(100)", "常用对数"), "sqrt": ("sqrt(25)", "√", "平方根"),
    "abs": ("abs(-5)", "绝对值"),
    "floor": ("floor(-1.2)", "向下取整"), "ceil": ("ceil(1.2)", "向上取整"),
    "round": ("round(2.5)", "取整", "舍入"), "trunc": ("trunc(-2.8)", "截断"),
    "sign": ("sign(-5)", "符号函数"), "mod": ("mod(17,5)", "余数", "取模"),
    "iflt": ("iflt(2,3,10,20)", "条件选择"),
    "erf": ("erf(1)", "误差函数"), "gamma": ("gamma(5)", "伽马函数"),
    "gammaincc": ("gammaincc(2,1)", "正则化上不完全伽马函数"),
    "lambertw": ("lambertw(1)", "朗伯函数"), "expi": ("expi(-1)", "指数积分"),
    "product": ("product([2,3,4])", "连乘"),
    "norm": ("norm([3,4])", "范数"),
    "dot": ("dot([1,2],[3,4])", "点积"), "transpose": ("transpose([[1,2],[3,4]])", "转置"),
    "pick": ("pick([3,5,8],2)", "取元素"),
    "pair": ("pair(3,4)", "复数"), "repart": ("repart(pair(3,4))", "实部"),
    "impart": ("impart(pair(3,4))", "虚部"), "conj": ("conj(pair(3,4))", "共轭"),
    "rootof": ("rootof(u^2-2, u in 0..2)", "区间求根"),
    "integral": ("integral(t^2, t in 0..3)", "积分", "定积分"),
}
_FUNCTIONS = {key: ("show "+value, *aliases) for key,(value,*aliases) in _FUNCTIONS.items()}
_FUNCTIONS.update({
    **{name: (math_help.ARRAY + "\nshow " + expr,) for name, expr in math_help.TRIALS.items()},
    "sumproduct": (math_help.ASSIGNMENT,),
    "any": (math_help.LOOP,),
    "if": (math_help.LAZY,),
    "distinct": ("choice x[1..3] in [1,2,3]\nminimize x[1]\nrequire distinct(x)", "互异"),
    "same_bag": ("choice p[1..3] in [1,2]\nminimize p[1]\nrequire same_bag(p,[1,1,2])", "同多重集"),
    "derivative": (_DERIVATIVE, "导数", "求导"),
    "rateof": ("timeline t=0..2 step 0.5\nflow x'=2-rateof(x)\ninitial x(0)=0", "变化率"),
    "sample_at": ("real a start 1\ntimeline t=0..2 step 0.5\nflow x'=a\ninitial x(0)=0\n"
                  "require sample_at(x,0.75)=1.5\nusing root_once", "时刻取值"),
    "drift_reading": (_TOOL, "漂移读数"),
})
_METHODS = {
    "auto": (_MIN, "自动选择"),
    "trf": (_LINE, "信赖域反射"),
    "trf_scaled": (_LINE, "尺度自适应拟合"),
    "slsqp": ("real x,y\nminimize x^2+y^2\nrequire x+y>=1", "序列二次规划"),
    "roots": (_SOLVE, "多起点求根"),
    "root_once": (_SOLVE, "单起点求根"),
    "grid": ("whole x in [0,4]\nminimize (x-2)^2", "网格穷举"),
    "profile": (_FIT_GRID, "分组枚举拟合"),
    "mixed": ("real a\nwhole n,m in [1,400]\nfit y = a*x+n+m*x^2\ntable (x,y) [\n  1 3\n  2 8\n  3 15\n]", "混合拟合"),
    "mixed_de": ("real x in [0,5]\nwhole n in [0,4]\nminimize (x-2)^2+(n-3)^2\nrequire x+n<=4", "混合差分进化"),
    "milp": ("whole n in [0,8]\nmaximize 5*n\nrequire 3*n <= 14", "混合整数线性规划"),
    "lattice": ("whole x in [0,5]\nminimize (x-2)^2", "离散搜索"),
    "oscillatory": ("real x in [0,10]\nminimize x^2-3*sin(20*x^2)", "振荡搜索"),
    "de": (_MIN, "差分进化"),
    "annealing": (_MIN, "双重退火"),
    "direct_search": (_MIN, "区域划分"),
    "powell": (_MIN, "方向搜索"),
    "nelder_mead": (_MIN, "单纯形搜索"),
    "lbfgsb": (_MIN, "有限内存拟牛顿"),
    "scout": (_MIN, "多起点搜索"),
    "mpde": (
        "real x in [0, ]\nminimize (x-3)^2",
        "改进差分进化", "MPDE"),
    "jso": (OPEN_FIT, "成功历史自适应差分进化"),
    "lshade": ("real x\nminimize (x-7)^2", "线性种群缩减差分进化"),
    "shade": ("real x in [,2] start 0\nmaximize 9-(x-4)^2", "成功历史差分进化"),
    "nl_shade_lbc": ("real x in [0,] search [1,2]\nminimize (x-5)^2", "非线性种群缩减差分进化"),
    "l_srtde": ("real x in [0,2]\nreal y in [,0]\nreal z\n"
                "minimize (x-3)^2 + (y+2)^2 + (z-4)^2", "成功率自适应差分进化"),
    "cma_es_ipop": ("real x,y search [-1,1] start 0\nminimize (x+y-4)^2 + (x-y-2)^2",
                    "协方差自适应进化策略"),
}
_OPERATORS = {
    "+": ("show 2+3", "加法"), "-": ("show -(2-5)", "减法"), "*": ("show 2*3", "×", "乘法"),
    "/": ("show 6/3", "除法"), "^": ("show 2^3^2", "幂", "乘方"),
    "@": ("show [[1,2],[3,4]] @ [2,1]", "矩阵乘法"),
    "=": (_SOLVE, "等号"), "<=": (_STATEMENTS["whole"][0], "≤"), ">=": (_STATEMENTS["require"][0], "≥"),
    "<": ("solve u+v=9\nsolve u*v=20\nrequire u<v", "小于"),
    ">": ("solve u+v=9\nsolve u*v=20\nrequire v>u", "大于"),
    "..": (_EACH, "索引范围"), "'": (_ODE, "撇号"),
    "#": ("# unit price\nshow 3*4", "注释"),
    "[]": ("given xs=[3,5,7]\nshow xs[2]", "方括号"),
    "()": ("show (2+3)*4", "圆括号"),
}

def _entries():
    spellings = FUNCTION_OPS | LOOP_ALIASES
    for category, block in (("statement",_STATEMENTS), ("option",_OPTIONS), ("function",_FUNCTIONS),
                            ("method",_METHODS), ("operator",_OPERATORS)):
        for key, (example, *aliases) in block.items():
            if key in spellings:
                aliases.extend(name for name, canonical in spellings.items()
                               if canonical == key and name != key)
            if category == "method" and key != "auto":
                example += "\nusing " + key
            yield key, (category, example, tuple(aliases))
    for key, alias in _LOSSES.items():
        yield key, ("metric", _LINE+"\nloss "+key, (alias,))
    yield "pi", ("constant", "show 2*pi", ("π", "圆周率"))


ENTRIES = MappingProxyType(dict(_entries()))
