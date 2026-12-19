"""Localized quick and detailed help for Python prediction models.

The text is static, local-only reference material.  It never imports user
Python modules, resolves model files or evaluates a fitting problem.
"""

from time import perf_counter

from .i18n import LANGUAGES
from .keyword_help_fast_fit import (
    FAST_FIT, FAST_REFINE, POLISH, POLISH_SPELLINGS, REFINE_SPELLINGS, SPELLINGS as FAST_FIT_SPELLINGS,
)
from .keyword_help_selection import SELECTION
from .logging_api import get_logger
from .math_functions_help import guide as math_guide
from .mp_guide import guide as mp_guide
from .prediction_examples import (
    PredictionExample,
    prediction_example_bundles,
    prediction_examples,
)

log = get_logger(__name__)


_SNIPPETS = {
    "dsl_tour": r'''question "Line fit"
real a, b in [-5, 5] start 0
loss rmse
fit y = a*x + b
table (x, y) [
  0  1
  1  3
  2  5
]''',
    "minimal": r'''predict python signal from "signal_model.py"
real b1 in [-2, 0] start -0.9
real b2 in [-6, -1] start -3.8
real b3 in [-4, 4] start 1.5
real b4 in [2, 8] start 4.8
fit y = signal(x, b1, b2, b3, b4)
table (x, y) [
  0.00  2.0000000000
  0.09  2.3075523659
  0.18  2.5753455228
  0.27  2.6641323925
  0.36  2.4927602942
  0.45  2.0478441549
  0.54  1.3818811818
  0.63  0.5995998120
  0.72 -0.1651456905
  0.81 -0.7776184458
  0.90 -1.1301548061
]''',
    "brief": r'''predict python decay
```
import math


def decay(x, k, *, step_scale=1.0):
    h = 0.002 * step_scale
    count = int(round(0.04 / h))
    axis = [i*h for i in range(count + 1)]
    return {"axis": axis, "values": {"y": [math.exp(k*v) for v in axis]}}
```
real k in [-150, -20] start -70
fit y = decay(x, k) align x linear
table (x, y) [
  0.000  1.0000000000
  0.030  0.0497870684
  0.040  0.0183156389
]''',
    "inline": r'''predict python decay
```
import math


def decay(x, t0, a, *, step_scale=1.0):
    h = 0.005 * step_scale
    count = int(round(0.06 / h))
    axis = [t0 + i*h for i in range(count + 1)]
    return {"axis": axis, "values": {"y": [math.exp(a*(v-t0)) for v in axis]}}
```
given t0 = 0
real a in [-200, -1] start -50
fit y = decay(x, t0, a) align x linear
table (x, y) [
  0.00  1.00000000
  0.02  0.13533528
  0.04  0.01831564
]''',
    "table_view": r'''table "K01" (time, disp) with (E=750, temperature=-0.5) [
    0  0.000
   10  0.010
]

# DSL table handles: one-based table number, closed row slices
table[1]
table["K01"]
table[1][1:2, "time"]

# Python table handle: zero-based rows, end-exclusive slices
t.id
t.name
t.meta["E"]
t.row_numbers
t["time"]
t[:50]''',
    "catalog": r'''predict python creep
```
def prepare(table):
    return {"axes": {t.id: [0.5*i for i in range(41)] for t in table}}


def creep(table, rate, *, context=None):
    out = {}
    for t in table:
        axis = context["axes"][t.id]
        out[t.id] = {
            "values": {
                "disp": [t.meta["E"]*rate*v for v in axis],
            },
        }
    return out
```
real rate in [0, 0.001] start 0.00005
fit disp = creep(table, rate) align time linear
table "A" (time, disp) with (E=750) [
   2.25  0.168750
   7.75  0.581250
  13.25  0.993750
  18.75  1.406250
]
table "B" (time, disp) with (E=800) [
   2.25  0.180000
   7.75  0.620000
  13.25  1.060000
  18.75  1.500000
]''',
    "outputs": r'''# Direct row-aligned vector for one response
return [y1, y2, y3]

# Direct row-aligned named responses
return {"disp": disp_values, "mises": mises_values}

# Arbitrary prediction coordinates, shared by all responses
return {"axis": axis_values, "values": {"disp": disp_values, "mises": mises_values}}

# Equally spaced prediction coordinates: t[k] = start + k * step
return {"start": 0.0, "step": 0.002, "values": {"disp": disp_values}}

# Whole table catalog: one result for each original one-based table id
return {1: result_for_table_1, 2: result_for_table_2}''',
    "align": r'''# Alternatives for the inline decay and catalog examples above
fit y = decay(x, t0, a) align x linear
fit disp = creep(table, rate) align time pchip
fit disp = creep(table, rate) align time nearest
fit disp = creep(table, rate) align time previous
fit y = decay(x, t0, a) align x exact

# Prediction nodes (0, 0) and (2, 4), observation t = 0.5:
# linear shape r = (0.5 - 0) / (2 - 0) = 0.25
# sampled prediction y = 0 + 0.25 * (4 - 0) = 1.0''',
    "probe": r'''# model.mp: a real stepping entry with keyword-only step_scale=1.0
predict python decay
```
import math


def decay(x, k, *, step_scale=1.0):
    h = 0.002 * step_scale
    count = int(round(0.06 / h))
    axis = [i*h for i in range(count + 1)]
    return {"axis": axis, "values": {"y": [math.exp(k*v) for v in axis]}}
```
real k in [-150, -20] start -70
fit y = decay(x, k) align x linear
table (x, y) [
  0.000  1.0000000000
  0.015  0.2231301601
  0.030  0.0497870684
  0.060  0.0024787522
]

# SDK: confirm is passed only when this model needs confirmation.
options = {"base_dir": folder}
plan = sdk.check(source, **options)
if plan.get("requires_confirmation"):
    options["confirm"] = plan["confirm"]
trust = plan["python_digest"]
once = sdk.run(source, trust_python=trust, probe="once", **options)
step = sdk.run(
    source,
    trust_python=trust,
    trial_at=[-100.0],
    probe="step",
    **options,
)

# CLI (installed); step performs two real FE with step_scale=1.0, then step_scale=0.5.
mathParam --check model.mp
mathParam --run model.mp --probe once --trust-python <python_digest>
mathParam --run model.mp --probe step --trial-at "[-100.0]" --trust-python <python_digest>
# If check reports requires_confirmation, add --confirm <confirm> as well.
# Source checkout alternatives (run from the project root):
# python -I -B -X utf8 src/main.py --check model.mp
# python -I -B -X utf8 src/main.py --run model.mp --probe once --trust-python <python_digest>''',
}

_DSL_INTRO = {
    "zh_CN": (
        """**总体 DSL 入门**
• 一道题由 `question "标题"` 开始。`given` 固定已知量，`let` 定义派生量，`real`/`whole`/`binary` 声明待求变量、范围和初值，`table` 存放观测数据；`predict python` 登记外部预测入口，`fit` 声明预测关系，`align` 按观测坐标取样，`on` 限定参与评分的行段，`weight`/`loss`/`missing` 分别控制权重、误差目标和缺测处理。
• 同一套变量与表达式也用于其他任务：`minimize`/`maximize` 写目标，`solve` 写方程，`require` 加问题约束，`param require` 在目标求值前约束参数；`using`/`chain` 选算法，`tune` 设预算、种子或舍入；`timeline`/`flow`/`initial`/`boundary`/`observe` 描述原生动态系统。普通表达式使用 `+ - * / ^` 和 `sin`、`cos`、`exp`、`log`、`sqrt` 等函数，DSL 数组切片从 1 开始。
• 检查和运行分开：`mathParam --check model.mp` 只做静态检查，不执行 Python、不消耗 FE；`mathParam --run model.mp` 才求解或在授权后执行外部预测。下面是一道可直接检查的公式拟合题：""",
        """零、总体 DSL 入门
• 题块与执行：`question "标题"` 开启一题，一个 `.mp` 或 `.mpbook` 可包含多题；同一题块只承担一种主任务（拟合、方程、优化或动态系统）。主窗体 F4 检查、F5 运行；命令行使用 `mathParam --check model.mp` 与 `mathParam --run model.mp`。源代码工作区可在项目根使用 `python -I -B -X utf8 src/main.py --check model.mp` 或 `--run model.mp`。检查不调用预测函数且计 0 FE，真正的参数评估才计 FE。
• 量、变量与数据：`given` 保存固定已知量，`let` 定义派生表达式，`real` 声明连续待求量并可带 `in [下界,上界]`、`start`、`decimals`，`whole`/`integer` 表示整数，`binary` 表示 0/1，`choice`/`permutation` 表示候选与排列。`table` 用列名与二维数字数组写观测，可命名并用 `with (...)` 附加工况；`missing` 选择缺测报错、去行或按响应屏蔽。`tablefile` 读取受支持格式的外部数据表，`input`/`note` 用于待补数据与说明。
• 公式与拟合：`fit` 左侧必须显式写响应列，例如 `fit y = a*x + b`、`fit z = ...` 或 `fit disp, mises = ...`。右侧可以是普通数学公式，也可以是先用 `predict python` 登记的 Python 模型。`weight` 选择权重列，`loss` 选择 `sse`、`std_sse`、`rmse`、`mae` 等，`align` 用观测坐标列和插值方法对齐曲线，`on` 限定评分行段；外部预测调用、表切片与返回值规则见本文后续章节。
• 优化与方程：`minimize`/`maximize` 写标量目标，`solve` 写一条或多条方程；`require` 定义问题级约束，`param require` 在目标或误差函数调用前检查参数向量。`using` 指定算法，`chain` 串联多个阶段，`tune` 调整 `max_fe`、`seed`、`patience`、`target`、`rounding` 等策略设置。任务类型、求解器能力和约束支持在 F4 检查时给出诊断，不会自动换成不兼容的方法。
• 原生动态系统：`timeline` 定义区间与步长，`flow` 写一阶或二阶微分方程，`initial` 给初值，`boundary` 给边界条件，`observe` 选择与观测表比较的状态。它适用于已有原生动态建模；外部 Python 递推或积分模型使用 `predict python` + `fit` + `align`，不要把两种入口混为一个任务。
• 表达式与输出：数值表达式支持 `+ - * / ^`、比较、括号、同形数组、`@` 矩阵乘和 `sin`、`cos`、`tan`、`exp`、`log`、`sqrt`、`abs`、`min`、`max` 等内置函数；`each` 用于局部索引聚合。`show` 可显示计算量，`readout` 定义派生读出值。DSL 的表号、数组下标和闭区间切片按自身规则解析，进入 Python 后才切换为零基半开切片。
• 总体工作流程：编写模型与数据 → F4 或 `--check` 检查语法、角色、表与约束 → 在有外部 Python 时核对来源并用宿主显式授权 → F5/`--run` 求解 → 查看参数、残差、误差、FE 和诊断。`--trust-python <python_digest>` 与 `sdk.run(..., trust_python=plan["python_digest"])` 只授权本次已检查的源码指纹，不能由模型文本或 JSON 字段自行授予。
• 试算与复核：F4 始终是 0 FE。需要先确认返回值形状或坐标覆盖时，主窗体或 `--probe once` / `sdk.run(..., probe="once")` 消耗 1 FE；`probe="step"` 消耗 2 FE，但只对声明仅关键字参数 `step_scale=1.0` 的递推/积分函数生效，并在第二次传 `step_scale=0.5`。例如 `signal` 只是直接预测函数时不能做步长复核，应使用下文 `decay(..., *, step_scale=1.0)` 这类真正改变内部步长的函数。
• 帮助与兼容边界：在编辑器选中词、公式或示例，或打开“简要帮助/详细帮助”，可查阅关键字的含义、写法、默认值、限制和示例；示例均为 mathParam 自身语法，解析器只处理 mathParam DSL。预测章节之外的 DSL 行为沿用既有检查器与文档。""",
    ),
    "en_US": (
        """**Overall DSL basics**
• A model starts with `question "Title"`. `given` stores fixed known values, `let` defines derived expressions, `real`/`whole`/`binary` declare unknowns, bounds and starting values, and `table` holds observations. `predict python` registers an external predictor, `fit` declares a prediction relation, `align` samples it at observed coordinates, `on` limits scored rows, and `weight`/`loss`/`missing` control weights, error objectives and missing data.
• The same variables and expressions serve other tasks: `minimize`/`maximize` define objectives, `solve` defines equations, `require` adds problem constraints, and `param require` filters parameters before objective evaluation. `using`/`chain` choose algorithms, `tune` sets budgets, seeds or rounding, and `timeline`/`flow`/`initial`/`boundary`/`observe` express native dynamical systems. Expressions use `+ - * / ^` and functions such as `sin`, `cos`, `exp`, `log` and `sqrt`; DSL array slices are one-based.
• Check and run are separate: `mathParam --check model.mp` performs static checks without running Python or consuming FE; `mathParam --run model.mp` solves the model or runs an external predictor after explicit authorization. A directly checkable formula fit follows:""",
        """0. Overall DSL primer
• Blocks and execution: `question "Title"` starts a question, and one `.mp` or `.mpbook` can contain several questions. A block has one main task: fitting, equations, optimization or native dynamics. Desktop F4 checks and F5 runs. CLI uses `mathParam --check model.mp` and `mathParam --run model.mp`; from a source checkout at the project root use `python -I -B -X utf8 src/main.py --check model.mp` or `--run model.mp`. Checking never calls a Python predictor and costs 0 FE; real parameter evaluations consume FE.
• Values, variables and data: `given` stores fixed known values, `let` defines derived expressions, `real` declares continuous unknowns with optional `in [lower, upper]`, `start` and `decimals`, `whole`/`integer` declare integers, `binary` declares 0/1, and `choice`/`permutation` declare discrete candidates or orderings. `table` gives named columns and numeric rows, optionally named and followed by `with (...)` working conditions. `missing` chooses error, row drop or per-response masking. `tablefile` loads supported external files; `input` and `note` mark pending inputs or notes.
• Formula fitting: the response on the left of `fit` is explicit, for example `fit y = a*x + b`, `fit z = ...` or `fit disp, mises = ...`. The right side is a mathematical formula or a Python predictor previously registered with `predict python`. `weight` chooses a weight column, `loss` selects `sse`, `std_sse`, `rmse`, `mae` and other objectives, `align` selects an observed coordinate column and interpolation method, and `on` restricts scored rows. External-call, table-slice and return rules appear later in this help.
• Optimization and equations: `minimize`/`maximize` define scalar objectives, `solve` declares one or more equations, `require` adds problem constraints, and `param require` screens parameter vectors before the objective or prediction loss is called. `using` names a solver, `chain` combines stages, and `tune` adjusts `max_fe`, `seed`, `patience`, `target` and `rounding`. F4 reports missing solver capabilities or unsupported constraints rather than silently substituting an incompatible method.
• Native dynamics: `timeline` sets the interval and step, `flow` defines first- or second-order differential equations, `initial` supplies initial states, `boundary` supplies boundary conditions, and `observe` chooses states compared with observations. This is the native dynamic-model route. External Python recurrences or integrators use `predict python` + `fit` + `align`; do not merge both routes into one task.
• Expressions and outputs: expressions support `+ - * / ^`, comparisons, parentheses, same-shape arrays, `@` matrix multiplication and built-ins such as `sin`, `cos`, `tan`, `exp`, `log`, `sqrt`, `abs`, `min` and `max`; `each` builds local indexed aggregates. `show` displays calculated values and `readout` names derived outputs. DSL table numbers, array indices and closed slices follow native rules; Python uses zero-based end-exclusive slices only after crossing the language boundary.
• Normal workflow: write the model and data, run F4 or `--check` to inspect syntax, roles, tables and constraints, verify external source consent, then run with F5 or `--run` and inspect parameters, residuals, metrics, FE and diagnostics. `--trust-python <python_digest>` and `sdk.run(..., trust_python=plan["python_digest"])` authorize only the examined source fingerprint for that call; model text or JSON fields cannot grant consent.
• Probes and step review: F4 stays at 0 FE. To check return shape or coordinate coverage first, desktop actions or `--probe once` / `sdk.run(..., probe="once")` cost 1 FE. `probe="step"` costs 2 FE but only applies to recurrence or integration entries that declare the keyword-only parameter `step_scale=1.0`; the second call passes `0.5`. A direct predictor such as `signal` cannot be step-reviewed unless it implements a real step parameter; use a stepper such as the `decay(..., *, step_scale=1.0)` shown below.
• Help and compatibility boundary: select a word, formula or example in the editor, or open Quick Help / Detailed Help, to read each keyword's meaning, syntax, defaults, limits and example. All examples use mathParam syntax, and the parser processes only mathParam DSL. DSL features outside this prediction section retain their established checker and documentation.""",
    ),
    "zh_TW": (
        """**總體 DSL 入門**
• 一題由 `question "標題"` 開始。`given` 存固定已知量，`let` 定義衍生量，`real`/`whole`/`binary` 宣告未知量、範圍與初值，`table` 存放觀測資料；`predict python` 登記外部預測入口，`fit` 宣告預測關係，`align` 依觀測座標取樣，`on` 限定評分列段，`weight`/`loss`/`missing` 控制權重、誤差目標與缺測處理。
• 同一套變數與表達式也用於其他任務：`minimize`/`maximize` 定義目標，`solve` 定義方程，`require` 加問題約束，`param require` 在目標求值前篩選參數；`using`/`chain` 選演算法，`tune` 設預算、種子或捨入；`timeline`/`flow`/`initial`/`boundary`/`observe` 描述原生動態系統。表達式使用 `+ - * / ^` 與 `sin`、`cos`、`exp`、`log`、`sqrt` 等函式，DSL 陣列切片從 1 開始。
• 檢查與執行分開：`mathParam --check model.mp` 只做靜態檢查，不執行 Python、不消耗 FE；`mathParam --run model.mp` 才求解或在明確授權後執行外部預測。以下是一道可直接檢查的公式擬合題：""",
        """零、總體 DSL 入門
• 題塊與執行：`question "標題"` 開始一題，一份 `.mp` 或 `.mpbook` 可含多題；同一題塊只承擔一種主任務（擬合、方程、最佳化或動態系統）。主視窗 F4 檢查、F5 執行；CLI 使用 `mathParam --check model.mp` 與 `mathParam --run model.mp`。原始碼工作區可在專案根執行 `python -I -B -X utf8 src/main.py --check model.mp` 或 `--run model.mp`。檢查不呼叫預測函式且為 0 FE，真實參數評估才計 FE。
• 量、變數與資料：`given` 存固定已知量，`let` 定義衍生表達式，`real` 宣告連續未知量，可帶 `in [下界,上界]`、`start`、`decimals`，`whole`/`integer` 表示整數，`binary` 為 0/1，`choice`/`permutation` 為候選與排列。`table` 用欄名與二維數字列寫觀測，可命名並用 `with (...)` 附工況；`missing` 選擇缺測報錯、去列或依響應遮罩。`tablefile` 讀取支援格式的外部資料表，`input`/`note` 用於待補資料與說明。
• 公式與擬合：`fit` 左側必須明示響應欄，如 `fit y = a*x + b`、`fit z = ...` 或 `fit disp, mises = ...`。右側可為一般數學公式，也可為先用 `predict python` 登記的 Python 模型。`weight` 選權重欄，`loss` 選 `sse`、`std_sse`、`rmse`、`mae` 等，`align` 用觀測座標欄與插值方法對齊曲線，`on` 限定評分列段；外部呼叫、表切片與回傳規範見後文。
• 最佳化與方程：`minimize`/`maximize` 寫純量目標，`solve` 寫一或多條方程；`require` 定義問題層級約束，`param require` 在目標或誤差函式呼叫前檢查參數向量。`using` 指定演算法，`chain` 串聯階段，`tune` 調整 `max_fe`、`seed`、`patience`、`target`、`rounding`。F4 會報告求解器能力或約束不支援，不自動替換為不相容方法。
• 原生動態系統：`timeline` 定義區間與步長，`flow` 寫一階或二階微分方程，`initial` 給初值，`boundary` 給邊界條件，`observe` 選擇與觀測表比較的狀態。外部 Python 遞推或積分模型則用 `predict python` + `fit` + `align`，兩種入口不要混為一題。
• 表達式與輸出：數值表達式支援 `+ - * / ^`、比較、括號、同形陣列、`@` 矩陣乘法與 `sin`、`cos`、`tan`、`exp`、`log`、`sqrt`、`abs`、`min`、`max` 等內建函式，`each` 用於局部索引彙總。`show` 顯示計算量，`readout` 定義衍生讀出值。DSL 表號、陣列下標與閉區間切片按自身規則解析，進入 Python 後才切換為零基半開切片。
• 一般工作流程：撰寫模型與資料 → 用 F4 或 `--check` 檢查語法、角色、表與約束 → 有外部 Python 時核對來源並由宿主明確授權 → F5/`--run` 求解 → 查看參數、殘差、誤差、FE 與診斷。`--trust-python <python_digest>` 與 `sdk.run(..., trust_python=plan["python_digest"])` 只授權本次已檢查的來源指紋，不能由模型文字或 JSON 欄位自行授予。
• 試算與複核：F4 始終為 0 FE。先確認回傳形狀或座標覆蓋時，主視窗或 `--probe once` / `sdk.run(..., probe="once")` 消耗 1 FE；`probe="step"` 消耗 2 FE，但只對宣告僅關鍵字參數 `step_scale=1.0` 的遞推/積分函式有效，第二次傳 `step_scale=0.5`。直接預測函式如 `signal` 若未實作步長參數，不能做步長複核，應使用下文 `decay(..., *, step_scale=1.0)` 這類真正改變內部步長的函式。
• 幫助與相容邊界：在編輯器選詞、公式或範例，或打開「簡要說明/詳細說明」，可查看關鍵字的意義、寫法、預設、限制與範例；範例均為 mathParam 自身語法，解析器只處理 mathParam DSL。預測章節之外的 DSL 行為沿用既有檢查器與文件。""",
    ),
}

_DSL_INTRO.update({
    "ja_JP": (
        """**DSL 全体の入門**
• 問題は `question "タイトル"` で始まります。`given` は固定の既知量、`let` は派生式、`real`/`whole`/`binary` は未知数と範囲・初期値、`table` は観測データです。`predict python` は外部予測を登録し、`fit` は予測関係、`align` は観測座標でのサンプリング、`on` は採点行範囲、`weight`/`loss`/`missing` は重み・誤差目的・欠測処理を定めます。
• 同じ変数と式が他のタスクにも使えます。`minimize`/`maximize` は目的、`solve` は方程式、`require` は問題制約、`param require` は目的評価前のパラメーター条件です。`using`/`chain` はアルゴリズム選択、`tune` は予算・乱数種・丸め、`timeline`/`flow`/`initial`/`boundary`/`observe` はネイティブ動的システムを表します。式では `+ - * / ^` と `sin`、`cos`、`exp`、`log`、`sqrt` などを使い、DSL の配列切片は 1 始まりです。
• 検査と実行は別です。`mathParam --check model.mp` は Python を実行せず FE を消費しない静的検査、`mathParam --run model.mp` は求解または明示許可後の外部予測実行です。すぐ検査できる数式フィットの例を示します：""",
        """0. DSL 全体の入門
• ブロックと実行：`question "タイトル"` で問題を開始し、`.mp` や `.mpbook` には複数問題を書けます。1 ブロックの主任務はフィット、方程式、最適化、ネイティブ動的モデルのいずれかです。デスクトップは F4 で検査し F5 で実行します。CLI は `mathParam --check model.mp` と `mathParam --run model.mp` を使い、ソース作業領域ではプロジェクトルートで `python -I -B -X utf8 src/main.py --check model.mp` または `--run model.mp` を実行できます。検査は予測関数を呼ばず 0 FE、実評価だけが FE を消費します。
• 値・変数・データ：`given` は固定既知量、`let` は派生式、`real` は連続未知数で必要なら `in [下限,上限]`、`start`、`decimals` を指定します。`whole`/`integer` は整数、`binary` は 0/1、`choice`/`permutation` は候補値と順列です。`table` は列名と二次元数値行を持ち、名前と `with (...)` 条件を付けられます。`missing` はエラー、行削除、応答別マスクを選びます。`tablefile` は対応する外部表、`input`/`note` は入力待ちや注記です。
• 数式フィット：`fit` 左辺の応答列は必須で、`fit y = a*x + b`、`fit z = ...`、`fit disp, mises = ...` のように書きます。右辺は通常の数式か、先に `predict python` で登録した Python モデルです。`weight` は重み列、`loss` は `sse`、`std_sse`、`rmse`、`mae` などの目的、`align` は観測座標列と補間法、`on` は採点する行範囲を指定します。外部呼び出し、表スライス、戻り値は後半で説明します。
• 最適化と方程式：`minimize`/`maximize` はスカラー目的、`solve` は一連の方程式、`require` は問題制約、`param require` は目的や予測誤差を呼ぶ前にパラメーターを選別します。`using` は解法、`chain` は段階の連結、`tune` は `max_fe`、`seed`、`patience`、`target`、`rounding` を設定します。F4 は互換性のない解法を黙って替えず、能力不足や非対応制約を報告します。
• ネイティブ動的システム：`timeline` が区間と刻み、`flow` が一階・二階微分方程式、`initial` が初期状態、`boundary` が境界条件、`observe` が観測と比べる状態を定めます。外部 Python の漸化式や積分器は `predict python` + `fit` + `align` を使い、二つの入口を同じ問題に混ぜません。
• 式と出力：`+ - * / ^`、比較、括弧、同形配列、`@` 行列積、`sin`、`cos`、`tan`、`exp`、`log`、`sqrt`、`abs`、`min`、`max` などが使え、`each` は局所添字集計です。`show` は計算値、`readout` は派生出力を表示します。DSL の表番号、配列添字、閉区間スライスは DSL の規則に従い、Python に入ってから 0 始まりの右端非包含に切り替わります。
• 標準手順：モデルとデータを書き、F4 または `--check` で構文・役割・表・制約を確認し、外部 Python の出所を確認してホストが明示許可し、F5/`--run` で実行し、パラメーター、残差、誤差、FE、診断を確認します。`--trust-python <python_digest>` と `sdk.run(..., trust_python=plan["python_digest"])` は今回検査したソース指紋だけを許可し、モデル本文や JSON 欄からは許可できません。
• 試算とステップ確認：F4 は常に 0 FE です。戻り形状や座標被覆を確認するデスクトップ操作または `--probe once` / `sdk.run(..., probe="once")` は 1 FE を使います。`probe="step"` は 2 FE ですが、キーワード専用 `step_scale=1.0` を宣言した漸化式・積分器だけに有効で、2 回目は `step_scale=0.5` を渡します。直接予測関数 `signal` は実際のステップ引数を実装しない限り使えず、下の `decay(..., *, step_scale=1.0)` のような真のステップ関数で例示します。
• ヘルプと互換境界：エディターで語・式・例を選択するか、「クイックヘルプ/詳細ヘルプ」を開くと、各キーワードの意味、構文、既定値、制約、例を確認できます。例はすべて mathParam 自身の構文で、解析器は mathParam DSL のみを処理します。予測章以外の DSL は既存の検査器と文書に従います。""",
    ),
    "es_ES": (
        """**Introducción general al DSL**
• Un problema empieza con `question "Título"`. `given` guarda valores conocidos fijos, `let` define expresiones derivadas, `real`/`whole`/`binary` declaran incógnitas, límites e inicios y `table` contiene observaciones. `predict python` registra un predictor externo, `fit` declara la relación de predicción, `align` muestrea en las coordenadas observadas, `on` limita las filas puntuadas y `weight`/`loss`/`missing` controlan pesos, objetivos de error y datos ausentes.
• Las mismas variables y expresiones sirven para otras tareas: `minimize`/`maximize` definen objetivos, `solve` ecuaciones, `require` restricciones del problema y `param require` filtra parámetros antes de evaluar la pérdida. `using`/`chain` eligen algoritmos, `tune` fija presupuesto, semilla o redondeo, y `timeline`/`flow`/`initial`/`boundary`/`observe` describen sistemas dinámicos nativos. Las expresiones usan `+ - * / ^` y funciones como `sin`, `cos`, `exp`, `log`, `sqrt`; los cortes de arreglos DSL empiezan en 1.
• Comprobar y ejecutar son pasos distintos: `mathParam --check model.mp` solo hace comprobación estática sin ejecutar Python ni consumir FE; `mathParam --run model.mp` resuelve o ejecuta la predicción externa tras recibir autorización explícita. A continuación hay un ajuste de fórmula directamente comprobable:""",
        """0. Introducción general al DSL
• Bloques y ejecución: `question "Título"` inicia una pregunta y un `.mp` o `.mpbook` puede contener varias. Cada bloque tiene una tarea principal: ajuste, ecuaciones, optimización o dinámica nativa. El escritorio usa F4 para comprobar y F5 para ejecutar. La CLI usa `mathParam --check model.mp` y `mathParam --run model.mp`; desde el código fuente en la raíz del proyecto también sirve `python -I -B -X utf8 src/main.py --check model.mp` o `--run model.mp`. La comprobación no llama a Python y cuesta 0 FE; las evaluaciones reales consumen FE.
• Valores, variables y datos: `given` guarda valores conocidos fijos, `let` expresiones derivadas, `real` declara incógnitas continuas con `in [inferior, superior]`, `start` y `decimals` opcionales, `whole`/`integer` enteros, `binary` 0/1 y `choice`/`permutation` candidatos u ordenamientos. `table` contiene columnas y filas numéricas, con nombre y condiciones `with (...)` opcionales. `missing` elige error, eliminar filas o máscara por respuesta. `tablefile` lee tablas externas admitidas; `input`/`note` marcan datos pendientes o notas.
• Ajuste de fórmulas: el lado izquierdo de `fit` es explícito, por ejemplo `fit y = a*x + b`, `fit z = ...` o `fit disp, mises = ...`. El derecho es una fórmula o un predictor Python registrado con `predict python`. `weight` elige una columna de pesos, `loss` selecciona `sse`, `std_sse`, `rmse`, `mae` y otros objetivos, `align` elige columna observada y método de interpolación, y `on` limita las filas puntuadas. Las llamadas externas, cortes de tabla y retornos se explican más adelante.
• Optimización y ecuaciones: `minimize`/`maximize` definen un objetivo escalar, `solve` una o varias ecuaciones, `require` restricciones del problema y `param require` filtra vectores de parámetros antes de evaluar el objetivo o la pérdida. `using` nombra un solucionador, `chain` une etapas y `tune` ajusta `max_fe`, `seed`, `patience`, `target` y `rounding`. F4 informa capacidades no disponibles o restricciones incompatibles en vez de cambiar en silencio el método.
• Dinámica nativa: `timeline` fija intervalo y paso, `flow` define ecuaciones diferenciales de primer o segundo orden, `initial` da estados iniciales, `boundary` condiciones de frontera y `observe` estados que se comparan con observaciones. Las recurrencias o integradores Python externos usan `predict python` + `fit` + `align`; no mezcle ambas rutas en un mismo bloque.
• Expresiones y salidas: admiten `+ - * / ^`, comparaciones, paréntesis, arreglos de igual forma, producto matricial `@` y funciones integradas como `sin`, `cos`, `tan`, `exp`, `log`, `sqrt`, `abs`, `min` y `max`; `each` construye agregados con índice local. `show` muestra valores calculados y `readout` nombra salidas derivadas. Los números de tabla, índices y cortes cerrados DSL siguen sus reglas; en Python se pasa a índices desde 0 y extremo derecho excluido solo al cruzar el límite de lenguaje.
• Flujo habitual: escriba modelo y datos, use F4 o `--check` para revisar sintaxis, papeles, tablas y restricciones, verifique la procedencia externa y autorice desde el host, ejecute con F5 o `--run` y revise parámetros, residuos, métricas, FE y diagnósticos. `--trust-python <python_digest>` y `sdk.run(..., trust_python=plan["python_digest"])` autorizan solo la huella comprobada para esa llamada; el texto del modelo o un campo JSON no pueden concederla.
• Pruebas y revisión de paso: F4 permanece en 0 FE. Para comprobar antes la forma de retorno o cobertura use las acciones de escritorio o `--probe once` / `sdk.run(..., probe="once")`, que cuestan 1 FE. `probe="step"` cuesta 2 FE, pero solo se aplica a funciones de recurrencia o integración que declaren el argumento solo palabra clave `step_scale=1.0`; la segunda llamada recibe `0.5`. Un predictor directo como `signal` no sirve salvo que implemente un paso real; use un integrador como `decay(..., *, step_scale=1.0)` mostrado abajo.
• Ayuda y límites de compatibilidad: seleccione una palabra, fórmula o ejemplo en el editor, o abra Ayuda rápida / Ayuda detallada, para leer significado, sintaxis, valores por defecto, límites y ejemplo de cada palabra clave. Todos los ejemplos usan sintaxis mathParam y el analizador solo procesa el DSL de mathParam; las funciones DSL fuera de esta sección conservan su comprobador y documentación existentes.""",
    ),
    "de_DE": (
        """**Allgemeine DSL-Einführung**
• Eine Aufgabe beginnt mit `question "Titel"`. `given` speichert feste bekannte Werte, `let` definiert abgeleitete Ausdrücke, `real`/`whole`/`binary` deklarieren Unbekannte, Grenzen und Startwerte und `table` enthält Beobachtungen. `predict python` registriert einen externen Prädiktor, `fit` deklariert die Vorhersagebeziehung, `align` tastet an beobachteten Koordinaten ab, `on` begrenzt bewertete Zeilen und `weight`/`loss`/`missing` steuern Gewichte, Fehlerziele und Fehlwerte.
• Dieselben Variablen und Ausdrücke dienen weiteren Aufgaben: `minimize`/`maximize` definieren Ziele, `solve` Gleichungen, `require` Problembedingungen und `param require` filtert Parameter vor der Zielauswertung. `using`/`chain` wählen Algorithmen, `tune` setzt Budget, Seed oder Rundung und `timeline`/`flow`/`initial`/`boundary`/`observe` beschreiben native dynamische Systeme. Ausdrücke verwenden `+ - * / ^` und Funktionen wie `sin`, `cos`, `exp`, `log`, `sqrt`; DSL-Arrayausschnitte beginnen bei 1.
• Prüfen und Ausführen sind getrennt: `mathParam --check model.mp` prüft statisch, ohne Python auszuführen oder FE zu verbrauchen; `mathParam --run model.mp` löst das Modell oder führt die externe Vorhersage nach ausdrücklicher Freigabe aus. Es folgt eine direkt prüfbare Formelanpassung:""",
        """0. Allgemeine DSL-Einführung
• Blöcke und Ausführung: `question "Titel"` startet eine Aufgabe; eine `.mp`- oder `.mpbook`-Datei kann mehrere enthalten. Jeder Block hat eine Hauptaufgabe: Anpassung, Gleichungen, Optimierung oder native Dynamik. Desktop nutzt F4 zum Prüfen und F5 zum Ausführen. Die CLI nutzt `mathParam --check model.mp` und `mathParam --run model.mp`; in einer Quellarbeitskopie im Projektstamm auch `python -I -B -X utf8 src/main.py --check model.mp` oder `--run model.mp`. Prüfen ruft keinen Python-Prädiktor auf und kostet 0 FE; echte Auswertungen verbrauchen FE.
• Werte, Variablen und Daten: `given` hält feste bekannte Werte, `let` abgeleitete Ausdrücke, `real` deklariert kontinuierliche Unbekannte mit optional `in [unten, oben]`, `start` und `decimals`, `whole`/`integer` ganze Zahlen, `binary` 0/1 sowie `choice`/`permutation` Kandidaten oder Reihenfolgen. `table` enthält Spaltennamen und Zahlenzeilen, optional benannt und mit `with (...)`-Bedingungen. `missing` wählt Fehler, Zeilenlöschung oder Maskierung je Antwort. `tablefile` lädt unterstützte externe Tabellen; `input`/`note` markieren fehlende Eingaben oder Notizen.
• Formelanpassung: links von `fit` steht die Antwort ausdrücklich, etwa `fit y = a*x + b`, `fit z = ...` oder `fit disp, mises = ...`. Rechts steht eine Formel oder ein zuvor mit `predict python` registrierter Prädiktor. `weight` wählt eine Gewichtsspalte, `loss` Ziele wie `sse`, `std_sse`, `rmse`, `mae`, `align` Beobachtungsspalte und Interpolationsmethode, `on` begrenzt bewertete Zeilen. Externe Aufrufe, Tabellenausschnitte und Rückgaben werden unten erklärt.
• Optimierung und Gleichungen: `minimize`/`maximize` definieren ein skalares Ziel, `solve` eine oder mehrere Gleichungen, `require` Problembedingungen und `param require` filtert Parametervektoren vor Ziel- oder Verlustauswertung. `using` nennt einen Löser, `chain` verbindet Stufen, `tune` stellt `max_fe`, `seed`, `patience`, `target` und `rounding` ein. F4 meldet fehlende Löserfähigkeiten oder ungeeignete Bedingungen, statt still eine unpassende Methode einzusetzen.
• Native Dynamik: `timeline` setzt Intervall und Schrittweite, `flow` definiert Differentialgleichungen erster oder zweiter Ordnung, `initial` Anfangszustände, `boundary` Randbedingungen und `observe` mit Beobachtungen verglichene Zustände. Externe Python-Rekursionen oder Integratoren nutzen `predict python` + `fit` + `align`; beide Wege werden nicht in einer Aufgabe vermischt.
• Ausdrücke und Ausgaben: erlaubt sind `+ - * / ^`, Vergleiche, Klammern, gleichförmige Arrays, Matrixprodukt `@` und eingebaute Funktionen wie `sin`, `cos`, `tan`, `exp`, `log`, `sqrt`, `abs`, `min`, `max`; `each` bildet lokale indizierte Aggregate. `show` zeigt berechnete Werte, `readout` benennt abgeleitete Ausgaben. DSL-Tabellen-IDs, Arrayindizes und geschlossene Ausschnitte folgen eigenen Regeln; erst in Python gelten nullbasierte, rechts offene Ausschnitte.
• Üblicher Ablauf: Modell und Daten schreiben, mit F4 oder `--check` Syntax, Rollen, Tabellen und Bedingungen prüfen, externe Quelle kontrollieren und vom Host freigeben, mit F5 oder `--run` ausführen und Parameter, Residuen, Metriken, FE sowie Diagnose prüfen. `--trust-python <python_digest>` und `sdk.run(..., trust_python=plan["python_digest"])` erlauben nur den geprüften Quellenabdruck für diesen Aufruf; Modelltext oder JSON-Felder können keine Freigabe erteilen.
• Probeläufe und Schrittprüfung: F4 bleibt bei 0 FE. Zur vorherigen Prüfung von Rückgabeform oder Achsabdeckung kosten Desktop-Aktionen oder `--probe once` / `sdk.run(..., probe="once")` 1 FE. `probe="step"` kostet 2 FE, gilt aber nur für Rekursions- oder Integrationsfunktionen mit dem Keyword-only-Parameter `step_scale=1.0`; der zweite Aufruf erhält `0.5`. Ein direkter Prädiktor wie `signal` taugt dafür nur mit wirklich genutztem Schrittparameter; verwenden Sie einen Integrator wie das gezeigte `decay(..., *, step_scale=1.0)`.
• Hilfe und Kompatibilitätsgrenze: Wählen Sie im Editor ein Wort, eine Formel oder ein Beispiel oder öffnen Sie Kurzhilfe / Ausführliche Hilfe, um Bedeutung, Syntax, Standard, Grenzen und Beispiel jedes Schlüsselworts zu lesen. Alle Beispiele nutzen mathParam-Syntax und der Parser verarbeitet nur mathParam-DSL; DSL-Funktionen außerhalb dieses Vorhersageabschnitts behalten Prüfer und Dokumentation.""",
    ),
})

