# mathParam 核心算法出处与许可说明

本文档面向发布审查和后续开源交付，说明 mathParam 数值算法从哪里来、实际使用哪一份实现、哪些部分是本项目自行组合或自行编写的逻辑。本文档不是“与论文逐位相同”的复现声明，也不替代最终权利人的法律意见。

核对日期：2026-12-16。

## 阅读规则

每一项算法按以下四类区分：

- **文献算法**：公开论文或专著提出的原始方法，给出作者、标题、年份和 DOI 或原始链接。
- **调用库实现**：运行时实际调用独立安装的 SciPy 1.18.1，而不是复制 SciPy 源码。例外会在“许可与风险”中指出。
- **本项目独立实现**：本项目用 Python 和 NumPy 自行编写的实现。即使参照公开论文或既有库校准参数，也不宣称与原作者代码逐位一致。
- **本项目组合策略**：把库调用、启发式搜索、预算账本和问题结构识别组合起来的策略。它没有单一论文对应，不能归到某个同名算法名下。

本次只增加注释、文档和只读测试，没有修改任何数值运算逻辑、准入规则、精度检查或运行时数值轨迹。`src/mathparam/solvers/adaptive_domain_core/` 是用户交付核心，本次没有改写其中任何文件，以保持交付件字节摘要和既有准入依据。

公式搜索引擎与外部公式发现引擎的出处由另一份文档负责，不在本文档范围内。

## 注册优化方法总表

`using`、命令行 `--method`、SDK、算法实验和分组拟合最终都解析到 `src/mathparam/strategy.py` 的同一张 `METHODS` 表。下表覆盖该表以及用户可见的 `auto`、`chain` 策略。

| 用户标识 | 实际后端或入口 | 实现归属 | 主要依据 |
| --- | --- | --- | --- |
| `trf` | `scipy.optimize.least_squares(method="trf")` | 调用库实现；本项目负责残差变换、边界、预算与复核 | 信赖域反射算法 [R01]；SciPy 文档 [R50] |
| `trf_scaled` | 同一 SciPy TRF，配置 `x_scale="jac"`、`jac="3-point"`、`diff_step=2**-17` | 调用库实现 + 本项目参数配置 | [R01]、[R09]、[R50] |
| `roots` | 多个确定性起点上的 SciPy TRF 多起点求根 | 本项目组合策略 | [R01]、[R50] |
| `root_once` | 指定初点上的一次 SciPy TRF 求根 | 调用库实现 + 本项目原式回代验证 | [R01]、[R50] |
| `slsqp` | `scipy.optimize.minimize(method="SLSQP")` | 调用库实现；本项目把用户约束映射为 SciPy 约束回调并计 FE | Kraft 1988 [R03]；[R09]、[R50] |
| `powell` | `scipy.optimize.minimize(method="Powell")` | 调用库实现 | Powell 1964 [R04]；[R50] |
| `nelder_mead` | `scipy.optimize.minimize(method="Nelder-Mead", adaptive=True)` | 调用库实现；本项目另生成有界初始单纯形 | Nelder–Mead [R05]、自适应参数 [R06]；[R50] |
| `lbfgsb` | `scipy.optimize.minimize(method="L-BFGS-B", jac="3-point")` | 调用库实现；三点差分计入真实 FE | Byrd 等 [R07]、Zhu 等 [R08]；[R50] |
| `de` | `scipy.optimize.differential_evolution(init="sobol")` | 调用库实现 | Storn–Price [R10]、Sobol [R20]、Joe–Kuo [R19]；[R50] |
| `annealing` | `scipy.optimize.dual_annealing` | 调用库实现 | 广义模拟退火 [R12]、[R13]；[R50] |
| `direct_search` | `scipy.optimize.direct(locally_biased=False)` | 调用库实现，关闭局部偏向 | DIRECT [R14]；局部偏向变体对照 [R15]；[R50] |
| `scout` | 本项目多起点：Brent 逐轴求根、Sobol 低差异采样、可选 DE、TRF/SLSQP 局部精修 | 本项目组合策略 | Brent [R18]、[R01]、[R03]、[R10]、[R19]、[R50] |
| `grid` | `scipy.optimize.brute` 完整离散网格枚举 | 调用库实现 + 本项目精确离散轴映射 | SciPy `brute` [R50]；不声称属于某篇新算法论文 |
| `profile` | 外层 `scipy.optimize.brute` 枚举离散组，内层 SciPy TRF 拟合连续参数 | 本项目组合策略 | [R01]、[R50] |
| `mixed` | 外层 SciPy DE 搜索有限离散组，内层 SciPy TRF 拟合连续参数 | 本项目组合策略 | [R01]、[R10]、[R50] |
| `mixed_de` | SciPy `differential_evolution(integrality=True, ...)` + 本项目归一化编码、约束回调和批次账本 | 调用库实现 + 本项目组合 | [R10]、可行性规则 [R11]、[R19]、[R50] |
| `oscillatory` | 本项目包络搜索与相位投影，内部调用 DIRECT、DE、L-BFGS-B、SLSQP、Nelder–Mead | 本项目组合策略 | [R01]、[R03]、[R04]、[R05]、[R06]、[R07]、[R08]、[R10]、[R14]、[R50] |
| `milp` | `scipy.optimize.milp`，由 SciPy 内置 HiGHS 求解 | 调用库实现 + 本项目模型编译与线性化 | HiGHS [R16]；线性整数规划标准建模；[R50] |
| `lattice` | 小域用 `scipy.optimize.brute`；大排列用随机键 + SciPy DE | 本项目组合策略 | [R10]、[R19]、[R50] |
| `jso` | `advanced_champion.py::jso` | 本项目纯 NumPy 独立实现 | Brest 等 [R39]；Minion 1.9.1 校核记录 [R42] |
| `lshade` | `advanced_champion.py::lshade` | 本项目纯 NumPy 独立实现 | Tanabe–Fukunaga [R38]；Minion [R42] |
| `shade` | `advanced_champion.py::shade` | 本项目纯 NumPy 独立实现 | Tanabe–Fukunaga [R37]；Minion [R42] |
| `nl_shade_lbc` | `advanced.py::_adaptive_de` 的 NL-SHADE-LBC 分支 | 本项目实现，按交付源码说明属于移植调度 | Stanovov 等 [R40]；Minion [R42]；来源缺口见下文 |
| `l_srtde` | `advanced.py::_adaptive_de` 的 L-SRTDE 分支 | 本项目实现，按交付源码说明属于移植调度 | Stanovov–Semenkin [R41]；Minion [R42]；来源缺口见下文 |
| `cma_es_ipop` | `advanced.py::_cma` | 本项目全协方差 NumPy 实现，带 IPOP 重启和本项目反射边界映射 | Hansen–Ostermeier [R34]、Hansen 教程 [R35]、Auger–Hansen [R36]；来源记录 [R42] |
| `mpde` | `adaptive_domain.py` → 用户提供的 `adaptive_domain_core` | 用户交付实现 + 本项目宿主适配 | 交付来源与上游声明 [R43]–[R47]；许可记录见 `docs/mathParam/spec/adaptive-notices.txt` |
| `auto` | 本项目方法选择规则 | 本项目逻辑 | 按任务、域和约束选择已登记后端，无单一论文 |
| `chain` | 本项目多阶段续算 | 本项目逻辑 | 每段独立预算、传递已测最佳点，无单一论文 |

