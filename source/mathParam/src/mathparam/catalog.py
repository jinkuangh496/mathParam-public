"""Local editor and help index. Entries come only from shipped mathParam features."""
from .examples import SAMPLES
from .language._lex import (COMPARISON_OPS, FUNCTIONS, FUNCTION_ALIASES, FUNCTION_WORDS,
                            LOOP_ALIASES, LOOP_WORDS, P7_FUNCTIONS, PLAN_WORDS, SCIENCE_WORDS,
                            SYSTEM_WORDS, _CONTEXT, _GLYPHS, _STATEMENTS)

# Internal kinds stay lowercase. Completion, F1 and the index share display spellings.
OUTPUT_NAMES = {name.lower(): name for name in (
    "plotView", "saveResult", "savePlot", "saveTable", "copyPlot",
)}
OUTPUT_ZH = {
    "plotview": "图形视图", "saveresult": "保存结果", "saveplot": "保存图形",
    "savetable": "保存表格", "copyplot": "复制图形",
}

FORMS = {
    "model": '"…"', "table": "(x,y) [ … ]", "real": "a in [0,1] start 0.5",
    "fit": "y = a*x+b", "given": "a = 1", "let": "z = x^2",
    "predict": 'python signal from "models/signal.py"',
    "align": "x linear", "with": "(E=750, temperature=-0.5)",
    "on": 'table["K01"][1:50]',
    "python": "Python", "linear": "linear", "pchip": "pchip",
    "nearest": "nearest", "previous": "previous", "exact": "exact",
    "binary": "p", "whole": "k in [1,4]", "integer": "k in [-3,3]",
    "choice": "d in [1,4,8]",
    "solve": "u + v = 9", "minimize": "(x-2)^2", "maximize": "a + b",
    "require": "a + b <= 4", "show": "total(i^2 each i in 1..4)",
    "permutation": "p of [2,5,9]", "in": "[0,5]", "start": "0.5",
    "search": "[-1,1]", "weight": "w", "row": "real k", "group": "real k by g",
    "by": "g", "each": "i in 1..4", "for": "i in 1..5", "of": "[2,5,9]", "at": "x=2",
    "timeline": "t = 0..2 step 0.1", "step": "0.1", "flow": "q' = -k*q",
    "initial": "q(0) = 6", "boundary": "q(2) = 0", "observe": "q, z",
    "using": "trf", "tune": "seed = 17", "chain": "trf(10,17), slsqp(40,23)",
    "seed": "= 17", "max_fe": "= 128",
    "fast_fit": "= 5", "fast_refine": "= hybrid", "polish": "= on", "patience": "= 100", "min_delta": "= 1e-9", "eq_atol": "= 1e-12", "eq_rtol": "= 1e-10", "target": "= 1e-8",
    "toolbox": "calibration(1)",
    "sweep": "k in [1,2,3]", "missing": "mask_response",
    "readout": "minutes = hours*60",
    "question": '"Curve 1"', "tablefile": '"data.xlsx" sheet "Sheet1" range "A1:C20"',
    "fitrows": "[1:100:5]", "fitwhere": "(x >= 0)", "detect": 'block | last | column "A"',
    "groupplot": "(1,2,3)", "slotplot": "(1,2)", "loss": "std_sse", "error": "rmse",
    "chart": '"…" [ tables=["CD_1"] x=axial y=q style="Triaxial" ]',
    "series": 'in chart [ observed("CD_1", axial, q) [ marker=square ] ]',
    "style": '"Triaxial" [ observed=dotted predicted=solid ]',
    "curvereport": '[ metrics=[mre,r] include=all excelReference=true ]',
    "historyplot": '"…" [ x=generation y=bestObjective ]',
    "plotview": "[ panel=1 mode=point_line xcolumn=1 ycolumn=2 tool=zoom ]",
    "saveresult": '"result.xlsx" [ scope=question path="results" onExists=number ]',
    "saveplot": '"plot.png" [ width=1200 height=800 path="results" onExists=number ]',
    "savetable": '"fit.csv" [ view=output_fit_rows table=1 path="results" onExists=number ]',
    "copyplot": "[ what=image ]",
    "sensitivity": '"…" [ method=css plots=[ranking] ]',
    "from": "(xValues, yValues)",
    "max_rhs": "= 200000", "max_analysis": "= 20000",
    "as": "[p1, p2]", "decimals": "8", "param require": "p1 + p2 <= 4",
    "paramNames": "as [p1, p2]", "paramUpper": "as [5, 5]",
    "paramLower": "as [-5, -5]", "paramStart": "as [0, 0]",
    "paramInitial": "as [0, 0]", "paramDecimals": "as [8, 8]",
}
_SIGNATURE = {
    "pick": "(v,index)", "min": "(A)  ·  min(a,b)", "max": "(A)  ·  max(a,b)",
    "mod": "(a,b)", "atan2": "(y,x)",
    "iflt": "(a,b,yes,no)", "gammaincc": "(a,x)", "pair": "(a,b)", "sample_at": "(state,t)",
    "dot": "(x,y)", "same_bag": "(x,y)", "transpose": "(A)",
    "total": "(A)", "norm": "(v)", "mean": "(A)", "product": "(v)",
    "count": "(A)", "sumproduct": "(A,B)", "sumif": "(mask,values)",
    "countif": "(mask)", "averageif": "(mask,values)",
    "if": "(condition,yes,no)", "and": "(c1,c2,…)", "or": "(c1,c2,…)",
    "not": "(condition)", "any": "(mask)", "all": "(mask)",
    "distinct": "(v)", "rootof": "(u^2-2, u in 0..2)", "integral": "(t^2, t in 0..3)", "derivative": "(x^3,x) at x=2",
}
_TERMS = _STATEMENTS | _CONTEXT | SCIENCE_WORDS | LOOP_WORDS | SYSTEM_WORDS | PLAN_WORDS | {"toolbox": "工具箱"}
_TERMS.update(sweep="扫描", missing="缺测", readout="读出", max_rhs="右端上限", max_analysis="分析上限")
_TERMS["from"] = "来自"
_TERMS.update(fitrows="拟合行", fitwhere="拟合条件", detect="探测")
_TERMS.update(question="问题", tablefile="文件表", groupplot="分表图", slotplot="跨表图",
              loss="损失", error="误差")