_DSL_INTRO.update({
    "fr_FR": (
        """**Introduction générale au DSL**
• Une question commence par `question "Titre"`. `given` conserve les valeurs connues fixes, `let` définit les expressions dérivées, `real`/`whole`/`binary` déclarent les inconnues, bornes et valeurs initiales et `table` contient les observations. `predict python` enregistre un prédicteur externe, `fit` déclare la relation de prédiction, `align` échantillonne aux coordonnées observées, `on` limite les lignes notées et `weight`/`loss`/`missing` règlent poids, objectif d’erreur et valeurs manquantes.
• Les mêmes variables et expressions servent aux autres tâches : `minimize`/`maximize` définissent un objectif, `solve` des équations, `require` des contraintes du problème et `param require` filtre les paramètres avant l’évaluation. `using`/`chain` choisissent les algorithmes, `tune` règle budget, graine ou arrondi, et `timeline`/`flow`/`initial`/`boundary`/`observe` décrivent les systèmes dynamiques natifs. Les expressions emploient `+ - * / ^` et des fonctions comme `sin`, `cos`, `exp`, `log`, `sqrt` ; les tranches de tableaux DSL commencent à 1.
• Vérification et exécution sont séparées : `mathParam --check model.mp` ne fait qu’un contrôle statique sans exécuter Python ni consommer de FE ; `mathParam --run model.mp` résout le modèle ou exécute la prédiction externe après autorisation explicite. Voici un ajustement de formule directement vérifiable :""",
        """0. Introduction générale au DSL
• Blocs et exécution : `question "Titre"` ouvre une question et un `.mp` ou `.mpbook` peut en contenir plusieurs. Chaque bloc porte une tâche principale : ajustement, équations, optimisation ou dynamique native. Le bureau utilise F4 pour vérifier et F5 pour exécuter. La CLI utilise `mathParam --check model.mp` et `mathParam --run model.mp` ; depuis une copie source à la racine du projet, `python -I -B -X utf8 src/main.py --check model.mp` ou `--run model.mp` fonctionne aussi. Le contrôle n’appelle aucun prédicteur Python et coûte 0 FE ; les évaluations réelles consomment des FE.
• Valeurs, variables et données : `given` stocke les constantes connues, `let` les expressions dérivées, `real` déclare les inconnues continues avec `in [borne, borne]`, `start` et `decimals` facultatifs, `whole`/`integer` les entiers, `binary` les 0/1 et `choice`/`permutation` les candidats ou ordres. `table` contient colonnes nommées et lignes numériques, avec nom et conditions `with (...)` facultatifs. `missing` choisit erreur, suppression de ligne ou masquage par réponse. `tablefile` lit les tables externes prises en charge ; `input`/`note` signalent saisies en attente ou notes.
• Ajustement par formule : le côté gauche de `fit` est explicite, par exemple `fit y = a*x + b`, `fit z = ...` ou `fit disp, mises = ...`. Le côté droit est une formule ou un prédicteur Python enregistré par `predict python`. `weight` choisit une colonne de poids, `loss` des objectifs comme `sse`, `std_sse`, `rmse`, `mae`, `align` la colonne observée et la méthode d’interpolation, `on` limite les lignes notées. Les appels externes, tranches de table et retours sont détaillés plus bas.
• Optimisation et équations : `minimize`/`maximize` définissent un objectif scalaire, `solve` une ou plusieurs équations, `require` des contraintes du problème et `param require` filtre les vecteurs de paramètres avant l’appel à l’objectif ou à la perte. `using` nomme un solveur, `chain` enchaîne des étapes et `tune` règle `max_fe`, `seed`, `patience`, `target` et `rounding`. F4 signale les capacités manquantes ou contraintes incompatibles au lieu de remplacer silencieusement la méthode.
• Dynamique native : `timeline` fixe intervalle et pas, `flow` définit des équations différentielles d’ordre 1 ou 2, `initial` fournit les états initiaux, `boundary` les conditions aux limites et `observe` les états comparés aux observations. Les récurrences ou intégrateurs Python externes utilisent `predict python` + `fit` + `align` ; ne mélangez pas les deux voies dans une même tâche.
• Expressions et sorties : `+ - * / ^`, comparaisons, parenthèses, tableaux de même forme, produit matriciel `@` et fonctions intégrées comme `sin`, `cos`, `tan`, `exp`, `log`, `sqrt`, `abs`, `min`, `max` sont disponibles ; `each` construit des agrégats indexés locaux. `show` affiche des valeurs calculées et `readout` nomme des sorties dérivées. Numéros de table, indices et tranches fermées DSL suivent leurs règles ; Python n’utilise indices à partir de 0 et borne droite exclue qu’après la frontière de langage.
• Déroulement habituel : écrire modèle et données, lancer F4 ou `--check` pour inspecter syntaxe, rôles, tables et contraintes, vérifier l’origine externe et l’autoriser depuis l’hôte, exécuter par F5 ou `--run`, puis examiner paramètres, résidus, métriques, FE et diagnostics. `--trust-python <python_digest>` et `sdk.run(..., trust_python=plan["python_digest"])` autorisent seulement l’empreinte contrôlée pour cet appel ; le texte du modèle ou un champ JSON ne peut pas donner cette autorisation.
• Essais et revue de pas : F4 reste à 0 FE. Pour vérifier d’abord forme de retour ou couverture des axes, les actions du bureau ou `--probe once` / `sdk.run(..., probe="once")` coûtent 1 FE. `probe="step"` coûte 2 FE mais ne s’applique qu’aux fonctions de récurrence ou d’intégration déclarant le paramètre mot-clé réservé `step_scale=1.0` ; le second appel reçoit `0.5`. Un prédicteur direct comme `signal` ne convient pas sans vrai paramètre de pas ; utilisez un intégrateur tel que `decay(..., *, step_scale=1.0)` ci-dessous.
• Aide et frontière de compatibilité : sélectionnez un mot, une formule ou un exemple dans l’éditeur, ou ouvrez Aide rapide / Aide détaillée, pour lire sens, syntaxe, valeurs par défaut, limites et exemple de chaque mot-clé. Tous les exemples emploient la syntaxe mathParam et l’analyseur ne traite que le DSL mathParam ; les fonctions DSL hors de cette section conservent leur vérificateur et leur documentation.""",
    ),
    "pt_BR": (
        """**Introdução geral ao DSL**
• Um problema começa com `question "Título"`. `given` guarda valores conhecidos fixos, `let` define expressões derivadas, `real`/`whole`/`binary` declaram incógnitas, limites e inícios e `table` contém observações. `predict python` registra um preditor externo, `fit` declara a relação de previsão, `align` amostra nas coordenadas observadas, `on` limita linhas pontuadas e `weight`/`loss`/`missing` controlam pesos, objetivos de erro e ausentes.
• As mesmas variáveis e expressões atendem outras tarefas: `minimize`/`maximize` definem objetivos, `solve` equações, `require` restrições do problema e `param require` filtra parâmetros antes da avaliação. `using`/`chain` escolhem algoritmos, `tune` define orçamento, semente ou arredondamento, e `timeline`/`flow`/`initial`/`boundary`/`observe` descrevem sistemas dinâmicos nativos. Expressões usam `+ - * / ^` e funções como `sin`, `cos`, `exp`, `log`, `sqrt`; fatias de vetores DSL começam em 1.
• Verificar e executar são etapas distintas: `mathParam --check model.mp` só faz checagem estática sem executar Python nem consumir FE; `mathParam --run model.mp` resolve o modelo ou executa a previsão externa após autorização explícita. A seguir há um ajuste de fórmula diretamente verificável:""",
        """0. Introdução geral ao DSL
• Blocos e execução: `question "Título"` inicia uma pergunta e um `.mp` ou `.mpbook` pode conter várias. Cada bloco tem uma tarefa principal: ajuste, equações, otimização ou dinâmica nativa. O desktop usa F4 para checar e F5 para executar. A CLI usa `mathParam --check model.mp` e `mathParam --run model.mp`; numa cópia do código-fonte na raiz do projeto também se usa `python -I -B -X utf8 src/main.py --check model.mp` ou `--run model.mp`. A checagem não chama preditor Python e custa 0 FE; avaliações reais consomem FE.
• Valores, variáveis e dados: `given` guarda constantes conhecidas, `let` expressões derivadas, `real` declara incógnitas contínuas com `in [inferior, superior]`, `start` e `decimals` opcionais, `whole`/`integer` inteiros, `binary` 0/1 e `choice`/`permutation` candidatos ou ordenações. `table` contém colunas nomeadas e linhas numéricas, com nome e condições `with (...)` opcionais. `missing` escolhe erro, remover linha ou máscara por resposta. `tablefile` lê tabelas externas suportadas; `input`/`note` indicam dados pendentes ou notas.
• Ajuste por fórmula: o lado esquerdo de `fit` é explícito, por exemplo `fit y = a*x + b`, `fit z = ...` ou `fit disp, mises = ...`. O direito é uma fórmula ou preditor Python registrado por `predict python`. `weight` escolhe a coluna de pesos, `loss` seleciona `sse`, `std_sse`, `rmse`, `mae` e outros objetivos, `align` escolhe coluna observada e método de interpolação, e `on` restringe as linhas pontuadas. Chamadas externas, fatias de tabela e retornos são detalhados adiante.
• Otimização e equações: `minimize`/`maximize` definem objetivo escalar, `solve` uma ou mais equações, `require` restrições do problema e `param require` filtra vetores de parâmetros antes de chamar o objetivo ou a perda. `using` nomeia o solucionador, `chain` encadeia etapas e `tune` ajusta `max_fe`, `seed`, `patience`, `target` e `rounding`. F4 informa recursos ausentes ou restrições incompatíveis em vez de trocar silenciosamente o método.
• Dinâmica nativa: `timeline` define intervalo e passo, `flow` equações diferenciais de primeira ou segunda ordem, `initial` estados iniciais, `boundary` condições de contorno e `observe` estados comparados às observações. Recorrências ou integradores Python externos usam `predict python` + `fit` + `align`; não misture as duas rotas no mesmo problema.
• Expressões e saídas: há suporte a `+ - * / ^`, comparações, parênteses, vetores de mesma forma, produto matricial `@` e funções como `sin`, `cos`, `tan`, `exp`, `log`, `sqrt`, `abs`, `min` e `max`; `each` cria agregações com índice local. `show` exibe valores calculados e `readout` nomeia saídas derivadas. Números de tabela, índices e fatias fechadas do DSL seguem suas regras; somente no Python passam a valer índices desde 0 e extremo direito excluído.
• Fluxo comum: escrever modelo e dados, usar F4 ou `--check` para rever sintaxe, papéis, tabelas e restrições, conferir a origem externa e autorizar pelo host, executar com F5 ou `--run` e examinar parâmetros, resíduos, métricas, FE e diagnósticos. `--trust-python <python_digest>` e `sdk.run(..., trust_python=plan["python_digest"])` autorizam apenas a impressão digital verificada naquela chamada; texto do modelo ou campo JSON não podem conceder autorização.
• Testes e revisão de passo: F4 permanece em 0 FE. Para verificar antes a forma de retorno ou cobertura de eixo, ações do desktop ou `--probe once` / `sdk.run(..., probe="once")` custam 1 FE. `probe="step"` custa 2 FE, mas só se aplica a funções de recorrência ou integração que declarem o argumento somente palavra-chave `step_scale=1.0`; a segunda chamada recebe `0.5`. Um preditor direto como `signal` não serve sem implementar um passo real; use um integrador como `decay(..., *, step_scale=1.0)` mostrado abaixo.
• Ajuda e limite de compatibilidade: selecione palavra, fórmula ou exemplo no editor, ou abra Ajuda rápida / Ajuda detalhada, para ver significado, sintaxe, padrões, limites e exemplo de cada palavra-chave. Todos os exemplos usam sintaxe mathParam e o analisador processa apenas o DSL do mathParam; recursos DSL fora desta seção mantêm verificador e documentação atuais.""",
    ),
    "ko_KR": (
        """**전체 DSL 입문**
• 한 문제는 `question "제목"`으로 시작합니다. `given`은 고정된 알려진 값, `let`은 파생 식, `real`/`whole`/`binary`는 미지수와 범위·초기값, `table`은 관측 데이터입니다. `predict python`은 외부 예측 진입점을 등록하고 `fit`은 예측 관계, `align`은 관측 좌표에서 샘플링, `on`은 점수 대상 행 범위, `weight`/`loss`/`missing`은 가중치·오차 목표·결측 처리를 정합니다.
• 같은 변수와 식이 다른 작업에도 쓰입니다. `minimize`/`maximize`는 목적, `solve`는 방정식, `require`는 문제 제약, `param require`는 목표 평가 전의 매개변수 조건입니다. `using`/`chain`은 알고리즘 선택, `tune`은 예산·난수 시드·반올림, `timeline`/`flow`/`initial`/`boundary`/`observe`는 네이티브 동적 시스템을 나타냅니다. 식에는 `+ - * / ^`와 `sin`, `cos`, `exp`, `log`, `sqrt` 등을 쓰며 DSL 배열 슬라이스는 1 시작입니다.
• 검사와 실행은 분리됩니다. `mathParam --check model.mp`는 Python을 실행하지 않고 FE를 쓰지 않는 정적 검사이며, `mathParam --run model.mp`가 해석하거나 명시 허용 후 외부 예측을 실행합니다. 바로 검사할 수 있는 수식 적합 예를 보입니다:""",
        """0. 전체 DSL 입문
• 블록과 실행: `question "제목"`이 문제를 시작하며 `.mp`와 `.mpbook`에는 여러 문제를 담을 수 있습니다. 한 블록의 주 작업은 적합, 방정식, 최적화, 네이티브 동적 모델 중 하나입니다. 데스크톱은 F4로 검사하고 F5로 실행합니다. CLI는 `mathParam --check model.mp`와 `mathParam --run model.mp`를 쓰며, 소스 작업 영역에서는 프로젝트 루트에서 `python -I -B -X utf8 src/main.py --check model.mp` 또는 `--run model.mp`를 쓸 수 있습니다. 검사는 예측 함수를 호출하지 않고 0 FE이며 실제 평가만 FE를 소비합니다.
• 값·변수·데이터: `given`은 고정 알려진 값, `let`은 파생 식, `real`은 선택적 `in [하한,상한]`, `start`, `decimals`를 가진 연속 미지수, `whole`/`integer`는 정수, `binary`는 0/1, `choice`/`permutation`은 후보와 순열입니다. `table`은 열 이름과 2차원 숫자 행을 쓰며 이름과 `with (...)` 조건을 붙일 수 있습니다. `missing`은 오류, 행 제거, 응답별 마스크 중 고르고 `tablefile`은 지원 외부 표, `input`/`note`는 입력 대기와 설명을 나타냅니다.
• 수식 적합: `fit` 왼쪽 응답 열은 반드시 명시하며 `fit y = a*x + b`, `fit z = ...`, `fit disp, mises = ...`처럼 씁니다. 오른쪽은 일반 수식이나 먼저 `predict python`으로 등록한 Python 모델입니다. `weight`는 가중치 열, `loss`는 `sse`, `std_sse`, `rmse`, `mae` 등 목표, `align`은 관측 좌표 열과 보간법, `on`은 점수 대상 행 범위입니다. 외부 호출, 표 슬라이스, 반환값은 뒤에서 설명합니다.
• 최적화와 방정식: `minimize`/`maximize`는 스칼라 목적, `solve`는 하나 이상의 방정식, `require`는 문제 제약, `param require`는 목적이나 예측 손실을 호출하기 전에 매개변수 벡터를 선별합니다. `using`은 해석기 이름, `chain`은 단계 연결, `tune`은 `max_fe`, `seed`, `patience`, `target`, `rounding`을 설정합니다. F4는 지원하지 않는 능력이나 제약을 보고하며 호환되지 않는 방법을 조용히 바꾸지 않습니다.
• 네이티브 동역학: `timeline`은 구간과 스텝, `flow`는 1계·2계 미분방정식, `initial`은 초기 상태, `boundary`는 경계 조건, `observe`는 관측과 비교할 상태를 정합니다. 외부 Python 재귀나 적분기는 `predict python` + `fit` + `align`을 쓰며 두 경로를 한 문제에 섞지 않습니다.
• 식과 출력: `+ - * / ^`, 비교, 괄호, 같은 모양 배열, `@` 행렬곱, `sin`, `cos`, `tan`, `exp`, `log`, `sqrt`, `abs`, `min`, `max` 등을 지원하며 `each`는 국소 인덱스 집계를 만듭니다. `show`는 계산값, `readout`은 파생 출력을 표시합니다. DSL의 표 번호, 배열 인덱스, 닫힌 슬라이스는 DSL 규칙을 따르고 Python으로 넘어간 뒤에야 0 시작 오른쪽 제외로 바뀝니다.
• 일반 작업 순서: 모델과 데이터를 쓰고 F4 또는 `--check`로 문법·역할·표·제약을 검사하고 외부 Python 출처를 확인해 호스트가 명시 허용한 뒤 F5/`--run`으로 실행하며 매개변수, 잔차, 오차, FE, 진단을 봅니다. `--trust-python <python_digest>`와 `sdk.run(..., trust_python=plan["python_digest"])`는 이번 검사에서 확인한 소스 지문만 허용하며 모델 본문이나 JSON 필드로는 허용할 수 없습니다.
• 시험과 단계 검토: F4는 항상 0 FE입니다. 반환 모양이나 좌표 범위를 먼저 확인하는 데스크톱 동작이나 `--probe once` / `sdk.run(..., probe="once")`는 1 FE를 씁니다. `probe="step"`은 2 FE지만 키워드 전용 `step_scale=1.0`을 선언한 재귀·적분 함수에만 유효하며 두 번째 호출에 `step_scale=0.5`를 넘깁니다. 직접 예측 함수 `signal`은 실제 스텝 인수를 구현하지 않으면 쓸 수 없으므로 아래의 `decay(..., *, step_scale=1.0)`처럼 실제로 내부 스텝을 바꾸는 함수로 예를 듭니다.
• 도움말과 호환 경계: 편집기에서 단어·수식·예제를 선택하거나 “간단 도움말/상세 도움말”을 열면 각 키워드의 의미, 문법, 기본값, 제한, 예를 볼 수 있습니다. 모든 예는 mathParam 자체 문법이며 해석기는 mathParam DSL만 처리합니다. 예측 절 외의 DSL 동작은 기존 검사기와 문서를 따릅니다.""",
    ),
    "ru_RU": (
        """**Общее введение в DSL**
• Задача начинается с `question "Заголовок"`. `given` хранит фиксированные известные значения, `let` задаёт производные выражения, `real`/`whole`/`binary` объявляют неизвестные, границы и начальные значения, `table` содержит наблюдения. `predict python` регистрирует внешний предиктор, `fit` задаёт отношение предсказания, `align` выбирает значения в наблюдаемых координатах, `on` ограничивает оцениваемые строки, а `weight`/`loss`/`missing` управляют весами, целью ошибки и пропусками.
• Те же переменные и выражения используются в других задачах: `minimize`/`maximize` задают цель, `solve` уравнения, `require` ограничения задачи, `param require` фильтрует параметры до вычисления цели. `using`/`chain` выбирают алгоритмы, `tune` задаёт бюджет, seed или округление, `timeline`/`flow`/`initial`/`boundary`/`observe` описывают встроенные динамические системы. В выражениях работают `+ - * / ^` и функции `sin`, `cos`, `exp`, `log`, `sqrt` и др.; срезы массивов DSL начинаются с 1.
• Проверка и запуск разделены: `mathParam --check model.mp` выполняет только статическую проверку без запуска Python и расхода FE; `mathParam --run model.mp` решает модель или запускает внешнее предсказание после явного разрешения. Ниже приведена непосредственно проверяемая подгонка формулы:""",
        """0. Общее введение в DSL
• Блоки и запуск: `question "Заголовок"` открывает задачу, а файл `.mp` или `.mpbook` может содержать несколько задач. Один блок имеет одну основную задачу: подгонка, уравнения, оптимизация или встроенная динамика. Рабочий стол использует F4 для проверки и F5 для запуска. CLI применяет `mathParam --check model.mp` и `mathParam --run model.mp`; в исходной рабочей копии из корня проекта также работают `python -I -B -X utf8 src/main.py --check model.mp` и `--run model.mp`. Проверка не вызывает Python-предиктор и расходует 0 FE; реальные оценки расходуют FE.
• Значения, переменные и данные: `given` хранит фиксированные известные величины, `let` производные выражения, `real` объявляет непрерывные неизвестные с необязательными `in [нижняя, верхняя]`, `start` и `decimals`, `whole`/`integer` — целые, `binary` — 0/1, `choice`/`permutation` — кандидаты и перестановки. `table` задаёт столбцы и числовые строки, при необходимости имя и условия `with (...)`. `missing` выбирает ошибку, удаление строки или маску по отклику. `tablefile` читает поддерживаемые внешние таблицы; `input`/`note` отмечают незаполненные входы и примечания.
• Подгонка формул: слева от `fit` отклик указывается явно, например `fit y = a*x + b`, `fit z = ...` или `fit disp, mises = ...`. Справа стоит формула или Python-предиктор, ранее зарегистрированный через `predict python`. `weight` задаёт столбец весов, `loss` выбирает цели `sse`, `std_sse`, `rmse`, `mae` и др., `align` — наблюдаемый столбец и метод интерполяции, `on` ограничивает оцениваемые строки. Внешние вызовы, срезы таблиц и результаты подробно описаны ниже.
• Оптимизация и уравнения: `minimize`/`maximize` задают скалярную цель, `solve` — одно или несколько уравнений, `require` — ограничения задачи, `param require` фильтрует векторы параметров до вызова цели или потерь. `using` называет решатель, `chain` объединяет этапы, `tune` настраивает `max_fe`, `seed`, `patience`, `target` и `rounding`. F4 сообщает о недостающей поддержке решателя или несовместимых ограничениях вместо молчаливой замены метода.
• Встроенная динамика: `timeline` задаёт интервал и шаг, `flow` — дифференциальные уравнения первого или второго порядка, `initial` — начальные состояния, `boundary` — граничные условия, `observe` — состояния для сравнения с наблюдениями. Внешние Python-рекурсии и интеграторы используют `predict python` + `fit` + `align`; не смешивайте два пути в одной задаче.
• Выражения и вывод: поддерживаются `+ - * / ^`, сравнения, скобки, массивы одинаковой формы, матричное умножение `@` и встроенные функции `sin`, `cos`, `tan`, `exp`, `log`, `sqrt`, `abs`, `min`, `max` и др.; `each` строит локальные индексированные агрегаты. `show` выводит рассчитанные значения, `readout` именует производные выходы. Номера таблиц, индексы массивов и замкнутые срезы DSL подчиняются его правилам; только в Python действуют индексы с нуля и правый конец исключён.
• Обычный порядок работы: опишите модель и данные, выполните F4 или `--check` для проверки синтаксиса, ролей, таблиц и ограничений, проверьте внешний источник и разрешите его от хоста, запустите через F5 или `--run`, затем изучите параметры, остатки, метрики, FE и диагностику. `--trust-python <python_digest>` и `sdk.run(..., trust_python=plan["python_digest"])` разрешают только проверенный отпечаток источника для данного вызова; текст модели или поле JSON дать разрешение не могут.
• Пробные запуски и проверка шага: F4 всегда расходует 0 FE. Для предварительной проверки формы результата или покрытия координат действия рабочего стола либо `--probe once` / `sdk.run(..., probe="once")` расходуют 1 FE. `probe="step"` расходует 2 FE, но применяется только к рекуррентным или интегрирующим функциям, объявившим keyword-only параметр `step_scale=1.0`; второй вызов получает `0.5`. Прямой предиктор вроде `signal` не подходит, пока не реализует реальный шаг; используйте интегратор `decay(..., *, step_scale=1.0)`, показанный ниже.
• Справка и граница совместимости: выделите слово, формулу или пример в редакторе либо откройте «Краткая справка» / «Подробная справка», чтобы прочитать значение, синтаксис, умолчания, ограничения и пример каждого ключевого слова. Все примеры используют синтаксис mathParam, а разборщик обрабатывает только mathParam DSL; возможности DSL вне этого раздела сохраняют прежний проверщик и документацию.""",
    ),
})


_TITLES = {
    "zh_CN": ("预测模型与观测对齐 · 简要帮助", "预测模型与观测对齐 · 详细帮助"),
    "en_US": ("Prediction Models and Observation Alignment · Quick Help",
              "Prediction Models and Observation Alignment · Detailed Help"),
    "zh_TW": ("預測模型與觀測對齊 · 簡要說明", "預測模型與觀測對齊 · 詳細說明"),
    "ja_JP": ("予測モデルと観測の整列 · クイックヘルプ",
              "予測モデルと観測の整列 · 詳細ヘルプ"),
    "es_ES": ("Modelos de predicción y alineación de observaciones · Ayuda rápida",
              "Modelos de predicción y alineación de observaciones · Ayuda detallada"),
    "de_DE": ("Vorhersagemodelle und Beobachtungsausrichtung · Kurzhilfe",
              "Vorhersagemodelle und Beobachtungsausrichtung · Ausführliche Hilfe"),
    "fr_FR": ("Modèles de prédiction et alignement des observations · Aide rapide",
              "Modèles de prédiction et alignement des observations · Aide détaillée"),
    "pt_BR": ("Modelos de previsão e alinhamento de observações · Ajuda rápida",
              "Modelos de previsão e alinhamento de observações · Ajuda detalhada"),
    "ko_KR": ("예측 모델과 관측 정렬 · 간단 도움말", "예측 모델과 관측 정렬 · 상세 도움말"),
    "ru_RU": ("Модели предсказания и выравнивание наблюдений · Краткая справка",
              "Модели предсказания и выравнивание наблюдений · Подробная справка"),
}


