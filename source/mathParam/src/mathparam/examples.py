"""Original starter inputs. Choosing a new language never replaces an open document."""
from .annotated_examples import TEACHING_INDICES, teaching_source


SAMPLES = (
    ("example_fit", "script",
     "拟合 读数 = 增益*输入 + 零点\n\n表格 (输入, 读数) [\n    0    2\n    1    5\n    2    8\n]",
     "fit y = a*x + b\n\ntable (x, y) [\n    0    2\n    1    5\n    2    8\n]"),
    ("example_minimize", "script", "实数 x, y\n最小化 (x-2)^2 + (y+3)^2",
     "real x, y\nminimize (x-2)^2 + (y+3)^2"),
    ("maximize", "script", "整数 大盒, 小盒 在 [0,6]\n最大化 7*大盒 + 4*小盒\n约束 3*大盒 + 2*小盒 <= 12",
     "whole big, small in [0,6]\nmaximize 7*big + 4*small\nrequire 3*big + 2*small <= 12"),
    ("example_solve", "script", "求解 u + v = 9\n求解 u*v = 20\n约束 u < v",
     "solve u + v = 9\nsolve u*v = 20\nrequire u < v"),
    ("example_calculate", "expression", "-2^2 + 2^3^2", "-2^2 + 2^3^2"),
    ("sample_weighted", "script",
     "拟合 y = a*x 权重 w\n表格 (x, y, w) [\n    1    0    1\n    2    4    2\n    3    0    0\n]",
     "fit y = a*x weight w\ntable (x, y, w) [\n    1    0    1\n    2    4    2\n    3    0    0\n]"),
    ("sample_matrix", "expression",
     "[[1,2,3],[4,5,6]] @ [[1,2],[3,4],[5,6]]",
     "[[1,2,3],[4,5,6]] @ [[1,2],[3,4],[5,6]]"),
    ("sample_permutation", "script",
     "排列 p 取自 [2,5,9]\n最小化 p[1] + 2*p[2] + 3*p[3]",
     "permutation p of [2,5,9]\nminimize p[1] + 2*p[2] + 3*p[3]"),
    ("sample_integral", "expression", "integral(t^2, t 在 0..3)", "integral(t^2, t in 0..3)"),
    ("sample_derivative", "expression", "derivative(x^3, x) 取点 x=2", "derivative(x^3, x) at x=2"),
    ("sample_ode", "script",
     "已知 k = 0.5\n时轴 t = 0..2 步长 0.1\n微分 q' = -k*q\n初态 q(0) = 6",
     "given k = 0.5\ntimeline t = 0..2 step 0.1\nflow q' = -k*q\ninitial q(0) = 6"),
    ("noisy_fit", "script",
     "拟合 y = a*x + b\n表格 (x, y) [\n  -2   -3\n  -1   -2\n   0    2\n   1    4\n   2    9\n]",
     "fit y = a*x + b\ntable (x, y) [\n  -2   -3\n  -1   -2\n   0    2\n   1    4\n   2    9\n]"),
    ("sample_staged", "script",
     "实数 a,b\n拟合 y=a*x+b\n表格 (x,y) [\n  0 2\n  1 5\n  2 8\n]\n串联 trf(5,17), slsqp(50,23)",
     "real a,b\nfit y=a*x+b\ntable (x,y) [\n  0 2\n  1 5\n  2 8\n]\nchain trf(5,17), slsqp(50,23)"),
    ("sample_drift", "script",
     "工具箱 calibration(1)\n实数 gain,zero,drift\n拟合 y=drift_reading(x,dt,gain,zero,drift)\n"
     "表格 (x,dt,y) [\n  0 0 -0.75\n  1 0 1.75\n  0 2 -0.5\n  2 4 4.75\n  -2 8 -4.75\n  3 1 6.875\n]",
     "toolbox calibration(1)\nreal gain,zero,drift\nfit y=drift_reading(x,dt,gain,zero,drift)\n"
     "table (x,dt,y) [\n  0 0 -0.75\n  1 0 1.75\n  0 2 -0.5\n  2 4 4.75\n  -2 8 -4.75\n  3 1 6.875\n]"),
    ("sample_osc", "script",
     "实数 x1,x2 在 [0,100]\n最小化 -40*x1*Cos(x2)-35*x2*Sin(x1)+15*x1^2-Sin(x1)*20+12*x2^2-25*x1*x2*Sin(x1*x2^2*Cos(x1+x2))",
     "real x1,x2 in [0,100]\nminimize -40*x1*Cos(x2)-35*x2*Sin(x1)+15*x1^2-Sin(x1)*20+12*x2^2-25*x1*x2*Sin(x1*x2^2*Cos(x1+x2))"),
    ("sample_batches", "script",
     "# 在算法实验里选择分组列 g\n实数 a,b\n拟合 y=a*x+b\n"
     "表格 (g,x,y) [\n    2 0 2\n    1 0 5\n    2 1 5\n    1 1 3\n    2 2 8\n    1 2 1\n]",
     "# Group by g in the experiment window\nreal a,b\nfit y=a*x+b\n"
     "table (g,x,y) [\n    2 0 2\n    1 0 5\n    2 1 5\n    1 1 3\n    2 2 8\n    1 2 1\n]"),
    ("sample_refine", "script",
     "实数 x,y 在 [-8,8]\n最小化 (x-2)^2 + (y+3)^2\n串联 de(96,17), powell(260,9)",
     "real x,y in [-8,8]\nminimize (x-2)^2 + (y+3)^2\nchain de(96,17), powell(260,9)"),
    ("sample_mixed_de", "script",
     "实数 x 在 [0,5]\n整数 n 在 [0,4]\n最小化 (x-2)^2 + (n-3)^2\n约束 x+n<=4.5\n约束 x>=1",
     "real x in [0,5]\nwhole n in [0,4]\nminimize (x-2)^2 + (n-3)^2\nrequire x+n<=4.5\nrequire x>=1"),
    ("sample_batch_params", "script",
     "paramNames as [p1, p2]\nreal paramUpper as [5, 5]\nreal paramLower as [-5, -5]\n"
     "real paramStart as [0, 0]\nwhole paramDecimals as [8, 8]\n"
     "param require p1 + p2 <= 4\n最小化 (p1-3)^2 + (p2-3)^2\n选用 slsqp",
     "paramNames as [p1, p2]\nreal paramUpper as [5, 5]\nreal paramLower as [-5, -5]\n"
     "real paramStart as [0, 0]\nwhole paramDecimals as [8, 8]\n"
     "param require p1 + p2 <= 4\nminimize (p1-3)^2 + (p2-3)^2\nusing slsqp"),
    ("sample_param_require", "script",
     "实数 p1, p2 在 [-5, 5] 初猜 0\nparam require p1 + p2 <= 4\n最小化 (p1-3)^2 + (p2-3)^2\n选用 slsqp",
     "real p1, p2 in [-5, 5] start 0\nparam require p1 + p2 <= 4\n"
     "minimize (p1-3)^2 + (p2-3)^2\nusing slsqp"),
    ("sample_quantized", "script",
     "实数 x 在 [-5, 5] 初猜 0 小数位数 8\n最小化 (x-1.25)^2",
     "real x in [-5, 5] start 0 decimals 8\nminimize (x-1.25)^2"),
    ("sample_slice_constraint", "script",
     "paramNames as [p1, p2]\nreal paramUpper as [5, 5]\nreal paramLower as [-5, -5]\n"
     "real paramStart as [0, 0]\nparam require total(paramStart[1:2]) <= 1\n"
     "param require total(paramNames[1:2]) <= 3\n最小化 (p1-1)^2 + (p2-1)^2\n选用 slsqp",
     "paramNames as [p1, p2]\nreal paramUpper as [5, 5]\nreal paramLower as [-5, -5]\n"
     "real paramStart as [0, 0]\nparam require total(paramStart[1:2]) <= 1\n"
     "param require total(paramNames[1:2]) <= 3\n"
     "minimize (p1-1)^2 + (p2-1)^2\nusing slsqp"),
    ("sample_fixed_params", "script",
     "实数 x 在 [3, 3] 初猜 3\n实数 y 在 [-5, 5] 初猜 0\n最小化 (x-1)^2 + (y-2)^2",
     "real x in [3, 3] start 3\nreal y in [-5, 5] start 0\nminimize (x-1)^2 + (y-2)^2"),
)