## SciPy 后端与拟合、求根方法

### 信赖域最小二乘：`trf`、`trf_scaled`、`roots`、`root_once`

- **实际实现**：`src/mathparam/solvers/scipy_adapter.py::_continuous_from` 调用 SciPy 1.18.1 的 `least_squares(method="trf", loss="linear")`。残差的权重、缺测、缩放和绝对值损失由 `fit_metrics.py` 及宿主包装器提供。SciPy 的差分回调同样经过 `Evaluator`，每个真实模型点计入 FE。
- **方法来源**：信赖域反射（TRF）算法来自 Branch、Coleman 与 Li 的带界子空间/内点方法 [R01]。
- **`trf_scaled`**：不是另一篇论文的方法。它通过 SciPy 的 `x_scale="jac"` 按 Jacobian 列缩放，`jac="3-point"` 用三点差分，`diff_step=2**-17` 调整相对步长。参数缩放和信赖域思想参见 Nocedal–Wright [R09]。本项目对零点、边界、非有限差分和 FE 的处理属于自主适配。
- **`roots`**：`planning.py::_starts` 构造给定初值及两个方向扰动起点，每个起点调用 TRF；只有回代原方程且满足约束的结果才进入根列表并去重。它不是“全部根”证明，也不复刻外部历史多起点软件。
- **`root_once`**：只使用用户给出的起点；其余求根验证规则与 `roots` 相同。

### 约束与无约束连续优化：`slsqp`、`powell`、`nelder_mead`、`lbfgsb`

- **SLSQP**：SciPy 实现源自 Dieter Kraft 的序列二次规划程序 [R03]；Schittkowski 的 NLPQL [R02] 是相关 SQP 路线，但本产品实际调用的是 SciPy/Kraft SLSQP。本项目 `_Samples` 以独立回调提供目标与约束裕量，缓存仅属于本次运行，并由宿主对最终候选回代检查。
- **Powell**：SciPy 的 Powell 方向集法基于 Powell 1964 年的无导数方法 [R04]。本项目允许单侧和双侧无界参数，不含自写 Powell 求解器。
- **Nelder–Mead**：原始单纯形法见 Nelder–Mead [R05]；SciPy 的 `adaptive=True` 采用 Gao–Han 的自适应参数 [R06]。`extrema.py::_simplex` 由本项目按边界生成初始单纯形，避免零起点导致所有顶点挤在一点。
- **L-BFGS-B**：SciPy 内置 L-BFGS-B 的实现基于 Byrd 等 [R07] 与 Zhu 等 [R08] 的受限记忆拟牛顿方法。本项目用三点差分，且差分采样也记真实 FE。

### 全局盒约束搜索：`de`、`annealing`、`direct_search`

- **`de`**：SciPy `differential_evolution`，使用 `init="sobol"`、单 worker 和 PCG64 随机源。单独运行时关闭库自带的末次精修，统一由下述 `tune polish` 选择局部算法。显式串联保留原阶段的库精修，除非用户显式关闭。算法源头是 Storn–Price [R10]；SciPy 的求解选项见官方文档 [R50]。
- **`annealing`**：SciPy `dual_annealing`，来源为广义模拟退火 [R12]、[R13]，默认局部精修也是 SciPy L-BFGS-B，见 [R50]。本项目限制的是外层迭代次数与总真实 FE，不改变其数学接受/降温规则。
- **`direct_search`**：SciPy `direct(locally_biased=False)`，对应经典无 Lipschitz 常数 DIRECT [R14]。Gablonsky–Kelley 的局部偏向变体 [R15] 只作对照；本产品调用的是关闭局部偏置的经典分支，并使用零相对改善门槛以避免目标加常数改变停止行为。

### 本项目组合：`scout`、`grid`、`profile`、`mixed`、`mixed_de`

- **`scout`**（`src/mathparam/solvers/scout.py`）：自行编写的多起点编排。若方程可三角化，使用 SciPy `brentq` [R18] 逐轴扩界；否则使用 SciPy Sobol 序列 [R19]、[R20] 做低差异探索，必要时调用 SciPy DE [R10]，再以 TRF/SLSQP 局部精修。`search` 只限定初始采样窗，不成为数学边界。
- **`grid`**（`planning.py` + `scipy_adapter.py::_discrete`）：调用 SciPy `brute` 枚举全部离散组合。本项目按候选表原位置编码、把初始值先访问，并在完整遍历且回代成功后才记录 `proven=True`。
- **`profile`**：外层用 SciPy `brute` 枚举有限离散组，内层对每组连续实数调用 SciPy TRF。属于本项目组合，不对应单独论文。
- **`mixed`**：用于有限离散域过大或带约束的混合拟合。外层是 SciPy `differential_evolution(..., integrality=True)` [R10]、[R50]，内层是本项目包装的 SciPy TRF。连续变量边界保持原声明，不把 `search` 当边界。
- **`mixed_de`**（`src/mathparam/solvers/mixed_extrema.py`）：SciPy 向量化差分进化 [R10] 加 `NonlinearConstraint`。约束可行性比较遵循 Lampinen 的可行性规则 [R11]；本项目负责把实坐标归一到 `[0,1]`、把离散轴映射到整数索引、保留原参数顺序，以及按批次去重并计真实 FE。只支持非严格不等式和有限实/离散域。

## 本项目组合的专用策略

- `tune polish` 在全局搜索后复用全量目标、约束及实际测得的最佳可行点。连续拟合复用 SciPy TRF [R01]，标量优化和受约束拟合复用 SLSQP [R03]，离散及量化参数使用下述模式搜索 [R54] 与联合步。预算调度及保留较优结果由本项目实现。开关控制自动追加的末段，保留全局算法内部的重启、局部试探及可行性校正。