_BRIEF = {
    "zh_CN": """预测模型与观测对齐，让 Python 根据一组参数生成预测值，再由 mathParam 负责参数反演、插值取样、误差汇总和诊断。直接公式 `fit y = a*x + b` 仍按原方式工作。

<<DSL_INTRO>>
<<DSL_TOUR>>

**最短用法**
<<BRIEF>>

**必须记住的规则**
• `fit` 左侧因变量必须显式写出，例如 `fit y = ...`、`fit z = ...` 或 `fit disp, mises = ...`，不省略 y 或 z。
• `predict python 入口名 from "文件.py"` 从文件加载；也可以写 `predict python 入口名`，下一行用独立反引号围栏放普通 Python 模块。一个入口只能选文件或内嵌之一。
• `fit` 右侧调用入口：`signal(x, b1, b2, b3, b4)` 每张表传整列；`creep(table, ...)` 一次接收本题表目录，返回按 `t.id` 编排的结果。
• Python 里的表句柄提供 `t.id`、`t.name`、`t.meta`、`t.row_numbers`、`t["time"]`、`t[:50]`。DSL 的 `table[1]`、`table[1][1:50]` 从 1 开始且两端包含；Python 下标从 0 开始、右端不含。
• 可写 `prepare(table)` 在每题准备一次缓存，入口用可选关键字参数 `context` 接收（推荐写成 `*, context=None`）；配合 `align` 时，`prepare` 返回的 `axes` 可为每表提供固定预测网格。

**返回什么**
• 直接逐行预测：单个向量，或 `disp`、`mises` 等名称到向量的映射。
• 任意网格曲线：`axis` 加 `values`；等距网格也可写 `start` 和正 `step` 加 `values`。
• 表目录模式：返回“原表号 → 上述任一结果”。如果 `prepare` 已给出该表 `axes`，结果可只写 `values`。
• `fit` 左侧的每个响应都要有同名输出。多列预测共用一条轴，各列长度与轴一致。辅助列可用于绘图。
• 用 `observed_table` 画观测点，`aligned_table` 查同一坐标的预测，`residuals` 查预测减观测。用 `trajectory_table` 中实际返回的节点画完整曲线，没有记录就不补点。

**对齐方式**
• 不写 `align` 时按输入行顺序逐行比较。坐标不同但长度相同，不能假定逐行对应，应写 `align`。
• `align 坐标列 方法`，例如 `align time linear`。方法有 `linear`（默认）、`pchip`、`nearest`、`previous`、`exact`。
• `linear` 做分段直线加权，`pchip` 做保形三次 Hermite，`nearest` 取最近节点且中点取较早节点，`previous` 保持在时刻之前最近节点，`exact` 只接受精确命中。预测坐标必须有限、严格递增并覆盖全部观测，默认不外推。
• 多列可写 `fit disp, mises = ...`，再选 `loss sse` 或 `loss std_sse` 等目标和 `weight`。

**检查、授权与试算**
• F4 检查不导入也不执行 Python，消耗 0 FE；它报告来源、摘要、入口、实参、表号、行段、输出名、推断角色与缺失策略。实际返回形状、预测坐标范围、固定轴和插值结果需在试算或运行时确认。
• 执行外部预测必须显式授权摘要：主窗体 F5 会确认；CLI 用 `--trust-python <python_digest>`；SDK 用 `trust_python=plan["python_digest"]`。`trust_python` 只能由宿主通过 `sdk.run` 关键字或 CLI 参数传入，不能从 JSON 请求或模型正文读入。
• 主窗体的“试算一次”和“步长复核”可先验证模型；也可用 `sdk.run(..., probe="once"|"step", trial_at=[...])` 与 CLI `--probe once|step`。默认使用当前位置或显式试验参数；`step` 只对声明并实际使用仅关键字参数 `step_scale=1.0` 的步进入口做两次真实 FE，第二次传 `0.5`。
• 修改 Python 文件或内嵌源码后摘要失效，需要重新检查并授权。外部代码以当前账户运行，属于受信任的本机代码。

主窗体的“简要帮助”和“详细帮助”使用本文；“补全声明”可把推断的角色预览写回显式声明。“详细帮助”逐项解释语法、返回值、切片、插值、误差、诊断、性能和排查步骤。""",
    "en_US": """Prediction models let Python compute predictions from one parameter vector while mathParam handles parameter estimation, observation alignment, sampling, error aggregation and diagnostics. Direct formulas such as `fit y = a*x + b` continue to work as before.

<<DSL_INTRO>>
<<DSL_TOUR>>

**Quick start**
<<BRIEF>>

**Rules to remember**
• The response on the left of `fit` is mandatory. Write `fit y = ...`, `fit z = ...` or `fit disp, mises = ...`; y or z is never omitted.
• `predict python entry from "file.py"` loads a file. Alternatively write `predict python entry` and put an ordinary Python module in a standalone backtick fence on following lines. Choose one source per entry.
• The call on the right of `fit` invokes the entry: `signal(x, b1, b2, b3, b4)` receives a whole column per table, while `creep(table, ...)` receives the whole table catalog once and returns results keyed by `t.id`.
• A Python table handle exposes `t.id`, `t.name`, `t.meta`, `t.row_numbers`, `t["time"]` and `t[:50]`. DSL references `table[1]` and `table[1][1:50]` are one-based and closed; Python indices are zero-based with an end-exclusive right bound.
• An optional `prepare(table)` runs once per task and its result is passed to the entry through the optional `context` keyword parameter (recommended as `*, context=None`). For a call using `align`, an `axes` mapping supplies fixed prediction axes for each table.

**Return shapes**
• Direct row-aligned values: one vector for a single response, or a mapping from names such as `disp` and `mises` to vectors.
• Curves on any grid: `axis` plus `values`. An evenly spaced grid may use `start` and positive `step` plus `values` instead.
• Catalog mode returns “original table id → one of the above”. When `prepare` supplied that table's `axes`, the result may contain only `values`.
• Provide a matching output for each response on the left of `fit`. All vectors must match the shared axis length. Extra columns can be plotted.
• Plot the observations in `observed_table` as points. Use `aligned_table` for predictions at those coordinates and `residuals` for prediction minus observation. `trajectory_table` traces the full curve using only recorded nodes.

**Alignment**
• Without `align`, returned vectors are compared row by row in input order. Equal lengths with different coordinates do not prove row correspondence; add `align`.
• Write `align coordinate_column method`, for example `align time linear`. Methods are `linear` (default), `pchip`, `nearest`, `previous` and `exact`.
• `linear` uses piecewise weighted lines; `pchip` uses shape-preserving cubic Hermite interpolation; `nearest` picks the closest node and the earlier node at a tie; `previous` holds the latest node not after the observation; `exact` accepts node hits only. Prediction coordinates must be finite, strictly increasing and cover all observations. Extrapolation is rejected by default.
• Multiple responses may be written `fit disp, mises = ...`, followed by `loss sse`, `loss std_sse` and other objectives or `weight`.

**Checks, trust and probe runs**
• F4 never imports or runs Python and consumes 0 FE. It reports sources, digests, entries, arguments, table ids, row ranges, output names, inferred roles and missing policy. Actual return shapes, prediction coordinate ranges, fixed axes and interpolation results are confirmed during a trial or run.
• Running external prediction requires explicit trust for that digest. Desktop F5 confirms it; CLI uses `--trust-python <python_digest>`; SDK uses `trust_python=plan["python_digest"]`. `trust_python` may come only from an explicit host `sdk.run` keyword or CLI option, never from a JSON request field or model text.
• Desktop “Trial once” and “Step review” can verify a model first. Programmatically use `sdk.run(..., probe="once"|"step", trial_at=[...])` or CLI `--probe once|step`. A trial uses the current or explicitly supplied point; `step` is only for steppers that declare and actually use the keyword-only `step_scale=1.0`, performing two real FE with `1.0` and then `0.5`.
• Editing the Python file or inline source invalidates the digest, so check and authorize again. External code runs under the current account as trusted local code.

The desktop “Quick Help” and “Detailed Help” entries display this material. “Complete declarations” writes inferred roles into explicit declarations. Detailed help covers syntax, return values, slicing, interpolation, objectives, diagnostics, performance and troubleshooting step by step.""",
    "zh_TW": """預測模型讓 Python 依一組參數產生預測值，再由 mathParam 負責參數反演、觀測對齊、取樣、誤差彙總與診斷。直接公式 `fit y = a*x + b` 照原方式運作。

<<DSL_INTRO>>
<<DSL_TOUR>>

**最短用法**
<<BRIEF>>

**必須記住的規則**
• `fit` 左側因變數必須明示，例如 `fit y = ...`、`fit z = ...` 或 `fit disp, mises = ...`，不省略 y 或 z。
• `predict python 入口名 from "檔案.py"` 從檔案載入；也可寫 `predict python 入口名`，在下一行以獨立反引號圍欄放入一般 Python 模組。一個入口只能擇一來源。
• `fit` 右側呼叫入口：`signal(x, b1, b2, b3, b4)` 每表接收整欄；`creep(table, ...)` 一次接收本題表目錄，並以 `t.id` 為鍵回傳結果。
• Python 表句柄提供 `t.id`、`t.name`、`t.meta`、`t.row_numbers`、`t["time"]`、`t[:50]`。DSL 的 `table[1]`、`table[1][1:50]` 自 1 起始且兩端包含；Python 索引自 0 起始且右端不含。
• 可選 `prepare(table)` 每題只準備一次，結果由入口的可選關鍵字參數 `context` 接收（推薦寫成 `*, context=None`）；配合 `align` 時，回傳的 `axes` 即為該表固定的預測網格。

**回傳內容**
• 直接逐列預測：單一向量，或 `disp`、`mises` 等名稱到向量的映射。
• 任意網格曲線：`axis` 加上 `values`；等距網格也可用 `start`、正 `step` 加 `values`。
• 表目錄模式：回傳「原表號 → 上述任一結果」。若 `prepare` 已提供 `axes`，結果可只寫 `values`。
• `fit` 左側的每個響應都要有同名輸出。多欄預測共用同一座標軸，各欄長度與軸一致。輔助欄可用來繪圖。
• 用 `observed_table` 畫觀測點，`aligned_table` 查相同座標的預測，`residuals` 查預測減觀測。用 `trajectory_table` 中實際傳回的節點畫完整曲線，沒有記錄就不補點。

**對齊方式**
• 不寫 `align` 時依輸入列順序逐列比較；座標不同但長度相同不代表逐列對應，應加 `align`。
• 寫 `align 座標欄 方法`，例如 `align time linear`。方法有 `linear`（預設）、`pchip`、`nearest`、`previous`、`exact`。
• `linear` 分段直線加權；`pchip` 保形三次 Hermite；`nearest` 取最近節點且中點取較早者；`previous` 保持在時刻之前的最近節點；`exact` 只接受精確命中。預測座標必須有限、嚴格遞增並覆蓋全部觀測，預設不外推。
• 多欄可寫 `fit disp, mises = ...`，再設 `loss sse`、`loss std_sse` 等目標與 `weight`。

**檢查、授權與試算**
• F4 不匯入也不執行 Python，消耗 0 FE；它報告來源、摘要、入口、實參、表號、行段、輸出名、推斷角色與缺測策略。實際回傳形狀、預測座標範圍、固定軸與插值結果需在試算或執行時確認。
• 執行外部預測必須明確授權摘要：主視窗 F5 會確認；CLI 用 `--trust-python <python_digest>`；SDK 用 `trust_python=plan["python_digest"]`。`trust_python` 只能由宿主以 `sdk.run` 關鍵字或 CLI 參數傳入，不能由 JSON 請求欄位或模型文字讀入。
• 主視窗的「試算一次」與「步長複核」可先驗證；程式也可用 `sdk.run(..., probe="once"|"step", trial_at=[...])` 與 CLI `--probe once|step`。預設使用目前位置或指定試驗參數；`step` 只對宣告並實際使用僅關鍵字參數 `step_scale=1.0` 的步進入門做兩次真實 FE，第二次傳 `0.5`。
• 修改 Python 檔或內嵌來源後摘要失效，必須重新檢查與授權。外部程式依目前帳號執行，屬於受信任的本機程式碼。

主視窗「簡要說明」與「詳細說明」使用這份內容；「補全宣告」可把推斷角色預覽寫回明確宣告。詳細說明逐步解釋語法、回傳值、切片、插值、誤差、診斷、效能與排錯。""",
    "ja_JP": """予測モデルでは Python が一組のパラメーターから予測値を計算し、mathParam がパラメーター推定、観測との整列、サンプリング、誤差集計、診断を担当します。`fit y = a*x + b` のような直接数式は従来どおり使えます。

<<DSL_INTRO>>
<<DSL_TOUR>>

**最短の使い方**
<<BRIEF>>

**忘れない規則**
• `fit` 左辺の従属変数は必須です。`fit y = ...`、`fit z = ...`、`fit disp, mises = ...` のように y や z を省略しません。
• `predict python 入口名 from "file.py"` はファイルを読み込みます。もう一つの方法は `predict python 入口名` の直後に独立したバッククォートフェンスを置き、通常の Python モジュールを書きます。入口ごとにどちらか一方です。
• `fit` 右辺で入口を呼びます。`signal(x, b1, b2, b3, b4)` は表ごとに列全体を受け取り、`creep(table, ...)` は問題内の表カタログ全体を一度受け取って `t.id` ごとの結果を返します。
• Python の表ハンドルは `t.id`、`t.name`、`t.meta`、`t.row_numbers`、`t["time"]`、`t[:50]` を提供します。DSL の `table[1]` と `table[1][1:50]` は 1 始まり両端包含、Python は 0 始まり右端非包含です。
• 任意で `prepare(table)` を定義すると問題ごとに一度だけ準備し、戻り値が入口の任意の `context` キーワード引数（推奨 `*, context=None`）に渡されます。`align` を使う呼び出しでは、返した `axes` が表ごとの固定予測格子として使われます。

**返す形**
• 行順の直接予測は、単一応答ならベクトル、複数なら `disp` や `mises` をキーとする写像です。
• 任意格子の曲線は `axis` と `values`。等間隔なら `start` と正の `step`、`values` でも表せます。
• 表カタログでは「元の表番号 → 上記の結果」を返します。`prepare` が `axes` を用意した表は `values` だけでも構いません。
• `fit` 左辺の各応答と同名の出力が必要です。各列の長さは共通の予測軸に合わせます。補助列も描画に使えます。
• `observed_table` で観測点を描き、`aligned_table` で同じ座標の予測値、`residuals` で予測値から観測値を引いた残差を確認します。`trajectory_table` では記録された節点だけで曲線全体を描きます。

**整列**
• `align` なしでは入力行順に直接比較します。座標が違い長さだけ同じ場合は行対応とみなさず `align` を書きます。
• `align 座標列 方法`、例えば `align time linear`。方法は `linear`（既定）、`pchip`、`nearest`、`previous`、`exact` です。
• `linear` は区間ごとの直線補間、`pchip` は形状保存三次 Hermite、`nearest` は最近節点で同距離なら早い方、`previous` は観測時刻以前の最後の節点を保持、`exact` は節点一致だけを受け入れます。予測座標は有限で厳密増加し全観測を覆う必要があり、既定では外挿しません。
• 複数応答は `fit disp, mises = ...` と書き、`loss sse`、`loss std_sse` などの目的や `weight` を指定します。

**検査、許可、試算**
• F4 は Python をインポートも実行もせず 0 FE です。出所、ダイジェスト、入口、引数、表番号、行範囲、出力名、推論ロール、欠測方針を報告します。実際の戻り形状、予測座標範囲、固定軸、補間結果は試算または実行時に確認します。
• 外部予測の実行にはそのダイジェストへの明示許可が必要です。デスクトップ F5 は確認し、CLI は `--trust-python <python_digest>`、SDK は `trust_python=plan["python_digest"]` を使います。`trust_python` はホストが `sdk.run` キーワードか CLI 引数で明示する場合だけで、JSON 要求やモデル本文からは読みません。
• デスクトップの「一度試算」「ステップ確認」で先に検証できます。プログラムからは `sdk.run(..., probe="once"|"step", trial_at=[...])`、CLI は `--probe once|step` です。既定は現在位置または指定した試算点で、`step` はキーワード専用 `step_scale=1.0` を宣言して実際に使う漸化式・積分器だけに二回の実 FE を実行し、二回目は `0.5` を渡します。
• Python ファイルやインライン文字列を変更するとダイジェストが無効になるため、再検査と再許可が必要です。外部コードは現在のアカウントで動く信頼済みローカルコードです。

デスクトップの「クイックヘルプ」と「詳細ヘルプ」がこの内容を表示し、「宣言を補完」で推論した役割を明示宣言へ書き戻せます。詳細ヘルプは構文、戻り値、スライス、補間、誤差、診断、性能、トラブル対応を順に説明します。""",
    "es_ES": """Los modelos de predicción permiten que Python calcule una predicción a partir de un vector de parámetros, mientras mathParam realiza la estimación, alineación con observaciones, muestreo, agregación de errores y diagnósticos. Las fórmulas directas como `fit y = a*x + b` siguen funcionando igual.

<<DSL_INTRO>>
<<DSL_TOUR>>

**Inicio rápido**
<<BRIEF>>

**Reglas esenciales**
• La respuesta izquierda de `fit` es obligatoria. Escriba `fit y = ...`, `fit z = ...` o `fit disp, mises = ...`; nunca se omiten y o z.
• `predict python entrada from "file.py"` carga un archivo. También puede escribir `predict python entrada` y colocar un módulo Python normal dentro de una valla independiente de acentos graves. Elija una sola fuente por entrada.
• La llamada a la derecha de `fit` invoca la entrada: `signal(x, b1, b2, b3, b4)` recibe la columna completa de cada tabla, mientras `creep(table, ...)` recibe una vez todo el catálogo de tablas y devuelve resultados indexados por `t.id`.
• Un identificador de tabla en Python expone `t.id`, `t.name`, `t.meta`, `t.row_numbers`, `t["time"]` y `t[:50]`. Las referencias DSL `table[1]` y `table[1][1:50]` empiezan en 1 e incluyen ambos extremos; Python empieza en 0 y excluye el extremo derecho.
• El opcional `prepare(table)` se ejecuta una vez por tarea y su resultado llega a la entrada por el argumento opcional `context` (recomendado `*, context=None`). Con `align`, un mapa `axes` proporciona coordenadas fijas para cada tabla.

**Formas de retorno**
• Valores directos por fila: un vector para un solo respuesta, o un mapa desde nombres como `disp` y `mises` hacia vectores.
• Curvas en cualquier malla: `axis` más `values`. Una malla uniforme puede usar `start`, `step` positivo y `values`.
• En modo catálogo devuelva «id original de tabla → cualquiera de los resultados anteriores». Si `prepare` dio `axes`, puede devolver solo `values`.
• Cada respuesta a la izquierda de `fit` requiere una salida con el mismo nombre. Todos los vectores deben tener la longitud del eje común. Las columnas auxiliares se pueden representar.
• Dibuje los puntos de `observed_table`. Consulte `aligned_table` para la predicción en esas coordenadas y `residuals` para la predicción menos la observación. `trajectory_table` traza la curva completa solo con los nodos registrados.

**Alineación**
• Sin `align` se comparan fila por fila en orden de entrada. Igual longitud con coordenadas distintas no prueba correspondencia; añada `align`.
• Escriba `align columna_coordenada método`, por ejemplo `align time linear`. Los métodos son `linear` (predeterminado), `pchip`, `nearest`, `previous` y `exact`.
• `linear` interpola segmentos rectos; `pchip` usa Hermite cúbico que conserva la forma; `nearest` elige el nodo más próximo y, en empate, el anterior; `previous` mantiene el último nodo no posterior; `exact` solo acepta coincidencias exactas. Las coordenadas deben ser finitas, estrictamente crecientes y cubrir todas las observaciones. No se extrapola por defecto.
• Varias respuestas se escriben `fit disp, mises = ...`, seguidas de `loss sse`, `loss std_sse`, otros objetivos o `weight`.

**Comprobación, confianza y pruebas**
• F4 nunca importa ni ejecuta Python y consume 0 FE. Informa fuentes, resúmenes, entradas, argumentos, ids de tabla, rangos de filas, nombres de salida, papeles inferidos y política de faltantes. La forma real de retorno, los rangos de coordenadas, los ejes fijos y la interpolación se confirman en una prueba o ejecución.
• Ejecutar predicción externa exige confianza explícita para ese resumen. El escritorio F5 lo confirma; CLI usa `--trust-python <python_digest>`; SDK usa `trust_python=plan["python_digest"]`. `trust_python` solo puede venir de una palabra clave explícita del host en `sdk.run` o de una opción CLI, nunca de un campo JSON ni del texto del modelo.
• «Probar una vez» y «Revisar paso» del escritorio sirven para validar antes. Desde código use `sdk.run(..., probe="once"|"step", trial_at=[...])`; en CLI `--probe once|step`. El ensayo usa el punto actual o los parámetros dados; `step` solo sirve para integradores que declaren y usen realmente `step_scale=1.0` como argumento solo palabra clave, con dos FE reales y valores `1.0` y después `0.5`.
• Editar el archivo Python o el texto incrustado invalida el resumen; compruebe y autorice otra vez. El código externo se ejecuta con la cuenta actual como código local de confianza.

Las entradas «Ayuda rápida» y «Ayuda detallada» muestran este material. «Completar declaraciones» escribe en forma explícita los roles inferidos. La ayuda detallada explica sintaxis, retornos, cortes, interpolación, objetivos, diagnósticos, rendimiento y resolución de problemas.""",
    "de_DE": """Vorhersagemodelle lassen Python aus einem Parametervektor Vorhersagen berechnen, während mathParam Parameterschätzung, Ausrichtung an Beobachtungen, Abtastung, Fehlerzusammenfassung und Diagnose übernimmt. Direkte Formeln wie `fit y = a*x + b` funktionieren weiter.

<<DSL_INTRO>>
<<DSL_TOUR>>

**Schnellstart**
<<BRIEF>>

**Wichtige Regeln**
• Die Antwort links von `fit` ist Pflicht. Schreiben Sie `fit y = ...`, `fit z = ...` oder `fit disp, mises = ...`; y oder z wird nie weggelassen.
• `predict python Eintrag from "file.py"` lädt eine Datei. Alternativ schreiben Sie `predict python Eintrag` und setzen ein normales Python-Modul zwischen einen eigenständigen Backtick-Zaun. Pro Eintrag ist genau eine Quelle erlaubt.
• Der Aufruf rechts von `fit` ruft den Eintrag auf: `signal(x, b1, b2, b3, b4)` erhält je Tabelle die ganze Spalte, während `creep(table, ...)` den gesamten Tabellenkatalog einmal erhält und Ergebnisse nach `t.id` liefert.
• Ein Python-Tabellen-Handle bietet `t.id`, `t.name`, `t.meta`, `t.row_numbers`, `t["time"]` und `t[:50]`. DSL-Referenzen `table[1]` und `table[1][1:50]` beginnen bei 1 und schließen beide Enden ein; Python beginnt bei 0 und schließt rechts aus.
• Ein optionales `prepare(table)` läuft einmal pro Aufgabe, und sein Ergebnis kommt über das optionale Schlüsselwortargument `context` (empfohlen `*, context=None`) zum Eintrag. Bei einem Aufruf mit `align` liefert ein `axes`-Mapping feste Vorhersageachsen je Tabelle.

**Rückgabeformen**
• Direkt zeilenbezogen: ein Vektor für eine Antwort oder eine Zuordnung von Namen wie `disp` und `mises` zu Vektoren.
• Kurven auf beliebigem Raster: `axis` und `values`. Gleichmäßige Raster dürfen `start`, positives `step` und `values` nutzen.
• Im Katalogmodus gilt „ursprüngliche Tabellen-ID → eine der obigen Formen“. Hat `prepare` die `axes` geliefert, genügt `values`.
• Für jede Zielgröße links von `fit` ist eine gleichnamige Ausgabe nötig. Alle Vektoren müssen so lang wie die gemeinsame Achse sein. Zusatzspalten lassen sich zeichnen.
• Zeichnen Sie die Punkte aus `observed_table`. `aligned_table` liefert die Vorhersagen an diesen Punkten, `residuals` die Vorhersage minus Messwert. `trajectory_table` zeigt die gesamte Kurve nur mit aufgezeichneten Knoten.

**Ausrichtung**
• Ohne `align` werden Vektoren zeilenweise in Eingabereihenfolge verglichen. Gleiche Länge bei anderen Koordinaten belegt keine Zeilenzuordnung; dann `align` angeben.
• Schreiben Sie `align Koordinatenspalte Methode`, etwa `align time linear`. Methoden sind `linear` (Standard), `pchip`, `nearest`, `previous` und `exact`.
• `linear` nutzt abschnittsweise Geraden; `pchip` formbewahrenden kubischen Hermite; `nearest` den nächsten Knoten und bei Gleichstand den früheren; `previous` hält den letzten Knoten nicht nach der Beobachtung; `exact` akzeptiert nur Knotentreffer. Koordinaten müssen endlich, streng steigend und vollständig sein. Extrapolation ist standardmäßig verboten.
• Mehrere Antworten lassen sich als `fit disp, mises = ...` schreiben, gefolgt von `loss sse`, `loss std_sse`, anderen Zielen oder `weight`.

**Prüfung, Freigabe und Probeläufe**
• F4 importiert und führt Python nie aus und kostet 0 FE. Es meldet Quellen, Digests, Einträge, Argumente, Tabellen-IDs, Zeilenbereiche, Ausgabenamen, abgeleitete Rollen und Fehlwertstrategie. Tatsächliche Rückgabeform, Vorhersagebereiche, feste Achsen und Interpolation werden erst bei Probelauf oder Ausführung bestätigt.
• Die Ausführung externer Vorhersagen braucht ausdrückliche Freigabe für den Digest. Desktop-F5 fragt nach; CLI nutzt `--trust-python <python_digest>`; SDK nutzt `trust_python=plan["python_digest"]`. `trust_python` darf nur aus einem ausdrücklichen Host-Schlüsselwort von `sdk.run` oder einer CLI-Option kommen, nie aus JSON-Feldern oder Modelltext.
• „Einmal probieren“ und „Schritt prüfen“ validieren vorab. Programmatisch stehen `sdk.run(..., probe="once"|"step", trial_at=[...])` und CLI `--probe once|step` bereit. Standard ist der aktuelle Punkt oder die angegebenen Versuchsparameter; `step` gilt nur für Integratoren, die das Keyword-only-Argument `step_scale=1.0` deklarieren und tatsächlich nutzen, und führt zwei echte FE mit `1.0` und danach `0.5` aus.
• Änderungen an Python-Datei oder Inline-Text machen den Digest ungültig; erneut prüfen und freigeben. Externer Code läuft unter dem aktuellen Konto als vertrauenswürdiger lokaler Code.

Die Desktop-Einträge „Kurzhilfe“ und „Ausführliche Hilfe“ zeigen diese Texte. „Deklarationen vervollständigen“ schreibt abgeleitete Rollen ausdrücklich zurück. Die ausführliche Hilfe erklärt Syntax, Rückgaben, Ausschnitte, Interpolation, Ziele, Diagnose, Leistung und Fehlersuche.""",
    "fr_FR": """Les modèles de prédiction permettent à Python de calculer une prédiction à partir d’un vecteur de paramètres, tandis que mathParam assure l’estimation, l’alignement aux observations, l’échantillonnage, l’agrégation des erreurs et les diagnostics. Les formules directes comme `fit y = a*x + b` restent inchangées.

<<DSL_INTRO>>
<<DSL_TOUR>>

**Démarrage rapide**
<<BRIEF>>

**Règles essentielles**
• La réponse à gauche de `fit` est obligatoire. Écrivez `fit y = ...`, `fit z = ...` ou `fit disp, mises = ...` ; y ou z n’est jamais omis.
• `predict python entrée from "file.py"` charge un fichier. Sinon, écrivez `predict python entrée` puis placez un module Python ordinaire entre des clôtures autonomes d’accents graves. Choisissez une seule source par entrée.
• L’appel à droite de `fit` appelle l’entrée : `signal(x, b1, b2, b3, b4)` reçoit la colonne entière par table, tandis que `creep(table, ...)` reçoit une fois tout le catalogue de tables et renvoie des résultats indexés par `t.id`.
• Un handle de table Python expose `t.id`, `t.name`, `t.meta`, `t.row_numbers`, `t["time"]` et `t[:50]`. Les références DSL `table[1]` et `table[1][1:50]` commencent à 1 et sont fermées ; Python commence à 0 et exclut la borne droite.
• Un `prepare(table)` facultatif s’exécute une fois par tâche et son résultat arrive par l’argument facultatif `context` (recommandé `*, context=None`). Pour un appel avec `align`, une correspondance `axes` fournit des coordonnées fixes par table.

**Formes de retour**
• Valeurs directes ligne à ligne : un vecteur pour une réponse, ou une correspondance de noms comme `disp` et `mises` vers des vecteurs.
• Courbes sur grille libre : `axis` et `values`. Une grille régulière peut utiliser `start`, un `step` positif et `values`.
• En mode catalogue, renvoyez « identifiant original de table → l’une des formes ci-dessus ». Si `prepare` a fourni `axes`, `values` suffit.
• Chaque réponse à gauche de `fit` exige une sortie du même nom. Tous les vecteurs doivent avoir la longueur de l’axe commun. Les colonnes auxiliaires peuvent servir au tracé.
• Tracez les points de `observed_table`. Consultez `aligned_table` pour les prédictions à ces coordonnées et `residuals` pour la prédiction moins l’observation. `trajectory_table` donne la courbe complète à partir des seuls nœuds enregistrés.

**Alignement**
• Sans `align`, les vecteurs sont comparés ligne à ligne dans l’ordre d’entrée. Même longueur avec des coordonnées différentes ne prouve pas la correspondance ; ajoutez `align`.
• Écrivez `align colonne_coordonnée méthode`, par exemple `align time linear`. Les méthodes sont `linear` (par défaut), `pchip`, `nearest`, `previous` et `exact`.
• `linear` interpole par segments droits ; `pchip` utilise Hermite cubique conservant la forme ; `nearest` prend le nœud le plus proche et le plus ancien à égalité ; `previous` maintient le dernier nœud non postérieur ; `exact` n’accepte que les correspondances exactes. Les coordonnées doivent être finies, strictement croissantes et couvrir toutes les observations. L’extrapolation est refusée par défaut.
• Plusieurs réponses s’écrivent `fit disp, mises = ...`, puis `loss sse`, `loss std_sse`, d’autres objectifs ou `weight`.

**Vérification, confiance et essais**
• F4 n’importe ni n’exécute Python et coûte 0 FE. Il indique les sources, résumés, entrées, arguments, identifiants de tables, plages de lignes, noms de sortie, rôles inférés et politique des manquants. La forme réelle des retours, les plages de coordonnées, les axes fixes et l’interpolation sont confirmés lors d’un essai ou d’une exécution.
• Exécuter une prédiction externe exige une confiance explicite pour ce résumé. Le bureau F5 la confirme ; la CLI utilise `--trust-python <python_digest>` ; le SDK utilise `trust_python=plan["python_digest"]`. `trust_python` ne peut venir que d’un mot-clé explicite de l’hôte dans `sdk.run` ou d’une option CLI, jamais d’un champ JSON ou du texte du modèle.
• « Essayer une fois » et « Vérifier le pas » valident d’abord. En code, utilisez `sdk.run(..., probe="once"|"step", trial_at=[...])` et en CLI `--probe once|step`. L’essai prend le point courant ou les paramètres donnés ; `step` ne vaut que pour un intégrateur qui déclare et utilise réellement l’argument mot-clé réservé `step_scale=1.0`, avec deux FE réelles à `1.0` puis `0.5`.
• Modifier le fichier Python ou le texte intégré invalide le résumé ; vérifiez et autorisez de nouveau. Le code externe s’exécute sous le compte courant comme code local de confiance.

Les entrées « Aide rapide » et « Aide détaillée » affichent ces textes. « Compléter les déclarations » écrit les rôles déduits en clair. L’aide détaillée explique syntaxe, retours, tranches, interpolation, objectifs, diagnostics, performances et dépannage.""",
    "pt_BR": """Modelos de previsão permitem que Python calcule uma previsão a partir de um vetor de parâmetros, enquanto mathParam cuida da estimativa, alinhamento às observações, amostragem, agregação de erros e diagnósticos. Fórmulas diretas como `fit y = a*x + b` continuam iguais.

<<DSL_INTRO>>
<<DSL_TOUR>>

**Uso rápido**
<<BRIEF>>

**Regras essenciais**
• A resposta à esquerda de `fit` é obrigatória. Escreva `fit y = ...`, `fit z = ...` ou `fit disp, mises = ...`; y ou z nunca é omitido.
• `predict python entrada from "file.py"` carrega um arquivo. Como alternativa, escreva `predict python entrada` e coloque um módulo Python comum entre cercas autônomas de crases. Escolha apenas uma fonte por entrada.
• A chamada à direita de `fit` invoca a entrada: `signal(x, b1, b2, b3, b4)` recebe a coluna inteira por tabela, enquanto `creep(table, ...)` recebe uma vez todo o catálogo de tabelas e devolve resultados por `t.id`.
• Um identificador de tabela em Python expõe `t.id`, `t.name`, `t.meta`, `t.row_numbers`, `t["time"]` e `t[:50]`. As referências DSL `table[1]` e `table[1][1:50]` começam em 1 e incluem os dois extremos; Python começa em 0 e exclui o extremo direito.
• Um `prepare(table)` opcional roda uma vez por tarefa e seu resultado chega à entrada pelo argumento opcional `context` (recomendado `*, context=None`). Com `align`, um mapa `axes` fornece eixos preditivos fixos para cada tabela.

**Formas de retorno**
• Valores diretos por linha: um vetor para uma resposta, ou um mapa de nomes como `disp` e `mises` para vetores.
• Curvas em qualquer malha: `axis` mais `values`. Uma malha uniforme pode usar `start`, `step` positivo e `values`.
• No modo catálogo, devolva «id original da tabela → uma das formas acima». Se `prepare` forneceu `axes`, basta `values`.
• Cada resposta à esquerda de `fit` exige uma saída com o mesmo nome. Todos os vetores devem ter o comprimento do eixo comum. As colunas auxiliares podem ser usadas no gráfico.
• Trace os pontos de `observed_table`. Consulte `aligned_table` para as previsões nessas coordenadas e `residuals` para a previsão menos a observação. `trajectory_table` mostra a curva completa usando apenas os nós registrados.

**Alinhamento**
• Sem `align`, os vetores são comparados linha a linha na ordem de entrada. Mesmo comprimento com coordenadas diferentes não prova correspondência; use `align`.
• Escreva `align coluna_coordenada método`, por exemplo `align time linear`. Os métodos são `linear` (padrão), `pchip`, `nearest`, `previous` e `exact`.
• `linear` interpola segmentos retos; `pchip` usa Hermite cúbico que preserva a forma; `nearest` escolhe o nó mais próximo e, no empate, o anterior; `previous` mantém o último nó não posterior; `exact` só aceita coincidências exatas. As coordenadas devem ser finitas, estritamente crescentes e cobrir todas as observações. Extrapolação é rejeitada por padrão.
• Várias respostas podem ser escritas `fit disp, mises = ...`, seguidas de `loss sse`, `loss std_sse`, outros objetivos ou `weight`.

**Verificação, confiança e testes**
• F4 nunca importa nem executa Python e consome 0 FE. Informa fontes, resumos, entradas, argumentos, ids de tabela, intervalos de linhas, nomes de saída, papéis inferidos e política de ausentes. A forma real de retorno, faixas de coordenadas, eixos fixos e interpolação são confirmados em um teste ou execução.
• Executar previsão externa exige confiança explícita no resumo. O desktop F5 confirma; a CLI usa `--trust-python <python_digest>`; o SDK usa `trust_python=plan["python_digest"]`. `trust_python` só pode vir de um argumento explícito do host em `sdk.run` ou opção CLI, nunca de campo JSON ou texto do modelo.
• «Testar uma vez» e «Revisar passo» validam antes. No código use `sdk.run(..., probe="once"|"step", trial_at=[...])`; na CLI, `--probe once|step`. O teste usa o ponto atual ou os parâmetros informados; `step` só serve a integradores que declarem e usem realmente o argumento somente palavra-chave `step_scale=1.0`, realizando dois FE reais com `1.0` e depois `0.5`.
• Alterar o arquivo Python ou o texto embutido invalida o resumo; verifique e autorize novamente. Código externo roda sob a conta atual como código local confiável.

As entradas «Ajuda rápida» e «Ajuda detalhada» exibem estes textos. «Completar declarações» grava papéis inferidos explicitamente. A ajuda detalhada cobre sintaxe, retornos, fatias, interpolação, objetivos, diagnósticos, desempenho e solução de problemas.""",
    "ko_KR": """예측 모델은 Python이 매개변수 벡터로 예측값을 계산하고 mathParam이 매개변수 추정, 관측 정렬, 샘플링, 오차 집계, 진단을 맡는 구조입니다. `fit y = a*x + b` 같은 직접 수식은 기존대로 동작합니다.

<<DSL_INTRO>>
<<DSL_TOUR>>

**가장 짧은 사용법**
<<BRIEF>>

**반드시 기억할 규칙**
• `fit` 왼쪽의 종속 변수는 필수입니다. `fit y = ...`, `fit z = ...`, `fit disp, mises = ...`처럼 y나 z를 생략하지 않습니다.
• `predict python 이름 from "file.py"`는 파일을 읽습니다. 또는 `predict python 이름` 아래에 독립 백틱 울타리를 두고 일반 Python 모듈을 넣습니다. 진입점마다 파일이나 인라인 중 하나만 고릅니다.
• `fit` 오른쪽의 호출이 진입점을 실행합니다. `signal(x, b1, b2, b3, b4)`는 표마다 열 전체를 받고, `creep(table, ...)`는 문제의 전체 표 카탈로그를 한 번 받아 `t.id`를 키로 결과를 돌려줍니다.
• Python 표 핸들은 `t.id`, `t.name`, `t.meta`, `t.row_numbers`, `t["time"]`, `t[:50]`을 제공합니다. DSL의 `table[1]`, `table[1][1:50]`은 1 시작 양 끝 포함이고 Python은 0 시작 오른쪽 제외입니다.
• 선택 사항인 `prepare(table)`은 작업마다 한 번 준비하며 결과가 진입점의 선택적 `context` 인수(권장 `*, context=None`)로 전달됩니다. `align`을 쓰는 호출에서는 반환한 `axes`가 표별 고정 예측 격자로 사용됩니다.

**반환 형태**
• 입력 행과 직접 대응하는 값은 단일 응답이면 벡터, 여러 응답이면 `disp`, `mises` 같은 이름에서 벡터로 가는 매핑입니다.
• 임의 격자 곡선은 `axis`와 `values`입니다. 등간격 격자는 `start`, 양의 `step`, `values`로 쓸 수 있습니다.
• 표 카탈로그 모드에서는 “원래 표 번호 → 위 결과 중 하나”를 반환합니다. `prepare`가 `axes`를 제공하면 `values`만 써도 됩니다.
• `fit` 왼쪽의 각 응답과 이름이 같은 출력이 필요합니다. 각 벡터의 길이는 공통 예측 축의 길이와 같아야 합니다. 보조 열도 그래프에 사용할 수 있습니다.
• `observed_table`의 관측점을 그립니다. 같은 좌표의 예측값은 `aligned_table`, 예측값에서 관측값을 뺀 잔차는 `residuals`에서 확인합니다. `trajectory_table`은 기록된 노드만으로 전체 곡선을 나타냅니다.

**정렬**
• `align`을 쓰지 않으면 입력 행 순서대로 직접 비교합니다. 좌표가 다르고 길이만 같다면 행 대응을 가정할 수 없으므로 `align`을 씁니다.
• `align 좌표열 방법`, 예: `align time linear`. 방법은 `linear`(기본), `pchip`, `nearest`, `previous`, `exact`입니다.
• `linear`는 구간 선형 가중, `pchip`은 형상 보존 3차 Hermite, `nearest`는 가장 가까운 노드이며 중점 동률이면 더 이른 노드, `previous`는 관측 시각보다 늦지 않은 마지막 노드 유지, `exact`는 정확히 일치하는 노드만 받습니다. 예측 좌표는 유한하고 엄격히 증가하며 모든 관측을 덮어야 하고 기본 외삽은 거부됩니다.
• 여러 응답은 `fit disp, mises = ...`처럼 쓰고 `loss sse`, `loss std_sse` 같은 목표와 `weight`를 지정합니다.

**검사, 신뢰, 시험 실행**
• F4는 Python을 가져오거나 실행하지 않으며 0 FE입니다. 출처, 요약, 진입점, 인수, 표 번호, 행 범위, 출력 이름, 추론 역할, 결측 정책을 보고합니다. 실제 반환 모양, 예측 좌표 범위, 고정 축, 보간 결과는 시험 또는 실행에서 확인합니다.
• 외부 예측 실행에는 그 요약에 대한 명시적 신뢰가 필요합니다. 데스크톱 F5가 확인하며 CLI는 `--trust-python <python_digest>`, SDK는 `trust_python=plan["python_digest"]`를 씁니다. `trust_python`은 호스트가 `sdk.run` 키워드나 CLI 옵션으로 명시할 때만 받으며 JSON 요청 필드나 모델 본문에서 읽지 않습니다.
• 데스크톱의 “한 번 시험”과 “단계 검토”로 먼저 검증할 수 있습니다. 코드에서는 `sdk.run(..., probe="once"|"step", trial_at=[...])`, CLI는 `--probe once|step`을 씁니다. 기본 시험은 현재 위치 또는 지정한 시험 매개변수를 사용하며 `step`은 키워드 전용 `step_scale=1.0`을 선언하고 실제로 쓰는 재귀·적분 함수에만 두 번의 실제 FE를 수행하며 두 번째에는 `0.5`를 넘깁니다.
• Python 파일이나 인라인 텍스트를 고치면 요약이 무효가 되므로 다시 검사하고 허용해야 합니다. 외부 코드는 현재 계정의 신뢰된 로컬 코드로 실행됩니다.

데스크톱의 “간단 도움말”과 “상세 도움말”이 이 내용을 보여 주며 “선언 완성”은 추론한 역할을 명시적 선언으로 되돌려 씁니다. 상세 도움말은 문법, 반환값, 슬라이스, 보간, 오차, 진단, 성능, 문제 해결을 차례로 설명합니다.""",
    "ru_RU": """Модели предсказания позволяют Python вычислять прогноз по вектору параметров, а mathParam отвечает за оценивание параметров, выравнивание с наблюдениями, выборку по координате, суммирование ошибок и диагностику. Прямые формулы вроде `fit y = a*x + b` работают как прежде.

<<DSL_INTRO>>
<<DSL_TOUR>>

**Быстрый старт**
<<BRIEF>>

**Главные правила**
• Зависимая переменная слева от `fit` обязательна. Пишите `fit y = ...`, `fit z = ...` или `fit disp, mises = ...`; y или z не опускаются.
• `predict python имя from "file.py"` загружает файл. Либо напишите `predict python имя` и поместите обычный модуль Python между отдельными строками обратных кавычек. Для каждой записи выберите только один источник.
• Вызов справа от `fit` обращается к записи: `signal(x, b1, b2, b3, b4)` получает весь столбец каждой таблицы, а `creep(table, ...)` один раз получает весь каталог таблиц и возвращает результаты по `t.id`.
• Дескриптор таблицы в Python даёт `t.id`, `t.name`, `t.meta`, `t.row_numbers`, `t["time"]` и `t[:50]`. Ссылки DSL `table[1]` и `table[1][1:50]` начинаются с 1 и включают оба конца; Python начинается с 0 и исключает правый конец.
• Необязательный `prepare(table)` выполняется один раз на задачу, его результат попадает в запись через необязательный аргумент `context` (рекомендуется `*, context=None`). При вызове с `align` отображение `axes` задаёт фиксированные оси предсказания для каждой таблицы.

**Формы результата**
• Прямые построчные значения: один вектор для одного отклика или отображение имён вроде `disp` и `mises` в векторы.
• Кривые на произвольной сетке: `axis` и `values`. Для равномерной сетки допустимы `start`, положительный `step` и `values`.
• В режиме каталога верните «исходный id таблицы → один из результатов выше». Если `prepare` дал `axes`, достаточно одного `values`.
• Для каждого отклика слева от `fit` нужен одноимённый выход. Длина всех векторов должна совпадать с длиной общей оси. Дополнительные столбцы можно использовать для графиков.
• Нанесите точки из `observed_table`. В `aligned_table` приведены прогнозы в этих точках, в `residuals` из прогноза вычтено наблюдение. Для полной кривой в `trajectory_table` используются только записанные узлы.

**Выравнивание**
• Без `align` векторы сравниваются построчно в порядке входа. Одинаковая длина при разных координатах не доказывает построчное соответствие; добавьте `align`.
• Напишите `align столбец_координаты метод`, например `align time linear`. Методы: `linear` (по умолчанию), `pchip`, `nearest`, `previous`, `exact`.
• `linear` строит линейную интерполяцию по отрезкам; `pchip` — сохраняющий форму кубический Эрмит; `nearest` берёт ближайший узел, а при равенстве более ранний; `previous` удерживает последний узел не позже наблюдения; `exact` допускает только точные попадания. Координаты должны быть конечными, строго возрастающими и покрывать все наблюдения. Экстраполяция по умолчанию запрещена.
• Несколько откликов пишутся `fit disp, mises = ...`, затем можно указать `loss sse`, `loss std_sse`, другие цели или `weight`.

**Проверка, доверие и пробные запуски**
• F4 никогда не импортирует и не выполняет Python и расходует 0 FE. Он сообщает источники, дайджесты, записи, аргументы, id таблиц, диапазоны строк, имена результатов, выведенные роли и политику пропусков. Фактические форма результата, диапазоны координат, фиксированные оси и интерполяция подтверждаются только при пробном или рабочем запуске.
• Запуск внешнего предсказания требует явного доверия к этому дайджесту. F5 на рабочем столе подтверждает его; CLI использует `--trust-python <python_digest>`; SDK — `trust_python=plan["python_digest"]`. `trust_python` принимается только из явного аргумента хоста `sdk.run` или опции CLI и никогда не читается из JSON-запроса или текста модели.
• «Пробный запуск» и «Проверка шага» на рабочем столе помогают проверить модель заранее. В коде используйте `sdk.run(..., probe="once"|"step", trial_at=[...])`, в CLI — `--probe once|step`. По умолчанию берётся текущая или заданная пробная точка; режим `step` подходит только интегратору, который объявил и реально использует keyword-only аргумент `step_scale=1.0`, и делает два реальных FE со значениями `1.0`, затем `0.5`.
• Изменение Python-файла или встроенного текста делает дайджест недействительным: проверьте и разрешите снова. Внешний код работает под текущей учётной записью как доверенный локальный код.

Пункты «Краткая справка» и «Подробная справка» показывают эти тексты. «Дополнить объявления» записывает выведенные роли явно. Подробная справка последовательно объясняет синтаксис, результаты, срезы, интерполяцию, ошибки, диагностику, производительность и поиск неполадок.""",
}