# The book is a complete document. Standalone examples above may themselves
# be wrapped in a model statement for batch runs by CLI and SDK clients.
ADVANCED_BOOK = """# Each model owns its declarations, inline data and numerical settings.
question "01 | Thermal probes - shared rate"
real k in [0, ] start 0.25
real bath start 20
real hot start 70
real warm start 45
missing mask_response
let decay = exp(-k*t)
fit left = bath + (hot-bath)*decay weight w
fit right = bath + (warm-bath)*decay weight w
readout halfTime = log(2)/k
readout leftAtFive = bath + (hot-bath)*exp(-5*k)
table (t, left, right, w) [
    0, 70.1, 45.0, 2
    1, 57.0, 38.6, 1
    2,     , 33.6, 1
    3, 40.4, 30.2, 1
    5, 31.1,     , 1
    8, 24.5, 22.3, 2
]

question "02 | Cooling time - two thresholds"
real fast, slow in [0, ] start 1
solve 20 + 50*exp(-0.6*fast) = 25
solve 20 + 50*exp(-0.2*slow) = 25
using scout

question "03 | Controller - changing set point"
timeline t = 0..12 step 0.2
let target = iflt(t, 4, 28, 22)
flow temperature' = (target-temperature)/2
flow energy' = abs(target-temperature)
initial temperature(0) = 18
initial energy(0) = 0

question "04 | Heat exposure - six scenarios"
sweep k in [0.2,0.3,0.6]
sweep hours in [4,8]
show integral(50*exp(-k*t), t in 0..hours)

question "05 | Production - integer batches"
whole large, small in [0,200]
binary overtime
maximize 11*large + 7*small - 32*overtime
require 5*large + 3*small <= 245 + 24*overtime
require 2*large + 4*small <= 214
require small >= 12
using milp
"""