- `fast_fit` 调度抽样拟合与全量精修。连续精修复用上述 SciPy TRF、SLSQP 适配器。`mathparam.local_pattern` 在本项目独立实现，借鉴 Hooke 与 Jeeves 的探索和模式移动 [R54]，增加按小数位、整数及离散取值的邻域搜索、耦合方向试探与可行性排序。局部线性方向由 NumPy `linalg.lstsq` [R51] 估计，候选仍需按原误差函数真实计费评估。
- `fast_refine = population` 复用原求解器的种群、自适应记忆和随机流，第二阶段重新评分。抽样预算上限按自由维数设定，属于本项目的调度策略。
- `fast_refine = hybrid` 将上述抽样全局、全量种群续算和全量局部精修串联。第三阶段从已重评的全量可行解起步。对于按小数位量化且列数适中的参数，用 NumPy 的 `linalg.qr` [R51] 将局部残差近似三角化，逆序保留代价较低的联合网格步。近似仅用于提出候选，最终用原始全量目标和约束决定是否接受。预算分配、候选限宽和阶段交接为本项目的组合策略。

### `oscillatory`

`src/mathparam/solvers/oscillatory.py` 不是外部库的同名算法。它先解析表达式，分离 `base(x) + amplitude(x)*sin/cos(phase(x))` 形式的调制，再在包络上做全局搜索，随后将候选投到最接近的载波极值相位，最后用原目标精修。内部调用关系如下：

- 包络全局搜索：SciPy DIRECT [R14]、差分进化 [R10]、L-BFGS-B [R07]、[R08]。
- 相位投影：SciPy SLSQP [R03]。
- 最终原目标精修：SciPy 自适应 Nelder–Mead [R05]、[R06]。
- `src/mathparam/solvers/envelope_domain.py` 使用 Python `fractions.Fraction` 做精确有理数区间界和二次型下界，为部分非负无上界问题导出有限搜索包络。它使用区间分析思想 [R33]，但实现为本项目自有逻辑；没有导出包络时不会伪造边界。

因此它是“本项目组合策略 + SciPy 数值组件”，不是对某个现成振荡优化器的逐位移植。

### `milp`

- **库实现**：`src/mathparam/solvers/discrete_search.py::_milp` 调用 `scipy.optimize.milp`，后端为 SciPy 内置 HiGHS。HiGHS 的主引用为 Huangfu–Hall [R16]，官方入口见 [R50]。
- **本项目逻辑**：`_rows` 把仿射目标与约束编译为稀疏矩阵；`_compile_mip` / `_complete_order` 识别完整排列；`_cycle_mip` 构造有向/无向环选边、单商品流连通性和小集合子回路割；`_walk_mip` 构造分层状态—转移线性规划；排列也通过两两顺序指示量精确线性化。这些编码由本项目实现，采用了组合优化中标准的全不同、网络流和子回路消除建模思想 [R52]。
- 后端返回的候选必须再由原模型回代，整数距整数不超过 `1e-8`，目标与回代值一致才标完成。结果不输出数学最优性证书，`proven` 保持为假。

### `lattice`

- 候选总数不超过 `100000` 时调用 SciPy `brute` 完整枚举 [R50]；排列使用字典序秩还原，避免一次性分配全部排列。
- 更大排列问题使用连续随机键与稳定排序保持互异，再交由 SciPy 差分进化 [R10]、[R19]、[R50] 搜索。该分支只报告已找到的可行点，不宣称完备或无解。

### `auto` 与 `chain`

- **`auto`**：本项目按任务、参数种类、约束和可识别结构选择已登记后端。选择过程不执行目标函数，也不改写用户脚本。
- **`chain`**：本项目按段执行 `METHODS` 中的显式方法，每段拥有自己的上限和种子，仅把前段实际测得且可行的最佳点作为后段初值。它不是某个外部库的“混合算法”，不保存旧求解器内部状态。`mpde` 不允许写入 `chain`。

## 六种群体优化方法

六种方法均由 `src/mathparam/solvers/advanced.py` 统一接入宿主账本，`advanced_domain.py` 负责有限/开放实域的坐标编码。它们都是纯 NumPy 实现，不依赖外部 C++ 二进制。

### jSO、L-SHADE、SHADE

实现位于 `advanced_champion.py`，共享 success-history 差分进化骨架：

- **SHADE**：成功历史参数自适应、current-to-pbest/1、外部档案和常数种群。论文 Tanabe–Fukunaga [R37]。
- **L-SHADE**：在 SHADE 上加入线性种群缩减（LPSR）。论文 Tanabe–Fukunaga [R38]。
- **jSO**：在 L-SHADE 上加入加权变异 `Fw`、按进度调整的 `F/CR` 下界、旧/新记忆算术平均及末槽固定规则。论文 Brest、Maučec、Bošković [R39]。

源码注释原先即说明按 MIT 许可的 Minion 1.9.1 校核。上游 `khoirulmuzakka/Minion` 的 v1.9.1 对应提交 `c3b4845c0bcbb3192facc4043c5e8c89ca795db5`；版权和 MIT 许可正文见 [R42] 与“许可与风险”一节。本文件声明其为独立重写；无论是否包含受版权保护的可复制表达，均保留上游署名更稳妥。

### NL-SHADE-LBC、L-SRTDE

实现位于 `advanced.py::_adaptive_de`。两者共享成功记忆、莱默均值/加权均值和学习率参数，但分支不同：

- **NL-SHADE-LBC**：非线性种群缩减、线性参数自适应偏置、排序交叉率和随机/指数交叉切换、中点边界修复、档案样本以质量随机淘汰。论文 Stanovov、Akhmedova、Semenkin [R40]。
- **L-SRTDE**：按成功率调整前沿采样和缩放因子分布，成功子代可暂时扩大种群再截断到计划规模。论文 Stanovov、Semenkin [R41]。