_DETAILED = {
    "zh_CN": """<<DSL_INTRO>>
<<DSL_TOUR>>

一、定位与边界
• 你负责描述模型：数学公式，或者一个 Python 函数根据参数计算预测值；mathParam 负责参数搜索、观测表绑定、坐标取样、权重、误差函数、预算、日志与结果追溯。
• 外部预测不是另一种求解器。`using python` 不存在，`predict python` 只登记预测入口；求解器仍由 `using`、`chain` 或自动选择决定。
• 本功能是 mathParam 自己的语法，解析器只处理 mathParam DSL。普通 `fit y = a*x + b`、`solve`、`minimize`、动态系统等既有模型保持原有行为。
• 桌面、CMD 和 Python SDK 使用同一份解析与检查结果。三者对参数角色、预测调用、表号、行号、误差和 FE 计数应一致。

二、最小可运行结构与声明顺序
• 推荐顺序：`question` 标题 → `predict` 入口（文件或内嵌）→ `real` / `given` 参数与常量 → `fit` 调用 → `table` 数据 → 可选 `loss`、`weight`、`missing`、`using`、`tune`。
• `fit` 等号左侧必须明确写因变量：单列为 `fit y = ...`，平面拟合为 `fit z = ...`，多列为 `fit disp, mises = ...`。省略 y 或 z 的旧提案写法不采用。
• 只有出现在公式或外部调用实参中的未绑定裸标量才会被推断为待优化参数；显式 `real` 声明优先。列名、`given`、`let`、局部变量不会擅自增加优化自由度。
• 入口返回值必须提供 `fit` 左侧要求的每个名字。额外命名的输出可以用于诊断或绘图，但不应改变必需输出的名称和顺序要求。
<<MINIMAL>>

三、文件与内嵌 Python
• 文件形式：`predict python 入口名 from "signal_model.py"`。相对路径以当前已保存 `.mp` 文件所在文件夹为基准；内存中尚未保存的文本应提供显式基目录，不能猜工作目录。
• 内嵌形式：`predict python 入口名` 的下一行以独立一行至少三个反引号开始，再由同长度、只含反引号的独立结束行闭合。内部代码保持原样，缩进、注释、字符串和多行内容不交给 DSL 解析。
• 一个入口只能在文件与本体内嵌二选一。需要保存包含反引号的源码时，外层可以使用更长围栏。漏写结束围栏应在起始位置附近诊断。
• Python 语法或缩进错误要映射到外部文件位置，或映射到 `.mp` 内嵌块的实际行列，同时给出 `fit` 调用行，方便区分定义错误和调用错误。
• 文件与内嵌都记录 SHA-256 风格的内容摘要。F4 只读已声明来源并做静态解析，不导入模块、不运行顶层赋值、不解析或执行任意导入的第三方模块。
<<INLINE>>

四、表目录、表句柄与切片
• 每张 `table` 在本题内按出现顺序获得从 1 开始的稳定表号。名称可选，写 `table "K01"` 后可按名引用，名称必须唯一；`tablefile` 展开的逻辑表同样占表号。
• DSL 表号与数组索引分开：`table[1]` 是第一张表，`table["K01"]` 是命名表；`table[0]` 报错。选定表后的 `table[1][2:5, "time"]` 行号从 1 开始且包含第 2、3、4、5 行。
• Python 收到的表句柄提供 `t.id`（原一基表号）、`t.name`、`t.meta`（`with` 工况）、`t.row_numbers`（原始行号）和按列名取值的 `t["time"]`。数值列可转成只读数组交给 NumPy 等已安装库。
• 进入 Python 后使用 Python 自己的下标规则：`t["time"][:50]` 取前 50 个元素，`t["time"][-1]` 取末尾。DSL 的一基闭区间与 Python 的零基半开区间以语言边界切换，不应互相套用。
• 切片保留原表号、名称、工况和源行号。先选表再选切片，不要把“表号”和“行号”混为一个下标。
• 工况与评分范围：`with (...)` 写在列名之后、数据之前，为对应表提供 `t.meta` 且不增加参数；`on table["K01"][1:50]` 写在预测调用之后，只限定进入误差的观测行段，与调用实参里的输入切片不同。
<<TABLE_VIEW>>

五、两种调用粒度与 prepare 缓存
• 逐表调用：`fit y = signal(x, b1, b2, b3, b4)` 中传入的是该表的整列 `x` 与标量参数；每张绑定表各调用一次，返回按该表行顺序排列的直接预测或带自身坐标的曲线。
• 目录调用：`fit disp = creep(table, rate)` 把整表目录作为实参传给入口，一次调用处理本题所有绑定表。入口返回“原表号 → 结果”的字典，不能丢表、重号或按完成顺序错配。首版不要把整个目录与含义不明的裸列混用。
• 参数推断：`real` / `given` / `let` 先确定角色；函数调用中尚未绑定的裸标量才推断为待优化参数。函数内部的循环变量、局部状态、导入别名、模块名不会成为优化变量。
• 可选准备函数：同一模块可定义 `prepare(table)`。每次任务只调用一次，返回缓存对象（例如预计算数组、网格、常量矩阵，建议保持只读），并通过入口的可选关键字参数 `context` 传入（推荐写成 `*, context=None`）。入口签名可写 `def creep(table, rate, *, context=None)`。
• 固定预测轴：若 `prepare(table)` 返回包含 `axes` 的字典，例如表号到坐标向量的映射，则当对应 `fit` 调用写了 `align` 时，该表结果只需 `values`，软件自动使用这些固定坐标做对齐。
• 每次候选必须从相同初态重新计算。不能把上一组参数的末状态、缓存预测值或插值结果带入下一组参数。
<<CATALOG>>

六、返回值协议
• 直接逐行值：单响应可返回长度等于行数的一维数值向量；多响应返回形如 `{"disp": 向量, "mises": 向量}` 的映射。只有写 `align` 时，预测坐标才与观测列独立比较；不写 `align` 时按输入行顺序直接比较。
• 任意坐标曲线：返回 `axis` 和 `values`。`axis` 是一维有限、严格递增的预测坐标；`values` 始终是响应名到一维向量的映射，即使只有一个响应也要写出响应名（如 `{"axis": axis, "values": {"y": values}}`）。同一结果中的多个响应共用同一坐标轴和长度。
• 等距曲线：通过 `start`、正数 `step` 和 `values` 描述，长度 M 的坐标是 `start + k*step`（k 从 0 到 M-1）。当首末点或步长随参数变化时同样可返回这三个字段；不能用长度和观测首末值反推网格。
• 固定坐标：`prepare` 已给出该表 `axes` 且调用使用 `align` 时，返回 `{"values": ...}` 即可，不必重复 `axis`。若要返回动态坐标，应显式给出 `axis`；固定轴与显式轴建议二选一。
• 目录模式：对每个表号返回上述四种形态之一。结果键必须覆盖本次参与的表，类型可为 NumPy 数组或普通序列；所有数字必须有限，NaN/Inf、字符串、布尔和非一维形状应报可定位错误。
• 只有 `fit` 左侧要求的响应进入误差。附加输出可用于绘图和诊断；若缺少必需响应或输出长度与预测轴不符，必须停止并指出表号、响应名、期望长度和实际长度。
• 在 Excel 重绘时，用 `observed_table` 的原表坐标画观测点。`aligned_table` 给出同一坐标上的预测值，`residuals` 为预测减观测。`output_fit_rows` 按行并排显示各响应的观测、预测、残差、权重和参与标记。
• `saveTable "curve.csv" [view=trajectory_table table=1]` 导出第一张原表的完整预测轨迹。每个实际返回的积分节点占一行，含轴和已记录的辅助预测列。用轨迹自身的轴画线。没有记录就不补点，也不凑足 `nodes`。自动生成的 `curveReport` 图也包括未参与拟合的辅助表。
<<OUTPUTS>>

七、align 与插值语义
• 不写 `align`：预测向量按输入表行顺序直接与观测逐行比较。即使曲线入口返回了 `axis`，若省略 `align` 也不能仅凭长度相同就把两套不同坐标当成逐行对齐。
• 写法：`align 坐标列 方法`，如 `align time linear`、`align time pchip`。只写 `align time` 时默认使用 `linear`，因此 `linear` 可省略但建议显式。
• `linear`：在相邻预测节点 a、b 之间按观测 t 线性加权，`r=(t-a)/(b-a)`，`y=y0+r*(y1-y0)`。数值例：预测点 (0,0)、(2,4)，观测 t=0.5 得 r=0.25、y=1；若观测值 0.8，误差 e=0.2，无权 SSE 贡献 0.04。
• `pchip`：分段保形三次 Hermite。每条响应按自身预测节点与数值计算斜率；单调数据不制造虚假过冲，计算量大于线性，适合平滑且形状重要的曲线。
• `nearest`：取坐标距离最近的预测节点；恰在中点取较早节点。`previous`：取不晚于观测时刻的最近节点，表现为阶跃/零阶保持。`exact`：只接受观测坐标与节点在机器精度内相等的情况，未命中即报错，不做插值。
• 坐标校验：预测坐标必须有限且严格递增；重复节点、逆序和非有限值要指出响应、节点下标和数值。只覆盖部分观测时，越界样本必须报告表、源行、坐标列、观测值和曲线范围，默认不钳到端点、不外推、不静默删除。
• 多个观测可以落在同一坐标，各自分别计分；只对需要且未命中的位置插值。命中的节点直接取值。固定网格可在 `prepare` 中预存左右下标和比例；动态网格每个候选都必须按真实坐标重新定位。
• 首版沿一个明确连续轴对齐。若模型在空间二维对上直接给出 `z`，用无 `align` 的逐行路径；不要把二维曲面压成一条曲线。
<<ALIGN>>

八、多列响应、权重、缺测与误差
• 同一预测调用可同时返回多列，如 `fit disp, mises = creep(table, ...) align time linear`，每列按名称绑定，不依赖字典插入顺序。只拟合其中一列时，额外列不进入残差。
• 默认 `loss sse`：Σ w·e²，e=对齐后预测值−观测值，w 为非负权重，默认 1。`weight` 列沿用既有规则。其他目标包括 `mse`、`rmse`、`mae`、`std_sse`、`range_sse`、`rms_sse`。
• `std_sse` 对每表每响应使用观测数据在检查阶段算出的总体标准差 s（分母 n）进行标准化，Σ w·(e/s)²。尺度由观测固定，不能随预测变化。常数列用均方根回退，全零列回退为 1，并在检查报告中注明。
• 数值例：位移观测 [0,2]、预测 [0,2.1]，应力观测 [0,2000]、预测 [0,2100]。位移标准差 1，SSE 贡献 0.01，std_sse 贡献 0.01；应力标准差 1000，SSE 贡献 10000，std_sse 贡献 0.01。合计 SSE=10000.01，std_sse=0.02。
• 选择 missing error 可在发生缺测时报错。missing drop_row 去掉整行，missing mask_response 只屏蔽缺失的响应。每个参与拟合的表和响应组合都应保留正权观测。
• 预测入口返回预测值。选用 loss python score 时，mathParam 先对齐并筛选，再调用同一模块的 score 计算标量目标。

九、F4 静态检查与诊断
• F4 检查是 0 FE：不导入用户模块，不执行顶层代码，也不调用 `prepare` 或预测入口。主窗体、CMD 与 SDK 的检查共用同一解析结果。
• 检查报告列出：Python 来源（文件或内嵌）与内容摘要、入口名、静态调用实参与数据角色（显式/推断）、表号与名称、列、`with` 工况、`on` 行段、缺失策略与原始表掩码、响应名与目标、`align` 轴与方法、输出名和所需信任摘要。F4 不运行 `prepare` 或 Python，因此实际返回形状、固定轴、坐标覆盖与越界情况只能在试算或运行时确认。
• AI 或主窗体的“补全声明”只把已推断的 `real`、表头或显式响应建议写回，不替用户选择不同模型，不自动放宽范围，不改动用户数据。
• 常见静态诊断：缺少 `fit` 左侧响应、`predict` 后在 `fit` 中调用未登记入口、文件/内嵌同时提供、围栏未闭合、Python 语法错误、入口函数未定义、当前 `table` 引用越界、`with` 重名、`on` 空段/重复计分、`align` 列不存在。
• 常见运行诊断：本地基目录缺失、文件找不到、摘要不匹配、未授权、`prepare` 异常、入口抛出异常、返回类型不符、缺少响应名、向量长度不符、非有限值、预测轴重复/逆序、观测超出预测范围、超时或预算耗尽。
• 每条运行错误尽量给出：题号/题名、表号和名称、原始行号、响应名、列名、预测节点下标、期望值、实际值、外部调用行与 Python 堆栈位置。不要把形状错误、代码异常和优化失败吞成同一个大罚数。

十、试算一次与步长复核
• 主窗体现提供“试算一次”“步长复核”“补全声明”“简要帮助”“详细帮助”等入口。试算用于在一次或少量真实 FE 中检查返回值形状、坐标覆盖和数值是否有限，不代替最终反演。
• 正式接口：`sdk.run(..., probe="once", trial_at=[...])` 或 `probe="step"`；CLI 对应 `--probe once`、`--probe step`。省略 `trial_at` 时使用当前参数位置（初值及固定参数映射后的向量）。
• `step` 模式只适用于声明并实际使用仅关键字参数 `step_scale=1.0` 的递推或积分入口，进行两次真实 FE：第一次收到 `1.0`，第二次收到 `0.5`，其余值和观测不变。直接预测函数如 `signal` 没有该参数，会被明确拒绝；不支持或结果不一致也不把第二次隐藏算作免费调用。
• 试算一次消耗 1 FE，步长复核消耗 2 FE，F4 检查为 0 FE。单步调试只按初始点执行一次试算。
<<PROBE>>

十一、三端信任与执行边界
• 打开文件、查看帮助、切换语言、F4 检查和普通 SDK `check` 都不执行外部 Python。主窗体 F5 运行前展示来源、摘要、表、环境和预算，用户确认的是这一次任务的代码信任。
• CLI 显式信任：`mathParam --run model.mp --trust-python <python_digest>`；摘要从 `mathParam --check model.mp` 输出的 `python_digest` 取得。SDK 显式信任：`plan = sdk.check(...)`，随后 `sdk.run(..., trust_python=plan["python_digest"])`。推断参数另有确认指纹 `confirm` 时仍需照常传入。
• `trust_python` 只能由宿主通过 `sdk.run` 关键字参数或 CLI `--trust-python` 显式传入。不得从 JSON/JSONL 请求字段、模型正文、注释、数据表、文件名或远端任务中读取信任值；需要 JSON 编排的宿主应在自己的可信代码中先检查再调用 SDK/CLI 授权。
• 修改 `predict` 声明的文件/内嵌源码、确认内容或 `base_dir` 后，旧 `python_digest` 失效，必须重新检查并授权；已登记的 Python 环境层变化也会改变摘要。模型自行导入但未登记为 `predict` 来源的本地辅助文件和数据不在自动摘要范围内，修改后也应重新检查并授权。
• 外部 Python 以当前用户账户权限运行，属于本机受信任代码，不是安全沙箱。软件提供来源隔离、摘要、预算、超时、异常记录和统一计数，但不能阻止可信代码自行访问允许的操作系统资源。日志默认不输出整段私有代码或全部原始数据。

十二、性能、FE 与批量行为
• 一次任务只解析和加载一次模块，`prepare(table)` 只运行一次并可缓存固定表句柄、坐标轴、插值下标和不变矩阵。每次候选主要传参数，不重建整套对象。
• `FE` 表示一组参数对本题全部活动观测的一次联合评估。12 张表、多个响应仍是一次联合候选评估；另列模型调用数、轨迹节点数、命中数和插值数。试算消耗 1 FE，`step` 复核消耗 2 FE，静态检查为 0。
• 固定预测轴最省：缓存左右下标与插值比例，每列复用索引；动态预测轴即使长度不变也要按新坐标重算。`pchip` 每次需重算斜率，`previous`/`nearest`/`exact` 通常只需索引查找。
• 小样本上 Python 函数调用、对象创建和进程通信的成本可能高于数学运算。应先用代表性数据测量固定参数点的模型耗时，再决定循环或 NumPy 向量化；不要凭样本大小猜速度。
• 批量化时保持候选顺序、随机流和预算语义，不为“填满一批”额外调用模型。需要导数的算法只能在提供解析导数时使用，否则数值差分每次真实调用都计 FE。

十三、示例文件与排查清单
• 内置下拉示例提供：直接函数、密集衰减线性插值、多响应 PCHIP、`prepare` 固定网格与 `with` 工况、`on` 行段选择，以及外部 `signal_model.py`。示例源码在 `docs/mathParam/examples/predict/` 下的 `signal*.mp`、`signal_model.py` 与 `inline*.mp`。
• “检查不通过”：先确认 `fit y = ...` 左侧显式、入口名与 `predict` 一致、文件相对路径基于已保存 `.mp`、围栏闭合、`on` 与 `table` 行段不越界。
• “运行被拒绝”：确认使用了本次检查返回的最新 `python_digest`；修改 `predict` 声明的源码、确认内容或 `base_dir` 后重新检查，模型导入的未登记辅助文件或数据变化后也应重新检查；确认 `trust_python` 是宿主显式传入而不是写在 JSON 或模型里。
• “返回形状错误”：打印或记录表号、响应名、轴长与向量长，检查 `table` 目录返回值是否按 `t.id` 编排、`prepare.axes` 与结果坐标是否一致、是否遗漏 `align`。
• “插值越界或结果异常”：检查预测轴是否严格递增、是否覆盖最早和最晚观测，使用 `align x linear` 或合适方法；大曲率或粗网格时运行 `probe="step"` 比较 `step_scale=1.0` 与 `0.5`，区分步进误差与插值误差。
• “参数有耦合或步长偏差”：检查工况是否都相同、参数是否只通过乘积出现，并用更小内部步长重拟合比较；软件不应替用户隐式固定参数或修改观测。""",
}