MULTI_BOOK = """# Shared calibration across two instruments. Blank cells are unobserved.
question "01 | Two tables - per-table plots"
real gain,offset start 1
missing mask_response
loss std_sse
fit left=gain*x+offset
fit right=1000*(gain*x+offset)
table "Bench A" (x,left,right) [
  1,3.12,3070
  2,5.01,5010
  3,,6860
  4,8.97,9120
  5,11.09,11000
]
table "Bench B" (x,left,right) [
  1,2.95,3020
  2,4.91,
  3,7.08,7100
  4,9.02,9010
  5,11.07,10990
]
groupPlot(1,2,3)

question "02 | Compare columns across tables"
real gain,offset
loss range_sse
fit y=gain*x+offset
table "April" (x,y) [
  1,3.2
  2,5.0
  3,6.8
  4,9.1
]
table "May" (x,y) [
  1,2.8
  2,4.8
  3,7.2
  4,8.9
]
slotPlot(1,2)

question "03 | Complex impedance"
real r in [0, ] start 10
real k in [0, ] start 0.1
let impedance=pair(r,0)/pair(1,k*f)
fit re=repart(impedance)
fit im=impart(impedance)
table (f,re,im) [
  1,9.90,-0.99
  2,9.61,-1.93
  5,8,-4.02
  10,4.99,-5
  20,1.99,-4.01
]"""


ADAPTIVE_BOOK = """# Domain-aware adaptive search accepts finite and open real bounds. F4 checks, F5 runs.
question "1 | Curved valley"
# real declares a continuous coordinate. Omitting "in" leaves both sides unbounded.
real x,y
let a=x-0.7
let b=y+0.3-a^2
minimize 1.25+2*a^2+120*b^2
using mpde
# seed fixes the random stream. target stops on a feasible score.
tune seed=104
tune target=1.25000001
tune patience=100

question "2 | Mixed allocation"
# whole and binary declare integer counts and an on/off switch.
whole a,b in [0,10]
binary enabled
real power in [0,1]
minimize (a-3)^2+(b-4)^2+(power-0.9)^2-0.2*enabled
# require checks equality and inequalities in the original units.
require power<=enabled
require a+2*b<=13
require a+b=7
using mpde
tune seed=29
tune target=-0.199999
tune patience=100

question "3 | Two response scales"
# fit defines a prediction. Both tables use the same two unknowns.
real k in [0,5]
real b in [-2,2]
fit y=k*x+b
fit z=1000*(k*x+b)
missing mask_response
loss std_sse
table "A" (x,y,z) [
  1,3,3000
  2,5,5000
  3,,7000
]
table "B" (x,y,z) [
  1,3,3000
  2,5,
  3,7,7000
]
# Compare column 2 and column 3 across tables, each against column 1.
slotPlot(1,2,3)
using mpde
tune seed=104
tune target=1e-10
tune patience=100"""


def sample(index, language="en_US"):
    """Return English by default. An explicit language selects the script, never the UI."""
    _, mode, zh, en = SAMPLES[index]
    return mode, zh if language == "zh_CN" else en


def teaching_sample(index, language="zh_CN"):
    """Return a compact, commented teaching script for a compatible SAMPLES index.

    The legacy SAMPLES tuple and sample() return values remain unchanged. This
    separate entry is for user-facing loading, where each script teaches its
    keywords, states the expected answer directly below the question heading,
    and carries an explicit work budget.
    """
    return "script", teaching_source(index, language)