**来源说明**　这两种方法的数学依据为 [R40]、[R41]。本项目在同一个 NumPy 求解函数中使用随机数组、统一目标评价、约束筛选和预算截断。L-SRTDE 的缩放系数以正态分布取样，标准差为 0.02。共同的成功率公式和种群调度不能单独确定代码来源。参考实现包括 [MetaBox v2.0.0](https://github.com/MetaEvo/MetaBox/tree/v2.0.0) 与 [L-SRTDE 作者的竞赛工程](https://github.com/VladimirStanovov/L-SRTDE_CEC-2024)。前者采用 BSD-3-Clause，后者采用 GPL-3.0。本包没有收录后者的 C++ 实现。

### CMA-ES / IPOP

实现位于 `advanced.py::_cma`：

- 标准全协方差 CMA-ES 的加权重组、步长控制、协方差自适应与特征分解，来源为 Hansen–Ostermeier [R34] 和 Hansen 教程 [R35]。
- 重启时种群规模翻倍属于 IPOP 规则，来源为 Auger–Hansen [R36]。
- 本项目在单位盒上使用反射映射，并用开放域物理坐标检查提前停止；`cma_restarts`、`cma_sigma`、`cma_tol_fun` 是本项目控制参数。它属于本项目 NumPy 实现，不是 Hansen 参考实现的逐位副本。

## Wid 自适应实现与变体

### 注册入口与用户交付核心

- 注册标识为 `mpde`，计算计划为 `mathparam.mpde`。接口 `prepare_mpde`、`solve_mpde` 复用下述自适应差分进化核心。原有模型仍可用 `adaptive_wid_domain_4m` 读取。
- 宿主适配：`src/mathparam/solvers/adaptive_domain.py`，负责物理坐标、真实 FE 账本、约束/方程/残差回代、批量结果、取消和目标停止。
- 核心目录：`src/mathparam/solvers/adaptive_domain_core/`。
- 来源记录：用户提供的 `adaptive-wid-domain-4m.zip`，既有交付摘要为 `6f5c51bceadee18133034a6b6c2d8417efe441e2218d911615f2ef2d6a3aea91`；交付记录说明原核心仅修正子包导入，数值逻辑保持交付状态。本次没有改动该目录。
- 上游声明文件：`docs/mathParam/spec/adaptive-notices.txt`。该文件明确说明其中是独立编写的 NumPy 实现，连续前沿求解器研究 RDEx / RDE26 策略族，不包含上游竞赛求解器、基准数据或外部优化库，并保留 RDEx 与 RDE26 的 MIT 许可和版权声明。

内部变体的调用谱系为：`wide` → `wide_quality` / `adaptive_wide_plus`（并调用 `frontier_de`、`covariance_search`）→ `adaptive_solver` → `adaptive_de` → `adaptive_wid` → `adaptive_wid_quality` → `adaptive_wid_4m` → `adaptive_wid_domain_4m`；带类型入口另由 `typed_solver` → `mixed_quality` → `mixed_portfolio` → `evolved_de` / `hybrid_de` 组成。这些阶段共享真实 FE 台账，宿主仅用 `mpde` 登记最外层的自适应实现。

相关研究来源：

- RDE 系列 2024 论文 [R43]。
- RDEx-SOP / RDEx-CSOP 论文 [R44]、[R45] 及 RDEx 软件仓库 [R46]。
- RDE26 软件仓库 [R47]。截至本次核验，上游仓库说明 RDE26 尚无独立论文，引用应保留仓库与竞赛资料链接，不能虚构论文或 DOI。

这些文献是研究谱系与算法思想来源；本项目的 `adaptive_wid_domain_4m` 是用户交付的独立实现与宿主集成，**不声称是 RDEx 或 RDE26 的完整复现**。

### 内部模块与各变体分工

以下模块都不是额外注册的用户算法 ID，而是 `adaptive_domain_core` 内部阶段或备选组合：

| 模块 | 作用与来源性质 |
| --- | --- |
| `adaptive_de.py` | 公开自适应差分进化入口与带类型入口转发；本项目/用户交付独立实现 |
| `adaptive_solver.py` | 质量优先入口与停滞后的条件分块搜索；本项目/用户交付独立实现 |
| `adaptive_wid.py` | 质量优先自适应 DE，停滞时平衡尺度覆盖；独立实现 |
| `adaptive_wid_quality.py` | 第二层维度相关子空间检验；独立实现 |
| `adaptive_wid_4m.py` | 4M 硬上限封装的宽度/质量优先核心；独立实现 |
| `adaptive_wid_domain_4m.py` | 域感知包装：有限问题继承冻结的 `adaptive_wid_4m` 轨迹，缺失边界走 `search_domain`；停滞阈值默认 100，总上限 4,000,000 FE |
| `wide.py`、`wide_quality.py`、`hybrid_de.py`、`frontier_de.py`、`evolved_de.py` | 宽搜索 DE、两前沿 DE、曲率/信任步精修、混合整数 DE 等独立算子 |
| `adaptive_wide.py`、`adaptive_wide_plus.py`、`mixed_portfolio.py`、`mixed_quality.py`、`typed_solver.py`、`typed_4m.py` | 在线算子组合、混合/带类型组合、混合域质量复检与 4M 总预算封装；均为本项目/用户交付自主逻辑 |
| `regional_search.py`、`shape_search.py`、`subspace_search.py`、`ridge_search.py` | 区域、形状/频率、子空间与脊线搜索；基于真实观测的自主启发式 |
| `direction_search.py` | Powell 风格的无导数线搜索与方向更新 [R04]；本项目独立实现 |
| `covariance_search.py` | 单位盒内正权全协方差 CMA-ES 风格搜索 [R34]、[R35]；本项目独立实现，不含 IPOP 重启 |
| `constraint_polish.py`、`residual_polish.py`、`residual_search.py` | 小规模约束活动集步、投影 Levenberg–Marquardt 残差精修 [R28]、[R29] 和残差子空间搜索；本项目独立组合 |
| `search_domain/spec.py`、`initialize.py`、`repair.py`、`scale.py`、`restart.py`、`local.py` | 显式边界/初值存在性、分层多尺度 Halton [R30] 初始化、反射/重采样、Dykstra 线性投影 [R32]、自适应尺度、停滞重启、物理坐标差分 BFGS [R09]；本项目/用户交付独立实现 |

这里引用的经典算法（Powell、CMA-ES、Levenberg–Marquardt、BFGS、Dykstra、Halton）说明内部算子的数学来源；相应 Python 代码并不是对这些作者程序的复制。`adaptive_domain_core` 中 `covariance_search.py`、`direction_search.py` 等已由用户交付声明为“独立编写 NumPy 实现”，以现有声明和文件摘要为准。

## 动态、微积分、插值、拟合与统计

### 常微分方程与边值问题

实现位置：`src/mathparam/dynamics.py`。

- **初值问题**：`scipy.integrate.solve_ivp(method="DOP853", rtol=1e-10, atol=1e-12, max_step=...)`。算法来自 Dormand–Prince 8(7) 嵌入 Runge–Kutta 方法 [R21]；SciPy 实现基于 Hairer、Nørsett、Wanner 的 DOP853 系数与算法 [R22]、[R50]。
- **隐式代数速率**：`scipy.optimize.root(..., method="hybr")`，实现来自 MINPACK 的 `hybrd` Powell 混合方法 [R17]，回代要求残差不超过 `1e-9`。
- **边值问题**：`scipy.integrate.solve_bvp`，实现来源为 Kierzenka–Shampine 的残差控制配点 BVP 方法 [R23]、[R50]。本项目自行验证端点残差、网格 RMS 残差和状态/右端预算，初猜中的一维线性插值使用 `numpy.interp`。

### 符号微积分与数值求积

实现位置：`src/mathparam/calculus.py`。

- **导数**：本项目 `_derivative` 直接对已绑定表达式树应用标准求导法则，不调用 SymPy、外部符号系统或字符串求值器；表达式合法性由原编译器约束。属于本项目自主逻辑，无第三方实现来源。
- **标量定积分**：`scipy.integrate.quad`，底层为 QUADPACK [R24]、[R50]。
- **数组/向量定积分**：`scipy.integrate.quad_vec`，使用自适应 Gauss–Kronrod 求积并主要遵循 QUADPACK DQAG* 的误差控制思想 [R24]、[R50]；本项目先将被积区间归一化到 `[0,1]`，并把每次回调记入分析工作量。

### 预测对齐插值

实现位置：`src/mathparam/prediction_sampling.py`。

| `align` 方法 | 实际逻辑 | 来源与性质 |
| --- | --- | --- |
| `linear` | 相邻节点线性插值；节点精确命中时直接取值 | 基本分段线性插值，本项目独立实现 |
| `pchip` | 分段三次 Hermite、保形斜率；内部无 SciPy 调用 | 算法来自 Fritsch–Carlson [R25]、Fritsch–Butland [R26]，端点方案对应 Moler [R27]；实现方式紧贴 SciPy `PchipInterpolator` 的导数公式，许可处理见下文 |
| `nearest` | 取距离最近节点，等距时取左节点 | 本项目规则 |
| `previous` | 取不大于查询时刻的最近节点（前值保持） | 本项目规则 |
| `exact` | 仅接受节点命中，否则报错 | 本项目规则 |

所有方法都不在预测网格外推；网格外点按模型规则报错或由分析层标记外推范围。`dynamics.py` 的 BVP 初始猜测使用 NumPy `interp`，只生成初猜，不改变最终 BVP 收敛检验。

### 拟合目标、误差指标与拟合统计

实现位置：`src/mathparam/fit_metrics.py`、`src/mathparam/analysis.py`。

- **损失函数**：`sse`、`mse`、`rmse`、`mae` 是加权残差的最小二乘/绝对误差形式；`std_sse`、`range_sse`、`rms_sse` 是本项目自定义的按响应标准差、极差或 RMS 归一化的 SSE，用于让不同尺度响应可比较，并未被声称为论文算法。`python` 损失来自获准的独立 Python 预测模型，属于用户自定义目标。
- **拟合指标**：`pearson_r`、`r2`、`adjusted_r2`、`bias`、`max_abs_error`、`mape`、`residual_se`、`f_statistic`、`f_probability` 由本项目按定义实现；Pearson 相关来源 [R49]。R²、MAPE、偏置和区间定义见程序内文档和测试。
- **统计推断**：`analysis.py` 用 `central_difference` 近似 Jacobian，再用 NumPy SVD 计算秩、方差和参数标准误；参数置信区间（报告方法标识 `linear_ols_student_t`）只对完整、单响应、仿射最小二乘并满足正态独立同方差假设时给出，t 临界值调用 `scipy.stats.t` [R48]、[R50]。回归 F 概率调用 `scipy.special.fdtrc` [R50]。
- **灵敏度**：绝对 RMS、按响应尺度归一化 RMS、偏导曲线和扰动稳定性检查均为本项目规则，详见 `docs/mathParam/spec/analysis.md`。有限差分是数值微分标准方法，参见 Nocedal–Wright [R09]。

### 数组聚合与特殊函数

实现位置：`src/mathparam/evaluation.py`。

- `total`、`product`、`mean`、`norm`、`count`、`sumproduct`、`same_bag`、`distinct` 等聚合由本项目在 NumPy 数组运算上实现，并加入掩码、支路选择、整数安全检查和缺测传播规则；基础数组语义见 NumPy 2.5.5 文档 [R51]。
- `erf`、`gamma`、`gammaincc`、`expi`、`lambertw` 等特殊函数直接调用 SciPy 1.18.1 `scipy.special` [R50]；`lambertw` 明确固定主分支。`analysis.py::_statistics` 的 F 尾概率和 t 分位数也分别由 `scipy.special.fdtrc` 与 `scipy.stats.t` 提供。本项目只增加有限性、定义域和参数校验，不重写这些函数。

## 许可与风险核查

以下结论基于仓库源码、已安装的 SciPy 1.18.1 / NumPy 2.5.5 包内许可、公开上游仓库和 `docs/mathParam/spec/adaptive-notices.txt`。这不是法律意见；最终分发范围由主代理和权利负责人确认。

### SciPy 与 NumPy

- NumPy 2.5.5、SciPy 1.18.1 以 BSD-3-Clause 为主许可 [R50]、[R51]；SciPy wheel 还携带 OpenBLAS、LAPACK、GCC runtime 等组件的许可文本，既有科学依赖记录已专项登记。二进制再分发须随发行材料保留相应版权和许可文本。
- SciPy `milp` 捆绑 HiGHS；HiGHS 上游为 MIT [R16]。请在最终打包时核对 SciPy 自带 HiGHS 声明是否随发行材料保留。
- **发现的风险（PCHIP）**：`prediction_sampling.py` 注释明确写“matching SciPy's PchipInterpolator”，其导数构造、端点分支和三次 Hermite 求值结构与本机 SciPy 1.18.1 `scipy.interpolate._cubic.PchipInterpolator` 非常接近。即使数值公式本身早已公开，建议将其作为基于 SciPy 源码的适配实现，在最终发行中保留 SciPy 的 BSD-3-Clause 版权/许可文本，并在该文件或随包通知中明确署名。该文件不在本次允许修改范围内，需主代理处理。

### Minion 1.9.1

- 公开仓库 `https://github.com/khoirulmuzakka/Minion/tree/v1.9.1`（提交 `c3b4845c0bcbb3192facc4043c5e8c89ca795db5`）的 `LICENSE.txt` 为 MIT License，版权为 `Copyright (c) 2024 Dr. Khoirul Faiq Muzakka (Forschungszentrum Jülich GmbH)` [R42]。软件论文记录见 Zenodo DOI `10.5281/zenodo.14794240`。
- `advanced_champion.py` 原注释已写明按 Minion 1.9.1 校核，但此前没有保留版权人和完整 MIT 正文；`advanced.py` 的 L-SRTDE/NL-SHADE-LBC 调度与 Minion 1.9.1 存在高度参数/流程对应，却没有保留该声明。本次已在两个源文件增加版权指向，并在下方附上完整 MIT 文本。
- **上游传递许可风险**：Minion 1.9.1 的 `minion/algorithms/lsrtde.h` 明言 L-SRTDE 改编自 P. N. Suganthan 的 CEC 2024 仓库 [R53] 中的原始代码；本次核对时该仓库未声明许可证。Minion 自身的 MIT 许可不能自动证明这份上游代码已获得再许可。如果 mathParam 的 L-SRTDE 实现被认定包含来自 Minion 或该原始仓库的受保护表达，不能仅凭 Minion 的 MIT 文件解决全部权利问题。应由权利负责人确认原作者许可，或在开源前按公开论文独立重写并留存对照记录。
- **未解决的来源缺口与核查范围**　早期注释中的 FastSimSolution 已定位到先前的 C# 实现，其调度参考独立 NumPy 实现以及 [Hansen 的 purecma](https://github.com/CMA-ES/pycma/blob/master/cma/purecma.py)。现有记录不授予重新发布参考工程源码的权利。保留 Minion 的 MIT 声明，MetaBox 和 pycma 许可随第三方材料提供。论文、实现和软件授权应分别核对。

### RDEx 与 RDE26（Wid 自适应核心）

- `adaptive-notices.txt` 已保留 MIT 许可正文、版权人和固定提交 URL：RDEx `5c5ebff304a3ad9fac0f9628310f5f4eb730ee0f`、RDE26 `877e68555ecbed73d05b98c57a196a3a0d1d3147`。既有交付盘点工具将此文件映射为 `third-party/adaptive_de/NOTICES.txt`，应保持原文件字节不变并随安装包保留。
- 现有声明称核心为独立 NumPy 实现，未包含上游竞赛求解器、基准数据或 MinionPy。该声明与当前目录结构相符；本次未改变核心文件，也未删除任何上游版权声明。
- RDE26 暂无独立论文；引用时使用软件仓库与公开竞赛资料 [R47]，不要虚构 DOI。

### 本项目自有部分

- `strategy.py`、`planning.py` 的方法路由，`adaptive_domain.py` 的宿主账本，`scout.py` / `oscillatory.py` / `envelope_domain.py` 的组合逻辑，`discrete_search.py` 的 MILP 线性化，`fit_metrics.py` 与 `analysis.py` 的指标和统计检查，均属本项目逻辑；上述文献仅说明采用的数学方法。
- 在本次核对范围内，本项目自有代码未发现除已列上游外的外部实现声明。任何后续修改应继续保持数值逻辑、来源引用和上游声明同步。

## 参考文献

以下条目均核验过作者/机构、标题、年份与 DOI 或原始链接。访问版本以 2026-12-16 为准。

- **[R01]** Mary Ann Branch, Thomas F. Coleman & Yuying Li (1999). *A Subspace, Interior, and Conjugate Gradient Method for Large-Scale Bound-Constrained Minimization Problems*. SIAM Journal on Scientific Computing 21(1), 1–23. DOI: https://doi.org/10.1137/S1064827595289108
- **[R02]** K. Schittkowski (1986). *NLPQL: A FORTRAN subroutine solving constrained nonlinear programming problems*. Annals of Operations Research 5, 485–500. DOI: https://doi.org/10.1007/BF02739235
- **[R03]** Dieter Kraft (1988). *A Software Package for Sequential Quadratic Programming*. DFVLR-FB 88-28, German Aerospace Center Institute for Flight Mechanics, Cologne. SciPy 1.18.1 对其 SLSQP 实现的引用与说明：https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.minimize.html 和固定版本源码 https://github.com/scipy/scipy/blob/v1.18.1/scipy/optimize/_slsqp_py.py
- **[R04]** M. J. D. Powell (1964). *An efficient method for finding the minimum of a function of several variables without calculating derivatives*. The Computer Journal 7(2), 155–162. DOI: https://doi.org/10.1093/comjnl/7.2.155
- **[R05]** J. A. Nelder & R. Mead (1965). *A Simplex Method for Function Minimization*. The Computer Journal 7(4), 308–313. DOI: https://doi.org/10.1093/comjnl/7.4.308
- **[R06]** Fuchang Gao & Lixing Han (2012; online 2010). *Implementing the Nelder-Mead simplex algorithm with adaptive parameters*. Computational Optimization and Applications 51, 259–277. DOI: https://doi.org/10.1007/s10589-010-9329-3
- **[R07]** Richard H. Byrd, Peihuang Lu, Jorge Nocedal & Ciyou Zhu (1995). *A Limited Memory Algorithm for Bound Constrained Optimization*. SIAM Journal on Scientific Computing 16(5), 1190–1208. DOI: https://doi.org/10.1137/0916069
- **[R08]** Ciyou Zhu, Richard H. Byrd, Peihuang Lu & Jorge Nocedal (1997). *Algorithm 778: L-BFGS-B: Fortran subroutines for large-scale bound-constrained optimization*. ACM Transactions on Mathematical Software 23(4), 550–560. DOI: https://doi.org/10.1145/279232.279236
- **[R09]** Jorge Nocedal & Stephen J. Wright (2006). *Numerical Optimization* (2nd ed.). Springer. DOI: https://doi.org/10.1007/978-0-387-40065-5
- **[R10]** Rainer Storn & Kenneth Price (1997). *Differential Evolution – A Simple and Efficient Heuristic for Global Optimization over Continuous Spaces*. Journal of Global Optimization 11, 341–359. DOI: https://doi.org/10.1023/A:1008202821328
- **[R11]** Jouni Lampinen (2002). *A constraint handling approach for the differential evolution algorithm*. Proceedings of the 2002 Congress on Evolutionary Computation, 2, 1468–1473. DOI: https://doi.org/10.1109/CEC.2002.1004459
- **[R12]** Constantino Tsallis & Daniel A. Stariolo (1996). *Generalized simulated annealing*. Physica A 233, 395–406. DOI: https://doi.org/10.1016/S0378-4371(96)00271-3
- **[R13]** Y. Xiang, D. Y. Sun, W. Fan & X. G. Gong (1997). *Generalized simulated annealing algorithm and its application to the Thomson model*. Physics Letters A 233, 216–220. DOI: https://doi.org/10.1016/S0375-9601(97)00474-X
- **[R14]** D. R. Jones, C. D. Perttunen & B. E. Stuckman (1993). *Lipschitzian optimization without the Lipschitz constant*. Journal of Optimization Theory and Applications 79, 157–181. DOI: https://doi.org/10.1007/BF00941892
- **[R15]** J. M. Gablonsky & C. T. Kelley (2001). *A Locally-Biased form of the DIRECT Algorithm*. Journal of Global Optimization 21, 27–37. DOI: https://doi.org/10.1023/A:1017930332101
- **[R16]** Q. Huangfu & J. A. J. Hall (2018). *Parallelizing the dual revised simplex method*. Mathematical Programming Computation 10(1), 119–142. DOI: https://doi.org/10.1007/s12532-017-0130-5 ; HiGHS 官方项目 https://highs.dev/ ；上游 MIT 许可 https://github.com/ERGO-Code/HiGHS/blob/master/LICENSE.txt
- **[R17]** Jorge J. Moré, Burton S. Garbow & Kenneth E. Hillstrom (1980). *User Guide for MINPACK-1*. Argonne National Laboratory ANL-80-74. DOI: https://doi.org/10.2172/6997568
- **[R18]** R. P. Brent (1971). *An algorithm with guaranteed convergence for finding a zero of a function*. The Computer Journal 14(4), 422–425. DOI: https://doi.org/10.1093/comjnl/14.4.422
- **[R19]** Stephen Joe & Frances Y. Kuo (2008). *Constructing Sobol Sequences with Better Two-Dimensional Projections*. SIAM Journal on Scientific Computing 30(5), 2635–2654. DOI: https://doi.org/10.1137/070709359
- **[R20]** I. M. Sobol (1967). *On the distribution of points in a cube and the approximate evaluation of integrals*. USSR Computational Mathematics and Mathematical Physics 7(4), 86–112. DOI: https://doi.org/10.1016/0041-5553(67)90144-9
- **[R21]** J. R. Dormand & P. J. Prince (1980). *A family of embedded Runge-Kutta formulae*. Journal of Computational and Applied Mathematics 6(1), 19–26. DOI: https://doi.org/10.1016/0771-050X(80)90013-3
- **[R22]** E. Hairer, S. P. Nørsett & G. Wanner (1993). *Solving Ordinary Differential Equations I: Nonstiff Problems* (2nd ed.). Springer. DOI: https://doi.org/10.1007/978-3-540-78862-1
- **[R23]** J. Kierzenka & L. F. Shampine (2001). *A BVP solver based on residual control and the Matlab PSE*. ACM Transactions on Mathematical Software 27(3), 299–316. DOI: https://doi.org/10.1145/502800.502801
- **[R24]** R. Piessens, E. de Doncker-Kapenga, C. W. Überhuber & D. K. Kahaner (1983). *QUADPACK: A Subroutine Package for Automatic Integration*. Springer. DOI: https://doi.org/10.1007/978-3-642-61786-7
- **[R25]** F. N. Fritsch & R. E. Carlson (1980). *Monotone Piecewise Cubic Interpolation*. SIAM Journal on Numerical Analysis 17(2), 238–246. DOI: https://doi.org/10.1137/0717021
- **[R26]** F. N. Fritsch & J. Butland (1984). *A Method for Constructing Local Monotone Piecewise Cubic Interpolants*. SIAM Journal on Scientific and Statistical Computing 5(2), 300–304. DOI: https://doi.org/10.1137/0905021
- **[R27]** Cleve B. Moler (2004). *Numerical Computing with MATLAB*. SIAM. DOI: https://doi.org/10.1137/1.9780898717952
- **[R28]** Kenneth Levenberg (1944). *A method for the solution of certain non-linear problems in least squares*. Quarterly of Applied Mathematics 2(2), 164–168. DOI: https://doi.org/10.1090/qam/10666
- **[R29]** Donald W. Marquardt (1963). *An Algorithm for Least-Squares Estimation of Nonlinear Parameters*. Journal of the Society for Industrial and Applied Mathematics 11(2), 431–441. DOI: https://doi.org/10.1137/0111030
- **[R30]** J. H. Halton (1960). *On the efficiency of certain quasi-random sequences of points in evaluating multi-dimensional integrals*. Numerische Mathematik 2, 84–90. DOI: https://doi.org/10.1007/BF01386213
- **[R31]** M. D. McKay, R. J. Beckman & W. J. Conover (1979). *A Comparison of Three Methods for Selecting Values of Input Variables in the Analysis of Output From a Computer Code*. Technometrics 21(2), 239–245. DOI: https://doi.org/10.2307/1268522
- **[R32]** James P. Boyle & Richard L. Dykstra (1986). *A Method for Finding Projections onto the Intersection of Convex Sets in Hilbert Spaces*. Lecture Notes in Statistics 37, 28–47. DOI: https://doi.org/10.1007/978-1-4613-9940-7_3
- **[R33]** Ramon E. Moore, R. Baker Kearfott & Michael J. Cloud (2009). *Introduction to Interval Analysis*. SIAM. DOI: https://doi.org/10.1137/1.9780898717716
- **[R34]** Nikolaus Hansen & Andreas Ostermeier (2001). *Completely Derandomized Self-Adaptation in Evolution Strategies*. Evolutionary Computation 9(2), 159–195. DOI: https://doi.org/10.1162/106365601750190398
- **[R35]** Nikolaus Hansen (2016). *The CMA Evolution Strategy: A Tutorial*. arXiv:1604.00772. DOI: https://doi.org/10.48550/arXiv.1604.00772
- **[R36]** Anne Auger & Nikolaus Hansen (2005). *A Restart CMA Evolution Strategy With Increasing Population Size*. IEEE Congress on Evolutionary Computation 2005, 1769–1776. DOI: https://doi.org/10.1109/CEC.2005.1554902
- **[R37]** Ryoji Tanabe & Alex Fukunaga (2013). *Success-history based parameter adaptation for Differential Evolution*. IEEE Congress on Evolutionary Computation 2013, 71–78. DOI: https://doi.org/10.1109/CEC.2013.6557555
- **[R38]** Ryoji Tanabe & Alex S. Fukunaga (2014). *Improving the search performance of SHADE using linear population size reduction*. IEEE Congress on Evolutionary Computation 2014, 1658–1665. DOI: https://doi.org/10.1109/CEC.2014.6900380
- **[R39]** Janez Brest, Mirjam Sepesy Maučec & Borko Bošković (2017). *Single objective real-parameter optimization: Algorithm jSO*. IEEE Congress on Evolutionary Computation 2017, 1311–1318. DOI: https://doi.org/10.1109/CEC.2017.7969456
- **[R40]** Vladimir Stanovov, Shakhnaz Akhmedova & Eugene Semenkin (2022). *NL-SHADE-LBC algorithm with linear parameter adaptation bias change for CEC 2022 Numerical Optimization*. IEEE Congress on Evolutionary Computation 2022. DOI: https://doi.org/10.1109/CEC55065.2022.9870295
- **[R41]** Vladimir Stanovov & Eugene Semenkin (2024). *Success Rate-based Adaptive Differential Evolution L-SRTDE for CEC 2024 Competition*. IEEE Congress on Evolutionary Computation 2024, 1–8. DOI: https://doi.org/10.1109/CEC60901.2024.10611907
- **[R42]** Khoirul Faiq Muzakka, Sören Möller & Martin Finsterbusch (2025). *Minion: a high-performance derivative-free optimization library designed for solving complex optimization problems*. Zenodo. DOI: https://doi.org/10.5281/zenodo.14794240 ; 1.9.1 源码 https://github.com/khoirulmuzakka/Minion/tree/v1.9.1 （提交 `c3b4845c0bcbb3192facc4043c5e8c89ca795db5`）；MIT 许可 Copyright (c) 2024 Dr. Khoirul Faiq Muzakka (Forschungszentrum Jülich GmbH)
- **[R43]** Sichen Tao, Ruihan Zhao, Kaiyu Wang & Shangce Gao (2024). *An Efficient Reconstructed Differential Evolution Variant by Some of the Current State-of-the-art Strategies for Solving Single Objective Bound Constrained Problems*. arXiv:2404.16280. DOI: https://doi.org/10.48550/arXiv.2404.16280
- **[R44]** Sichen Tao, Yifei Yang, Ruihan Zhao, Kaiyu Wang, Sicheng Liu & Shangce Gao (2026). *RDEx-SOP: Exploitation-Biased Reconstructed Differential Evolution for Fixed-Budget Bound-Constrained Single-Objective Optimization*. arXiv:2603.27089. DOI: https://doi.org/10.48550/arXiv.2603.27089
- **[R45]** Sichen Tao, Yifei Yang, Ruihan Zhao, Kaiyu Wang, Sicheng Liu & Shangce Gao (2026). *RDEx-CSOP: Feasibility-Aware Reconstructed Differential Evolution with Adaptive epsilon-Constraint Ranking*. arXiv:2603.27090. DOI: https://doi.org/10.48550/arXiv.2603.27090
- **[R46]** Sichen Tao, Yifei Yang, Ruihan Zhao, Kaiyu Wang, Sicheng Liu & Shangce Gao (2026). *RDEx* 软件仓库，MIT License，固定提交 `5c5ebff304a3ad9fac0f9628310f5f4eb730ee0f`。https://github.com/SichenTao/RDEx/tree/5c5ebff304a3ad9fac0f9628310f5f4eb730ee0f
- **[R47]** Sichen Tao, Hanyu Hu, Ruihan Zhao, Qingke Zhang, Yifei Yang, Jian Wang, Masatoshi Kawai & Hiroyuki Takizawa (2026). *RDE26* 软件仓库，MIT License，固定提交 `877e68555ecbed73d05b98c57a196a3a0d1d3147`；截至核验尚无独立论文。https://github.com/SichenTao/RDE26/tree/877e68555ecbed73d05b98c57a196a3a0d1d3147
- **[R48]** Student (1908). *The Probable Error of a Mean*. Biometrika 6(1), 1–25. DOI: https://doi.org/10.1093/biomet/6.1.1
- **[R49]** Karl Pearson (1895). *Notes on regression and inheritance in the case of two parents*. Proceedings of the Royal Society of London 58, 240–242. DOI: https://doi.org/10.1098/rspl.1895.0041
- **[R50]** SciPy Developers (2026). *SciPy 1.18.1 Reference Documentation*（核对本机 SciPy 1.18.1）。https://docs.scipy.org/doc/scipy/reference/ ；具体页面包括 https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.least_squares.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.minimize.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.differential_evolution.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.dual_annealing.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.direct.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.brute.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.root.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.integrate.solve_ivp.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.integrate.solve_bvp.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.integrate.quad.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.integrate.quad_vec.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.interpolate.PchipInterpolator.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.qmc.Sobol.html 、https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.t.html 和 https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.fdtrc.html 。BSD-3-Clause 许可正文见安装包 `scipy-1.18.1.dist-info/LICENSE.txt`。
- **[R51]** NumPy Developers (2026). *NumPy 2.5.5 Documentation*. https://numpy.org/doc/2.5/reference/ ；许可说明 https://numpy.org/doc/stable/license.html 。本机包许可文件位于 `.venv/Lib/site-packages/numpy-2.5.5.dist-info/`。
- **[R52]** George B. Dantzig, Ray Fulkerson & Selmer M. Johnson (1954). *Solution of a Large-Scale Traveling-Salesman Problem*. Operations Research 2(4), 393–410. DOI: https://doi.org/10.1287/opre.2.4.393
- **[R53]** P. N. Suganthan（仓库所有者）与贡献者 (2024). *2024 IEEE CEC Numerical Optimization Competition Materials*. GitHub repository. https://github.com/P-N-Suganthan/2024-CEC （本次核对时 GitHub 元数据中无声明许可证；仅作为竞赛原始材料与传递来源核验记录，不表示该仓库授予再分发许可）。
- **[R54]** Robert Hooke & T. A. Jeeves (1961). *“Direct Search” Solution of Numerical and Statistical Problems*. Journal of the ACM 8(2), 212–229. DOI: https://doi.org/10.1145/321062.321069

## 上游许可正文

### Minion 1.9.1 MIT License

> MIT License
>
> Copyright (c) 2024 Dr. Khoirul Faiq Muzakka (Forschungszentrum Jülich GmbH)
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

### RDEx 与 RDE26 MIT License

RDEx 与 RDE26 的版权和许可正文已保存在 `docs/mathParam/spec/adaptive-notices.txt`，本次未修改该文件。其原文对应提交分别为 `5c5ebff304a3ad9fac0f9628310f5f4eb730ee0f` 与 `877e68555ecbed73d05b98c57a196a3a0d1d3147`，版权年份与作者名单以该文件为准。