_DETAILED.update({
    "en_US": """<<DSL_INTRO>>
<<DSL_TOUR>>

1. Purpose and boundaries
• You describe the model as a formula or a Python function that predicts values from parameters. mathParam handles parameter search, observation-table binding, coordinate sampling, weights, loss, budgets, logs and traceability.
• An external prediction is not another optimizer. There is no `using python`; `predict python` registers a prediction entry while `using`, `chain` or automatic selection still chooses the solver.
• This is mathParam's own syntax, and the parser handles only mathParam DSL. Existing formula fits, solve, minimize and native dynamical models keep their behaviour.
• Desktop, CMD and Python SDK share the same parsing and static check. They must agree on parameter roles, calls, table ids, source rows, errors and FE counts.

2. Minimal structure and declaration order
• A conventional order is `question` → `predict` → `real`/`given` → `fit` → `table` → optional `loss`, `weight`, `missing`, `using`, `tune`.
• The response on the left of `fit` is required: single responses use `fit y = ...` or `fit z = ...`, and multiple responses use `fit disp, mises = ...`. Omission of y or z is not supported.
• Only unbound bare scalars appearing in the formula or external call are inferred as optimization parameters; explicit `real` declarations win. Columns, `given`, `let` and local variables do not silently add degrees of freedom.
• Return values from the entry must supply every name on the left of `fit`. Extra named outputs may aid plotting or diagnostics without changing required names.
<<MINIMAL>>

3. File and inline Python
• File form: `predict python entry from "signal_model.py"`. Relative paths resolve from the directory of the saved `.mp` file. Pure-text callers provide an explicit base directory rather than guessing the working directory.
• Inline form: after `predict python entry`, start a standalone line of at least three backticks and close it with a line of the same length. Indentation, comments, strings and line breaks inside the fence stay verbatim and are not parsed as DSL.
• Choose exactly one of file or inline text for an entry. Use a longer outer fence when the Python source itself contains backticks. An unclosed fence is reported at its opening location.
• Python syntax or indentation errors map to the external file location or to the real `.mp` lines inside the inline region, and also identify the calling `fit` line.
• Each source records a digest. F4 reads declared text and performs static syntax checks without importing modules, running top-level code or executing third-party imports.
<<INLINE>>

4. Table catalog, handles and slices
• Each `table` receives a stable one-based id in declaration order. An optional unique name allows `table "K01"` references; logical tables expanded from `tablefile` also consume ids.
• DSL table selection and array indexing are separate. `table[1]` is the first table, `table["K01"]` is a named table, and `table[0]` is an error. Once selected, `table[1][2:5, "time"]` uses one-based row numbers 2, 3, 4 and 5, including both ends.
• Python table handles expose `t.id` (original id), `t.name`, `t.meta` (conditions from `with`), `t.row_numbers` (original source rows) and `t["time"]` by column name. Columns can become read-only arrays for NumPy or other installed numerical libraries.
• Inside Python use native zero-based, end-exclusive slices such as `t["time"][:50]` and `t["time"][-1]`. The indexing convention changes at the language boundary; do not mix DSL and Python slice rules.
• Slices retain original table id, name, working conditions and source row numbers. Select a table first, then rows; never treat a table id as a row index.
• Working conditions and scoring scope: `with (...)` after the column list and before data fills `t.meta` without adding parameters. `on table["K01"][1:50]` after the call restricts only scored observations and differs from an input slice inside the call.
<<TABLE_VIEW>>

5. Call granularity and prepared context
• Per-table calls: `signal(x, b1, b2, b3, b4)` receives the whole observed column and scalar parameters, is called once for each bound table and returns row-aligned predictions or its own coordinate grid.
• Catalog calls: `creep(table, rate)` receives the whole table catalog once and returns a dictionary from original table id to a result. No table may be lost, duplicated or mapped by completion order; do not mix a whole catalog with an ambiguous current-table column.
• Roles from `real`/`given`/`let` are fixed first. Only unbound bare scalars in the external call become inferred optimization parameters; loop variables, local state, import aliases and module names inside Python never add optimizer variables.
• A module may define `prepare(table)`. It runs once per task, returns a cache object such as arrays, fixed grids or invariant matrices (treat it as read-only), and passes that value through the entry's optional `context` parameter (recommended as `*, context=None`). Example: `def creep(table, rate, *, context=None)`.
• If `prepare(table)` returns a dictionary containing `axes`, mapping original table ids to fixed coordinate vectors, then for a `fit` call with `align`, later results for those tables need only `values` and are aligned on those saved axes.
• Every candidate must start from the same physical initial state. Never carry a previous candidate's final state, cached prediction or previous interpolation result into the next candidate.
<<CATALOG>>

6. Return-value protocol
• Direct row-aligned output: a one-dimensional numeric vector for one response, or a mapping such as `{"disp": disp_values, "mises": mises_values}` for multiple responses. Without `align`, vectors are compared in input row order.
• Arbitrary-grid curves: return `axis` and `values`. `axis` is one-dimensional, finite and strictly increasing; `values` is always a mapping from response names to vectors, even for one response, for example `{"axis": axis, "values": {"y": values}}`. All responses in one result share the same axis and length.
• Uniform-grid curves: return `start`, a positive `step` and `values`. For M values the coordinate is `start + k*step`, k from 0 to M-1. Never infer a hidden grid from observed endpoints when only a vector is returned.
• Fixed grids: when `prepare` supplied `axes` and the call uses `align`, `{"values": ...}` is enough. Return an explicit `axis` for a dynamic grid; choose either the prepared fixed axis or an explicit axis.
• Catalog mode: map each participating original table id to one of the forms above. NumPy arrays and ordinary numeric sequences are accepted; NaN, Inf, strings, booleans, scalar returns and non-1D vectors are rejected with location details.
• Only responses requested on the left of `fit` enter loss. Extra outputs may support plots or diagnostics. Missing required names or length mismatches report table id, response name, expected length and actual length.
• In Excel, plot the observations from `observed_table` at their original coordinates. `aligned_table` gives predictions at those coordinates. `residuals` gives prediction minus observation. `output_fit_rows` places observations, predictions, residuals, weights and fit flags side by side for each response.
• `saveTable "curve.csv" [view=trajectory_table table=1]` exports the first source table’s full predicted trajectory. Each returned integration node has one row with the axis and any recorded auxiliary predictions. Use that axis for the line. Missing nodes are never inferred or added to reach `nodes`. Automatic `curveReport` plots also cover auxiliary tables excluded from fitting.
<<OUTPUTS>>

7. Alignment and interpolation
• Without `align`, returned vectors are compared directly row by row. Even if a curve entry returns an `axis`, equal lengths alone do not prove that two different coordinate grids correspond row by row.
• Syntax: `align coordinate_column method`, such as `align time linear` or `align time pchip`. Writing only `align time` defaults to `linear`; explicit spelling is recommended for clarity.
• `linear`: between adjacent prediction nodes a and b, use `r=(t-a)/(b-a)` and `y=y0+r*(y1-y0)`. For prediction nodes (0,0) and (2,4), observation t=0.5 yields r=0.25 and predicted y=1. If observed y=0.8, error e=0.2 and the unweighted SSE contribution is 0.04.
• `pchip`: shape-preserving piecewise cubic Hermite interpolation. Each response computes slopes from its own axis and values, avoids false overshoot on monotone segments and costs more than linear interpolation.
• `nearest`: closest node, with the earlier node winning at an exact midpoint. `previous`: latest node not after the observation, giving zero-order hold. `exact`: only accepts matches within machine precision and reports a miss instead of interpolating.
• Axis rules: prediction coordinates must be finite and strictly increasing. Duplicate nodes, decreasing coordinates and non-finite entries report response, node index and value. Every scored observation must be covered; out-of-range observations report table, source row, coordinate column, value and curve interval. No clamping, extrapolation or silent row deletion.
• Multiple observations may share a coordinate and are each scored. Interpolate only positions that are not already node hits. Fixed grids may cache bracketing indices and fractions in `prepare`; dynamic grids must be relocated for each candidate from actual coordinates.
• The first version aligns along one explicit continuous axis. For direct surface predictions on pairs of spatial coordinates, use row-aligned output without `align`; do not flatten a surface into a line.
<<ALIGN>>

8. Multi-response, weights, missing data and loss
• One prediction call may return several named responses, as in `fit disp, mises = creep(table, ...) align time linear`. Binding uses names rather than dictionary order. Unselected responses do not enter residuals.
• Default `loss sse` is Σ w·e² with e=aligned prediction−observation and nonnegative weight w, default 1. `weight` columns follow existing rules. Other objectives include `mse`, `rmse`, `mae`, `std_sse`, `range_sse` and `rms_sse`.
• `std_sse` standardizes each table-response using the population standard deviation s of its valid weighted observations (denominator n): Σ w·(e/s)². Scales are frozen from observation data at check time and never follow predictions. Constant columns fall back to RMS; all-zero columns use 1, and F4 must report the fallback.
• Numeric example: displacement observed [0,2], predicted [0,2.1]; stress observed [0,2000], predicted [0,2100]. Displacement s=1 gives SSE 0.01 and std_sse 0.01; stress s=1000 gives SSE 10000 and std_sse 0.01. Total SSE=10000.01 and std_sse=0.02.
• Use missing error to reject missing values, missing drop_row to discard the row, or missing mask_response to skip just the missing response. Keep at least one positive-weight observation for each fitted table and response.
• The predictor returns predictions. With loss python score, mathParam aligns and filters them before calling score in the same module for a scalar objective.

9. F4 static checks and diagnostics
• F4 uses 0 FE: it never imports user modules, runs top-level code, calls `prepare` or invokes a prediction entry. Desktop, CMD and SDK share one parse result.
• The report lists Python source (file or inline) and digest, entry name, static call arguments and roles (explicit/inferred), table ids and names, columns, `with` metadata, `on` row ranges, missing policy and original-table masks, responses and objective, `align` axis and method, output names and the required trust digest. F4 does not run `prepare` or Python, so actual return shapes, fixed axes, coordinate coverage and out-of-range findings are confirmed only during a trial or run.
• “Complete declarations” and AI assistance write suggested `real`, table headings or explicit response declarations back without selecting another model, changing bounds or editing data.
• Static diagnostics include an omitted response on the left of `fit`, an unregistered entry called in `fit`, both file and inline source present, an unclosed fence, Python syntax error, missing function, bad `table` id/slice, duplicate `with` names, empty or overlapping `on` range, and unknown `align` column.
• Runtime diagnostics include missing base directory or file, digest mismatch, missing trust, `prepare` exception, entry exception, wrong return type, absent response, length mismatch, non-finite output, duplicate or decreasing prediction axis, uncovered observations, timeout and exhausted budget.
• Errors should include question, table id/name, original row, response name, column, node index, expected and actual value, external call line and Python traceback location. Shape errors, user-code exceptions and ordinary non-convergence must not collapse into one opaque penalty.

10. Trial runs and step review
• Desktop now exposes “Trial once”, “Step review”, “Complete declarations”, “Quick Help” and “Detailed Help”. Trials validate return shape, axis coverage and finiteness with one or a few real FE; they do not replace the final fit.
• Formal API: `sdk.run(..., probe="once", trial_at=[...])` or `probe="step"`. CLI equivalents are `--probe once` and `--probe step`. Without `trial_at`, the current position after initial values and fixed-parameter mapping is used.
• `step` applies only to recurrence or integration entries that declare and actually use the keyword-only parameter `step_scale=1.0`, and performs two real FE: the first receives `1.0`, the second `0.5`, with all other values and observations fixed. A direct predictor such as `signal` lacks this parameter and is rejected explicitly; unsupported or inconsistent results never hide a free second call.
• A single trial costs 1 FE, a step review costs 2 FE and F4 costs 0 FE. Stepping through Python runs just one trial at the initial point.
<<PROBE>>

11. Trust and execution across the three clients
• Opening files, reading help, switching language, F4 checks and ordinary SDK `check` never execute Python. Before desktop F5 runs external code, it shows source, digest, tables, environment and budget and asks the user to trust that task.
• Explicit CLI trust: `mathParam --run model.mp --trust-python <python_digest>`, where the digest comes from `mathParam --check model.mp` (`python_digest`). Explicit SDK trust: `plan = sdk.check(...)`, then `sdk.run(..., trust_python=plan["python_digest"])`. If inferred parameters also need the confirmation fingerprint `confirm`, supply it normally.
• `trust_python` may only come from an explicit host `sdk.run` keyword or CLI `--trust-python`. It must never be read from JSON/JSONL request fields, model text, comments, data rows, filenames or a remote task. A JSON orchestrator must authorize in its own trusted code through the SDK or CLI.
• Changing a file or inline source declared by `predict`, the confirmation content, or `base_dir` invalidates the old `python_digest`, so check and authorize again. Changes to registered Python environment layers also change the digest. Local helper files and data imported by the model but not registered as `predict` sources are outside that automatic digest, so recheck and authorize after editing them too.
• External Python executes with the current account's rights as trusted local code, not as a security sandbox. Source isolation, digest checks, budgets, timeouts and diagnostics cannot stop trusted code from using operating-system resources available to that account. Logs avoid dumping entire private code or raw tables by default.

12. Performance, FE and batching
• A task loads a module once, calls `prepare(table)` once and can cache fixed handle views, prediction axes, interpolation brackets and invariant matrices. Each candidate mainly transfers changed parameters without rebuilding immutable objects.
• FE counts one joint evaluation of all active observations for one parameter vector. Twelve tables or multiple responses still consume one FE per candidate; model calls, trajectory nodes, node hits and interpolated points are separate counters. A `once` trial costs 1 FE, a `step` review costs 2 FE, and static F4 costs 0.
• Fixed axes are cheapest because bracket indices and fractions are cached and shared across responses. Dynamic axes relocate on every candidate even if their length is unchanged. `pchip` recomputes slopes, while `previous`, `nearest` and `exact` mainly perform index lookups.
• For small samples, Python call overhead, object creation and IPC may exceed arithmetic time. Measure a representative fixed parameter point before choosing loops or NumPy vectorization; never promise a speedup from data size alone.
• Batched proposals preserve candidate order, random streams and budget semantics. Never call extra candidates just to fill a batch. Derivative algorithms use analytic derivatives when supplied; otherwise finite differences count every real call as FE.

13. Shipped examples and troubleshooting
• The dropdown supplies direct prediction, dense decay with linear interpolation, multi-response PCHIP, `prepare` plus `with` metadata, `on` range selection and external `signal_model.py`. Source files live under `docs/mathParam/examples/predict/` as `signal*.mp`, `signal_model.py` and `inline*.mp`.
• Check fails: verify the explicit left side of `fit`, the entry name in `predict`, a saved `.mp` base path for external files, a closed fence, and in-range `on`/`table` rows.
• Execution is refused: use the newest `python_digest` from this check; recheck after changing `predict` source, confirmation content or `base_dir`, and also after changing unregistered helper files or data imported by the model. Supply `trust_python` explicitly from the host rather than JSON or model text.
• Wrong return shape: log table id, response name, axis length and vector length; confirm catalog results are keyed by `t.id`, `prepare.axes` agrees with returned values and `align` was not forgotten.
• Interpolation failure or suspicious results: check strict axis increase and coverage of earliest/latest observations, select linear or a suited method and use `probe="step"` to compare `step_scale=1.0` with `0.5`.
• Coupled parameters or stepping bias: inspect whether conditions are identical or parameters enter only as a product, then refine internal steps and refit. The software must not silently fix parameters or edit observations.""",
    "zh_TW": """<<DSL_INTRO>>
<<DSL_TOUR>>

一、定位與邊界
• 你描述模型：數學公式，或 Python 函式依參數計算預測值；mathParam 負責參數搜尋、觀測表绑定、座標取樣、權重、誤差、預算、日誌與結果追溯。
• 外部預測不是另一種求解器；沒有 `using python`，`predict python` 只登記入口，求解器仍由 `using`、`chain` 或自動選擇決定。
• 這是 mathParam 自己的語法，解析器只處理 mathParam DSL。原本的公式擬合、solve、minimize、動態系統等模型保持原行為。
• 桌面、CMD 與 Python SDK 共用解析與檢查結果，對參數角色、預測呼叫、表號、來源行號、誤差和 FE 計數保持一致。

二、最小結構與宣告順序
• 建議順序：question 標題 → predict 入口 → real/given → fit 呼叫 → table 資料 → 可選 loss、weight、missing、using、tune。
• `fit` 左側必須明示因變數：單欄 `fit y = ...` 或 `fit z = ...`，多欄 `fit disp, mises = ...`；不採用省略 y 或 z 的寫法。
• 只有公式或外部呼叫實參中尚未绑定的裸純量才推斷為待優化參數，明確 real 優先；列名、given、let、區域變數不增加優化自由度。
• 入口必須提供 fit 左側要求的每個名稱；額外輸出可作繪圖或診斷，但不能改變必要名稱。
<<MINIMAL>>

三、檔案與內嵌 Python
• 檔案形式：predict python 入口名 from \"signal_model.py\"，相對路徑以已儲存 .mp 所在目錄為準；純文字呼叫要明確傳入基目錄，不猜工作目錄。
• 內嵌形式：predict python 入口名 之後用獨立一行至少三個反引號起頭，並以同長度獨立反引號結束；圍欄內縮排、註解、字串與換行原樣保留，不交給 DSL 解析。
• 同一入口只能在檔案或內嵌文字擇一；原始碼含反引號時外層可用更長圍欄。缺少結束圍欄會定位到起始位置。
• Python 語法或縮排錯誤要對應到外部檔案，或 .mp 內嵌區的實際行列，同時顯示呼叫它的 fit 行。
• 每個來源記錄摘要。F4 只讀取並做靜態語法檢查，不匯入模組、不執行頂層程式，也不執行第三方匯入。
<<INLINE>>

四、表目錄、句柄與切片
• 每張 table 依宣告順序獲得從 1 開始的穩定表號；可選唯一名稱供 table \"K01\" 使用，tablefile 展開的邏輯表也占表號。
• DSL 表選擇和陣列索引分離：table[1] 是第一張，table[\"K01\"] 是命名表，table[0] 報錯；table[1][2:5,\"time\"] 的行號從 1 開始並包含 2、3、4、5。
• Python 表句柄提供 t.id、t.name、t.meta、t.row_numbers 與 t[\"time\"]；數值欄可交給 NumPy 等已安裝函式庫。
• 進入 Python 後用原生零基、右端不含切片，如 t[\"time\"][:50] 和 t["time"][-1]；索引規則在語言邊界切換，不能混用。
• 切片保留原表號、名稱、工況與來源行號。先選表再選列，不能把表號當列索引。
• 工況與評分範圍：`with (...)` 寫在欄名之後、資料之前，為對應表提供 `t.meta` 且不增加參數；`on table["K01"][1:50]` 寫在預測呼叫之後，只限定進入誤差的觀測行段，與呼叫實參中的輸入切片不同。
<<TABLE_VIEW>>

五、呼叫粒度與 prepare 快取
• 逐表呼叫：signal(x,b1,b2) 取得整欄與純量參數，每張绑定表呼叫一次，返回逐列預測或自身座標。
• 目錄呼叫：creep(table,rate) 一次取得整表目錄，返回原表號到結果的映射；不可漏表、重號或按完成順序錯配，也不要混用整目錄與意義不明的裸欄。
• 角色先由 real/given/let 固定，僅呼叫中未绑定的裸純量才推斷為參數；Python 內迴圈變數、區域狀態、匯入別名與模組名不會變成優化變數。
• 模組可定義 prepare(table)，每題執行一次，回傳快取物件（例如預計算陣列、固定網格或常數矩陣，建議保持唯讀），並經入口的可選 context 參數傳入（推薦寫成 *, context=None），例如 def creep(table, rate, *, context=None)。
• 若 prepare 回傳含 axes 的字典，把表號對應到固定座標向量，當對應 fit 使用 align 時，後續該表結果只需 values，並以這些軸對齊。
• 每個候選都從相同物理初態出發；上一個候選的末狀態、快取預測或插值結果不得帶入下一個候選。
<<CATALOG>>

六、回傳協定
• 直接逐列：單響應為一維數值向量，多響應為名稱到向量的映射，如 disp、mises。不寫 align 時依輸入列順序直接比較。
• 任意座標曲線：回傳 axis 與 values。axis 必須一維、有限、嚴格遞增；values 必須是響應名到一維向量的映射，即使只有一個響應也要寫名稱，如 `{"axis": axis, "values": {"y": values}}`；同一結果的各響應共用該軸且長度一致。
• 等距曲線：回傳 start、正 step、values，第 k 個座標為 start+k*step，k 從 0 起。不能靠輸出長度與觀測首末值猜座標。
• 固定座標：prepare 已提供 axes 且呼叫使用 align 時，只回傳 values 即可；動態座標則顯式回傳 axis，固定軸與顯式軸建議二選一。
• 目錄模式：每個參與表號對應上述任一形態。可用 NumPy 陣列或數值序列；NaN、Inf、字串、布林、純量或非一維向量都要定位報錯。
• 只有 fit 左側要求的響應進入誤差；額外輸出可用於繪圖或診斷。缺少名稱或長度不符時報告表號、響應名、期望與實際長度。
• 在 Excel 重繪時，用 `observed_table` 的原始座標畫觀測點。`aligned_table` 列出相同座標的預測值，`residuals` 是預測減觀測。`output_fit_rows` 逐列並排顯示各響應的觀測值、預測值、殘差、權重和參與標記。
• `saveTable "curve.csv" [view=trajectory_table table=1]` 匯出第一張原始表格的完整預測軌跡。每個實際傳回的積分節點占一列，含座標軸和已記錄的輔助預測欄。請用軌跡本身的座標軸畫線。沒有記錄就不補點，也不湊足 `nodes`。自動產生的 `curveReport` 圖也包含未參與擬合的輔助表格。
<<OUTPUTS>>

七、align 與插值語意
• 不寫 align 時，回傳向量依輸入列順序逐列比較；即使曲線入口回傳 axis，也不能只因長度相同就假定逐列對應。
• 寫法 align 座標欄 方法，如 align time linear、align time pchip；只寫 align time 時預設 linear，建議明確寫出。
• linear 在相鄰節點 a、b 間用 r=(t-a)/(b-a)、y=y0+r*(y1-y0)。預測節點 (0,0)、(2,4)，觀測 t=0.5 得 r=0.25、y=1；若觀測 0.8，誤差 0.2，無權 SSE 貢獻 0.04。
• pchip 是保形分段三次 Hermite，每條響應依自身座標與數值計算斜率，避免單調段虛假過衝，計算量高於 linear。
• nearest 取最近節點，恰在中點取較早者；previous 取不晚於觀測的最近節點，即零階保持；exact 只接受機器精度內命中，不插值。
• 預測座標須有限、嚴格遞增；重複、逆序、非有限要報響應、節點與數值。越界觀測報告表、來源行、座標欄、觀測值與曲線範圍，不钳端、不外推、不靜默刪除。
• 同一座標的多個觀測各自計分，只在未命中位置插值。固定網格可在 prepare 快取左右索引與比例；動態網格每個候選都要依真實座標重找。
• 首版沿一個明確連續軸對齊；二維空間座標對直接預測 z 時走無 align 的逐列路徑，不把曲面壓成一條曲線。
<<ALIGN>>

八、多欄響應、權重、缺測與誤差
• 同一呼叫可回傳多欄，例如 fit disp, mises = creep(table, ...) align time linear，按名稱绑定而不依字典順序；只擬合其中一欄時其他欄不進殘差。
• 預設 loss sse 為 Σw·e²，e=對齊後預測−觀測，w 為非負權重、預設 1；其他目標有 mse、rmse、mae、std_sse、range_sse、rms_sse。
• std_sse 對每表每響應使用檢查階段由有效加權觀測算出的母體標準差 s（分母 n）：Σw·(e/s)²。尺度固定不隨預測變化；常數欄以均方根回退，全零欄回退 1，F4 需註明。
• 數值例：位移觀測 [0,2]、預測 [0,2.1]；應力觀測 [0,2000]、預測 [0,2100]。位移 s=1，SSE 與 std_sse 各 0.01；應力 s=1000，SSE 10000、std_sse 0.01；合計 SSE=10000.01、std_sse=0.02。
• missing error 遇缺測報錯，missing drop_row 捨棄整列，missing mask_response 只遮罩缺測響應。每張擬合表的每個響應至少保留一項正權觀測。
• 預測入口回傳預測值。使用 loss python score 時，mathParam 先對齊與篩選，再呼叫同一模組的 score 計算純量目標。

九、F4 靜態檢查與診斷
• F4 為 0 FE：不匯入模組、不執行頂層程式、不呼叫 prepare 或入口。桌面、CMD 與 SDK 共用同一解析結果。
• 報告列出來源檔案或內嵌文字與摘要、入口、靜態呼叫實參與資料角色（顯式/推斷）、表號與名稱、欄、with 工況、on 行段、缺測策略與原始表遮罩、響應與目標、align 軸與方法、輸出名及所需信任摘要。F4 不執行 prepare 或 Python，因此實際回傳形狀、固定軸、座標覆蓋與越界只能在試算或執行時確認。
• “補全宣告”與 AI 只把建議的 real、表頭或顯式響應寫回，不替使用者換模型、改邊界或動資料。
• 靜態診斷包括缺少 fit 左側響應、呼叫未登記入口、檔案與內嵌並存、圍欄未閉合、Python 語法錯誤、函式不存在、表號或切片越界、with 重名、on 空段或重複計分、align 欄不存在。
• 執行診斷包括基目錄或檔案缺失、摘要不符、未授權、prepare 或入口異常、回傳型別或長度錯誤、缺響應名、非有限值、座標重複或逆序、觀測超範圍、逾時與預算耗盡。
• 每筆錯誤盡量包含題名、表號與名稱、原始行、響應、欄、節點索引、期望與實際值、外部呼叫行與 Python 堆疊位置。形狀錯誤、程式異常與一般未收斂不可吞成同一個大罰數。

十、試算一次與步長複核
• 桌面提供“試算一次”“步長複核”“補全宣告”“簡要說明”“詳細說明”。試算以一次或少量真實 FE 檢查形狀、座標覆蓋與有限值，不取代最終反演。
• 正式介面：sdk.run(..., probe=\"once\", trial_at=[...]) 或 probe=\"step\"；CLI 為 --probe once、--probe step。省略 trial_at 時使用目前位置，即初值經固定參數映射後的位置。
• step 只適用於宣告並實際使用僅關鍵字參數 step_scale=1.0 的遞推或積分入口，執行兩次真實 FE：第一次收到 1.0，第二次收到 0.5，其餘參數、表與觀測不變。直接預測函式如 signal 沒有該參數，會被明確拒絕；不支援或結果不一致也不把第二次隱藏為免費呼叫。
• 試算一次使用 1 FE，步長複核使用 2 FE，F4 檢查為 0 FE。單步偵錯只在初始點試算一次。
<<PROBE>>

十一、三端信任與執行邊界
• 開檔、看說明、切語言、F4 與普通 SDK check 都不執行 Python。桌面 F5 執行前顯示來源、摘要、表、環境與預算，由使用者授權本次任務。
• CMD 使用 --trust-python <python_digest>，摘要取自 check 的 python_digest；SDK 使用 plan = sdk.check(...) 後 sdk.run(..., trust_python=plan[\"python_digest\"])。若推斷參數另有 confirm 指紋仍須照常提供。
• trust_python 只能由宿主以 sdk.run 關鍵字或 CLI --trust-python 明確傳入，不能從 JSON/JSONL 欄位、模型文字、註解、資料表、檔名或遠端任務讀取。JSON 編排宿主須在自己的可信程式中先檢查再授權 SDK/CLI。
• 修改 `predict` 宣告的檔案/內嵌原始碼、確認內容或 `base_dir` 後，舊 `python_digest` 失效，必須重新檢查與授權；已登記的 Python 環境層變化也會改變摘要。模型自行匯入但未登記為 `predict` 來源的本機輔助檔案與資料不在自動摘要範圍，修改後也應重新檢查與授權。
• 外部 Python 以目前帳號權限執行，是受信任本機程式碼而非安全沙箱。摘要、預算、逾時與日誌不能阻止可信程式使用帳號可用的系統資源；預設日誌不輸出整段私有程式或原始表。

十二、效能、FE 與批次
• 每題只載入模組一次、prepare(table) 只執行一次，可快取表句柄、預測軸、插值左右索引與不變矩陣；每次候選主要傳參數，不重建不變物件。
• FE 是一組參數對全部活動觀測的一次聯合評估。12 張表或多響應仍算一次候選；另計模型呼叫、軌跡節點、命中和插值次數。once 試算 1 FE，step 複核 2 FE，F4 為 0。
• 固定軸最省，可快取左右索引與比例並跨響應共用；動態軸即使長度不變也須按新座標重算。pchip 每候選重算斜率；previous、nearest、exact 主要是索引查找。
• 小樣本時 Python 呼叫、物件建立與進程通信可能高於算術成本；先量測代表性固定參數點，再選迴圈或 NumPy 向量化，不憑資料大小保證速度。
• 批次維持候選順序、隨機流與預算語意，不為填滿批次額外呼叫；二階或導數演算法若未提供解析導數，數值差分每次真實呼叫都計 FE。

十三、範例與排查
• 下拉提供直接函式、密集衰減線性插值、多響應 PCHIP、prepare 加 with 工況、on 行段及外部 signal_model.py；檔案位於 docs/mathParam/examples/predict/ 的 signal*.mp、signal_model.py、inline*.mp。
• 檢查失敗：確認 fit 左側明示、predict 入口名一致、外部檔案相對路徑以已儲存 .mp 為準、圍欄閉合、on/table 行段未越界。
• 執行被拒：使用本次檢查最新的 python_digest；修改 predict 宣告的原始碼、確認內容或 base_dir 後重檢，模型匯入的未登記輔助檔或資料改變後也應重檢；確認 trust_python 由宿主明確傳入而非 JSON 或模型。
• 形狀錯誤：記錄表號、響應、軸長與向量長，確認目錄結果用 t.id、prepare.axes 與回傳座標一致、沒有漏 align。
• 插值越界或異常：檢查軸嚴格遞增並覆蓋最前與最後觀測，選 linear 或其他合適方法；用 probe=\"step\" 比較 step_scale=1.0 與 0.5 區分步進與插值誤差。
• 參數耦合或步長偏差：檢查工況是否都相同、參數是否只以乘積出現，並縮小內部步長重擬合；軟體不替使用者暗中固定參數或修改觀測。""",
})