_TERMS.update(chart="图表", series="系列", style="图样", curvereport="曲线评价",
              historyplot="优化过程图", sensitivity="参数敏感性")
_TERMS.update(OUTPUT_ZH)
_TERMS.update({
    "as": "绑定", "decimals": "小数位数", "param require": "参数域约束",
    "paramNames": "参数名列表", "paramUpper": "参数上限数组", "paramLower": "参数下限数组",
    "paramStart": "参数初值数组", "paramInitial": "参数初值别名", "paramDecimals": "小数位数组",
    "predict": "预测入口", "align": "对齐", "with": "工况", "on": "选表",
    "python": "python", "linear": "线性", "pchip": "保形三次",
    "nearest": "最近邻", "previous": "前值保持", "exact": "仅命中",
})
_SIGNATURES = {key: key + _SIGNATURE.get(FUNCTION_ALIASES.get(key, key), "(x)")
               for key in sorted(FUNCTIONS | P7_FUNCTIONS)}
_FUNCTION_EN = {zh: name for name, zh in FUNCTION_WORDS.items()}
_EQUIVALENTS = {**FUNCTION_ALIASES, **{op: alias for alias, op in FUNCTION_ALIASES.items()}}
_SIGNATURES["drift_reading"] = "calibration  ·  drift_reading(x,dt,gain,zero,drift)"


def public_index():
    """Reference material for local help and future retrieval, containing no user data."""
    return dict(version=1, statements={k: (zh, FORMS[k]) for k, zh in _TERMS.items() if k in FORMS},
                functions=dict(_SIGNATURES), examples={k: (zh, en) for k, _, zh, en in SAMPLES})


def hint(spelling):
    name = spelling.lower() if spelling.isascii() else spelling
    if name == "fastrefine":
        name = "fast_refine"
    if name == "fastfit":
        name = "fast_fit"
    if name == "√":
        name = "sqrt"
    if _GLYPHS.get(name, name) in COMPARISON_OPS:
        return f"(a {name} b) ≡ if(a {name} b,1,0)"
    function = _FUNCTION_EN.get(name, name)
    if function in _SIGNATURES:
        signature = _SIGNATURES[function]
        if function != name:
            signature = signature.replace(function + "(", name + "(") + "  ·  " + signature
        if function in _EQUIVALENTS:
            signature += " ≡ " + _SIGNATURES[_EQUIVALENTS[function]]
        return signature
    for word, zh in _TERMS.items():
        if name in (word, zh):
            form = FORMS.get(word, "")
            if word in LOOP_WORDS:
                forms = [word] + [other for other in LOOP_WORDS if other != word
                                  and LOOP_ALIASES[other] == LOOP_ALIASES[word]]
                return " ≡ ".join(f"{key} {form}" for key in forms) + f"   ·   {zh}"
            spelling = {"fitrows": "fitRows", "fitwhere": "fitWhere"}.get(word, OUTPUT_NAMES.get(word, word))
            return f"{spelling} {form}   ·   {zh}"
    return ""