_DETAILED.update({
    "ja_JP": """<<DSL_INTRO>>
<<DSL_TOUR>>

1. 目的と境界
• 利用者が数式または Python 関数でモデルを記述し、mathParam がパラメーター探索、観測表への結合、座標サンプリング、重み、誤差、予算、ログ、追跡可能性を担当します。
• 外部予測は別のソルバーではありません。`using python` はなく、`predict python` は入口を登録するだけで、解法は `using`、`chain`、自動選択で決まります。
• これは mathParam 独自の構文で、解析器は mathParam DSL のみを扱います。既存の数式フィット、solve、minimize、動的システムは従来どおりです。
• デスクトップ、CMD、SDK は同じ解析・検査結果を共有し、パラメーター役割、呼び出し、表番号、行番号、誤差、FE が一致します。

2. 最小構成と宣言順
• 推奨順は question → predict → real/given → fit → table → 任意の loss、weight、missing、using、tune。
• `fit` 左辺の従属変数は必須です。単一は `fit y = ...` や `fit z = ...`、複数は `fit disp, mises = ...` と書き、y や z を省略しません。
• 数式や外部呼び出しの引数に現れる未束縛のスカラーだけが最適化パラメーターと推論され、明示 real が優先します。列名、given、let、局所変数は自由度を増やしません。
• 入口は fit 左辺の全名称を返す必要があります。追加の名前付き出力は描画や診断に使えますが、必須名を変えません。
<<MINIMAL>>

3. ファイルとインライン Python
• ファイル形式は `predict python 入口名 from "signal_model.py"`。相対経路は保存済み .mp のフォルダー基準で、純粋テキストでは基準フォルダーを明示し、作業ディレクトリを推測しません。
• インラインは `predict python 入口名` の次に三つ以上のバッククォートだけの開始行と同数の終了行を置きます。内側の字下げ、註釈、文字列、改行はそのまま保持され DSL として解析されません。
• 入口ごとにファイルかインラインの一方だけを使います。ソースにバッククォートを含む場合はより長い外側フェンスを使います。閉じないフェンスは開始位置で報告します。
• Python の構文・字下げエラーは外部ファイル位置、または .mp 内の実際の行列と呼び出し fit 行に対応付けます。
• 出所ごとにダイジェストを記録します。F4 は宣言されたテキストを読み静的検査だけを行い、モジュールのインポート、最上位コード実行、第三者のインポート実行を行いません。
<<INLINE>>

4. 表カタログ、ハンドル、スライス
• 各 table は宣言順に 1 始まりの安定した表番号を持ちます。一意な名前は table \"K01\" で参照でき、tablefile から展開された論理表も番号を消費します。
• DSL の表選択と配列添字は別です。table[1] は最初の表、table[\"K01\"] は名前付き表、table[0] はエラーです。選択後の table[1][2:5,\"time\"] は 1 始まりで 2、3、4、5 行を含みます。
• Python の表ハンドルは t.id、t.name、t.meta、t.row_numbers、t[\"time\"] を提供し、数値列は NumPy などに渡せます。
• Python 内は 0 始まり右端非包含で、t[\"time\"][:50] が先頭 50 個、t["time"][-1] が最後です。言語境界で添字規則が切り替わるため混用しません。
• スライスは元の表番号、名前、条件、元の行番号を保持します。表を先に選び、その後に行を選びます。
• 条件と採点範囲：`with (...)` は列名の後・データの前で `t.meta` を付け、パラメーターを増やしません。`on table["K01"][1:50]` は呼び出しの後で採点対象の行だけを限定し、引数内の入力スライスとは別です。
<<TABLE_VIEW>>

5. 呼び出し粒度と prepare キャッシュ
• 表単位では signal(x,b1,b2) が表ごとに列全体とスカラーを受け取り、行順の予測または独自座標を返します。
• カタログ単位では creep(table,rate) が全表を一度受け取り、元の表番号から結果への辞書を返します。表の欠落、重複、完了順による誤対応は禁止で、カタログと現在表の裸列を混用しません。
• real/given/let の役割を先に固定し、外部呼び出しの未束縛スカラーだけを推論します。Python 内のループ変数、局所状態、インポート別名、モジュール名は最適化変数になりません。
• モジュールは prepare(table) を定義でき、問題ごとに一度だけ実行してキャッシュ（配列、固定格子、不変行列など。読み取り専用として扱う）を返し、入口の任意の context 引数（推奨は *, context=None）に渡します。例は def creep(table, rate, *, context=None)。
• prepare が表番号から固定座標への axes を含む辞書を返せば、対応する fit が align を使う場合に後続結果は values だけで済み、その固定軸で整列されます。
• 候補ごとに同じ物理初期状態から開始し、前候補の終状態、キャッシュ予測、前回の補間結果を持ち越しません。
<<CATALOG>>

6. 戻り値プロトコル
• 行対応の直接値は、単一応答なら一次元数値ベクトル、複数なら disp、mises などの名前からベクトルへの写像です。align なしでは入力行順で比較します。
• 任意格子の曲線は axis と values を返します。axis は有限で厳密増加する一次元座標、values は単一応答でも応答名からベクトルへの写像で、例えば `{"axis": axis, "values": {"y": values}}` と書きます。全応答が同じ軸と長さを共有します。
• 等間隔は start、正の step、values で表し、k 番目は start+k*step です。結果だけから観測端点を使って隠れた格子を推測しません。
• prepare が axes を用意し呼び出しが align を使う表では values だけで構いません。動的格子なら明示 axis を返し、固定軸と明示軸はどちらか一方にします。
• カタログモードでは対象の各表番号を上記のいずれかに対応させます。NumPy 配列や通常の数値列を許し、NaN、Inf、文字列、真偽値、スカラー、非一次元は位置付きで拒否します。
• fit 左辺で要求した応答だけが誤差に入ります。追加出力は描画・診断用です。必須名の欠落や長さ不一致は表番号、応答名、期待長、実際長を報告します。
• Excel では `observed_table` の元の座標に観測点を描きます。`aligned_table` は同じ座標の予測値、`residuals` は予測値から観測値を引いた残差です。`output_fit_rows` は各応答の観測値、予測値、残差、重み、採否を行ごとに並べます。
• `saveTable "curve.csv" [view=trajectory_table table=1]` は最初の元表の予測軌跡全体を出力します。返された積分節点ごとに軸の値と記録済みの補助予測列が 1 行に並びます。線はこの軸で描きます。記録のない点や `nodes` に合わせるための点は補いません。自動生成の `curveReport` グラフには当てはめに使わなかった補助表も含まれます。
<<OUTPUTS>>

7. align と補間
• align なしでは返却ベクトルを入力行順に直接比較します。曲線入口が axis を返しても、長さが同じだけで二つの異なる座標格子が行対応するとはみなしません。
• 構文は `align 座標列 方法`、例 `align time linear`、`align time pchip`。`align time` だけなら既定の linear で、明示が推奨されます。
• linear は隣接節点 a、b の間を r=(t-a)/(b-a)、y=y0+r*(y1-y0) で補間します。予測点 (0,0)、(2,4)、観測 t=0.5 なら r=0.25、y=1 です。観測 0.8 なら誤差 0.2、無重み SSE 寄与 0.04 です。
• pchip は形状保存区分三次 Hermite で、応答ごとに自身の座標と値から傾きを計算し、単調区間の不要な振動を抑えますが linear より計算量が増えます。
• nearest は最近節点、ちょうど中点なら早い方。previous は観測時刻以前の最後の節点で零次保持。exact は機械精度内の一致だけを受け付け、未命中は補間せずエラーです。
• 予測座標は有限かつ厳密増加が必要です。重複、逆順、非有限は応答、節点、値を報告します。全観測を覆う必要があり、範囲外は表、元行、座標列、観測値、曲線区間を示し、端点固定・外挿・黙った削除をしません。
• 同じ座標の複数観測は別々に採点し、節点以外の位置だけ補間します。固定軸は prepare で左右添字と割合をキャッシュでき、動的軸は候補ごとに実際の座標で再配置します。
• 初版は一つの明示的な連続軸に沿って整列します。空間二座標から直接 z を予測する場合は align なしの行対応を使い、曲面を一本に潰しません。
<<ALIGN>>

8. 複数応答、重み、欠測、誤差
• 一つの予測呼び出しが `fit disp, mises = creep(table, ...) align time linear` のように複数応答を返せます。辞書順ではなく名前で結合し、選択しない応答は残差に入りません。
• 既定 loss sse は Σw·e²、e は整列後の予測−観測、w は非負で既定 1 です。weight 列、mse、rmse、mae、std_sse、range_sse、rms_sse も使えます。
• std_sse は各表・各応答の有効重み付き観測の母標準偏差 s（分母 n）で標準化し Σw·(e/s)² とします。尺度は観測から検査時に固定され、予測で変わらず、定数列は RMS、全零列は 1 にフォールバックし F4 に記録します。
• 数値例：変位の観測 [0,2]、予測 [0,2.1]、応力の観測 [0,2000]、予測 [0,2100]。変位 s=1 で SSE 0.01、std_sse 0.01、応力 s=1000 で SSE 10000、std_sse 0.01。合計 SSE=10000.01、std_sse=0.02。
• missing error は欠測をエラーとし、missing drop_row は行全体、missing mask_response は欠測した応答のみを除外します。各表の各応答に正の重みの観測を 1 個以上残します。
• 予測関数は予測値を返します。loss python score では整列とマスクの適用後、同じモジュールの score でスカラーの目的値を計算します。

9. F4 静的検査と診断
• F4 は 0 FE で、ユーザーモジュールのインポート、最上位コード、prepare、予測入口の実行をしません。デスクトップ、CMD、SDK は同じ解析を使います。
• 報告には出所ファイルまたはインライン文字とダイジェスト、入口、静的な呼び出し引数とデータ役割（明示/推論）、表番号と名前、列、with 条件、on 行範囲、欠測方針と元表のマスク、応答と目的、align 軸と方法、出力名、必要信頼ダイジェストを含めます。F4 は prepare や Python を実行しないため、実際の戻り形状、固定軸、座標被覆、範囲外かどうかは試算または実行時にのみ確認できます。
• 宣言補完は推論した real、表頭、明示応答を書き戻すだけで、別モデル選択、範囲変更、データ編集をしません。
• 静的診断は fit 左辺応答欠落、未登録入口呼び出し、ファイルとインライン同時指定、閉じないフェンス、Python 構文エラー、関数欠落、表番号・スライス不正、with 重複、on 空範囲・重複採点、align 列不存在です。
• 実行診断は基準フォルダー・ファイル欠如、ダイジェスト不一致、信頼未付与、prepare や入口例外、戻り型・長さ・応答名不正、非有限値、軸の重複・逆順、観測範囲外、タイムアウト、予算枯渇です。
• エラーには問題名、表番号と名前、元行、応答、列、節点、期待・実際値、外部呼び出し行、Python スタック位置を含め、形状エラー、例外、通常の未収束を一つの罰則にまとめません。

10. 一度試算とステップ確認
• デスクトップに「一度試算」「ステップ確認」「宣言補完」「クイックヘルプ」「詳細ヘルプ」があります。試算は少量の実 FE で形状、軸範囲、有限値を確認し、最終推定の代わりではありません。
• 正式 API は sdk.run(..., probe=\"once\", trial_at=[...]) または probe=\"step\"、CLI は --probe once、--probe step です。trial_at 省略時は初期値と固定パラメーター写像後の現在位置を使います。
• step はキーワード専用 step_scale=1.0 を宣言して実際に使う漸化式・積分器だけに有効で、二回の実 FE を行います。一回目は 1.0、二回目は 0.5 を受け、他の値と観測は固定です。直接予測関数 signal はこのパラメーターを持たないため明示的に拒否され、未対応や結果不一致でも二回目を隠れた無料呼び出しにしません。
• 試算は 1 FE、ステップ幅の確認は 2 FE、F4 は 0 FE です。ステップ実行では初期点を 1 回試算します。
<<PROBE>>

11. 三端の信頼と実行境界
• ファイルを開く、ヘルプを見る、言語切替、F4、通常の SDK check は Python を実行しません。デスクトップ F5 は実行前に出所、ダイジェスト、表、環境、予算を示し、そのタスクの信頼を確認します。
• CLI は --trust-python <python_digest>、SDK は plan = sdk.check(...) 後の sdk.run(..., trust_python=plan[\"python_digest\"]) を使います。推論パラメーターの confirm 指紋が必要なら通常どおり渡します。
• trust_python はホストの sdk.run キーワードまたは CLI --trust-python からだけ明示します。JSON/JSONL 欄、モデル本文、註釈、データ、ファイル名、遠隔タスクから読んではいけません。JSON 編成ホストは自身の信頼コードで SDK/CLI を呼んで許可します。
• `predict` が宣言したファイル/インライン出所、確認内容、`base_dir` が変わると旧 `python_digest` は無効なので、再検査と再許可が必要です。登録済み Python 環境レイヤーの変化もダイジェストを変えます。モデルが独自にインポートし `predict` 来源として登録されていないローカル補助ファイルやデータは自動ダイジェストの対象外なので、変更後も再検査・再許可してください。
• 外部 Python は現在アカウント権限で動く信頼済みローカルコードで、安全サンドボックスではありません。ダイジェスト、予算、タイムアウト、例外記録はアカウントが利用できる OS 資源へのアクセスを防ぎません。ログは既定で私有コード全文や元データを出しません。

12. 性能、FE、バッチ
• タスクごとにモジュールを一度読み込み、prepare(table) も一度だけ実行して、表ハンドル、予測軸、補間左右添字、不変行列をキャッシュできます。各候補は主に変更パラメーターを渡します。
• FE は一組のパラメーターによる全活動観測の一度の共同評価です。12 表や複数応答でも候補ごとに 1 FE で、モデル呼び出し、軌跡節点、命中、補間数は別集計です。once は 1 FE、step は 2 FE、F4 は 0 FE です。
• 固定軸では左右添字と割合をキャッシュして応答間で共有します。動的軸は長さが同じでも候補ごとに再配置します。pchip は傾きを再計算し、previous、nearest、exact は主に索引参照です。
• 小規模標本では Python 呼び出し、オブジェクト生成、通信コストが計算より大きいことがあります。代表的な固定パラメーター点で計測してからループや NumPy を選び、データ規模だけで速度を保証しません。
• バッチは候補順、乱数、予算を保ち、バッチを埋めるために追加候補を呼びません。解析導関数がなければ数値差分の各実呼び出しが FE です。

13. 同梱例とトラブル対応
• ドロップダウンには直接関数、高密度減衰線形補間、複数応答 PCHIP、prepare と with 条件、on 行範囲、外部 signal_model.py があります。ファイルは docs/mathParam/examples/predict/ の signal*.mp、signal_model.py、inline*.mp です。
• 検査失敗：fit 左辺明示、predict 入口名一致、保存 .mp 基準の相対経路、閉じたフェンス、on/table 行範囲を確認します。
• 実行拒否：今回の検査の最新 python_digest を使い、predict 宣言のソース・確認内容・base_dir の変更後に再検査し、未登録の補助ファイルやデータ変更後も再検査します。trust_python は JSON やモデルではなくホストから明示します。
• 形状エラー：表番号、応答名、軸長、ベクトル長を確認し、カタログ結果が t.id キー、prepare.axes と座標が一致、align の書き忘れがないか調べます。
• 補間範囲外・異常：軸が厳密増加し最古・最新観測を覆うか確認し、probe=\"step\" で step_scale=1.0 と 0.5 を比較してステップ誤差と補間誤差を分けます。
• パラメーター結合・ステップ偏り：条件が同一でないか、パラメーターが積だけで現れるか確認し、内部ステップを細かくして再推定します。ソフトが黙って固定や観測変更をしません。""",
    "es_ES": """<<DSL_INTRO>>
<<DSL_TOUR>>

1. Propósito y límites
• Usted describe el modelo con una fórmula o una función Python que predice desde parámetros. mathParam gestiona búsqueda de parámetros, vínculo con tablas de observaciones, muestreo por coordenada, pesos, pérdida, presupuesto, registros y trazabilidad.
• La predicción externa no es otro solucionador. No existe `using python`; `predict python` registra una entrada mientras `using`, `chain` o la selección automática deciden el algoritmo.
• Esta es sintaxis propia de mathParam y el analizador solo procesa el DSL de mathParam. Los ajustes por fórmula, solve, minimize y modelos dinámicos existentes conservan su conducta.
• Escritorio, CMD y SDK comparten el mismo análisis y comprobación estática, por lo que coinciden en papeles de parámetros, llamadas, tablas, filas, errores y FE.

2. Estructura mínima y orden
• Orden habitual: question → predict → real/given → fit → table → opcionales loss, weight, missing, using, tune.
• El lado izquierdo de `fit` es obligatorio: `fit y = ...` o `fit z = ...` para una respuesta y `fit disp, mises = ...` para varias. No se omite y ni z.
• Solo los escalares libres presentes en la fórmula o llamada externa se infieren como parámetros; las declaraciones real explícitas tienen prioridad. Columnas, given, let y variables locales no añaden grados de libertad.
• La entrada debe devolver todos los nombres del lado izquierdo de fit. Salidas adicionales sirven para gráficos o diagnóstico sin cambiar los nombres requeridos.
<<MINIMAL>>

3. Python en archivo o incrustado
• Archivo: `predict python entrada from "signal_model.py"`. Las rutas relativas se resuelven desde la carpeta del .mp guardado. En texto puro se indica un directorio base explícito, sin adivinar el directorio actual.
• Incrustado: tras `predict python entrada`, una línea independiente con al menos tres acentos graves abre y otra de igual longitud cierra. Indentación, comentarios, cadenas y saltos internos se conservan y no se analizan como DSL.
• Elija exactamente archivo o texto incrustado por entrada. Si el código contiene acentos graves, use un cerco exterior más largo. Un cierre ausente se informa cerca de la apertura.
• Los errores de sintaxis o sangría Python se asignan al archivo externo o a las líneas y columnas reales dentro del .mp y a la línea de llamada fit.
• Cada fuente guarda un resumen. F4 solo lee el texto declarado y analiza sintaxis; no importa módulos, no ejecuta código de nivel superior ni ejecuta importaciones de terceros.
<<INLINE>>

4. Catálogo, handles y cortes de tabla
• Cada table recibe un id estable desde 1 según el orden de declaración. Un nombre opcional único permite table \"K01\"; las tablas lógicas expandidas desde tablefile también consumen id.
• La selección de tabla y el índice de arreglo son distintos: table[1] es la primera, table[\"K01\"] la nombrada y table[0] es error. Después, table[1][2:5,\"time\"] usa filas 2,3,4 y 5 incluidas ambas puntas.
• El handle Python ofrece t.id, t.name, t.meta, t.row_numbers y t[\"time\"]; las columnas pueden pasarse a NumPy u otras bibliotecas instaladas.
• En Python se usan cortes nativos desde 0 y con extremo derecho excluido: t[\"time\"][:50] y t["time"][-1]. La convención cambia en la frontera del lenguaje y no debe mezclarse.
• Los cortes conservan id, nombre, condiciones y filas originales. Elija primero la tabla y después las filas; un id de tabla no es un índice de fila.
• Condiciones y alcance de puntuación: `with (...)` va tras las columnas y antes de los datos, llena `t.meta` sin añadir parámetros. `on table["K01"][1:50]` va tras la llamada, limita solo las observaciones puntuadas y no es un corte de entrada.
<<TABLE_VIEW>>

5. Granularidad y contexto preparado
• Por tabla, signal(x,b1,b2) recibe la columna completa y parámetros escalares, se llama una vez por tabla y devuelve predicciones alineadas a filas o su propia rejilla.
• Con catálogo, creep(table,rate) recibe todo el catálogo una vez y devuelve un mapa de id original a resultado. No pierda tablas, duplique claves ni empareje por orden de terminación; no mezcle catálogo completo con una columna ambigua de la tabla actual.
• Los papeles de real/given/let se fijan primero. Solo escalares libres de la llamada externa se infieren; variables de bucle, estado local, alias de importación y módulos en Python nunca crean variables de optimización.
• El módulo puede definir prepare(table). Se ejecuta una vez por tarea, devuelve un objeto de caché (arreglos, rejillas fijas o matrices invariantes; trátelo como solo lectura) y lo pasa por el argumento opcional context de la entrada (recomendado *, context=None), por ejemplo def creep(table, rate, *, context=None).
• Si prepare devuelve un diccionario con axes que asigna ids a coordenadas fijas, cuando el fit usa align los resultados solo necesitan values y se alinean en esos ejes.
• Cada candidato comienza en el mismo estado inicial físico. No pase el estado final, la predicción cacheada ni la interpolación del candidato anterior al siguiente.
<<CATALOG>>

6. Protocolo de retorno
• Salida directa por fila: vector numérico 1D para una respuesta, o un mapa de nombres como disp y mises a vectores para varias. Sin align se compara en el orden de filas de entrada.
• Curvas en rejilla libre: axis y values. axis es 1D, finito y estrictamente creciente; values es siempre un mapa de nombres de respuesta a vectores, incluso con una sola respuesta, por ejemplo `{"axis": axis, "values": {"y": values}}`. Todas comparten eje y longitud.
• Rejilla uniforme: start, step positivo y values; la coordenada k es start+k*step desde 0. No se deduce una rejilla oculta a partir solo de la salida y los extremos observados.
• Rejilla fija: si prepare dio axes y la llamada usa align, basta `{"values": ...}`. Para una rejilla dinámica devuelva axis explícito; elija eje preparado o eje explícito.
• Modo catálogo: asigne a cada id participante una de las formas anteriores. Se aceptan arreglos NumPy y secuencias numéricas; NaN, Inf, texto, booleanos, escalares o vectores no 1D se rechazan con ubicación.
• Solo las respuestas del lado izquierdo de fit entran en la pérdida. Los nombres ausentes o longitudes distintas informan tabla, respuesta, longitud esperada y real.
• En Excel, dibuje los puntos de `observed_table` con sus coordenadas originales. `aligned_table` contiene las predicciones en esas coordenadas y `residuals` la predicción menos la observación. `output_fit_rows` reúne por fila y respuesta la observación, la predicción, el residuo, el peso y la participación en el ajuste.
• `saveTable "curve.csv" [view=trajectory_table table=1]` exporta la trayectoria predicha completa de la primera tabla de origen. Cada nodo de integración devuelto ocupa una fila con el eje y las predicciones auxiliares registradas. Trace la línea con ese eje. No se añaden puntos ausentes ni se rellena hasta `nodes`. Los gráficos automáticos de `curveReport` también incluyen las tablas auxiliares excluidas del ajuste.
<<OUTPUTS>>

7. Alineación e interpolación
• Sin align, los vectores se comparan fila por fila. Aunque una curva devuelva axis, igual longitud no demuestra correspondencia entre dos rejillas diferentes.
• Escriba `align columna_coordenada método`, por ejemplo `align time linear` o `align time pchip`. Solo `align time` implica linear, aunque conviene escribirlo.
• linear usa entre nodos a y b r=(t-a)/(b-a), y=y0+r*(y1-y0). Con nodos (0,0),(2,4) y t=0.5: r=0.25, y=1. Si el observado es 0.8, error 0.2 y aporte SSE sin peso 0.04.
• pchip es Hermite cúbico por tramos que conserva la forma; cada respuesta calcula sus pendientes y evita oscilaciones falsas en tramos monótonos con mayor coste que linear.
• nearest toma el nodo más cercano y en empate el anterior; previous mantiene el último nodo no posterior, retención de orden cero; exact solo acepta coincidencias dentro de precisión de máquina y falla si no hay nodo.
• Las coordenadas deben ser finitas y estrictamente crecientes. Duplicados, orden descendente o no finitos informan respuesta, índice y valor. Toda observación debe estar cubierta; fuera de rango se informa tabla, fila, columna, valor e intervalo, sin fijar extremos, extrapolar ni borrar filas.
• Varias observaciones pueden compartir coordenada y se puntúan separadas. Solo se interpola donde no hay coincidencia. Ejes fijos pueden cachear índices y fracciones en prepare; dinámicos se reubican en cada candidato.
• La primera versión alinea en un eje continuo explícito. Para superficies predichas directamente en pares espaciales use filas sin align y no convierta la superficie en una curva.
<<ALIGN>>

8. Multi-respuesta, pesos, ausentes y pérdida
• Una llamada puede devolver varias respuestas, como `fit disp, mises = creep(table, ...) align time linear`. El vínculo es por nombre, no por orden de diccionario; las no seleccionadas no entran en residuos.
• loss sse por defecto es Σw·e², con e=predicción alineada−observación y w no negativo por defecto 1. Se admiten columnas weight y objetivos mse, rmse, mae, std_sse, range_sse y rms_sse.
• std_sse estandariza cada tabla-respuesta con la desviación estándar poblacional s de observaciones válidas ponderadas (denominador n): Σw·(e/s)². Las escalas quedan fijas desde datos. Columna constante usa RMS y columna toda cero usa 1, informado por F4.
• Ejemplo numérico: desplazamiento [0,2] frente a [0,2.1], tensión [0,2000] frente a [0,2100]. Desplazamiento s=1 da SSE 0.01 y std_sse 0.01; tensión s=1000 da SSE 10000 y std_sse 0.01. Totales: SSE=10000.01, std_sse=0.02.
• missing error rechaza los datos ausentes, missing drop_row descarta la fila y missing mask_response omite solo la respuesta ausente. Conserve una observación de peso positivo por tabla y respuesta ajustada.
• La función de predicción devuelve predicciones. Con loss python score se alinean y filtran antes de llamar a score en el mismo módulo para calcular el objetivo escalar.

9. Comprobación F4 y diagnósticos
• F4 consume 0 FE: no importa módulos, no ejecuta nivel superior, no llama prepare ni la entrada. Escritorio, CMD y SDK comparten el análisis.
• El informe muestra origen de archivo o texto incrustado y resumen, entrada, argumentos estáticos y papeles (explícitos/inferidos), ids y nombres de tabla, columnas, metadatos with, rangos on, política de faltantes y máscaras de la tabla original, respuestas y objetivo, eje y método align, nombres de salida y resumen de confianza requerido. F4 no ejecuta prepare ni Python, así que la forma real de retorno, los ejes fijos, la cobertura de coordenadas y los excesos de rango solo se confirman en una prueba o ejecución.
• «Completar declaraciones» y la ayuda IA escriben sugerencias real, encabezados o respuestas explícitas sin elegir otro modelo, cambiar límites ni editar datos.
• Diagnósticos estáticos: falta la respuesta izquierda de fit, llamada a entrada no registrada, archivo e incrustado a la vez, cerco sin cerrar, sintaxis Python, función ausente, tabla o corte inválido, nombres with duplicados, rango on vacío o solapado, columna align desconocida.
• Diagnósticos de ejecución: carpeta base o archivo ausente, resumen distinto, confianza ausente, excepción de prepare o entrada, tipo o longitud de retorno erróneo, respuesta ausente, valor no finito, eje duplicado o descendente, observación fuera de rango, tiempo agotado y presupuesto consumido.
• Cada error debe indicar pregunta, tabla, fila original, respuesta, columna, nodo, valor esperado y real, línea de llamada y traza Python. Errores de forma, excepciones de usuario y no convergencia normal no deben convertirse en una única penalización opaca.

10. Prueba única y revisión de paso
• El escritorio ofrece «Probar una vez», «Revisar paso», «Completar declaraciones», «Ayuda rápida» y «Ayuda detallada». La prueba valida forma, cobertura de eje y finitud con uno o pocos FE reales y no reemplaza el ajuste final.
• API formal: sdk.run(..., probe=\"once\", trial_at=[...]) o probe=\"step\"; CLI: --probe once y --probe step. Sin trial_at se usa la posición actual después de valores iniciales y mapeo de parámetros fijos.
• step solo se aplica a entradas de recurrencia o integración que declaren y usen realmente el argumento solo palabra clave step_scale=1.0, y realiza dos FE reales: la primera recibe 1.0 y la segunda 0.5, con el resto de valores y observaciones fijos. Un predictor directo como signal carece de ese parámetro y se rechaza explícitamente; no admite ni resultados incoherentes no ocultan una segunda llamada gratuita.
• Una prueba consume 1 FE, la revisión del paso 2 FE y F4 0 FE. La depuración paso a paso prueba el punto inicial una vez.
<<PROBE>>

11. Confianza y ejecución en los tres clientes
• Abrir archivos, consultar ayuda, cambiar idioma, F4 y sdk.check ordinario no ejecutan Python. Antes de F5 en escritorio se muestran fuente, resumen, tablas, entorno y presupuesto y se pide confianza para esa tarea.
• CLI explícito: --trust-python <python_digest>, usando check.python_digest. SDK explícito: plan = sdk.check(...), luego sdk.run(..., trust_python=plan[\"python_digest\"]). Si hay huella confirm para parámetros inferidos, envíela normalmente.
• trust_python solo puede provenir de un argumento explícito del host en sdk.run o de --trust-python en CLI. Nunca se lee de campos JSON/JSONL, texto del modelo, comentarios, datos, nombres de archivo o tareas remotas. Un orquestador JSON debe autorizar en su propio código confiable mediante SDK/CLI.
• Cambiar un archivo o texto declarado por `predict`, el contenido de confirmación o `base_dir` invalida el antiguo `python_digest`: vuelva a comprobar y autorizar. Los cambios en capas registradas de Python también cambian el resumen. Los archivos auxiliares locales o datos importados por el modelo sin registrarse como fuentes de `predict` quedan fuera de ese resumen automático y también requieren nueva comprobación y autorización.
• Python externo corre con los derechos de la cuenta actual como código local confiable, no como sandbox. Los resúmenes, presupuestos, tiempos límite y diagnósticos no impiden que el código confiable use recursos del sistema disponibles; los registros evitan volcar todo el código privado o las tablas por defecto.

12. Rendimiento, FE y lotes
• Por tarea el módulo se carga una vez y prepare(table) se llama una sola vez, cacheando vistas de tabla, ejes, intervalos de interpolación y matrices invariantes. Cada candidato transfiere principalmente parámetros cambiados.
• FE cuenta una evaluación conjunta de todas las observaciones activas para un vector de parámetros. Doce tablas o múltiples respuestas siguen consumiendo 1 FE; las llamadas, nodos, coincidencias e interpolaciones se cuentan aparte. once cuesta 1 FE, step 2 FE y F4 0.
• Los ejes fijos permiten cachear índices y fracciones y compartirlos entre respuestas. Ejes dinámicos se reubican en cada candidato aunque la longitud no cambie. pchip recalcula pendientes; previous, nearest y exact suelen buscar índices.
• En muestras pequeñas, llamadas Python, creación de objetos y comunicación pueden superar la aritmética. Mida un punto fijo representativo antes de elegir bucles o NumPy y no prometa velocidad solo por el tamaño.
• Los lotes conservan orden, flujo aleatorio y presupuesto; no haga candidatos extra para llenar un lote. Sin derivadas analíticas, cada diferencia finita real cuenta FE.

13. Ejemplos y solución de problemas
• El desplegable ofrece función directa, decaimiento denso lineal, PCHIP multi-respuesta, prepare con metadatos with, rango on y signal_model.py externo. Los archivos están en docs/mathParam/examples/predict/ como signal*.mp, signal_model.py e inline*.mp.
• Falla de comprobación: verifique lado izquierdo de fit, nombre de entrada predict, ruta relativa al .mp guardado, cerco cerrado y rangos on/table dentro de límites.
• Ejecución rechazada: use el python_digest más reciente de esta comprobación; vuelva a comprobar tras cambiar el código declarado por predict, la confirmación o base_dir, y también tras cambiar archivos auxiliares o datos importados no registrados. Pase trust_python explícitamente desde el host, no desde JSON o el modelo.
• Forma errónea: registre tabla, respuesta, longitud de eje y vector; confirme claves t.id en catálogo, acuerdo con prepare.axes y que align no se olvidó.
• Error de interpolación: compruebe eje estrictamente creciente que cubra los extremos, elija linear u otro método y use probe=\"step\" para comparar step_scale=1.0 y 0.5.
• Acoplamiento o sesgo de paso: revise condiciones iguales y parámetros que solo aparecen como producto, reduzca el paso interno y vuelva a ajustar. El software no fija parámetros ni altera observaciones en silencio.""",
    "de_DE": """<<DSL_INTRO>>
<<DSL_TOUR>>

1. Zweck und Grenzen
• Sie beschreiben das Modell als Formel oder Python-Funktion, die aus Parametern Vorhersagen berechnet. mathParam übernimmt Parametersuche, Tabellenbindung, Koordinatenabtastung, Gewichte, Verlust, Budget, Protokoll und Nachvollziehbarkeit.
• Externe Vorhersage ist kein anderer Löser. `using python` existiert nicht; `predict python` registriert einen Eintrag, während `using`, `chain` oder Automatik den Solver wählen.
• Dies ist eigene mathParam-Syntax und der Parser verarbeitet ausschließlich mathParam-DSL. Bestehende Formelfits, solve, minimize und native dynamische Modelle bleiben unverändert.
• Desktop, CMD und SDK nutzen dieselbe Analyse und statische Prüfung und stimmen bei Rollen, Aufrufen, Tabellen, Zeilen, Fehlern und FE überein.

2. Minimalstruktur und Reihenfolge
• Übliche Reihenfolge: question → predict → real/given → fit → table → optional loss, weight, missing, using, tune.
• Die Antwort links von `fit` ist Pflicht: `fit y = ...` oder `fit z = ...` für eine Antwort, `fit disp, mises = ...` für mehrere. y oder z wird nie weggelassen.
• Nur freie, ungebundene Skalare in Formel oder externem Aufruf werden als Optimierungsparameter abgeleitet; explizite real-Deklarationen haben Vorrang. Spalten, given, let und lokale Variablen erzeugen keine Freiheitsgrade.
• Der Eintrag muss jeden Namen links von fit liefern. Zusatzausgaben für Plots oder Diagnose ändern die Pflichtnamen nicht.
<<MINIMAL>>

3. Datei- und Inline-Python
• Dateiform: `predict python Eintrag from "signal_model.py"`. Relative Pfade beziehen sich auf den Ordner der gespeicherten .mp-Datei. Bei reinem Text wird ein Basisordner ausdrücklich genannt, nie das Arbeitsverzeichnis geraten.
• Inline: nach `predict python Eintrag` öffnet eine eigene Zeile mit mindestens drei Backticks den Block und eine gleich lange Zeile schließt ihn. Einrückung, Kommentare, Zeichenketten und Umbrüche bleiben unverändert und werden nicht als DSL gelesen.
• Pro Eintrag genau Datei oder Inline-Text wählen. Enthält der Python-Code Backticks, einen längeren Außenzaun verwenden. Ein fehlender Abschluss wird nahe dem Beginn gemeldet.
• Python-Syntax- oder Einrückungsfehler werden der externen Datei oder den echten Zeilen und Spalten im .mp sowie der aufrufenden fit-Zeile zugeordnet.
• Jede Quelle erhält einen Digest. F4 liest nur den deklarierten Text und prüft Syntax statisch; es importiert keine Module, führt keinen Code oberster Ebene und keine Fremdimporte aus.
<<INLINE>>

4. Tabellenkatalog, Handles und Ausschnitte
• Jede `table` erhält in Deklarationsreihenfolge eine feste einbasierte ID. Ein optionaler eindeutiger Name erlaubt `table "K01"`; aus `tablefile` expandierte logische Tabellen verbrauchen ebenfalls IDs.
• DSL-Tabellenwahl und Arrayindex sind getrennt: `table[1]` ist die erste, `table["K01"]` die benannte Tabelle, `table[0]` ein Fehler. Danach nutzt `table[1][2:5,"time"]` die Zeilen 2, 3, 4 und 5 einschließlich beider Enden.
• Python-Handles bieten `t.id`, `t.name`, `t.meta`, `t.row_numbers` und `t["time"]`; Zahlen spalten können an NumPy oder andere installierte Bibliotheken gehen.
• In Python gelten native nullbasierte, rechts offene Ausschnitte wie `t["time"][:50]` und `t["time"][-1]`. Die Konvention wechselt an der Sprachgrenze und darf nicht vermischt werden.
• Ausschnitte erhalten Tabellen-ID, Namen, Bedingungen und ursprüngliche Zeilennummern. Zuerst Tabelle, dann Zeilen wählen; eine Tabellen-ID ist kein Zeilenindex.
• Bedingungen und Bewertungsbereich: `with (...)` steht nach der Spaltenliste vor den Daten, füllt `t.meta` ohne neue Parameter. `on table["K01"][1:50]` nach dem Aufruf begrenzt nur bewertete Beobachtungen und ist kein Eingabeausschnitt.
<<TABLE_VIEW>>

5. Aufruf granularität und vorbereiteter Kontext
• Pro Tabelle erhält `signal(x,b1,b2)` die ganze Spalte und Skalare, wird einmal je gebundener Tabelle aufgerufen und liefert zeilenbezogene Daten oder ein eigenes Raster.
• Im Katalogmodus erhält `creep(table,rate)` den Gesamtkatalog einmal und liefert eine Zuordnung von ursprünglicher Tabellen-ID zum Ergebnis. Keine Tabelle verlieren, doppeln oder nach Fertigstellungsreihenfolge zuordnen; Gesamtkatalog und unklare aktuelle Spalte nicht mischen.
• Rollen aus real/given/let stehen zuerst fest. Nur ungebundene Skalare im Aufruf werden abgeleitet; Schleifenvariablen, lokaler Zustand, Importaliase und Modulnamen in Python erzeugen keine Optimierungsvariablen.
• Das Modul darf `prepare(table)` definieren. Es läuft einmal je Aufgabe, liefert ein Cache-Objekt (etwa Arrays, feste Raster oder invariante Matrizen; als schreibgeschützt behandeln) und übergibt es über das optionale Argument `context` (empfohlen `*, context=None`), etwa `def creep(table, rate, *, context=None)`.
• Enthält das Rückgabe-Dictionary von prepare ein `axes`-Mapping von IDs zu festen Koordinaten, genügt bei einem fit mit align später `values`, und die Ausrichtung nutzt diese gespeicherten Achsen.
• Jeder Kandidat startet im selben physikalischen Anfangszustand. Endzustand, gecachte Vorhersage oder Interpolation des Vorgängers dürfen nicht übernommen werden.
<<CATALOG>>

6. Rückgabeprotokoll
• Direkte Zeilenwerte: ein 1D-Zahlenvektor für eine Antwort oder ein Mapping von Namen wie disp und mises zu Vektoren. Ohne align wird in Eingabereihenfolge verglichen.
• Freie Raster: `axis` und `values`. `axis` ist eindimensional, endlich und streng steigend; `values` ist stets ein Mapping von Antwortnamen auf Vektoren, auch bei einer Antwort, etwa `{"axis": axis, "values": {"y": values}}`. Alle Antworten teilen Achse und Länge.
• Gleichmäßig: `start`, positives `step` und `values`; Koordinate k ist `start+k*step` ab 0. Aus einer bloßen Vektorlänge keine verborgene Achse aus Beobachtungsenden ableiten.
• Feste Raster: Hat prepare `axes` geliefert und nutzt der Aufruf align, genügt `{"values": ...}`. Für dynamische Raster explizites `axis` zurückgeben; feste oder explizite Achse wählen.
• Katalogmodus: jede beteiligte Tabellen-ID auf eine obige Form abbilden. NumPy-Arrays und normale Zahlenfolgen sind erlaubt; NaN, Inf, Text, Booleans, Skalare und nicht-1D werden mit Ort abgelehnt.
• Nur Antworten links von fit gehen in den Verlust. Fehlende Namen oder Längenfehler melden Tabellen-ID, Antwort, erwartete und tatsächliche Länge.
• Zeichnen Sie in Excel die Messpunkte aus `observed_table` mit ihren ursprünglichen Koordinaten. `aligned_table` liefert die Vorhersage an diesen Punkten, `residuals` die Vorhersage minus Messwert. `output_fit_rows` stellt Messwert, Vorhersage, Residuum, Gewicht und Einbeziehung in die Anpassung pro Zielgröße zeilenweise nebeneinander.
• `saveTable "curve.csv" [view=trajectory_table table=1]` exportiert den gesamten Vorhersageverlauf der ersten Ausgangstabelle. Jeder zurückgegebene Integrationsknoten belegt eine Zeile mit Achsenwert und aufgezeichneten Zusatzprognosen. Zeichnen Sie die Linie mit dieser Achse. Fehlende Punkte werden auch zum Erreichen von `nodes` nicht ergänzt. Automatische `curveReport`-Diagramme zeigen auch Hilfstabellen außerhalb der Anpassung.
<<OUTPUTS>>

7. Ausrichtung und Interpolation
• Ohne align werden Vektoren zeilenweise verglichen. Auch wenn eine Kurve axis liefert, belegt gleiche Länge allein keine Zeilenzuordnung zweier verschiedener Raster.
• Schreiben Sie `align Koordinatenspalte Methode`, etwa `align time linear` oder `align time pchip`. Nur `align time` bedeutet standardmäßig linear; explizite Angabe ist empfohlen.
• linear nutzt zwischen Knoten a und b `r=(t-a)/(b-a)`, `y=y0+r*(y1-y0)`. Bei Knoten (0,0),(2,4) und t=0.5 gilt r=0.25 und y=1. Ist der Beobachtungswert 0.8, beträgt der Fehler 0.2 und der ungewichtete SSE-Anteil 0.04.
• pchip ist formbewahrender stückweiser kubischer Hermite. Jede Antwort berechnet Steigungen aus eigenen Koordinaten und Werten, vermeidet falsches Überschwingen in monotonen Abschnitten und kostet mehr als linear.
• nearest wählt nächsten Knoten, bei exakter Mitte den früheren; previous hält den letzten Knoten nicht nach der Beobachtung als Halteglied nullter Ordnung; exact akzeptiert nur Treffer innerhalb der Maschinengenauigkeit und interpoliert nicht bei Fehltreffern.
• Koordinaten müssen endlich und streng steigend sein. Dubletten, fallende Folge und nicht endliche Werte melden Antwort, Knotenindex und Wert. Alle Beobachtungen müssen abgedeckt sein; außerhalb werden Tabelle, Quellzeile, Spalte, Wert und Kurvenintervall genannt, ohne Klemmen, Extrapolation oder stilles Löschen.
• Mehrere Beobachtungen dürfen dieselbe Koordinate haben und werden einzeln bewertet. Nur Positionen ohne Knotentreffer werden interpoliert. Feste Achsen können Indizes und Anteile in prepare cachen; dynamische werden pro Kandidat neu gesucht.
• Die erste Version richtet an einer expliziten kontinuierlichen Achse aus. Für direkt auf räumlichen Koordinatenpaaren berechnete Flächen den zeilenbezogenen Weg ohne align nutzen und die Fläche nicht zu einer Linie reduzieren.
<<ALIGN>>

8. Mehrere Antworten, Gewichte, Fehlwerte und Verlust
• Ein Aufruf darf mehrere Antworten liefern, etwa `fit disp, mises = creep(table, ...) align time linear`. Bindung erfolgt über Namen statt Wörterbuchreihenfolge; nicht gewählte Antworten gehen nicht in Residuen.
• Standard `loss sse` ist Σw·e² mit e=ausgerichtete Vorhersage−Beobachtung und nichtnegativem w, Standard 1. weight-Spalten sowie mse, rmse, mae, std_sse, range_sse und rms_sse werden unterstützt.
• std_sse standardisiert jede Tabelle-Antwort mit der Populationsstandardabweichung s ihrer gültigen gewichteten Beobachtungen (Nenner n): Σw·(e/s)². Skalen werden beim Prüfen aus Beobachtungen eingefroren. Konstante Spalten fallen auf RMS, Nullspalten auf 1 zurück; F4 meldet das.
• Zahlenbeispiel: Verschiebung beobachtet [0,2], vorhergesagt [0,2.1]; Spannung [0,2000] gegenüber [0,2100]. Verschiebung s=1 ergibt SSE 0.01 und std_sse 0.01; Spannung s=1000 ergibt SSE 10000 und std_sse 0.01. Summen: SSE=10000.01, std_sse=0.02.
• missing error meldet Fehlwerte, missing drop_row verwirft die Zeile und missing mask_response nur die fehlende Antwort. Behalten Sie je Tabelle und Antwort wenigstens eine Beobachtung mit positivem Gewicht.
• Die Vorhersagefunktion liefert Vorhersagen. Bei loss python score berechnet score im selben Modul nach Ausrichtung und Filterung den skalaren Zielwert.

9. Statische F4-Prüfung und Diagnose
• F4 kostet 0 FE: keine Modulimporte, kein Code oberster Ebene, kein prepare- oder Eintragsaufruf. Desktop, CMD und SDK teilen das Ergebnis.
• Der Bericht nennt Datei- oder Inline-Quelle mit Digest, Eintrag, statische Aufrufargumente und Rollen (explizit/abgeleitet), Tabellen-IDs und Namen, Spalten, with-Metadaten, on-Zeilenbereiche, Fehlwertstrategie und Masken der Quelltabelle, Antworten und Ziel, align-Achse und -Methode, Ausgabenamen und benötigten Vertrauensdigest. F4 führt weder prepare noch Python aus; tatsächliche Rückgabeform, feste Achsen, Achsabdeckung und Bereichsfehler werden erst bei Probelauf oder Ausführung bestätigt.
• „Deklarationen vervollständigen“ und KI-Hilfe schreiben vorgeschlagene real-, Tabellen- oder Antwortdeklarationen zurück, ohne ein anderes Modell zu wählen, Grenzen zu ändern oder Daten zu bearbeiten.
• Statische Diagnosen: fehlende linke Antwort in fit, nicht registrierter Eintrag, Datei und Inline gleichzeitig, offener Zaun, Python-Syntaxfehler, fehlende Funktion, ungültige Tabellen-ID/Ausschnitt, doppelte with-Namen, leerer oder doppelter on-Bereich, unbekannte align-Spalte.
• Laufdiagnosen: fehlender Basisordner oder Datei, Digest-Abweichung, fehlende Freigabe, prepare- oder Eintragsausnahme, falscher Rückgabetyp oder falsche Länge, fehlende Antwort, nicht endliche Werte, doppelte/fallende Achse, nicht abgedeckte Beobachtung, Zeitüberschreitung und erschöpftes Budget.
• Jeder Fehler nennt möglichst Aufgabe, Tabellen-ID und Name, Originalzeile, Antwort, Spalte, Knotenindex, erwarteten und tatsächlichen Wert, externe Aufrufzeile und Python-Stackstelle. Formfehler, Benutzerausnahmen und gewöhnliche Nicht-Konvergenz dürfen nicht in einer undurchsichtigen Strafe verschwinden.

10. Einmaliger Probelauf und Schrittprüfung
• Der Desktop bietet „Einmal probieren“, „Schritt prüfen“, „Deklarationen vervollständigen“, „Kurzhilfe“ und „Ausführliche Hilfe“. Ein Probelauf prüft mit einem oder wenigen echten FE Form, Achsabdeckung und Endlichkeit und ersetzt nicht die Endanpassung.
• Formale API: `sdk.run(..., probe="once", trial_at=[...])` oder `probe="step"`; CLI: `--probe once` und `--probe step`. Ohne trial_at gilt die aktuelle Position nach Anfangswerten und Abbildung fester Parameter.
• step gilt nur für Rekursions- oder Integrationseinträge, die das Keyword-only-Argument `step_scale=1.0` deklarieren und tatsächlich verwenden, und führt zwei echte FE aus: zuerst mit `1.0`, dann mit `0.5`, bei sonst gleichen Werten und Beobachtungen. Ein direkter Prädiktor wie `signal` besitzt diesen Parameter nicht und wird ausdrücklich abgelehnt; fehlende Unterstützung oder abweichende Ergebnisse werden diagnostiziert, nie als verborgener Gratisaufruf behandelt.
• Ein Test verbraucht 1 FE, die Schrittweitenprüfung 2 FE und F4 0 FE. Der Debugger prüft den Startpunkt einmal.
<<PROBE>>

11. Vertrauen und Ausführung an den drei Clients
• Datei öffnen, Hilfe lesen, Sprache wechseln, F4 und normales SDK-check führen kein Python aus. Vor Desktop-F5 werden Quelle, Digest, Tabellen, Umgebung und Budget gezeigt und Vertrauen für diese Aufgabe erfragt.
• Explizites CLI-Vertrauen: `mathParam --run model.mp --trust-python <python_digest>`, Digest aus `mathParam --check model.mp` (`python_digest`). Im SDK: `plan = sdk.check(...)`, dann `sdk.run(..., trust_python=plan["python_digest"])`. Für abgeleitete Parameter bleibt ein vorhandener `confirm`-Fingerabdruck zusätzlich erforderlich.
• `trust_python` darf nur aus explizitem Host-Schlüsselwort von `sdk.run` oder CLI `--trust-python` kommen. Niemals aus JSON/JSONL-Feldern, Modelltext, Kommentaren, Daten, Dateinamen oder Remote-Aufgaben lesen. JSON-Orchestratoren müssen in vertrauenswürdigem Hostcode über SDK/CLI freigeben.
• Ändern sich eine von `predict` deklarierte Datei bzw. Inline-Quelle, der Bestätigungsinhalt oder `base_dir`, wird der alte `python_digest` ungültig: erneut prüfen und freigeben. Änderungen registrierter Python-Umgebungsschichten ändern den Digest ebenfalls. Vom Modell importierte lokale Hilfsdateien und Daten, die nicht als `predict`-Quellen registriert sind, liegen außerhalb dieses automatischen Digests und erfordern nach Änderung ebenfalls Prüfung und Freigabe.
• Externes Python läuft mit Rechten des aktuellen Kontos als vertrauenswürdiger lokaler Code, nicht als Sandbox. Digest, Budget, Zeitlimit und Protokoll verhindern keinen Zugriff auf Ressourcen dieses Kontos. Standardprotokolle schreiben nicht den gesamten privaten Code oder Rohdaten.

12. Leistung, FE und Batches
• Pro Aufgabe wird das Modul einmal geladen und prepare(table) einmal ausgeführt; feste Tabellenansichten, Achsen, Interpolationsindizes und invariante Matrizen können gecacht werden. Kandidaten übertragen vor allem geänderte Parameter ohne Neuaufbau unveränderlicher Objekte.
• FE zählt eine gemeinsame Bewertung aller aktiven Beobachtungen für einen Parametervektor. Zwölf Tabellen oder mehrere Antworten bleiben ein FE je Kandidat; Modellaufrufe, Knoten, Treffer und Interpolationen werden separat gezählt. once kostet 1 FE, step 2 FE, F4 0.
• Feste Achsen sind günstig, da Indizes und Anteile gespeichert und zwischen Antworten geteilt werden. Dynamische Achsen werden pro Kandidat neu gesucht, auch bei gleicher Länge. pchip berechnet Steigungen neu; previous, nearest und exact suchen meist nur Indizes.
• Bei kleinen Stichproben können Python-Aufrufe, Objekterzeugung und IPC die Rechenzeit übersteigen. Messen Sie einen repräsentativen festen Parameterpunkt, bevor Sie Schleifen oder NumPy wählen, und versprechen Sie keine Geschwindigkeit allein aus der Datenmenge.
• Batches bewahren Kandidatenreihenfolge, Zufallsstrom und Budgetsemantik; keine Zusatzkandidaten zum Auffüllen. Ohne analytische Ableitung zählt jedes reale Finite-Differenzen-Auswerten als FE.

13. Beispiele und Fehlersuche
• Das Dropdown enthält direkte Funktion, dichte Abklingkurve linear, Mehrantwort-PCHIP, prepare mit with-Metadaten, on-Bereich und externes signal_model.py. Dateien liegen in docs/mathParam/examples/predict/ als signal*.mp, signal_model.py und inline*.mp.
• Prüfung schlägt fehl: linke fit-Antwort, Name in predict, relativen Pfad zur gespeicherten .mp, geschlossenen Zaun und gültige on/table-Zeilen prüfen.
• Lauf abgelehnt: aktuellen python_digest dieser Prüfung verwenden; nach Änderung von predict-Quelle, Bestätigungsinhalt oder base_dir sowie nach Änderung nicht registrierter importierter Hilfsdateien oder Daten neu prüfen. trust_python ausdrücklich vom Host statt aus JSON oder Modell übergeben.
• Falsche Rückgabeform: Tabellen-ID, Antwort, Achs- und Vektorlänge protokollieren, t.id-Schlüssel im Katalog, Übereinstimmung mit prepare.axes und vorhandenes align prüfen.
• Interpolationsfehler oder auffällige Werte: streng steigende abdeckende Achse prüfen, lineares oder passendes Verfahren wählen und mit probe="step" step_scale=1.0 gegen 0.5 vergleichen.
• Parameterkopplung oder Schrittabweichung: identische Bedingungen und reine Produktauftritte prüfen, interne Schritte verfeinern und neu anpassen. Die Software darf Parameter nicht still festsetzen oder Beobachtungen ändern.""",
})

_DETAILED.update({
    "fr_FR": """<<DSL_INTRO>>
<<DSL_TOUR>>

1. Objectif et limites
• Vous décrivez le modèle par une formule ou une fonction Python qui prédit depuis des paramètres. mathParam gère la recherche des paramètres, la liaison aux tableaux d’observations, l’échantillonnage en coordonnée, les poids, la perte, le budget, les journaux et la traçabilité.
• La prédiction externe n’est pas un autre solveur. `using python` n’existe pas ; `predict python` enregistre une entrée et `using`, `chain` ou l’automatique choisissent toujours la méthode.
• C’est une syntaxe propre à mathParam et l’analyseur ne traite que le DSL mathParam. Les ajustements par formule, solve, minimize et modèles dynamiques natifs restent inchangés.
• Bureau, CMD et SDK partagent la même analyse et le même contrôle statique, donc les rôles, appels, tables, lignes, erreurs et FE concordent.

2. Structure minimale et ordre
• Ordre conseillé : question → predict → real/given → fit → table → éventuellement loss, weight, missing, using, tune.
• La réponse à gauche de `fit` est obligatoire : `fit y = ...` ou `fit z = ...` pour une réponse, `fit disp, mises = ...` pour plusieurs. y ou z ne s’omet jamais.
• Seuls les scalaires libres de la formule ou de l’appel externe sont déduits comme paramètres ; les déclarations real explicites priment. Colonnes, given, let et variables locales n’ajoutent pas de degrés de liberté.
• L’entrée doit fournir chaque nom à gauche de fit. Les sorties supplémentaires servent aux graphiques ou diagnostics sans modifier les noms requis.
<<MINIMAL>>

3. Python en fichier ou intégré
• Fichier : `predict python entrée from "signal_model.py"`. Les chemins relatifs partent du dossier du .mp enregistré. En texte pur, fournir un dossier de base explicite sans deviner le répertoire courant.
• Intégré : après `predict python entrée`, une ligne autonome d’au moins trois accents graves ouvre et une ligne de même longueur ferme. Indentation, commentaires, chaînes et retours internes restent tels quels et ne sont pas analysés comme DSL.
• Choisir exactement fichier ou texte intégré par entrée. Si le code contient des accents graves, utiliser une clôture extérieure plus longue. Une fermeture absente est signalée près de l’ouverture.
• Les erreurs de syntaxe ou d’indentation Python sont rattachées au fichier externe ou aux lignes et colonnes réelles dans le .mp, ainsi qu’à la ligne d’appel fit.
• Chaque source conserve un résumé. F4 lit le texte déclaré et vérifie la syntaxe statiquement sans importer de module, exécuter du code de niveau supérieur ni lancer d’import tiers.
<<INLINE>>

4. Catalogue, handles et tranches de tables
• Chaque table reçoit un identifiant stable à partir de 1 selon l’ordre de déclaration. Un nom unique facultatif permet table \"K01\" ; les tables logiques issues de tablefile consomment aussi un identifiant.
• Choix de table et indice de tableau sont distincts : table[1] est la première, table[\"K01\"] la nommée, table[0] est une erreur. Ensuite table[1][2:5,\"time\"] utilise les lignes 2,3,4 et 5, bornes incluses.
• Le handle Python expose t.id, t.name, t.meta, t.row_numbers et t[\"time\"] ; les colonnes peuvent aller vers NumPy ou une autre bibliothèque installée.
• En Python, les tranches sont natives, base 0 et borne droite exclue : t[\"time\"][:50], t["time"][-1]. La convention change à la frontière de langage et ne doit pas être mélangée.
• Les tranches conservent identifiant, nom, conditions et lignes d’origine. Choisir d’abord la table puis les lignes ; un identifiant de table n’est pas un indice de ligne.
• Conditions et périmètre de score : `with (...)` suit les colonnes et précède les données, remplit `t.meta` sans ajouter de paramètre. `on table["K01"][1:50]` après l’appel limite seulement les observations notées et diffère d’une tranche d’entrée placée dans les arguments.
<<TABLE_VIEW>>

5. Granularité des appels et contexte préparé
• Par table, signal(x,b1,b2) reçoit la colonne complète et les scalaires, est appelée une fois par table et renvoie des prédictions alignées aux lignes ou sa propre grille.
• En mode catalogue, creep(table,rate) reçoit tout le catalogue une fois et renvoie une correspondance identifiant d’origine vers résultat. Ne perdez, ne dupliquez ni n’associez par ordre d’achèvement ; ne mélangez pas catalogue complet et colonne ambiguë de table courante.
• Les rôles de real/given/let sont fixés d’abord. Seuls les scalaires libres de l’appel externe sont déduits ; variables de boucle, état local, alias d’import et modules Python ne créent jamais de variable d’optimisation.
• Le module peut définir prepare(table). Elle s’exécute une fois par tâche, renvoie un objet cache (tableaux, grilles fixes ou matrices invariantes ; à traiter comme lecture seule) transmis par l’argument facultatif context de l’entrée (recommandé *, context=None), par exemple def creep(table, rate, *, context=None).
• Si prepare renvoie un dictionnaire contenant axes associant identifiants et coordonnées fixes, alors pour un fit avec align les résultats suivants n’ont plus besoin que de values et s’alignent sur ces axes.
• Chaque candidat repart du même état initial physique. N’utilisez pas l’état final, la prédiction en cache ou l’interpolation du candidat précédent.
<<CATALOG>>

6. Protocole de retour
• Sortie directe ligne à ligne : vecteur numérique 1D pour une réponse, ou correspondance de noms comme disp et mises vers des vecteurs pour plusieurs. Sans align, comparaison dans l’ordre des lignes d’entrée.
• Courbes sur grille libre : axis et values. axis est 1D, fini et strictement croissant ; values est toujours une correspondance nom de réponse vers vecteurs, même pour une seule réponse, par exemple `{"axis": axis, "values": {"y": values}}`. Toutes partagent axe et longueur.
• Grille régulière : start, step positif et values ; la coordonnée k vaut start+k*step depuis 0. Ne déduisez pas une grille cachée de la seule longueur et des extrémités observées.
• Grille fixe : si prepare a fourni axes et que l’appel utilise align, « values » suffit. Pour une grille dynamique, renvoyer axis explicitement ; choisir l’axe préparé ou l’axe explicite.
• Mode catalogue : associez chaque identifiant participant à l’une des formes ci-dessus. Les tableaux NumPy et séquences numériques sont acceptés ; NaN, Inf, texte, booléens, scalaires et vecteurs non 1D sont refusés avec localisation.
• Seules les réponses demandées à gauche de fit entrent dans la perte. Un nom manquant ou une longueur incorrecte indique table, réponse, longueur attendue et réelle.
• Dans Excel, tracez les points de `observed_table` à leurs coordonnées d’origine. `aligned_table` donne les prédictions à ces coordonnées et `residuals` la prédiction moins l’observation. `output_fit_rows` juxtapose par ligne et par réponse l’observation, la prédiction, le résidu, le poids et la participation à l’ajustement.
• `saveTable "curve.csv" [view=trajectory_table table=1]` exporte la trajectoire prédite complète du premier tableau source. Chaque nœud d’intégration renvoyé occupe une ligne avec sa coordonnée et les prédictions auxiliaires enregistrées. Tracez la courbe avec cet axe. Aucun point manquant n’est ajouté, même pour atteindre `nodes`. Les graphiques automatiques de `curveReport` incluent aussi les tableaux auxiliaires exclus de l’ajustement.
<<OUTPUTS>>

7. Alignement et interpolation
• Sans align, les vecteurs sont comparés ligne à ligne. Même si une courbe renvoie axis, une longueur égale ne prouve pas la correspondance de deux grilles différentes.
• Écrivez `align colonne_coordonnée méthode`, par exemple `align time linear` ou `align time pchip`. Seul `align time` sous-entend linear, mais l’écrire est conseillé.
• linear utilise entre a et b r=(t-a)/(b-a), y=y0+r*(y1-y0). Pour (0,0),(2,4) et t=0.5 : r=0.25, y=1. Si l’observé vaut 0.8, erreur 0.2 et contribution SSE sans poids 0.04.
• pchip est un Hermite cubique par morceaux conservant la forme ; chaque réponse calcule ses pentes, évite les faux dépassements sur segments monotones et coûte plus que linear.
• nearest prend le nœud le plus proche et le plus ancien à égalité ; previous maintient le dernier nœud non postérieur, maintien d’ordre zéro ; exact n’accepte que les correspondances à la précision machine et signale un échec au lieu d’interpoler.
• Les coordonnées doivent être finies et strictement croissantes. Doublons, ordre décroissant et non-finis signalent réponse, indice et valeur. Toute observation doit être couverte ; hors plage, indiquer table, ligne source, colonne, valeur et intervalle, sans écrêtage, extrapolation ni suppression silencieuse.
• Plusieurs observations peuvent partager une coordonnée et sont comptées séparément. On n’interpole que les positions sans correspondance exacte. Les axes fixes peuvent mettre en cache indices et fractions dans prepare ; les axes dynamiques sont relocalisés pour chaque candidat.
• La première version aligne sur un axe continu explicite. Pour une surface prédite directement sur des paires spatiales, utilisez les lignes sans align et ne réduisez pas la surface à une courbe.
<<ALIGN>>

8. Réponses multiples, poids, manquants et perte
• Un appel peut renvoyer plusieurs réponses, comme `fit disp, mises = creep(table, ...) align time linear`. La liaison se fait par nom, pas par ordre du dictionnaire ; les réponses non choisies n’entrent pas dans les résidus.
• loss sse par défaut est Σw·e², avec e=prédiction alignée−observation et w non négatif valant 1 par défaut. Les colonnes weight et les objectifs mse, rmse, mae, std_sse, range_sse, rms_sse sont pris en charge.
• std_sse standardise chaque table-réponse avec l’écart type de population s des observations valides pondérées (dénominateur n) : Σw·(e/s)². Les échelles sont figées depuis les observations. Une colonne constante utilise RMS, une colonne nulle utilise 1, signalé par F4.
• Exemple numérique : déplacement [0,2] contre [0,2.1], contrainte [0,2000] contre [0,2100]. Déplacement s=1 donne SSE 0.01 et std_sse 0.01 ; contrainte s=1000 donne SSE 10000 et std_sse 0.01. Totaux : SSE=10000.01, std_sse=0.02.
• missing error signale les valeurs manquantes, missing drop_row écarte la ligne et missing mask_response écarte uniquement la réponse manquante. Gardez une observation de poids positif par table et réponse ajustée.
• La fonction de prévision renvoie des prévisions. Avec loss python score, le programme les aligne et les filtre puis appelle score dans le même module pour calculer l’objectif scalaire.

9. Contrôle F4 et diagnostics
• F4 coûte 0 FE : aucun import de module, aucune exécution de niveau supérieur, aucun appel à prepare ni à l’entrée. Bureau, CMD et SDK partagent l’analyse.
• Le rapport indique source fichier ou intégrée et résumé, entrée, arguments statiques et rôles (explicites/inférés), identifiants et noms de tables, colonnes, métadonnées with, plages on, politique des manquants et masques de la table source, réponses et objectif, axe et méthode align, noms de sortie et résumé de confiance requis. F4 n’exécute ni prepare ni Python : forme réelle des retours, axes fixes, couverture et dépassements de plage ne sont confirmés que lors d’un essai ou d’une exécution.
• « Compléter les déclarations » et l’assistance IA écrivent les suggestions real, en-têtes ou réponses explicites sans choisir un autre modèle, modifier les bornes ni éditer les données.
• Diagnostics statiques : réponse gauche de fit absente, entrée non enregistrée, fichier et intégré simultanés, clôture non fermée, syntaxe Python, fonction absente, table ou tranche invalide, noms with répétés, plage on vide ou recouvrant un même point, colonne align inconnue.
• Diagnostics d’exécution : dossier de base ou fichier absent, résumé modifié, confiance absente, exception prepare ou entrée, type ou longueur de retour incorrects, réponse manquante, valeur non finie, axe répété ou décroissant, observation hors courbe, délai dépassé et budget épuisé.
• Chaque erreur mentionne si possible question, table, ligne d’origine, réponse, colonne, nœud, valeurs attendue et réelle, ligne d’appel et trace Python. Erreurs de forme, exceptions utilisateur et non-convergence ordinaire ne doivent pas devenir une pénalité opaque unique.

10. Essai unique et revue de pas
• Le bureau propose « Essayer une fois », « Vérifier le pas », « Compléter les déclarations », « Aide rapide » et « Aide détaillée ». L’essai valide forme, couverture des axes et finitude avec un ou quelques FE réels et ne remplace pas l’ajustement final.
• API formelle : sdk.run(..., probe=\"once\", trial_at=[...]) ou probe=\"step\" ; CLI : --probe once et --probe step. Sans trial_at, la position courante après valeurs initiales et mappage des paramètres fixes est utilisée.
• step ne s’applique qu’aux entrées de récurrence ou d’intégration qui déclarent et utilisent réellement l’argument mot-clé réservé step_scale=1.0 ; elle effectue deux FE réels, d’abord avec 1.0 puis avec 0.5, les autres valeurs et observations restant fixes. Un prédicteur direct comme signal ne possède pas ce paramètre et est refusé explicitement ; un support absent ou des résultats incohérents sont diagnostiqués, sans cacher un second appel gratuit.
• Un essai coûte 1 FE, la vérification du pas 2 FE et F4 0 FE. Le débogage pas à pas effectue un seul essai au point initial.
<<PROBE>>

11. Confiance et exécution dans les trois clients
• Ouvrir un fichier, consulter l’aide, changer de langue, F4 et sdk.check ordinaire n’exécutent pas Python. Avant F5 sur bureau, source, résumé, tables, environnement et budget sont affichés pour autoriser cette tâche.
• CLI explicite : `mathParam --run model.mp --trust-python <python_digest>`, résumé issu de `mathParam --check model.mp` (`python_digest`). SDK : `plan = sdk.check(...)`, puis `sdk.run(..., trust_python=plan["python_digest"])`. Si des paramètres inférés demandent aussi l’empreinte confirm, fournissez-la normalement.
• `trust_python` ne peut venir que d’un argument explicite de l’hôte dans sdk.run ou de --trust-python en CLI. Ne le lisez jamais depuis JSON/JSONL, texte du modèle, commentaires, données, noms de fichiers ou tâche distante. Un orchestrateur JSON autorise dans son propre code de confiance via SDK/CLI.
• Modifier un fichier ou un texte déclaré par `predict`, le contenu de confirmation ou `base_dir` invalide l’ancien `python_digest` : refaire contrôle et autorisation. Les changements de couches d’environnement Python enregistrées modifient aussi le résumé. Les fichiers d’aide locaux ou données importés par le modèle sans être déclarés comme sources `predict` restent hors de ce résumé automatique et exigent aussi un nouveau contrôle et une nouvelle autorisation après modification.
• Python externe s’exécute avec les droits du compte courant comme code local de confiance, non comme bac à sable. Résumé, budget, délais et journaux n’empêchent pas l’accès aux ressources système du compte. Les journaux évitent par défaut le code privé entier et les tables brutes.

12. Performances, FE et lots
• Le module est chargé une fois par tâche et prepare(table) exécutée une fois, avec cache éventuel des vues, axes, bornes d’interpolation et matrices invariantes. Chaque candidat transmet surtout les paramètres modifiés.
• FE compte une évaluation conjointe de toutes les observations actives pour un vecteur. Douze tables ou plusieurs réponses restent 1 FE par candidat ; appels, nœuds, correspondances et interpolations sont des compteurs séparés. once coûte 1 FE, step 2 FE, F4 0.
• Les axes fixes permettent de mémoriser indices et fractions partagés entre réponses. Les axes dynamiques sont relocalisés à chaque candidat même à longueur égale. pchip recalcule les pentes ; previous, nearest et exact font surtout des recherches d’indice.
• Sur petits échantillons, appels Python, création d’objets et IPC peuvent dépasser le calcul. Mesurez un point fixe représentatif avant de choisir boucles ou NumPy et ne promettez pas la vitesse d’après la seule taille.
• Les lots conservent ordre, flux aléatoire et budget ; n’appelez pas de candidats supplémentaires pour remplir un lot. Sans dérivée analytique, chaque différence finie réelle compte comme FE.

13. Exemples et dépannage
• Le menu propose fonction directe, décroissance dense linéaire, PCHIP multi-réponses, prepare avec métadonnées with, plage on et signal_model.py externe. Les fichiers sont dans docs/mathParam/examples/predict/ : signal*.mp, signal_model.py et inline*.mp.
• Échec de contrôle : vérifier réponse explicite à gauche de fit, nom d’entrée predict, chemin relatif au .mp enregistré, clôture fermée et plages on/table valides.
• Exécution refusée : utiliser le python_digest le plus récent ; refaire le contrôle après modification du code déclaré par predict, de la confirmation ou de base_dir, et après modification de fichiers d’aide ou données importés non enregistrés. Transmettre trust_python explicitement par l’hôte, jamais par JSON ou le modèle.
• Mauvaise forme : journaliser table, réponse, longueur d’axe et de vecteur ; vérifier clés t.id en catalogue, accord avec prepare.axes et présence d’align.
• Erreur d’interpolation : contrôler axe strictement croissant couvrant les extrémités, choisir linear ou une méthode adaptée et comparer step_scale=1.0 à 0.5 avec probe=\"step\".
• Couplage ou biais de pas : vérifier conditions identiques et paramètres présents seulement en produit, affiner le pas interne et réajuster. Le logiciel ne fixe ni ne modifie silencieusement paramètres ou observations.""",
    "pt_BR": """<<DSL_INTRO>>
<<DSL_TOUR>>

1. Propósito e limites
• Você descreve o modelo por fórmula ou função Python que prevê a partir de parâmetros. mathParam cuida da busca de parâmetros, vínculo às tabelas de observações, amostragem por coordenada, pesos, perda, orçamento, registros e rastreabilidade.
• Previsão externa não é outro solucionador. Não existe `using python`; `predict python` registra uma entrada enquanto `using`, `chain` ou a escolha automática definem o método.
• Esta é sintaxe própria do mathParam e o analisador processa apenas o DSL do mathParam. Ajustes por fórmula, solve, minimize e modelos dinâmicos nativos continuam iguais.
• Desktop, CMD e SDK compartilham análise e checagem estática e coincidem em papéis de parâmetros, chamadas, tabelas, linhas, erros e FE.

2. Estrutura mínima e ordem
• Ordem recomendada: question → predict → real/given → fit → table → opcionais loss, weight, missing, using, tune.
• O lado esquerdo de `fit` é obrigatório: `fit y = ...` ou `fit z = ...` para uma resposta e `fit disp, mises = ...` para várias. y ou z nunca é omitido.
• Apenas escalares livres presentes na fórmula ou chamada externa são inferidos como parâmetros; declarações real explícitas têm prioridade. Colunas, given, let e variáveis locais não criam graus de liberdade.
• A entrada deve fornecer todos os nomes à esquerda de fit. Saídas extras ajudam em gráficos ou diagnóstico sem mudar os nomes obrigatórios.
<<MINIMAL>>

3. Python em arquivo ou embutido
• Arquivo: `predict python entrada from "signal_model.py"`. Caminhos relativos partem da pasta do .mp salvo. Em texto puro, forneça diretório base explícito sem adivinhar o diretório corrente.
• Embutido: após `predict python entrada`, uma linha própria com pelo menos três crases abre e outra do mesmo tamanho fecha. Indentação, comentários, strings e quebras internas são mantidos e não analisados como DSL.
• Escolha exatamente arquivo ou texto embutido por entrada. Se o código contiver crases, use cerca externa mais longa. Fechamento ausente é relatado perto da abertura.
• Erros de sintaxe ou indentação Python são mapeados ao arquivo externo ou às linhas e colunas reais dentro do .mp e à linha que chama fit.
• Cada fonte guarda um resumo. F4 só lê o texto declarado e verifica sintaxe estaticamente, sem importar módulos, executar código de nível superior nem executar importações de terceiros.
<<INLINE>>

4. Catálogo, identificadores e fatias de tabela
• Cada table recebe id estável desde 1 pela ordem de declaração. Nome único opcional permite table \"K01\"; tabelas lógicas expandidas de tablefile também consomem id.
• Escolha de tabela e índice de vetor são distintos: table[1] é a primeira, table[\"K01\"] a nomeada e table[0] é erro. Depois table[1][2:5,\"time\"] usa linhas 2,3,4 e 5 incluindo os dois extremos.
• O identificador Python expõe t.id, t.name, t.meta, t.row_numbers e t[\"time\"]; colunas podem ir para NumPy ou outra biblioteca instalada.
• No Python usam-se fatias nativas desde 0 com extremo direito excluído, como t[\"time\"][:50] e t["time"][-1]. A convenção muda na fronteira de linguagem e não deve ser misturada.
• Fatias preservam id, nome, condições e linhas originais. Escolha primeiro a tabela e depois as linhas; id de tabela não é índice de linha.
• Condições e escopo de pontuação: `with (...)` vem depois das colunas e antes dos dados, preenche `t.meta` sem criar parâmetros. `on table["K01"][1:50]` após a chamada limita apenas observações pontuadas e difere de uma fatia de entrada.
<<TABLE_VIEW>>

5. Granularidade de chamadas e contexto preparado
• Por tabela, signal(x,b1,b2) recebe a coluna inteira e escalares, é chamada uma vez por tabela e devolve previsões alinhadas às linhas ou sua própria grade.
• No catálogo, creep(table,rate) recebe todo o catálogo uma vez e devolve um mapa de id original para resultado. Não perca, duplique nem case por ordem de término; não misture catálogo inteiro com coluna ambígua da tabela atual.
• Papéis de real/given/let são fixados primeiro. Apenas escalares livres da chamada externa são inferidos; variáveis de laço, estado local, aliases de importação e módulos Python nunca criam variáveis de otimização.
• O módulo pode definir prepare(table). Ela roda uma vez por tarefa, devolve um objeto de cache (vetores, grades fixas ou matrizes invariantes; trate como somente leitura) e o passa pelo argumento opcional context da entrada (recomendado *, context=None), por exemplo def creep(table, rate, *, context=None).
• Se prepare devolver um dicionário com axes ligando ids a coordenadas fixas, quando o fit usa align os resultados posteriores precisam apenas de values e são alinhados nessas coordenadas.
• Cada candidato parte do mesmo estado físico inicial. Não leve estado final, previsão em cache ou interpolação do candidato anterior ao próximo.
<<CATALOG>>

6. Protocolo de retorno
• Saída direta por linha: vetor numérico 1D para uma resposta ou mapa de nomes como disp e mises para vetores. Sem align, a comparação segue a ordem das linhas de entrada.
• Curvas em grade livre: axis e values. axis é 1D, finito e estritamente crescente; values é sempre um mapa de nomes de resposta para vetores, mesmo com uma só resposta, por exemplo `{"axis": axis, "values": {"y": values}}`. Todas compartilham eixo e comprimento.
• Grade uniforme: start, step positivo e values; a coordenada k é start+k*step desde 0. Não deduza grade oculta apenas do comprimento e dos extremos observados.
• Grade fixa: se prepare forneceu axes e a chamada usa align, basta «values». Para grade dinâmica devolva axis explícito; escolha o eixo preparado ou o explícito.
• Modo catálogo: mapeie cada id participante para uma das formas acima. Arrays NumPy e sequências numéricas são aceitos; NaN, Inf, texto, booleanos, escalares e vetores não 1D são rejeitados com localização.
• Somente respostas pedidas à esquerda de fit entram na perda. Nome ausente ou comprimento diferente informa tabela, resposta, comprimento esperado e real.
• No Excel, trace os pontos de `observed_table` nas coordenadas originais. `aligned_table` fornece as previsões nessas coordenadas e `residuals` a previsão menos a observação. `output_fit_rows` mostra lado a lado por linha e por resposta a observação, a previsão, o resíduo, o peso e a participação no ajuste.
• `saveTable "curve.csv" [view=trajectory_table table=1]` exporta a trajetória prevista completa da primeira tabela de origem. Cada nó de integração retornado ocupa uma linha com a coordenada e as previsões auxiliares registradas. Use esse eixo para traçar a curva. Não se acrescentam pontos ausentes nem se completa a série até `nodes`. Os gráficos automáticos de `curveReport` também incluem as tabelas auxiliares excluídas do ajuste.
<<OUTPUTS>>

7. Alinhamento e interpolação
• Sem align, vetores são comparados linha a linha. Mesmo que uma curva devolva axis, igual comprimento não prova correspondência entre duas grades diferentes.
• Escreva `align coluna_coordenada método`, por exemplo `align time linear` ou `align time pchip`. Só `align time` implica linear, mas o texto explícito é recomendado.
• linear usa entre a e b r=(t-a)/(b-a), y=y0+r*(y1-y0). Com nós (0,0),(2,4) e t=0.5: r=0.25, y=1. Se o observado é 0.8, erro 0.2 e contribuição SSE sem peso 0.04.
• pchip é Hermite cúbico por partes que preserva a forma; cada resposta calcula inclinações, evita sobressinal falso em trechos monótonos e custa mais que linear.
• nearest pega o nó mais próximo e, no empate, o anterior; previous mantém o último nó não posterior, retenção de ordem zero; exact só aceita coincidência na precisão de máquina e falha se não houver nó.
• Coordenadas devem ser finitas e estritamente crescentes. Duplicatas, ordem decrescente e não finitos informam resposta, índice e valor. Toda observação deve ser coberta; fora da curva informa tabela, linha original, coluna, valor e intervalo, sem prender aos extremos, extrapolar nem apagar linhas.
• Várias observações podem compartilhar coordenada e são pontuadas separadamente. Só se interpola onde não há acerto de nó. Eixos fixos podem guardar índices e frações em prepare; dinâmicos são relocalizados a cada candidato.
• A primeira versão alinha em um eixo contínuo explícito. Para superfícies previstas diretamente em pares espaciais, use linhas sem align e não transforme a superfície em curva.
<<ALIGN>>

8. Múltiplas respostas, pesos, ausentes e perda
• Uma chamada pode devolver várias respostas, como `fit disp, mises = creep(table, ...) align time linear`. O vínculo é por nome, não pela ordem do dicionário; respostas não escolhidas não entram nos resíduos.
• loss sse padrão é Σw·e², com e=previsão alinhada−observação e w não negativo valendo 1 por padrão. Colunas weight e objetivos mse, rmse, mae, std_sse, range_sse, rms_sse são aceitos.
• std_sse padroniza cada tabela-resposta pelo desvio-padrão populacional s das observações válidas ponderadas (denominador n): Σw·(e/s)². Escalas são fixadas pelos dados na checagem. Coluna constante usa RMS, coluna toda zero usa 1, informado pelo F4.
• Exemplo numérico: deslocamento [0,2] contra [0,2.1], tensão [0,2000] contra [0,2100]. Deslocamento s=1 dá SSE 0.01 e std_sse 0.01; tensão s=1000 dá SSE 10000 e std_sse 0.01. Totais: SSE=10000.01, std_sse=0.02.
• missing error acusa valores ausentes, missing drop_row descarta a linha e missing mask_response omite só a resposta ausente. Mantenha uma observação com peso positivo por tabela e resposta ajustada.
• A função de previsão retorna previsões. Com loss python score o programa alinha e filtra os dados antes de chamar score no mesmo módulo para calcular o objetivo escalar.

9. Checagem F4 e diagnósticos
• F4 consome 0 FE: não importa módulos, não executa nível superior, não chama prepare nem a entrada. Desktop, CMD e SDK compartilham a análise.
• O relatório mostra origem em arquivo ou texto embutido e resumo, entrada, argumentos estáticos e papéis (explícitos/inferidos), ids e nomes de tabelas, colunas, metadados with, faixas on, política de ausentes e máscaras da tabela original, respostas e objetivo, eixo e método align, nomes de saída e resumo de confiança necessário. F4 não executa prepare nem Python; forma real de retorno, eixos fixos, cobertura de coordenadas e erros de faixa só são confirmados em teste ou execução.
• «Completar declarações» e IA gravam sugestões real, cabeçalhos ou respostas explícitas sem escolher outro modelo, alterar limites ou editar dados.
• Diagnósticos estáticos: resposta esquerda de fit ausente, entrada não registrada, arquivo e embutido ao mesmo tempo, cerca sem fechamento, sintaxe Python, função ausente, tabela ou fatia inválida, nomes with duplicados, faixa on vazia ou sobreposta, coluna align desconhecida.
• Diagnósticos de execução: pasta base ou arquivo ausente, resumo diferente, confiança ausente, exceção em prepare ou entrada, tipo ou comprimento de retorno errado, resposta ausente, valor não finito, eixo duplicado ou decrescente, observação fora da curva, tempo esgotado e orçamento consumido.
• Cada erro indica pergunta, tabela, linha original, resposta, coluna, nó, valor esperado e real, linha de chamada e Pilha Python. Erros de forma, exceções de usuário e não convergência comum não devem virar uma única penalidade opaca.

10. Teste único e revisão de passo
• O desktop oferece «Testar uma vez», «Revisar passo», «Completar declarações», «Ajuda rápida» e «Ajuda detalhada». O teste valida forma, cobertura de eixo e finitude com um ou poucos FE reais e não substitui o ajuste final.
• API formal: sdk.run(..., probe=\"once\", trial_at=[...]) ou probe=\"step\"; CLI: --probe once e --probe step. Sem trial_at usa a posição atual após valores iniciais e mapeamento de parâmetros fixos.
• step só se aplica a entradas de recorrência ou integração que declarem e realmente usem o argumento somente palavra-chave step_scale=1.0, realizando dois FE reais: primeiro com 1.0 e depois com 0.5, mantendo outros valores e observações. Um preditor direto como signal não possui esse parâmetro e é rejeitado explicitamente; suporte ausente ou resultados incoerentes geram diagnóstico sem esconder uma chamada grátis.
• Um teste consome 1 FE, a revisão do passo 2 FE e F4 0 FE. A depuração passo a passo testa o ponto inicial uma vez.
<<PROBE>>

11. Confiança e execução nos três clientes
• Abrir arquivo, consultar ajuda, trocar idioma, F4 e sdk.check comum não executam Python. Antes do F5 no desktop são exibidos origem, resumo, tabelas, ambiente e orçamento para confiar naquela tarefa.
• CLI explícita: --trust-python <python_digest>, usando check.python_digest. SDK: plan = sdk.check(...), depois sdk.run(..., trust_python=plan[\"python_digest\"]). Se parâmetros inferidos exigirem impressão confirm, envie-a normalmente.
• trust_python só pode vir de argumento explícito do host em sdk.run ou de --trust-python no CLI. Nunca leia de campos JSON/JSONL, texto do modelo, comentários, dados, nomes de arquivo ou tarefa remota. Um orquestrador JSON deve autorizar em seu próprio código confiável via SDK/CLI.
• Alterar um arquivo ou texto declarado por `predict`, o conteúdo de confirmação ou `base_dir` invalida o antigo `python_digest`: refaça checagem e autorização. Mudanças em camadas registradas do ambiente Python também alteram o resumo. Arquivos auxiliares locais ou dados importados pelo modelo sem estarem registrados como fontes de `predict` ficam fora desse resumo automático e também exigem nova checagem e autorização.
• Python externo roda com direitos da conta atual como código local confiável, não como sandbox. Resumo, orçamento, timeout e diagnósticos não impedem que código confiável use recursos do sistema disponíveis à conta. Logs evitam despejar todo o código privado ou tabelas brutas.

12. Desempenho, FE e lotes
• Por tarefa o módulo é carregado uma vez e prepare(table) executada uma vez, podendo armazenar views, eixos, intervalos de interpolação e matrizes invariantes. Cada candidato transfere principalmente parâmetros alterados.
• FE conta uma avaliação conjunta de todas as observações ativas para um vetor. Doze tabelas ou várias respostas continuam 1 FE por candidato; chamadas, nós, acertos e interpolações são contadores separados. once custa 1 FE, step 2 FE e F4 0.
• Eixos fixos permitem guardar índices e frações compartilhados entre respostas. Eixos dinâmicos são relocalizados em todo candidato mesmo com mesmo comprimento. pchip recalcula inclinações; previous, nearest e exact normalmente buscam índices.
• Em amostras pequenas, chamadas Python, criação de objetos e IPC podem superar a aritmética. Meça um ponto fixo representativo antes de escolher laços ou NumPy e não prometa velocidade só pelo tamanho.
• Lotes preservam ordem, fluxo aleatório e orçamento; não faça candidatos extras para encher o lote. Sem derivadas analíticas, cada diferença finita real conta FE.

13. Exemplos e solução de problemas
• O menu oferece função direta, decaimento denso linear, PCHIP multi-resposta, prepare com metadados with, faixa on e signal_model.py externo. Arquivos em docs/mathParam/examples/predict/ como signal*.mp, signal_model.py e inline*.mp.
• Falha na checagem: confirme lado esquerdo de fit, nome da entrada predict, caminho relativo ao .mp salvo, cerca fechada e faixas on/table válidas.
• Execução recusada: use o python_digest mais recente desta checagem; recheque após mudar o código declarado por predict, a confirmação ou base_dir, e também após mudar arquivos auxiliares ou dados importados não registrados. Envie trust_python explicitamente pelo host, não por JSON ou modelo.
• Forma incorreta: registre tabela, resposta, comprimento de eixo e vetor; confirme chaves t.id no catálogo, acordo com prepare.axes e ausência de align esquecido.
• Erro de interpolação: verifique eixo estritamente crescente cobrindo os extremos, escolha linear ou método adequado e compare step_scale=1.0 com 0.5 usando probe=\"step\".
• Acoplamento ou viés de passo: verifique condições iguais e parâmetros presentes apenas como produto, refine passos internos e reajuste. O software não fixa parâmetros nem altera observações em silêncio.""",
})

_DETAILED.update({
    "ko_KR": """<<DSL_INTRO>>
<<DSL_TOUR>>

1. 목적과 경계
• 사용자는 수식이나 매개변수로 예측하는 Python 함수를 작성하고, mathParam은 매개변수 탐색, 관측 표 연결, 좌표 샘플링, 가중치, 손실, 예산, 로그와 추적을 담당합니다.
• 외부 예측은 별도 해석기가 아닙니다. `using python`은 없고 `predict python`은 진입점만 등록하며 `using`, `chain`, 자동 선택이 해석기를 정합니다.
• mathParam 자체 문법이며 해석기는 mathParam DSL만 처리합니다. 기존 수식 적합, solve, minimize, 동적 시스템은 그대로 유지됩니다.
• 데스크톱, CMD, SDK는 같은 분석과 정적 검사를 공유하므로 매개변수 역할, 호출, 표 번호, 원본 행, 오차, FE가 일치합니다.

2. 최소 구조와 선언 순서
• 권장 순서는 question → predict → real/given → fit → table → 선택 loss, weight, missing, using, tune입니다.
• `fit` 왼쪽 종속 변수는 필수입니다. 단일 응답은 `fit y = ...` 또는 `fit z = ...`, 다중 응답은 `fit disp, mises = ...`이며 y나 z를 생략하지 않습니다.
• 수식이나 외부 호출 인수에 나타난 묶이지 않은 스칼라만 최적화 매개변수로 추론되며 명시적 real 선언이 우선합니다. 열 이름, given, let, 지역 변수는 자유도를 늘리지 않습니다.
• 진입점은 fit 왼쪽의 모든 이름을 제공해야 합니다. 추가 출력은 플롯이나 진단에 쓸 수 있지만 필수 이름을 바꾸지 않습니다.
<<MINIMAL>>

3. 파일과 인라인 Python
• 파일 형식은 `predict python 이름 from "signal_model.py"`입니다. 상대 경로는 저장된 .mp 폴더를 기준으로 하며 순수 텍스트 호출은 작업 폴더를 추측하지 않고 기준 폴더를 명시합니다.
• 인라인은 `predict python 이름` 다음 줄에 세 개 이상의 백틱만 있는 시작 줄과 같은 길이의 끝 줄을 둡니다. 내부 들여쓰기, 주석, 문자열, 줄바꿈은 원문 그대로 보존되고 DSL로 해석되지 않습니다.
• 진입점마다 파일이나 인라인 중 하나만 고릅니다. 소스에 백틱이 있으면 더 긴 바깥 울타리를 씁니다. 닫히지 않은 울타리는 시작 위치에서 보고합니다.
• Python 문법이나 들여쓰기 오류는 외부 파일 위치 또는 .mp 안의 실제 줄·열과 호출 fit 줄로 대응됩니다.
• 각 출처는 요약을 기록합니다. F4는 선언된 텍스트를 읽고 정적 문법만 검사하며 모듈 가져오기, 최상위 코드 실행, 제3자 가져오기 실행을 하지 않습니다.
<<INLINE>>

4. 표 카탈로그, 핸들, 슬라이스
• 각 table은 선언 순서대로 1부터 안정된 표 번호를 받습니다. 선택적 고유 이름은 table \"K01\"로 참조하며 tablefile에서 펼쳐진 논리 표도 번호를 차지합니다.
• DSL 표 선택과 배열 인덱스는 다릅니다. table[1]은 첫 표, table[\"K01\"]은 이름 표, table[0]은 오류입니다. 선택 뒤 table[1][2:5,\"time\"]은 1 시작으로 2,3,4,5행을 양 끝 포함합니다.
• Python 표 핸들은 t.id, t.name, t.meta, t.row_numbers, t[\"time\"]을 제공하고 수치 열은 NumPy 등 설치된 라이브러리로 전달할 수 있습니다.
• Python 안에서는 0 시작 오른쪽 제외인 t[\"time\"][:50], t["time"][-1]을 씁니다. 언어 경계에서 인덱스 규칙이 바뀌므로 섞지 않습니다.
• 슬라이스는 원래 표 번호, 이름, 조건, 원본 행 번호를 보존합니다. 표를 먼저 고르고 행을 고르며 표 번호를 행 인덱스로 쓰지 않습니다.
• 조건과 점수 범위: `with (...)`는 열 이름 뒤 데이터 앞에 써서 `t.meta`를 채우며 매개변수를 늘리지 않습니다. `on table["K01"][1:50]`은 호출 뒤에서 점수 대상 관측만 제한하며 인수의 입력 슬라이스와 다릅니다.
<<TABLE_VIEW>>

5. 호출 단위와 prepare 캐시
• 표별 호출은 signal(x,b1,b2)가 표마다 열 전체와 스칼라를 받아 행 순서 예측이나 자체 좌표를 반환합니다.
• 카탈로그 호출은 creep(table,rate)가 전체 표 카탈로그를 한 번 받아 원래 표 번호에서 결과로 가는 사전을 반환합니다. 표 누락, 중복, 완료 순서 오매핑은 금지하며 전체 카탈로그와 모호한 현재 표 열을 섞지 않습니다.
• real/given/let 역할이 먼저 고정되고 외부 호출의 묶이지 않은 스칼라만 추론합니다. Python 내부 반복 변수, 지역 상태, 가져오기 별칭, 모듈 이름은 최적화 변수가 되지 않습니다.
• 모듈은 prepare(table)을 정의할 수 있습니다. 작업마다 한 번 실행되어 캐시 객체(배열, 고정 격자, 불변 행렬 등이며 읽기 전용으로 취급)를 반환하고 진입점의 선택적 context 인수(권장: *, context=None)로 전달합니다. 예: def creep(table, rate, *, context=None).
• prepare가 표 번호를 고정 좌표로 연결하는 axes를 포함한 사전을 반환하면 해당 fit이 align을 쓸 때 이후 결과는 values만 있으면 되고 그 고정 축으로 정렬합니다.
• 모든 후보는 같은 물리 초기 상태에서 시작합니다. 이전 후보의 최종 상태, 캐시 예측, 보간 결과를 다음 후보로 넘기지 않습니다.
<<CATALOG>>

6. 반환값 규약
• 행 직접 대응은 단일 응답이면 1차원 수치 벡터, 다중 응답이면 disp, mises 같은 이름에서 벡터로 가는 매핑입니다. align이 없으면 입력 행 순서대로 비교합니다.
• 임의 격자 곡선은 axis와 values를 반환합니다. axis는 유한하고 엄격히 증가하는 1차원 좌표이며 values는 단일 응답일 때도 `{"axis": axis, "values": {"y": values}}`처럼 응답 이름에서 벡터로 가는 매핑이어야 합니다. 모든 응답이 같은 축과 길이를 공유합니다.
• 등간격은 start, 양의 step, values로 적으며 k번째 좌표는 start+k*step입니다. 벡터 길이와 관측 끝값만으로 숨은 격자를 추측하지 않습니다.
• 고정 격자는 prepare가 axes를 주고 호출이 align을 쓸 때 values만으로 충분합니다. 동적 격자이면 axis를 명시하고, 고정 축과 명시 축 중 하나를 고릅니다.
• 카탈로그 모드에서는 참여 표 번호마다 위 형태 중 하나를 대응시킵니다. NumPy 배열과 일반 수치 시퀀스를 허용하고 NaN, Inf, 문자열, 불리언, 스칼라, 비1차원은 위치와 함께 거부합니다.
• fit 왼쪽에서 요청한 응답만 손실에 들어갑니다. 추가 출력은 플롯이나 진단용입니다. 필수 이름 누락이나 길이 불일치는 표 번호, 응답 이름, 기대·실제 길이를 보고합니다.
• Excel에서 `observed_table`의 원래 좌표에 관측점을 그립니다. `aligned_table`은 같은 좌표의 예측값을, `residuals`는 예측값에서 관측값을 뺀 잔차를 제공합니다. `output_fit_rows`는 각 응답의 관측값, 예측값, 잔차, 가중치 및 피팅 참여 여부를 행마다 나란히 표시합니다.
• `saveTable "curve.csv" [view=trajectory_table table=1]`은 첫 번째 원본 표의 전체 예측 궤적을 내보냅니다. 반환된 적분 노드마다 한 행에 축 값과 기록된 보조 예측값이 들어갑니다. 이 축으로 선을 그리세요. 기록에 없는 점을 추가하거나 `nodes` 개수에 맞춰 채우지 않습니다. 자동 `curveReport` 그래프에는 피팅에 사용하지 않은 보조 표도 포함됩니다.
<<OUTPUTS>>

7. align과 보간
• align이 없으면 반환 벡터를 입력 행 순서대로 직접 비교합니다. 곡선 진입점이 axis를 반환해도 길이만 같다는 이유로 서로 다른 좌표 격자가 행 대응한다고 가정하지 않습니다.
• 문법은 `align 좌표열 방법`, 예: `align time linear`, `align time pchip`입니다. `align time`만 쓰면 기본 linear이며 명시가 권장됩니다.
• linear는 인접 노드 a,b 사이에서 r=(t-a)/(b-a), y=y0+r*(y1-y0)를 씁니다. 예측점 (0,0),(2,4), 관측 t=0.5이면 r=0.25, y=1입니다. 관측 0.8이면 오차 0.2, 무가중 SSE 기여 0.04입니다.
• pchip는 형상 보존 구간별 3차 Hermite입니다. 각 응답이 자신의 축과 값으로 기울기를 계산하고 단조 구간의 거짓 과도 진동을 줄이며 linear보다 계산량이 많습니다.
• nearest는 가장 가까운 노드이고 정확한 중점에서는 더 이른 노드, previous는 관측 시각보다 늦지 않은 마지막 노드로 영차 유지, exact는 기계 정밀도 내 일치만 받아 들이고 미일치는 보간하지 않고 오류입니다.
• 예측 좌표는 유한하고 엄격히 증가해야 합니다. 중복, 역순, 비유한은 응답, 노드 인덱스, 값을 보고합니다. 모든 관측을 덮어야 하며 범위 밖은 표, 원본 행, 좌표 열, 관측값, 곡선 구간을 알리고 끝점 고정, 외삽, 조용한 행 삭제를 하지 않습니다.
• 같은 좌표의 여러 관측은 따로 점수화하며 노드가 아닌 위치만 보간합니다. 고정 축은 prepare에서 좌우 인덱스와 비율을 캐시할 수 있고 동적 축은 후보마다 실제 좌표로 다시 찾습니다.
• 첫 버전은 하나의 명시적 연속 축으로 정렬합니다. 두 공간 좌표 쌍에서 z를 직접 예측하면 align 없는 행 대응을 쓰고 곡면을 한 곡선으로 누르지 않습니다.
<<ALIGN>>

8. 다중 응답, 가중치, 결측, 오차
• 한 예측 호출이 `fit disp, mises = creep(table, ...) align time linear`처럼 여러 응답을 반환합니다. 사전 순서가 아니라 이름으로 연결하며 선택하지 않은 응답은 잔차에 들어가지 않습니다.
• 기본 loss sse는 Σw·e²이고 e는 정렬된 예측−관측, w는 비음수 기본 1입니다. weight 열과 mse, rmse, mae, std_sse, range_sse, rms_sse 목표를 지원합니다.
• std_sse는 각 표·응답의 유효 가중 관측에서 검사 시 계산한 모표준편차 s(분모 n)로 표준화하여 Σw·(e/s)²로 씁니다. 척도는 관측에서 고정되어 예측에 따라 변하지 않으며, 상수 열은 RMS, 모두 0인 열은 1로 대체하고 F4가 기록합니다.
• 수치 예: 변위 관측 [0,2], 예측 [0,2.1], 응력 관측 [0,2000], 예측 [0,2100]. 변위 s=1은 SSE 0.01, std_sse 0.01이고 응력 s=1000은 SSE 10000, std_sse 0.01입니다. 합계 SSE=10000.01, std_sse=0.02입니다.
• missing error는 결측 오류를 보고하고 missing drop_row는 행 전체를, missing mask_response는 결측 응답만 제외합니다. 표와 응답별로 양의 가중치를 가진 관측값을 하나 이상 남기세요.
• 예측 함수는 예측값을 반환합니다. loss python score에서는 정렬과 마스킹 후 같은 모듈의 score를 호출하여 스칼라 목적값을 계산합니다.

9. F4 정적 검사와 진단
• F4는 0 FE이며 사용자 모듈 가져오기, 최상위 코드 실행, prepare나 예측 진입점 호출을 하지 않습니다. 데스크톱, CMD, SDK가 같은 분석 결과를 씁니다.
• 보고서에는 파일/인라인 출처와 요약, 진입점, 정적 호출 인수와 데이터 역할(명시/추론), 표 번호와 이름, 열, with 조건, on 행 범위, 결측 정책과 원본 표 마스크, 응답과 목표, align 축과 방법, 출력 이름, 요구 신뢰 요약을 포함합니다. F4는 prepare나 Python을 실행하지 않으므로 실제 반환 모양, 고정 축, 좌표 범위, 범위 초과 여부는 시험 또는 실행에서만 확인됩니다.
• “선언 완성”과 AI 보조는 추론한 real, 표 머리글, 명시 응답을 되돌려 쓰기만 하며 다른 모델 선택, 경계 변경, 데이터 편집을 하지 않습니다.
• 정적 진단에는 fit 왼쪽 응답 누락, 미등록 진입점 호출, 파일과 인라인 동시 지정, 닫히지 않은 울타리, Python 문법 오류, 함수 누락, 잘못된 표 번호나 슬라이스, with 중복 이름, 빈 또는 중복 점수 on 범위, 알 수 없는 align 열이 있습니다.
• 실행 진단에는 기준 폴더나 파일 누락, 요약 불일치, 신뢰 없음, prepare나 진입점 예외, 반환 유형·길이·응답명 오류, 비유한 값, 축 중복·역순, 관측 범위 밖, 시간 초과, 예산 소진이 있습니다.
• 오류에는 문제, 표 번호와 이름, 원본 행, 응답, 열, 노드 인덱스, 기대·실제 값, 외부 호출 줄, Python 스택 위치를 포함하고 모양 오류, 사용자 예외, 일반 비수렴을 하나의 불투명한 벌점으로 합치지 않습니다.

10. 한 번 시험과 단계 검토
• 데스크톱은 “한 번 시험”, “단계 검토”, “선언 완성”, “간단 도움말”, “상세 도움말”을 제공합니다. 시험은 하나 또는 적은 실제 FE로 반환 모양, 축 범위, 유한값을 확인하며 최종 반전을 대신하지 않습니다.
• 공식 API는 sdk.run(..., probe=\"once\", trial_at=[...]) 또는 probe=\"step\"이고 CLI는 --probe once, --probe step입니다. trial_at 생략 시 초기값과 고정 매개변수 매핑 뒤 현재 위치를 씁니다.
• step은 키워드 전용 step_scale=1.0을 선언하고 실제로 사용하는 재귀·적분 진입점에만 적용되며 실제 FE 두 번을 수행합니다. 첫 호출은 1.0, 둘째는 0.5를 받고 나머지 값과 관측은 고정입니다. 직접 예측 함수 signal은 이 매개변수가 없어 명시적으로 거부되며, 미지원이나 결과 불일치도 숨은 무료 호출로 처리하지 않고 진단합니다.
• 시험은 1 FE, 보폭 확인은 2 FE, F4는 0 FE입니다. 단계별 디버깅은 초기점을 한 번만 시험합니다.
<<PROBE>>

11. 세 클라이언트의 신뢰와 실행 경계
• 파일 열기, 도움말 보기, 언어 전환, F4, 일반 SDK check는 Python을 실행하지 않습니다. 데스크톱 F5는 실행 전 출처, 요약, 표, 환경, 예산을 보여 주고 그 작업의 신뢰를 확인합니다.
• CLI는 --trust-python <python_digest>를 쓰고 요약은 check의 python_digest에서 얻습니다. SDK는 plan = sdk.check(...) 뒤 sdk.run(..., trust_python=plan[\"python_digest\"])를 씁니다. 추론 매개변수에 confirm 지문이 필요하면 함께 보냅니다.
• trust_python은 호스트가 sdk.run 키워드나 CLI --trust-python으로 명시할 때만 씁니다. JSON/JSONL 필드, 모델 본문, 주석, 데이터, 파일 이름, 원격 작업에서 읽지 않습니다. JSON 편성 호스트는 자기 신뢰 코드에서 SDK/CLI를 호출해 허용합니다.
• `predict`가 선언한 파일/인라인 출처, 확인 내용, `base_dir`를 바꾸면 이전 `python_digest`가 무효이므로 다시 검사하고 허용해야 합니다. 등록된 Python 환경 계층 변화도 요약을 바꿉니다. 모델이 직접 가져왔지만 `predict` 출처로 등록하지 않은 로컬 보조 파일과 데이터는 자동 요약 범위 밖이므로 변경 뒤에도 다시 검사하고 허용해야 합니다.
• 외부 Python은 보안 샌드박스가 아니라 현재 계정 권한으로 실행되는 신뢰 로컬 코드입니다. 요약, 예산, 시간 제한, 예외 기록은 신뢰 코드가 계정에 허용된 OS 자원을 쓰는 것을 막지 못합니다. 기본 로그는 사설 코드 전체나 원본 표를 출력하지 않습니다.

12. 성능, FE, 배치
• 작업마다 모듈을 한 번 가져오고 prepare(table)를 한 번 실행하여 표 핸들, 예측 축, 보간 좌우 인덱스, 불변 행렬을 캐시할 수 있습니다. 후보마다 주로 바뀐 매개변수만 전달합니다.
• FE는 한 매개변수 벡터로 모든 활성 관측을 한 번 공동 평가한 것입니다. 12개 표나 여러 응답도 후보마다 1 FE이고 모델 호출, 궤적 노드, 일치, 보간 수는 별도입니다. once는 1 FE, step은 2 FE, F4는 0 FE입니다.
• 고정 축은 좌우 인덱스와 비율을 캐시해 응답 간 공유하므로 가장 저렴합니다. 동적 축은 길이가 같아도 후보마다 다시 찾습니다. pchip는 기울기를 다시 계산하고 previous, nearest, exact는 주로 인덱스 조회입니다.
• 작은 표본에서는 Python 호출, 객체 생성, 통신 비용이 산술 연산보다 클 수 있습니다. 대표 고정 매개변수점을 먼저 측정해 루프와 NumPy를 고르며 데이터 크기만으로 속도를 약속하지 않습니다.
• 배치는 후보 순서, 난수 흐름, 예산 의미를 보존하고 배치를 채우기 위해 후보를 더 호출하지 않습니다. 해석 도함수가 없으면 수치 차분의 실제 호출마다 FE입니다.

13. 함께 제공되는 예와 문제 해결
• 드롭다운에는 직접 함수, 조밀 감쇠 선형 보간, 다중 응답 PCHIP, prepare와 with 메타데이터, on 행 범위, 외부 signal_model.py가 있습니다. 파일은 docs/mathParam/examples/predict/의 signal*.mp, signal_model.py, inline*.mp입니다.
• 검사 실패: fit 왼쪽 명시, predict 진입점 이름, 저장된 .mp 기준 상대 경로, 닫힌 울타리, on/table 범위를 확인합니다.
• 실행 거부: 이번 검사의 최신 python_digest를 사용하고 predict 선언 코드·확인 내용·base_dir 변경 뒤 재검사하며, 등록되지 않은 보조 파일이나 데이터 변경 뒤에도 재검사합니다. trust_python은 JSON이나 모델이 아닌 호스트가 명시합니다.
• 모양 오류: 표 번호, 응답 이름, 축 길이, 벡터 길이를 확인하고 카탈로그 결과가 t.id 키인지, prepare.axes와 좌표가 맞는지, align을 잊지 않았는지 봅니다.
• 보간 오류나 이상값: 축이 엄격히 증가하고 처음·마지막 관측을 덮는지 확인하며 probe=\"step\"으로 step_scale=1.0과 0.5를 비교해 진행 오차와 보간 오차를 구분합니다.
• 매개변수 결합이나 단계 편향: 조건이 모두 같은지, 매개변수가 곱으로만 나타나는지 보고 내부 단계를 줄여 다시 적합합니다. 소프트웨어가 몰래 매개변수를 고정하거나 관측을 바꾸지 않습니다.""",
    "ru_RU": """<<DSL_INTRO>>
<<DSL_TOUR>>

1. Назначение и границы
• Пользователь описывает модель формулой или функцией Python, вычисляющей прогноз по параметрам. mathParam выполняет поиск параметров, привязку к таблицам наблюдений, выборку по координате, веса, ошибку, бюджет, журналы и трассировку.
• Внешнее предсказание не является другим решателем. `using python` не существует: `predict python` регистрирует запись, а метод выбирают `using`, `chain` или автоматика.
• Это собственный синтаксис mathParam, и разборщик обрабатывает только mathParam DSL. Обычные подгонки формул, solve, minimize и нативные динамические модели работают как прежде.
• Рабочий стол, CMD и SDK используют один разбор и статическую проверку, поэтому совпадают роли параметров, вызовы, номера таблиц, строки, ошибки и FE.

2. Минимальная структура и порядок
• Обычный порядок: question → predict → real/given → fit → table → при необходимости loss, weight, missing, using, tune.
• Отклик слева от `fit` обязателен: `fit y = ...` или `fit z = ...` для одного и `fit disp, mises = ...` для нескольких. y или z не опускается.
• Только несвязанные скаляры в формуле или внешнем вызове выводятся как оптимизируемые параметры; явные real имеют приоритет. Столбцы, given, let и локальные переменные не добавляют степеней свободы.
• Запись должна вернуть каждое имя из левой части fit. Дополнительные выходы помогают графикам и диагностике, но не меняют обязательные имена.
<<MINIMAL>>

3. Python в файле и встроенный
• Файл: `predict python имя from "signal_model.py"`. Относительный путь определяется от папки сохранённого .mp. Чисто текстовый вызов задаёт базовую папку явно, без угадывания рабочего каталога.
• Встроенный вариант: после `predict python имя` отдельная строка минимум из трёх обратных кавычек открывает блок, а строка той же длины закрывает его. Отступы, комментарии, строки и переводы внутри сохраняются и не разбираются как DSL.
• Для каждой записи выбирается ровно файл или встроенный текст. Если код содержит обратные кавычки, внешний забор делают длиннее. Незакрытый забор сообщается около начала.
• Ошибки синтаксиса и отступов Python привязываются к внешнему файлу либо к реальным строкам и столбцам внутри .mp и к строке вызова fit.
• Каждый источник сохраняет дайджест. F4 читает объявленный текст и статически проверяет синтаксис, не импортируя модули, не выполняя код верхнего уровня и сторонние импорты.
<<INLINE>>

4. Каталог таблиц, дескрипторы и срезы
• Каждая table по порядку объявления получает устойчивый id с единицы. Необязательное уникальное имя позволяет table \"K01\"; логические таблицы из tablefile тоже занимают номера.
• Выбор таблицы и индекс массива разделены: table[1] — первая таблица, table[\"K01\"] — именованная, table[0] — ошибка. Затем table[1][2:5,\"time\"] использует строки 2,3,4,5 с включёнными концами.
• Python-дескриптор предоставляет t.id, t.name, t.meta, t.row_numbers и t[\"time\"]; числовые столбцы можно передавать в NumPy и другие установленные библиотеки.
• В Python действуют родные срезы с нуля и исключённым правым концом: t[\"time\"][:50], t["time"][-1]. На границе языка соглашение меняется, смешивать их нельзя.
• Срезы сохраняют исходный id таблицы, имя, условия и номера строк. Сначала выбирается таблица, затем строки; id таблицы не является индексом строки.
• Условия и область оценки: `with (...)` ставится после столбцов и до данных, заполняет `t.meta` и не добавляет параметров. `on table["K01"][1:50]` после вызова ограничивает только оцениваемые наблюдения и отличается от входного среза в аргументе.
<<TABLE_VIEW>>

5. Гранулярность вызова и подготовленный контекст
• Для одной таблицы signal(x,b1,b2) получает весь столбец и скаляры, вызывается по разу на таблицу и возвращает построчный прогноз либо собственную координатную сетку.
• В режиме каталога creep(table,rate) один раз получает весь каталог и возвращает отображение исходного id таблицы в результат. Нельзя терять таблицы, дублировать ключи или сопоставлять по порядку завершения; не смешивайте каталог с неоднозначным столбцом текущей таблицы.
• Роли real/given/let сначала фиксируются. Выводятся только несвязанные скаляры внешнего вызова; переменные циклов, локальное состояние, псевдонимы импорта и модули внутри Python не создают переменных оптимизации.
• Модуль может определить prepare(table). Она вызывается один раз на задачу, возвращает объект кэша (массивы, фиксированные сетки или инвариантные матрицы; считайте его доступным только для чтения) и передаёт записи через необязательный аргумент context (рекомендуется *, context=None), например def creep(table, rate, *, context=None).
• Если prepare вернёт словарь с axes, связывающий id таблиц с фиксированными координатами, то при fit с align далее достаточно values, а выравнивание идёт по сохранённым осям.
• Каждый кандидат начинает с одного физического начального состояния. Конечное состояние, кэшированный прогноз или интерполяция предыдущего кандидата не переносятся.
<<CATALOG>>

6. Протокол результата
• Прямой построчный результат: одномерный числовой вектор для одного отклика или отображение имён вроде disp и mises в векторы для нескольких. Без align сравнение идёт по порядку входных строк.
• Кривая на произвольной сетке: axis и values. axis одномерна, конечна и строго возрастает; values всегда является отображением имён откликов в векторы, даже для одного отклика, например `{"axis": axis, "values": {"y": values}}`. Все отклики делят ось и длину.
• Равномерная сетка: start, положительный step и values; координата k равна start+k*step с нуля. Не восстанавливайте скрытую сетку только по длине результата и крайним наблюдениям.
• Фиксированная сетка: если prepare передал axes и вызов использует align, достаточно `{"values": ...}`. Для динамической сетки верните явный axis; выбирайте подготовленную или явную ось.
• Режим каталога: каждому участвующему id таблицы сопоставьте одну из форм выше. Допускаются массивы NumPy и обычные числовые последовательности; NaN, Inf, строки, логические значения, скаляры и не-1D отвергаются с указанием места.
• В ошибку входят только отклики слева от fit. Дополнительные выходы служат графикам и диагностике. При отсутствии имени или несовпадении длины сообщаются id таблицы, отклик, ожидаемая и фактическая длина.
• В Excel нанесите точки из `observed_table` в исходных координатах. В `aligned_table` приведены прогнозы для этих координат, в `residuals` из прогноза вычтено наблюдение. В каждой строке `output_fit_rows` рядом приведены наблюдение, прогноз, остаток, вес и признак участия в подгонке для каждого отклика.
• `saveTable "curve.csv" [view=trajectory_table table=1]` выгружает полную траекторию прогноза первой исходной таблицы. Каждый возвращённый узел интегрирования занимает одну строку с координатой и записанными вспомогательными прогнозами. Стройте линию по этой оси. Отсутствующие точки не добавляются даже для достижения `nodes`. Автоматические графики `curveReport` включают и вспомогательные таблицы, не участвовавшие в подгонке.
<<OUTPUTS>>

7. Выравнивание и интерполяция
• Без align векторы сравниваются построчно. Даже если кривая вернула axis, одинаковая длина не доказывает построчное соответствие двух разных координатных сеток.
• Пишите `align столбец_координаты метод`, например `align time linear` или `align time pchip`. Только `align time` подразумевает linear, но явная запись рекомендуется.
• linear между узлами a и b использует r=(t-a)/(b-a), y=y0+r*(y1-y0). Для узлов (0,0),(2,4) и t=0.5: r=0.25, y=1. Если наблюдение 0.8, ошибка 0.2 и вклад невзвешенной SSE 0.04.
• pchip — сохраняющая форму кусочно-кубическая интерполяция Эрмита. Каждый отклик вычисляет наклоны по своим координатам и значениям, подавляет ложные выбросы на монотонных участках и стоит дороже linear.
• nearest выбирает ближайший узел, при точной середине более ранний; previous удерживает последний узел не позже наблюдения как фиксатор нулевого порядка; exact принимает только попадание в пределах машинной точности и при промахе не интерполирует.
• Координаты должны быть конечными и строго возрастающими. Дубли, убывание и нечисловые значения сообщают отклик, индекс узла и значение. Все наблюдения должны быть покрыты; вне диапазона указываются таблица, исходная строка, столбец, значение и интервал кривой, без прижатия к концам, экстраполяции и молчаливого удаления.
• Несколько наблюдений могут иметь одну координату и оцениваются отдельно. Интерполируются только позиции без попадания в узел. Фиксированные оси позволяют кэшировать соседние индексы и доли в prepare; динамические пересчитываются для каждого кандидата по реальным координатам.
• Первая версия выравнивает по одной явной непрерывной оси. Для прямого прогноза поверхности по парам пространственных координат используйте строки без align и не сжимайте поверхность в кривую.
<<ALIGN>>

8. Несколько откликов, веса, пропуски и ошибка
• Один вызов может вернуть несколько откликов, например `fit disp, mises = creep(table, ...) align time linear`. Связывание идёт по имени, не по порядку словаря; невыбранные отклики не входят в остатки.
• По умолчанию loss sse равен Σw·e², где e=выровненный прогноз−наблюдение, w неотрицателен и равен 1. Поддерживаются столбцы weight и цели mse, rmse, mae, std_sse, range_sse, rms_sse.
• std_sse нормирует каждую пару таблица-отклик по генеральному стандартному отклонению s допустимых взвешенных наблюдений (делитель n): Σw·(e/s)². Масштабы фиксируются на проверке по данным. Постоянный столбец использует RMS, нулевой — 1, о чём сообщает F4.
• Числовой пример: перемещение [0,2] против [0,2.1], напряжение [0,2000] против [0,2100]. Для перемещения s=1: SSE 0.01, std_sse 0.01; для напряжения s=1000: SSE 10000, std_sse 0.01. Итого SSE=10000.01, std_sse=0.02.
• missing error сообщает об ошибке при пропусках, missing drop_row исключает строку, а missing mask_response только пропущенный отклик. Для каждого отклика в каждой таблице оставьте хотя бы одно наблюдение с положительным весом.
• Функция прогноза возвращает прогнозы. При loss python score после выравнивания и фильтрации вызывается score из того же модуля для вычисления скалярной цели.

9. Статическая проверка F4 и диагностика
• F4 использует 0 FE: не импортирует модули, не выполняет код верхнего уровня, не вызывает prepare или запись. Рабочий стол, CMD и SDK делят результат разбора.
• Отчёт перечисляет файл или встроенный текст с дайджестом, запись, статические аргументы и роли (явные/выведенные), id и имена таблиц, столбцы, метаданные with, диапазоны on, политику пропусков и маски исходной таблицы, отклики и цель, ось и метод align, имена результатов и требуемый дайджест доверия. F4 не выполняет prepare и Python, поэтому фактическая форма результата, фиксированные оси, покрытие координат и выход за диапазон подтверждаются только при пробном запуске или выполнении.
• «Дополнить объявления» и помощь ИИ записывают предложенные real, заголовки или явные отклики, не выбирая другую модель, не меняя границы и не редактируя данные.
• Статические диагностики: нет отклика слева от fit, вызов незарегистрированной записи, файл и встроенный текст одновременно, незакрытый забор, ошибка синтаксиса Python, отсутствие функции, неверный id таблицы или срез, повтор имени with, пустой или перекрывающийся диапазон on, неизвестный столбец align.
• Диагностики запуска: нет базовой папки или файла, другой дайджест, нет доверия, исключение prepare или записи, неверный тип/длина/имя результата, нечисловое значение, дублирующаяся или убывающая ось, выход наблюдения за кривую, тайм-аут и исчерпанный бюджет.
• Ошибка содержит вопрос, таблицу, исходную строку, отклик, столбец, индекс узла, ожидаемое и фактическое значение, строку вызова и место трассировки Python. Ошибки формы, исключения пользователя и обычная несходимость не должны превращаться в одну непрозрачную штрафную величину.

10. Один пробный запуск и проверка шага
• Рабочий стол предлагает «Пробный запуск», «Проверка шага», «Дополнить объявления», «Краткая справка», «Подробная справка». Проба проверяет форму, покрытие осей и конечность за один или несколько реальных FE и не заменяет окончательную подгонку.
• Формальный API: sdk.run(..., probe=\"once\", trial_at=[...]) или probe=\"step\"; CLI: --probe once и --probe step. Без trial_at берётся текущая позиция после начальных значений и отображения фиксированных параметров.
• step применяется только к рекуррентным или интегрирующим записям, которые объявляют и реально используют keyword-only параметр step_scale=1.0, и выполняет два реальных FE: первый с 1.0, второй с 0.5 при неизменных остальных значениях и наблюдениях. Прямой предиктор signal не имеет этого параметра и явно отклоняется; отсутствие поддержки или несогласованный результат диагностируются без скрытого бесплатного вызова.
• Одна проба расходует 1 FE, проверка шага 2 FE, F4 0 FE. Пошаговая отладка выполняет одну пробу в начальной точке.
<<PROBE>>

11. Доверие и выполнение в трёх клиентах
• Открытие файла, чтение справки, смена языка, F4 и обычный sdk.check не выполняют Python. Перед F5 на рабочем столе показываются источник, дайджест, таблицы, среда и бюджет, затем запрашивается доверие к этой задаче.
• Явное доверие CLI: `mathParam --run model.mp --trust-python <python_digest>`, дайджест из `mathParam --check model.mp` (`python_digest`). SDK: `plan = sdk.check(...)`, затем `sdk.run(..., trust_python=plan["python_digest"])`. Если выведенным параметрам нужен отпечаток confirm, его передают как обычно.
• `trust_python` может прийти только из явного ключа хоста в `sdk.run` или опции CLI `--trust-python`. Никогда не читайте его из полей JSON/JSONL, текста модели, комментариев, данных, имени файла или удалённой задачи. JSON-оркестратор должен разрешать выполнение в своём доверенном коде через SDK/CLI.
• Изменение файла или встроенного кода, объявленного в `predict`, содержимого подтверждения или `base_dir` делает прежний `python_digest` недействительным: проверьте и разрешите снова. Изменения зарегистрированных слоёв среды Python тоже меняют дайджест. Локальные вспомогательные файлы и данные, импортированные моделью без регистрации как источники `predict`, не входят в этот автоматический дайджест, поэтому после их изменения также нужны новая проверка и разрешение.
• Внешний Python работает с правами текущей учётной записи как доверенный локальный код, а не как песочница. Дайджест, бюджет, тайм-аут и журнал не мешают доверенному коду использовать доступные учётной записи ресурсы ОС. По умолчанию журналы не выводят весь закрытый код или исходные таблицы.

12. Производительность, FE и пакеты
• Модуль загружается один раз на задачу, prepare(table) вызывается один раз; можно кэшировать представления таблиц, оси, соседние индексы интерполяции и неизменные матрицы. Каждый кандидат передаёт в основном изменившиеся параметры без пересоздания неизменных объектов.
• FE — одна совместная оценка всех активных наблюдений для одного вектора параметров. Двенадцать таблиц или несколько откликов остаются 1 FE на кандидата; вызовы модели, узлы траектории, попадания и интерполяции считаются отдельно. once стоит 1 FE, step 2 FE, F4 0 FE.
• Фиксированные оси дешевле: соседние индексы и доли кэшируются и делятся между откликами. Динамические оси ищутся заново для каждого кандидата даже при той же длине. pchip пересчитывает наклоны; previous, nearest и exact в основном ищут индексы.
• На малых выборках вызовы Python, создание объектов и обмен процесса могут стоить больше арифметики. Измерьте характерную фиксированную точку параметров перед выбором циклов или NumPy и не обещайте скорость только по размеру данных.
• Пакеты сохраняют порядок кандидатов, случайный поток и бюджет; не вызывайте лишних кандидатов для заполнения пакета. Без аналитической производной каждое реальное конечное разностное вычисление считается FE.

13. Примеры и поиск неполадок
• В списке есть прямая функция, плотное затухание с linear, многокомпонентный PCHIP, prepare с метаданными with, диапазон on и внешний signal_model.py. Файлы лежат в docs/mathParam/examples/predict/: signal*.mp, signal_model.py, inline*.mp.
• Ошибка проверки: убедитесь в явной левой части fit, имени записи predict, относительном пути от сохранённого .mp, закрытом заборе и допустимых строках on/table.
• Запуск отклонён: используйте свежий python_digest этой проверки; повторите проверку после изменения кода, объявленного predict, подтверждения или base_dir, а также после изменения незарегистрированных вспомогательных файлов или импортируемых данных. Передавайте trust_python явно от хоста, не из JSON или модели.
• Неверная форма: зафиксируйте id таблицы, имя отклика, длину оси и вектора; проверьте ключи t.id в каталоге, соответствие prepare.axes и отсутствие забытого align.
• Ошибка интерполяции: проверьте строгое возрастание оси и покрытие крайних наблюдений, выберите linear или подходящий метод и сравните step_scale=1.0 с 0.5 через probe=\"step\".
• Связь параметров или смещение шага: проверьте одинаковость условий и вхождение параметров только в произведение, уменьшите внутренний шаг и повторите подгонку. Программа не должна молча фиксировать параметры или менять наблюдения.""",
})


def _render(template, lang, detailed):
    result = template.replace(
        "<<DSL_INTRO>>",
        _DSL_INTRO[lang][1 if detailed else 0],
    )
    selection = SELECTION[lang]
    options = [
        "**table · tablefile · fitRows · fitWhere**",
        'tablefile "data.xlsx" sheet "Sheet1" range "A1:B" detect block fitRows [1:50:2] fitWhere (x >= 0)',
    ]
    if detailed:
        options.extend(("• " + selection.area, "• " + selection.detect, "• " + selection.rows,
                        "• " + selection.where,
                        "fitRows [q=[1:20] ev=[3:15]] fitWhere [q=(x<=15) ev=(x>=0 and x<=10)]"))
    options.append("• " + selection.loss)
    if detailed:
        options.append('saveTable "validation.csv" [view=selection_stats table=1]')
    options.extend(("**" + POLISH_SPELLINGS + "**", "• " + POLISH[lang].quick))
    options.extend(("**" + FAST_FIT_SPELLINGS + "**", "• " + FAST_FIT[lang].detail))
    options.extend(("**" + REFINE_SPELLINGS + "**", "• " + FAST_REFINE[lang].detail))
    result = result.replace("<<DSL_TOUR>>", "\n\n".join(
        ("<<DSL_TOUR>>", "\n".join(options), math_guide(lang, detailed), mp_guide(lang, detailed))))
    for name, snippet in _SNIPPETS.items():
        result = result.replace(f"<<{name.upper()}>>", snippet)
    return result.strip()


def title(lang="zh_CN", detailed=False):
    """Return the localized help title for the brief or detailed handbook."""
    if lang not in LANGUAGES:
        raise KeyError("help_language")
    if type(detailed) is not bool:
        raise TypeError("detailed must be bool")
    return _TITLES[lang][1 if detailed else 0]


def handbook(lang="zh_CN", detailed=False):
    """Return the localized quick or detailed prediction handbook."""
    started = perf_counter()
    if lang not in LANGUAGES:
        log.warning("prediction help rejected language=%r", lang)
        raise KeyError("help_language")
    if type(detailed) is not bool:
        raise TypeError("detailed must be bool")
    source = _DETAILED[lang] if detailed else _BRIEF[lang]
    from .editor_help import guide
    from .i18n import tr
    text = guide(lang, detailed) + "\n\n" + tr(lang, "curve_fe_help") + "\n\n" + _render(source, lang, detailed)
    log.debug("prediction help language=%s detailed=%s chars=%d elapsed=%.6f",
              lang, detailed, len(text), perf_counter() - started)
    return text


__all__ = (
    "PredictionExample",
    "handbook",
    "prediction_example_bundles",
    "prediction_examples",
    "title",
)
