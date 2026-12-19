question "01 · 接驳车计费规则拟合"
# 答案　固定费 120 元、里程费 9 元/公里。18 公里应收 282 元，300 元报价高出 18 元。样本均价 183 元。
# 题目　某车队同一车型、同一时段的五笔订单，里程（公里）与实收（元）分别为 (2,138)、(4,156)、(7,183)、(10,210)、(12,228)。司机称没有堵车费或夜间加价，每次出车只收相同的固定费和按实际里程计算的费用。
# 要求　固定费在 0～300 元，每公里价格在 0～100 元。按每单等权、以均方根误差最小估计两个收费标准。给出五笔的均价，并判断 18 公里报价 300 元是否合理，差多少元。
# 核验　首末票据在 10 公里差上差 90 元，单位里程费为 9 元，回代首单得固定费 120 元，五条残差均为零。
# 导航　Ctrl+G 按题号或标题选题，F4 检查，F5 运行当前题。选词按 F1 看示例，在帮助里按 Ctrl+F 查找。
# 变式　题头的 question 可以换成同义词 model。下面的 tablefile 示范外部数据输入。
# 把脚本和接驳票据.csv 放在同一目录，删去原 table 行并将下一行开头的 # 去掉。
# tablefile "接驳票据.csv" range "A1:B6" name "票据"  # 用首行作列名，给该表命名
# tablefile "票据.xlsx" sheet "运费" range "A1:B6"  # 若改用同样格式的工作簿，可指定工作表
# 选行变式　仍用上面两列 distance、fare。请一次只用下面一行替换 table，先按 F4 检查，再按 F5 核对拟合与验证点。
# tablefile "接驳票据.csv" range "A1:B" detect block fitRows [1:5:2] fitWhere (distance >= 4)  # 默认在两列全空的首行停止。第 1、3、5 笔中只有第 3、5 笔满足里程条件
# tablefile "接驳票据.csv" range "A:B" fitRows [1::2]  # 未知末行时省略结束行。每两行取一点，本例用第 1、3、5 笔拟合，保留第 2、4 笔验证
# tablefile "票据.xlsx" sheet "运费" range "A1:B?" detect last fitRows source [3:6]  # 读到最后一个非空行，跳过全空行。按工作表原行号选第 3 至 6 行
# tablefile "票据.xlsx" sheet "运费" range "A:B" detect column "A" fitRows [-3:]  # 工作表绝对 A 列遇空即停。只用读入的最后三笔反演
# tablefile (distance,fare) "票据.xlsx" sheet "运费" range "A2:"  # 从 A2 自动找列，显式给出列名后首行即为数据。A2:? 与 A2: 同义
# tablefile "票据.xlsx" range "FitData"  # 也可给这两列及表头建立名为 FitData 的 Excel 结构化表或静态命名区域
# 五笔全部读入时，未选票据仍有预测，导出后可按参与标记复核。第 11 题直接演示内嵌表选行。
# saveTable "拟合与验证.csv" [view=selection_stats table=1 path="接驳车结果" onExists=number]  # 启用选行变式后可单独导出各响应的拟合和验证点数、有效预测数、原始尺度 SSE、RMSE、MAE
# input "等待补齐票据" 与 note "核验记录" 用于占位和说明页。此处只展示写法，保证整本可运行。
    given km = [2, 4, 7, 10, 12]  # 五次接驳里程，单位公里
    given fees = [138, 156, 183, 210, 228]  # 与里程逐行配对的票据金额，单位元
    real fixed in [0, 300] start 10  # 估计固定出车费，允许 0 到 300 元，从 10 元开始搜索
    real unit  in [0, 100] start 5  # 估计每公里费用，从 5 元/公里开始搜索
    fit fare = fixed + unit * distance  # 预测金额等于固定费加单位里程费乘里程
    table (distance, fare) from (km, fees)  # 由两组已知数组组成观测表，列名为 distance 和 fare
    error rmse  # 用均方根误差衡量每条票据的拟合偏差，单位元
    readout averageBill = mean (fees)  # 用原始票据均值核对样本平均金额
    readout predicted = fixed + 18 * unit  # 按同一价格规则计算 18 公里应收金额
    groupPlot (1, 2)  # 以第 1 列里程分组，绘制第 2 列金额的观测与拟合
    tune max_fe = 4000000  # 这是求值上限，提前收敛时会停止。可在算法列表中换方法比较
    tune fast_fit = 2  # 第一步从每表每响应的第 1 个有效拟合点起，每两点取一点。本题先拟合第 1、3、5 笔票据。
    tune polish = on  # 全局搜索后默认开启全量局部精修。也可用 true 或 1 表示开，off、false 或 0 表示关
    tune fast_refine = hybrid  # 明确选择默认的三阶段方式。省略算法时自动选 mpde，先抽样，再用全部五笔重评种群并继续全局搜索，最后从最佳可行解出发用同样五笔局部精修
# 显式 fast_refine 优先于 polish。删去上面的 fast_refine 行，保留 on 仍用 hybrid，改为 off 则默认用 population，全量种群搜索后结束。
# 普通全局拟合与极值问题也默认开启精修。精修与搜索共用总 FE，保留较优可行解。已达标、已证最优、没有可行解或预算用尽时跳过，局部算法不重复精修。
# 核对全部五笔的拟合结果，固定费约为 120 元，里程费约为 9 元/公里。局部精修不保证全局最优。
# 换用上面的 tablefile 变式时，fitRows 和 fitWhere 限定各阶段都能使用的票据。留作验证的票据始终不参与拟合。
# 精修变式　保留步长 2，用下列任一行替换上面的 fast_refine 行，去掉开头的 #。若未指定方式且所选算法无法传递种群，自动回退 local。
# tune fast_refine = local  # 从抽样阶段最佳可行参数出发，直接用全部五笔局部精修。没有可行候选时从原初值 10 和 5 开始
# tune fast_refine = population  # 继承实际种群和可用的自适应信息，清空旧分数与停滞计数，用全部五笔重评整群并重新排序后继续搜索
# hybrid 三步共用总 FE，第二步为第三步预留预算。未形成种群或预算不足时退回 local。第二步达到目标或没有可行解时，可能提前结束。
# 局部精修会保留已测得的较优全量解。比较不同方式时请核对全量误差和报价，参数未必逐项相同。
# 不写 fast_fit 时关闭快速拟合，步长可取 2 至 100000 的整数。注释掉 fast_fit 和已启用的 fast_refine 后，可保留 polish 试用普通拟合。
    sensitivity "SALib Morris" [  # 求解后在本段按 F9 查看各参数影响
        method = salibmorris  # 多参数轨迹筛选，按 μ* 比较影响强弱
        range = 10%  # 以本题解为中心，向上下各扰动 10%
        samples = 256  # 轨迹条数，试运行可先减到 20
        levels = 4  # 每轴网格水平数，可改为不小于 4 的偶数
        sampling = continuous  # 在连续参数域取样
        metric = mre  # 评价非零观测的相对误差，也可改用 objective
        penalty = false  # 分析时不计额外罚项
        run = manual  # 平时只反演，需要排序时再执行这一段
        plots = [ranking, sampleError]  # 参数排序与样本误差图
        seed = 23  # 固定随机种子，便于复现同一批轨迹
    ]  # 敏感性配置结束

# 交付　车队需要一份完整报告、一张可对账的明细表和一幅报价曲线。三份文件使用同一次拟合结果。
# 第一步　按 F4 查看文件清单和重名策略。按 F5 求解本题并保存三份文件，报告中可查看实际保存位置。
# 内置精编本尚未另存时，Windows 下的输出目录为 %LOCALAPPDATA%/mathParam/Examples/接驳车结果。
# 若已另存为 .mp，下面的相对目录从脚本所在文件夹算起。可改成自己的本机绝对目录，例如 path = "D:/车队/本月"。
    plotView [  # 设置本题的普通拟合图。运行后也可以把光标放在这段内按 F9 调整视图，不重新估计车费
        panel = 1  # 面板从 1 开始编号。这里选中 groupPlot 对应的第一幅图
        mode = point_line  # 票据实收金额画成离散点，按估计参数得到的计费金额连成线
        xcolumn = 1  # 横轴取 table 第 1 列 distance，表示接驳里程，单位公里
        ycolumn = 2  # 纵轴取第 2 列 fare，比较五张票据的实收金额与拟合值，单位元
        grid = true  # 打开网格线，便于从里程查到对应的车费
    ]  # 视图设置结束。应看到五个观测点都落在拟合直线上
    saveResult "接驳车计费报告.xlsx" [  # 保存本题的计算报告、参数、结果表和拟合图，可用 Excel 打开
        scope = question  # 只收录本题。若要合并本次实际运行的所有题，改为 run
        path = "接驳车结果"  # 这是保存目录，文件名写在 saveResult 后面。目录不存在时自动创建
        onExists = number  # 首次使用原名，重名时依次尝试 接驳车计费报告_1.xlsx、接驳车计费报告_2.xlsx，保留旧报告
    ]  # 打开报告核对 fixed 约为 120、unit 约为 9，18 公里的报价约为 282 元
    saveTable "逐笔核对.csv" [  # 单独导出原始票据与预测金额的逐行对照，便于交给财务核对
        view = output_fit_rows  # 每个观测点一行，查看实测值、预测值、残差和权重
        table = 1  # 从 1 开始计数，只取第一张 table。在多表题中可以指定其他表号
        path = "接驳车结果"  # 每条保存语句单独指定目录，前一条的设置不会自动传到这里
        onExists = number  # 重复运行时为 CSV 文件独立编号，不覆盖上次的对账明细
    ]  # 对照表应有五行数据，其中第 3 笔里程为 7 公里，实收和预测都约为 183 元
    savePlot "里程与车费.png" [  # 把上面 plotView 配置的拟合图保存为 PNG 图片，可插入报告
        width = 1200  # 图片宽度为 1200 像素，只影响导出图像，不改变观测点数
        height = 800  # 图片高度为 800 像素，与宽度配合得到 3 比 2 的画面
        path = "接驳车结果"  # 将图片与报告、对照表放在同一目录，方便一起交付
        onExists = number  # 同名图片自动追加序号，适合多次改变参数后比较绘图效果
    ]  # 图形保存设置结束。若需要曲线数据，可另写 savePlot "曲线.tsv" 并省略宽高
    copyPlot [what = image]  # 拟合完成后在本行按 F9 复制图像，再按 Ctrl+V 粘贴。改为 all 可复制全部点，selected 只复制框选点
# 第二步　再次按 F5 验证自动编号。若仅修改导出设置，可在相应保存语句中按 F9，复用本题已有结果。
# 重名变式　把某一行 onExists 的值改为 overwrite 可覆盖原文件，内容变化前会备份为 .bak。改为 error 或省略此项则遇重名报错。
# 以下是可选写法，保留开头的 # 就不会执行。若启用，先把目录换成自己的本机路径。
# saveResult "最新计费报告.docx" [path = "D:/车队/汇报" onExists = overwrite]  # 每次更新同一份 Word 报告，适合只需要最新文件名的场景

question "02 · 配对访谈的分组效应与权重审计"
# 答案　三组改进量依次为 -5、-3、-1 分钟，个人基线依次为 18、26、32、15、12、29 分钟，加权残差平方和为 0。
# 题目　公交部门评估三片区改线效果。每名乘客有各自的真实基线，同一片区共享一个后测减前测的变化量。记录按（片区，前测分钟，后测分钟，权重）为 (1,18,13,1)、(1,26,21,2)、(2,32,29,1)、(2,15,12,1)、(3,12,11,1)、(3,29,缺测,2)。
# 要求　基线在 0～50 分钟，变化量在 −10～10 分钟。使前后两次预测的加权平方误差和最小。第六人只缺后测，保留其前测。求六人基线、各片区变化量和误差，核对权重中大于 1 的项数、总和与均值。
# 核验　每个片区内前后测差均一致，目标在各行基线和组改进量处达到零残差。缺失后测按行内掩码排除，前测仍有效。
# 思路　row real 为每行建立个人基线，group real 按 hub 共享变化量，权重只影响目标汇总而不改变观测行号。
    given weights = [1, 2, 1, 1, 1, 2]  # 六次观察的重复次数权重，依次与数据行对应
    let heavyMask = and (weights > 1, weights <= 2)  # 标记权重大于 1 且不超过 2 的高重复记录
    let weightedReady = and ( all (weights > 0), any (weights > 1))  # 所有行权重为正且至少一行为高重复
    row real base in [0, 50] start 20  # 每名受访者一个独立基线等待时间，单位分钟
    group real shift in [-10, 10] start -2 by hub  # 每个片区共享一个改进变化量，单位分钟
    fit before = base weight w  # 改进前等待时间等于个人基线，并按权重 w 汇总
    fit after = base + shift weight w  # 改进后等待时间等于个人基线加所在片区变化量
    loss sse  # 用加权残差平方和作为联合拟合目标
    missing mask_response  # 仅屏蔽空白响应格，保留同一行仍有效的另一响应
# 分响应变式　把下面三行开头的 # 去掉，替换原表头，保留六条数据和末尾的 ]。
# table (sample, before, after, hub, w) source "访谈记录" rows [2, 3, 5, 6, 8, 9]  # 保留原始行号以便追溯访谈记录
#     fitRows [before=[1:6] after=[1:5]]  # 按数据行号取六人的前测和前五人的后测，含两端
#     fitWhere [before=(w > 0) after=(hub >= 1 and hub <= 3)] [  # 前测还须权重为正，后测须属于片区 1 至 3。各响应分别与上行取交集
    table (sample, before, after, hub, w) source "访谈记录" rows [2, 3, 5, 6, 8, 9] [  # 标记数据来源和原始行号，观测值仍内嵌在此表
        1, 18, 13, 1, 1  # 片区 1 的前后差为 -5 分钟，权重 1
        2, 26, 21, 1, 2  # 片区 1 的前后差仍为 -5 分钟，权重 2
        3, 32, 29, 2, 1  # 片区 2 的前后差为 -3 分钟，权重 1
        4, 15, 12, 2, 1  # 片区 2 的前后差仍为 -3 分钟，权重 1
        5, 12, 11, 3, 1  # 片区 3 的前后差为 -1 分钟，权重 1
        6, 29,   , 3, 2  # 片区 3 后测缺失，前测仍参与拟合
    ]  # 结束六行配对观测表
    groupPlot (1, 2, 3)  # 以样本号为分组列，同图显示改进前、改进后两列
    readout averageWeight = average (weights)  # 计算全部记录的算术平均权重
    readout weightCount = count (weights)  # 统计参与权重审计的记录总数
    readout heavyCount = countif (heavyMask)  # 统计权重严格大于 1 的行数
    readout heavySum = sumif (heavyMask, weights)  # 只累计高重复行的权重
    readout heavyAverage = averageif (heavyMask, weights)  # 对高重复行单独求平均权重
    readout weightSpan = max (weights) - min (weights)  # 计算权重的最大最小极差
    readout qualityFlag = if (weightedReady, 1, 0)  # 满足正权重与高重复两个条件时记 1
    readout reviewFlag = if ( or ( max (weights) > 2, not ( all (weights >= 1))), 1, 0)  # 检查异常极值或非正权重以决定复核
    tune max_fe = 4000000  # 显式提供充足预算，容纳多行基线与分组参数联合拟合

question "03 · 混合整数发电机调度"
# 答案　启用 1、2 号机组并产出 6、5 单位，电网购电 1 单位，最大净收益 63。
# 题目　园区下个时段必须恰好满足 12 单位负荷，禁止外售或弃电，至少开两台机组。每台只能停机或以整数出力运行。三台机组的（最小出力，最大出力，单位边际收益，开机费）为 (2,6,9,12)、(2,5,7,8)、(1,4,5,13)。
# 要求　外购电价为每单位 6，最多购 3 个整数单位。净收益等于发电边际收益减开机费和购电费。给出开机组合、各台发电量、购电量、最大净收益及自发电量占全部装机容量的比例。
# 核验　枚举三台启停、整数产量与有限购电量，唯一最优为启用 1、2 号，6+5+1=12，净收益 54+35-6-12-8=63。
# 思路　binary 控制启停，whole 表示非负整数产量，integer 表示可正可负但约束为非负的电网交换量，线性模型交给 milp。
    given margin as [9, 7, 5]  # 三台机组每单位的边际收益，单位万元
    given cap as [6, 5, 4]  # 三台机组的最大整数产量，单位兆瓦时
    given fixedCost as [12, 8, 13]  # 三台机组启用后的固定费用，单位万元
    given minRun as [2, 2, 1]  # 机组启用后必须达到的最小整数产量
    binary open[1..3]  # 三台机组是否启用的 0-1 决策变量
    whole gen[1..3] in [0, 6]  # 三台机组的非负整数产量，单位兆瓦时
    integer trade in [-2, 3]  # 带符号整数电网交换量，正数表示购电，单位兆瓦时
    maximize sumproduct (margin, gen) - 6 * trade - sumproduct (fixedCost, open)  # 最大化边际收益减购电成本与固定费用
    require gen[j] <= cap[j] * open[j] for j in 1..3  # 每台机组只有启用时才能生产且不超过容量
    require gen[j] >= minRun[j] * open[j] each j in 1..3  # 已启用机组必须达到各自的最小运行产量
    require total (gen) + trade = 12  # 机组总产量加电网购电必须恰好满足 12 单位需求
    require trade >= 0  # 本题只允许从电网购电，不允许向电网反送
    require sum (open) >= 2  # 调度规则要求至少同时启用两台机组
    using milp  # 线性目标与全部约束构成混合整数线性规划，由精确后端求解
    readout utilization = total (gen) / total (cap)  # 计算已启用机组产量占总装机容量的比例
    readout gridPurchase = trade  # 读出最优方案向电网购买的整数电量
    tune max_fe = 4000000  # 显式提供充足预算并保留候选回代核验额度

question "04 · 分级派工与定点闭环巡检"
# 答案　三点服务等级依次为 1、1、2，巡检路线为 1、2、3，最小综合成本为 24。
# 题目　三个采样点各派一个团队，现有一级两队、二级一队，无三级队可用。各点按一、二、三级服务的成本分别为 (8,5,6)、(4,9,2)、(7,3,5)。
# 要求　另有一辆车从 1 号点出发，恰好访问其他两点各一次后返回。按出发点为行的有向路费矩阵为 [[0,2,5],[7,0,3],[4,6,0]]。联合最小化服务费与往返路费。给出各点等级、巡检顺序和最小总成本。
# 核验　枚举 3^3 种等级和 6 种路线，结合多重集与起点条件后唯一最优为等级 [1,1,2]、路线 [1,2,3]，服务费 15、路程费 9。
# 思路　choice 表示有限等级候选，permutation 表示三站全排列，pick 按一维成本表查价，lattice 完整枚举离散组合。
    given service as [8, 5, 6, 4, 9, 2, 7, 3, 5]  # 三站配置一至三级服务的成本表，按站点优先展平
    given arc as [0, 2, 5, 7, 0, 3, 4, 6, 0]  # 三站有向闭环成本表，按起点行优先展平
    choice level[1..3] in [1, 2, 3]  # 三个站点各自选择一至三级服务团队
    permutation route of [1, 2, 3]  # 三站巡检顺序的完整排列
    let nxt = pick (route, [2, 3, 1])  # 将路线右移一位得到每个位置的下一站并闭合为环
    minimize sum ( pick (service, 3 * (i - 1) + level[i]) for i in 1..3) + total ( pick (arc, 3 * (route - 1) + nxt))  # 最小化服务成本与闭环路程成本之和
    require same_bag (level, [1, 1, 2])  # 服务等级多重集必须恰为两个一级与一个二级
    require distinct (route)  # 显式复核路线各位置互不重复，确保每站只访问一次
    require route[1] = 1  # 固定从 1 号站出发，消除闭环旋转造成的等价路线
    using lattice  # 对有限离散候选组合执行完整枚举求解
    tune max_fe = 4000000  # 显式给出充足预算，覆盖全部离散组合及回代核验

question "05 · 分层补货的舍入与情景扫描"
# 答案　需求 4.2、5.0、5.8 时，最优 (x,y) 依次为 (2.3,1.9)、(2.7,2.3)、(3.1,2.7)，目标依次为 0.0232、0.5032、1.6232。
# 题目　某仓库为两个网点订货，偏好量分别为 2.16 与 1.84 吨，均按 0.1 吨整批下单。每处可订 0～6 吨，总库容 5.8 吨。供应商把候选数向下取到批量网格后再验算。
# 要求　最低供货要求有 4.2、5.0、5.8 吨三种情景。对每种情景分别求使两处与各自偏好量的偏差平方和最小的方案。核对总量，并比较向上、向下、就近和向零取整。
# 核验　在 0.1 网格上逐点枚举并筛选 4.2、5.0、5.8 三个情景，所列三点分别达到唯一最小偏差平方和。
# 思路　批量元数据给出上下界、初值与小数位，floor 先把原始候选向下量化，param require 在目标评估前筛掉和超限的参数。
    paramNames          as [x   , y   ]  # 批量声明两个补货量参数，输出顺序与名单一致
    real paramUpper     as [   6,    6]  # 两个补货量的上界均为 6，单位吨
    real paramLower     as [   0,    0]  # 两个补货量的下界均为 0，单位吨
    real paramStart     as [1.31, 2.27]  # 原始初值不在网格点上，用来体现先量化再搜索
    whole paramDecimals as [   1,    1]  # 两个参数各保留一位小数，形成 0.1 吨网格
    tune rounding = floor  # 候选按十进制向左下网格量化，再夹紧到参数边界
    param require x + y <= 5.8  # 参数域硬约束，先于目标函数筛掉总和超限的候选
    sweep s in [4.2, 5.0, 5.8]  # 对三个需求下限依次运行独立优化
    minimize (x - 2.16) ^ 2 + (y - 1.84) ^ 2  # 最小化两补货量相对各自偏好中心的平方偏差
    require x + y >= s  # 问题约束，总补货量必须覆盖当前情景需求
    readout totalUse = x + y  # 读出当前情景的最优补货总量
    readout ceilUse = ceil (x + y)  # 给出补货总量向上取整的整吨数
    readout floorUse = floor (x + y)  # 给出补货总量向下取整的整吨数
    readout roundUse = round (x + y)  # 给出补货总量四舍五入后的整吨数
    readout truncUse = trunc (x + y)  # 给出补货总量向零截断后的整吨数
    using mpde  # 用域感知自适应搜索处理量化网格与线性约束
    tune seed = 19  # 固定随机流，便于复现三个情景的搜索结果
    tune min_delta = 0  # 任意严格改善均有效
    tune patience = 100  # 显式 N=100，连续 101 轮无严格改善才触发停止
    tune target = 1e-12  # 仅作非负平方目标的通用近零容差，并非本题答案，也不把达到阈值视为全局最优证明
    tune max_fe = 4000000  # 为三个情景显式保留充足的总求值预算

question "06 · 网格产量的凹收益分配"
# 答案　两个产量分别为 x=3.0、y=2.5，最大净收益 26.25，差值 x-y=0.5。
# 题目　两个渠道生产 x、y 批产品，单渠道上限均为 5 批，允许停产，最小生产单位为 0.1 批。两个渠道共享产能 5.5 批。利润分别为 8x−x² 与 7y−y²。
# 要求　将试算产量就近量化到网格后判断可行性。求利润之和最大的排产方案，报告总利润、两个产量及其差值，并说明共享产能是否用完。
# 核验　连续无约束最优为 (4,3.5)，和约束起作用的连续最优为 (3,2.5)，恰在 0.1 网格上且为唯一最优。
# 思路　paramInitial 给批量参数初值，round 模式四舍五入到网格，adaptive 搜索在参数约束内比较离散收益。
    paramNames          as [x  , y  ]  # 批量声明两个产量参数，输出顺序固定为 x、y
    real paramUpper     as [  5,   5]  # 两个产量的上界均为 5，单位吨
    real paramLower     as [  0,   0]  # 两个产量的下界均为 0，单位吨
    real paramInitial   as [1.3, 1.7]  # 兼容初值元数据，两个原始初值均不为最优解
    whole paramDecimals as [  1,   1]  # 两个参数各保留一位小数，形成 0.1 吨网格
    tune rounding = round  # 候选四舍五入到最近十进制网格点，并保留隐藏的精确网格值
    param require x + y <= 5.5  # 参数域硬约束，总产量不得超过 5.5 吨
    maximize 8 * x - x ^ 2 + 7 * y - y ^ 2  # 最大化两条凹收益曲线之和
    readout mix = x - y  # 读出两个最优产量之差，便于核对约束作用后的分配
    readout channelGap = abs (x - y)  # 取绝对差表示两条产量之间的无向差距
    using mpde  # 用域感知自适应搜索比较量化网格内的收益
    tune seed = 23  # 固定随机流，保证网格搜索可复现
    tune patience = 100  # 显式 N=100，连续 101 轮无严格改善才触发停止
    tune max_fe = 4000000  # 显式提供充足预算，覆盖量化候选与回代核验

question "07 · 三类非线性方程的网格求根"
# 答案　x=1.00、y=4、z=π/2，三个方程右端分别达到 1、6、0，右侧角为 90 度。
# 题目　三台仪表各有一个未知标定量。第一台满足 ln(x)+x=1，0.1≤x≤3，读数向零截断到百分位。第二台满足 √y+y=6，0.1≤y≤9。第三台满足 cos(z)=0，0≤z≤3.2 弧度。
# 要求　同时求三台仪表的标定量，将第三个量换算成度数，分别将三解代回方程核对。用 rootof 在区间 [0,3.2] 独立求第三式的零点，并与联立求解比较。
# 核验　log(1)+1=1、sqrt(4)+4=6、cos(π/2)=0。三个函数在各区间内单调或本区间仅一根，量化后的 x=1.00 恰落在网格上。
# 思路　search 只给初值探测区间，不替代硬边界。trunc 将 x 向零量化到百分位，adaptive 以方程残差平方和找根。
    real x in [0.1, 3] search [0.4, 0.9] start 0.6 decimals 2  # 第一个未知量，硬区间为 0.1 到 3，按百分位截断量化
    real y in [0.1, 9] search [1.5, 3.0] start 2  # 第二个未知量，硬区间为 0.1 到 9
    real z in [0, 3.2] search [0.7, 1.3] start 1  # 第三个未知量，硬区间覆盖余弦的一个零点
    tune rounding = trunc  # 对带小数位的候选执行向零截断量化
    solve log (x) + x = 1  # 第一方程，在给定区间有唯一实根 x=1
    solve sqrt (y) + y = 6  # 第二方程，在给定区间有唯一实根 y=4
    solve cos (z) = 0  # 第三方程，在给定区间有唯一实根 z=π/2
    tune eq_atol = 1e-12  # 等式绝对容差
    tune eq_rtol = 1e-10  # 等式相对容差
    readout cosineRoot = rootof ( cos (angle), angle in 0..3.2)  # 余弦方程的独立区间求根核验
    readout rightAngle = z * 180 / pi  # 把弧度根换算成正东参考角，单位度
    readout equation1 = log (x) + x  # 回代第一方程左侧，应与右侧 1 一致
    readout equation2 = sqrt (y) + y  # 回代第二方程左侧，应与右侧 6 一致
    readout equation3 = cos (z)  # 回代第三方程左侧，应接近 0
    using mpde  # 用量化感知的自适应搜索最小化三方程联合残差
    tune patience = 100  # 显式 N=100，连续 101 轮无严格改善才触发停止
    tune max_fe = 4000000  # 显式提供充足预算，容纳非线性残差与网格搜索
    historyPlot "目标值随代数变化" [  # 查看 MPDE 搜索是否趋于稳定
        x = generation  # 可改为 fe，按真实求值次数排列
        y = bestObjective  # 记录每一代找到的最优目标值
    ]  # 优化过程图结束

question "08 · 示踪剂隐式速率反演"
# 答案　进料强度 supply=5，观测浓度由 0 线性增至 9.270510，2.5 小时读数为 7.725425 mmol/L。
# 题目　示踪剂进入混合池，初始浓度为零，未知恒定供给强度 S 在 2～8 之间。瞬时增长率 v=dc/dt 受反馈限制，满足 v=S·(1−(v/S)²)，取非负速率分支。
# 要求　每半小时测一次，0～3 小时浓度依次为 0、1.545084971875、3.09016994375、4.635254915625、6.1803398875、7.725424859375、9.27050983125 mmol/L。用 0.25 小时步长积分，最小化浓度均方误差，求 S 和 2.5 小时的浓度。
# 核验　令无量纲 r=c'/supply，则 r=1-r^2 的正根为 (√5-1)/2≈0.618034，故 c(t)=r*supply*t，两端与全部观测一致。
# 思路　initial 给出显式初值，flow 以 rateof 把变化率嵌入右端，observe 将轨迹与表格配对，max_rhs 单独限制右端计算量。
    real supply in [2, 8] start 3.5  # 待反演的进料强度，单位 mmol/(L·h)，初值不取答案
    timeline t = 0..3 step 0.25  # 三小时观察窗，轨迹报告步长四分之一小时
    flow c ' = supply * (1 - ( rateof (c) / supply) ^ 2)  # 浓度变化率受自身相对速率平方反馈
    initial c (0) = 0  # 槽内初始浓度为零
    observe c  # 将计算浓度轨迹与下表时间、浓度列逐点比较
    loss mse  # 用浓度残差平方的均值反演进料强度
    table (t, c) [  # 时间与示踪剂浓度观测，浓度单位 mmol/L
          0,              0  # 初始时刻浓度为零
        0.5, 1.545084971875  # 半小时观测点
          1,  3.09016994375  # 一小时观测点
        1.5, 4.635254915625  # 一个半小时观测点
          2,   6.1803398875  # 两小时观测点
        2.5, 7.725424859375  # 两小时半观测点
          3,  9.27050983125  # 三小时末观测点
    ]  # 结束七行时程观测表
    readout c25 = sample_at (c, 2.5)  # 从已记录轨迹插值读出 2.5 小时浓度
    tune max_fe = 4000000  # 显式提供充足参数评估预算
    tune max_rhs = 200000  # 单题最多允许二十万次常微分方程右端计算

question "09 · 雪载电缆边值反演"
# 答案　负荷张力比 w=0.75，跨中位移为 1.5 米，三处观测残差接近零。
# 题目　长 4 米的电缆两端等高固定，向下位移为正。均匀雪载作用下的小挠度模型为 y''(x)=−w，未知等效载荷 w 在 0～2 之间，y(0)=y(4)=0。
# 要求　在距左端 1、2、3 米处测得位移 1.125、1.500、1.125 米。以 0.25 米步长求边值解，最小化三点位移的平方误差和。估计 w 并给出跨中挠度。
# 核验　两端边界给 y(x)=w*x*(4-x)/2，代入 x=2 得 y(2)=2w，故 w=0.75，再代回 x=1、2、3 得 1.125、1.5、1.125。
# 思路　boundary 为二阶方程提供两端约束，observe 用同一张表评价解，sample_at 在精确节点上读取跨中位移。
    real w in [0, 2] start 0.3  # 待反演的负荷张力比，单位每米，初值不取答案
    timeline x = 0..4 step 0.25  # 四米跨长，报告步长四分之一米
    flow y ' ' = -w  # 小挠度电缆的二阶控制方程
    boundary y (0) = 0  # 左端支座位移为零
    boundary y (4) = 0  # 右端支座位移为零
    observe y  # 将边值解与下表跨内位移观测配对
    loss sse  # 用位移残差平方和反演负荷比
    table (x, y) [  # 跨内位置与实测位移，位置单位米、位移单位米
        1, 1.125  # 距左端一米处位移观测
        2,   1.5  # 跨中位移观测
        3, 1.125  # 距左端三米处位移观测
    ]  # 结束三行位移观测表
    readout mid = sample_at (y, 2)  # 直接从边值轨迹读出跨中位移
    tune max_fe = 4000000  # 显式提供充足预算，覆盖边值求解与参数反演

question "10 · 监测站工程核算与风险摘要"
# 答案　按 show 顺序，前四项为弧长 104.219061 米、垂度 12.762597 米、竖向张力占比 0.462117、倾角 27.523808 度。
# 第 5 至 9 项　覆盖 53.021812 米，流量 2.948087 立方米/秒，方位 33.690068 度，距离 6.897576 公里，夹角余弦 −0.086630。
# 第 10 至 14 项　到达率增速 60 人/小时²，客流 1316.666667 人，需 38 个等候位。两种折现算法均得 3066.699903 兆瓦时。
# 第 15 至 20 项　pH 为 7，票价 20.83 元，毛利 8831.75986 元，期望支出 1.276174 万元，可靠度 0.976993，流量差为 6 百立方米。
# 题目　山区监测站规划需提交 20 项指标。① 等高索道跨度和悬链线参数均为 100 米，求索长、垂度、端部双曲正切指标和端部倾角。② 80 米高相机与竖直方向夹角为 10°～40°，求地面覆盖宽度。③ 半径 2 米圆管水深 1 米，均速 1.2 米/秒，求流量。
# 要求　④ 两站在 (0,0)、(8,1)，目标方向分别为 (6,4)、(−4,5)，求交点相对原点的方位、距离及两方向夹角余弦。⑤ 0～5 小时到达率为 180+100t−20t²，闸机每小时处理 280 人，初始无人等待。求第 1 小时末增速、五小时总客流和向上取整的最大等候人数。
# 要求　⑥ 年发电率为 1000/(1+t/10)，按连续利率 5% 折现 4 年，用积分和指数积分分别核算。氢离子浓度为 10⁻⁷ mol/L，求 pH。⑦ 票价 p 元时日客流为 1000/(1+exp((p−24)/4))，每客成本 8 元，求精确到分的最优票价与日毛利。
# 要求　⑧ 标准正态指标超过 1.25 时发生暴雨。条件损失服从形状 2.5、尺度 10 的 Gamma 分布，求超过 18 的期望超额乘暴雨概率与季节系数 1+0.5sin(π/6)。⑨ 独立并联两路中各元件串联，可靠度分别为 (0.96,0.94,0.92) 与 (0.91,0.95)。求系统可靠度，再求三天两路流量 (2,4)、(3,5)、(4,6) 第二列总量减第一列总量。
# 核验　各子式均可由解析式或标准特殊函数独立复算。最终 show 只汇总关键读数，所有中间定义均参与对应物理量或校验量计算。
# 思路　本题集中展示无优化题的直接计算与高阶函数：三角函数、双曲函数、复平面、微积分、特殊函数和矩阵归约各司其职。
    given span = 100  # 悬链线两支点水平跨距，单位米
    given a = 100  # 悬链线水平拉力与单位弧重之比，单位米
    let u = span / (2 * a)  # 端部相对跨中的无量纲位置
    let cable = 2 * a * sinh (u)  # 对称悬链线总弧长，单位米
    let sag = a * ( cosh (u) - 1)  # 支点相对跨中最低点的垂度，单位米
    let catenarySlope = tanh (u)  # 端部竖向张力占总张力的比例
    let catenaryAngle = atan ( sinh (u)) * 180 / pi  # 端部切线与水平线的夹角，单位度
    let cameraNear = 80 * tan (10 * pi / 180)  # 相机高 80 米、视场下缘 10 度时的近端投影
    let cameraFar = 80 * tan (40 * pi / 180)  # 视场上缘 40 度时的远端投影
    let cameraWidth = cameraFar - cameraNear  # 单幅相机在水平堤面上的覆盖长度，单位米
    given radius = 2  # 圆管内半径，单位米
    given depth = 1  # 圆管内水深，单位米
    given speed = 1.2  # 断面平均流速，单位米每秒
    let ratio = (radius - depth) / radius  # 圆心到水面的有向距离除以半径，无量纲
    let halfAngle = acos (ratio)  # 水下圆弧半角，单位弧度
    let chord = 2 * radius * cos ( asin (ratio))  # 水面弦宽，单位米
    let wetArea = radius ^ 2 * halfAngle - chord * (radius - depth) / 2  # 水下弓形过水面积，单位平方米
    let pipeFlow = speed * wetArea  # 圆管体积流量，单位立方米每秒
    let stationA = pair (0, 0)  # 站 A 在复平面上的坐标，单位公里
    let stationB = pair (8, 1)  # 站 B 在复平面上的坐标，单位公里
    let rayA = pair (6, 4)  # 站 A 测得的方向向量，单位公里
    let rayB = pair (-4, 5)  # 站 B 测得的方向向量，单位公里
    let crossDen = impart ( conj (rayA) * rayB)  # 两条方位向量的复叉积分母，单位平方公里
    let crossNum = impart ( conj (stationB - stationA) * rayB)  # 站间向量与 B 方向的复叉积分子，单位平方公里
    let rayScale = crossNum / crossDen  # 从站 A 沿 rayA 前进的比例参数，无量纲
    let targetZ = stationA + rayScale * rayA  # 两条方位射线的复平面交点，单位公里
    let targetX = repart (targetZ)  # 交点横坐标，单位公里
    let targetY = impart (targetZ)  # 交点纵坐标，单位公里
    let targetRange = sqrt ( dot ([targetX, targetY], [targetX, targetY]))  # 目标到站 A 的欧氏距离，单位公里
    let bearing = (180 / pi) * atan2 (targetY, targetX)  # 目标相对站 A 正东方向的方位角，单位度
    let rayAlignment = dot ([6, 4], [-4, 5]) / ( norm ([6, 4]) * norm ([-4, 5]))  # 两条方位向量夹角的余弦
    let growth = derivative (180 + 100 * t - 20 * t ^ 2, t) at t = 1  # 到达率在 1 小时处的瞬时增速
    let visits = integral (180 + 100 * t - 20 * t ^ 2, t in 0..5)  # 前五小时累计到场人数
    let peakStart = 2.5 - sqrt (1.25)  # 到达率首次超过 280 人每小时的时刻
    let peakEnd = 2.5 + sqrt (1.25)  # 到达率回落到 280 人每小时的时刻
    let queue = integral (-100 + 100 * t - 20 * t ^ 2, t in peakStart..peakEnd)  # 闸机前最大积压人数
    let discount = integral (1000 * exp (-0.05 * t) / (1 + t / 10), t in 0..4)  # 四年连续折现等效发电量，单位兆瓦时
    let discountClosed = 10000 * exp (0.5) * ( expi (-0.7) - expi (-0.5))  # 用指数积分函数复算同一折现积分
    let ph = - log10 (1e-7)  # 氢离子浓度 1e-7 mol/L 对应的中性水 pH
    let continuousPrice = 12 + 4 * repart ( lambertw ( exp (3)))  # 连续票价的 Lambert W 解析最优解，单位元
    let ticket = floor (100 * continuousPrice) / 100  # 向下取整到相邻整分票价，单位元
    let highTicket = ticket + 0.01  # 相邻高一档的整分票价，单位元
    let lowProfit = (ticket - 8) * 1000 / (1 + exp ((ticket - 24) / 4))  # 低档整分票价对应日毛利，单位元
    let highProfit = (highTicket - 8) * 1000 / (1 + exp ((highTicket - 24) / 4))  # 高档整分票价对应日毛利，单位元
    let bestProfit = max (lowProfit, highProfit)  # 两档整分票价中的最大日毛利，单位元
    given shape = 2.5  # 暴雨损失的 Gamma 分布形状参数，无量纲
    given theta = 10  # 暴雨损失的 Gamma 分布尺度参数，单位万元
    given excessLine = 18  # 单次事件免赔额，单位万元
    let pRain = (1 - erf (1.25 / sqrt (2))) / 2  # 标准正态在 1.25 以上的上尾暴雨概率
    let meanLoss = theta * gamma (shape + 1) / gamma (shape)  # Gamma 单次事件平均损失，单位万元
    let q0 = gammaincc (shape, excessLine / theta)  # 损失超过免赔额的概率
    let q1 = gammaincc (shape + 1, excessLine / theta)  # 一阶截断矩所需的正则上尾值
    let excess = meanLoss * q1 - excessLine * q0  # 免赔额以上的单次期望损失，单位万元
    let seasonal = 1 + 0.5 * sin (pi / 6)  # 月度洪峰调增系数，无量纲
    let risk = pRain * excess * seasonal  # 调增后的年度期望应急成本，单位万元
    let branchA = product ([0.96, 0.94, 0.92])  # A 支路三台串联设备的可靠度
    let branchB = product ([0.91, 0.95])  # B 支路两台串联设备的可靠度
    let reliability = 1 - (1 - branchA) * (1 - branchB)  # 两条支路并联后的系统可靠度
    given daily = [[2, 4], [3, 5], [4, 6]]  # 三天的两项流量记录矩阵，单位百立方米
    let columnTotals = transpose (daily) @ [1, 1, 1]  # 转置后矩阵乘全一列，求两天各自的累计流量
    let flowGap = pick (columnTotals, 2) - pick (columnTotals, 1)  # 两项监测总量的差值，单位百立方米
show [cable, sag, catenarySlope, catenaryAngle,  # 第 1 至 4 项，索道几何和张力
    cameraWidth, pipeFlow, bearing, targetRange, rayAlignment,  # 第 5 至 9 项，测绘与排水
    growth, visits, ceil (queue), discount, discountClosed,  # 第 10 至 14 项，客流与折现
      ph, ticket, bestProfit, risk, reliability, flowGap]  # 第 15 至 20 项，定价、风险与监测
    tune max_fe = 100000  # 显式给出充足预算，直接计算不依赖优化迭代
    tune max_analysis = 20000  # 为求导和多重数值积分显式保留分析次数上限

question "11 · 冷库电表漂移与分档结算"
# 答案　增益 1.05、零点 2 kWh、日漂移 -0.2 kWh/天。第 10 天 80 示值应计 84 kWh，分档结算 17 份、余 4 kWh。
# 题目　冷库以 E=aM+b+dt 校正旧电表，M 为示值，t 为天数。记录（示值，天数，标准电量）为 (0,0,2)、(40,0,44)、(40,5,43)、(60,6,缺失)、(80,8,84.4)。
# 要求　剔除缺失记录，用截至第 5 天的三条记录按最小二乘法求增益、零点与日漂移。用第 8 天的记录验证。第 10 天示值 80 kWh，计算应计电量、与示值之差、每份 5 kWh 的向上取整份数及余量。若应计量较高，再追加差额作为储备，否则按示值结算。
# 核验　第 0 天两点得斜率 42/40=1.05 与截距 2，第 5 天复测得漂移 -0.2。第 8 天未参与拟合，预测 1.05×80+2−0.2×8=84.4 kWh，与实测一致。
# 思路　toolbox 显式登记内置标定公式，drift_reading 展开为线性漂移模型，missing drop_row 舍弃通信中断行，再用读数函数完成结算。
    toolbox calibration (1)  # 仅在本题启用版本 1 的内置标定工具箱
    real gain, zero, drift  # 按增益、零点、每日漂移顺序声明三个待估参数
    missing drop_row  # 标准电量缺失的整行记录不参与拟合
    fit energy = drift_reading (meter, day, gain, zero, drift)  # 标准电量等于增益乘示值加零点与累计漂移
# 选行　列依次是电表示值、经过天数和标准电量。fitRows [1:] 从第一条数据取到末条，fitWhere 再按天数筛选。
    table (meter, day, energy) fitRows [1:] fitWhere (day <= 5) [  # 行号和条件取交集，只用前 3 条估计参数。第 8 天仍按原表顺序保留预测，用于验证
         0, 0,    2  # 零示值与零天的空载基准
        40, 0,   44  # 与空载点共同确定增益
        40, 5,   43  # 同一示值复测以辨识时间漂移
        60, 6,  # 标准表通信中断，整行剔除
        80, 8, 84.4  # 高负载独立复测点，保留预测，在结果表和图中与拟合点区分
    ]  # 结束五行电表校准表
# 运行后在结果表看 selection_stats。energy 拟合 3 点、验证 1 点，通信中断行不计入这两组。两组有效预测数分别为 3、1，SSE、RMSE、MAE 都应接近零。
# saveTable "电表校准.csv" [view=selection_stats table=1 onExists=number]  # 另存脚本后，可取消此行注释，在脚本目录导出分组统计
    let billValue = gain * 80 + zero + drift * 10  # 计算第 10 天示值 80 对应的应计电量
    let gapValue = billValue - 80  # 计算应计电量高于示值的差额
    readout bill = billValue  # 读出应计电量
    readout gap = gapValue  # 读出应计电量与示值的差额
    readout packs = ceil (billValue / 5)  # 按每份 5 kWh 向上取整得到结算份数
    readout remainder = mod (billValue, 5)  # 计算分档结算后不足一份的剩余电量
    readout direction = sign (gapValue)  # 用符号判断应计电量高于、等于或低于示值
    readout reserve = max (billValue - 80, 0)  # 只保留正向差额作为追加备付电量
    readout review = iflt (gapValue, 0, 0, 1)  # 差额非负时标记需确认，否则记零
    readout finalBill = if (gapValue > 0, billValue + gapValue, 80)  # 含备用额度的计划量为 88 kWh，实际应计电量仍为 84
    chain trf (1000000, 17), trf_scaled (3000000, 23)  # 先拟合，再用前一阶段的最佳参数作尺度精修
    tune max_fe = 4000000  # 两阶段共享上限。体验本题时让工具栏算法保持自动

question "12 · 双站充电曲线的线性对齐"
# 答案　共同充电效率为 0.9，南站和北站三小时末电量分别为 12.8、15.8 kWh，两表观测残差为零。
# 题目　南北站电池初始电量分别为 2、5 kWh。前三个小时各输入 4、6、2 kWh，两站共用未知充电效率 η∈[0.5,1]，小时内输入功率恒定，忽略自放电。
# 要求　南站（小时，电量）为 (0.5,3.8)、(1.5,8.3)、(2.5,11.9)，北站为 (0.75,7.7)、(1.25,9.95)、(3,15.8)。按整点递推后线性插值。按各站观测标准差缩放残差，联合估计 η，预测两站 3 小时末电量。
# 核验　南站 1.5 小时增量为 6.3 kWh 除以 7 kWh 输入得 0.9。北站 3 小时总输入 12 kWh，起点 5 kWh，终点 15.8 kWh。
# 思路　predict python 只返回固定网格，align hour linear 在观测时刻线性取样，with 为每张表传不同初始工况，slotPlot 叠画两表。
    real eta in [0.5, 1] start 0.7  # 两站共用的单次充电效率，初值不取答案
    predict python charge  # 登记内嵌 Python 预测入口 charge，每张绑定表调用一次
```
import mp  # 读取当前候选效率、工况元数据与网格返回接口
def charge():  # 只生成每小时整点的电量节点，不在 Python 内插值
    values = [mp.meta["base"]]  # 首节点取当前表 with 传入的初始电量
    for amount in (4, 6, 2):  # 三小时逐时输入电量依次为 4、6、2 kWh
        values.append(values[-1] + mp.eta*amount)  # 下一节点等于当前电量加效率乘输入
    return mp.grid(0, 1, energy=values)  # 返回零起点、一小时步长的整点预测网格
```
    fit energy = charge () align hour linear  # 按观测时刻对整点电量做线性插值并拟合共同效率
    loss std_sse  # 各站先按电量标准差缩放，再叠加残差平方
    table "South" (hour, energy) with (base = 2) [  # 南站初始电量为 2 kWh
        0.5,  3.8  # 首小时中点的半程电量
        1.5,  8.3  # 第二小时中点观测
        2.5, 11.9  # 第三小时中点观测
    ]  # 结束南站观测表
    table "North" (hour, energy) with (base = 5) [  # 北站初始电量为 5 kWh
        0.75,  7.7  # 首小时四分之三处观测
        1.25, 9.95  # 第二小时四分之一处观测
           3, 15.8  # 三小时末完整周期观测
    ]  # 结束北站观测表
    readout south = 2 + 12 * eta  # 补算南站三小时末电量
    readout north = 5 + 12 * eta  # 补算北站三小时末电量
    slotPlot (1, 2)  # 将南站与北站两条曲线叠放在同一幅图比较
    tune max_fe = 4000000  # 显式提供充足预算，覆盖 Python 候选评估与拟合
    style "观测与预测" [  # 多幅图可共用同一组样式
        colors = ["#0B628F", "#D56D31"]  # 两条曲线的配色
        observed = dotted  # 用点线连接观测点
        predicted = solid  # 预测曲线用实线
    ]  # 样式结束
    chart "南站充电曲线" [  # 按 F9 可在求解后单独更新图面
        style = "观测与预测"  # 复用上面的颜色和线型
        series observed("South", hour, energy)  # 原始观测值
        series predicted("South", hour, energy)  # 在相同横轴上绘制预测曲线
    ]  # 组合图结束
    curveReport "逐曲线评价" [  # 对照相对误差和相关性
        metrics = [mre, r]  # MRE 跳过零观测，R 用于看线性相关程度
        include = all  # 包括题内所有可用曲线
    ]  # 评价结束

question "13 · 客流累计曲线的保形对齐"
# 答案　客流放大倍数约为 2，三小时末累计客流为 1400 人，三处半点观测与保形插值一致。
# 题目　试运行时 0、1、2、3 小时累计上车量为 0、4、6、7 百人。正式运行保持相同增长形状，所有节点乘同一个未知比例，范围为 0.2～4。
# 要求　正式运行第 0.5、1.5、2.5 小时观测为 4.583333333333、10.333333333333、13.208333333333 百人。用保形分段三次插值与观测对齐，以极差归一化平方误差求比例和 3 小时末人数。
# 核验　保形三次插值的半点值为 4.583333、10.333333、13.208333 百人，均为基线相应值的两倍，故比例唯一为 2。
# 思路　Python 预测器按比例缩放整点累计量，align hour pchip 用保形三次插值到非整点观测，避免线性折点并保留单调形状。
    real factor in [0.2, 4] start 1  # 新线路相对试运行基线的流量放大倍数
    predict python board  # 登记内嵌 Python 预测入口 board
```
import mp  # 读取当前候选放大倍数与网格返回接口
def board():  # 缩放试运行基线整点累计客流，单位百人
    counts = [0, 4, 6, 7]  # 基线的四个整点累计节点
    return mp.grid(0, 1, riders=[mp.factor*v for v in counts])  # 按候选倍数缩放后返回整点网格
```
    fit riders = board () align hour pchip  # 用保形三次插值把整点预测对齐到半点观测
    loss range_sse  # 除以观测极差后累加平方误差，换用人数为单位也不改变这个分数
    table (hour, riders) [  # 半点抽样累计客流，单位百人
        0.5,  4.583333333333  # 第一个半点观测
        1.5, 10.333333333333  # 第二个半点观测
        2.5, 13.208333333333  # 第三个半点观测
    ]  # 结束三点客流观测表
    readout passengers = 700 * factor  # 将基线第三小时末 7 百人换算成实际人数
    tune max_fe = 4000000  # 显式提供充足预算，覆盖 Python 预测与比例拟合

question "14 · 仪器日志的最近邻匹配"
# 答案　手持仪器的固定偏高量为 0.6 摄氏度，四个有效时刻分别匹配 12、15、15、18 摄氏度的标准节点。
# 题目　标准温度计在第 0、2、4、6 分钟依次读出 12、15、11、18 ℃。手持仪器只存在固定偏差 b，范围 −2～2 ℃。采样（分钟，读数）为 (0.2,12.6)、(1.8,15.6)、(3.0,15.6)、(5.7,18.6)、(5.9,50.0)。
# 要求　前四行有效，末行是过热试验。按最近时刻配对，等距时取较早节点。最小化平均绝对误差，求 b 以及手持仪器在第 0 分钟应显示的温度。
# 核验　0.2、1.8、3.0、5.7 分钟分别最近于 0、2、2、6 分钟节点，3.0 分钟等距时按约定取较早节点，四个读数均比对应标准值高 0.6。
# 思路　align minute nearest 选择最近预测节点，on table["Log"][1:4] 限定参与评分的闭合行段，第五行维护哨兵不参与拟合。
    real bias in [-2, 2] start 0  # 手持仪器相对标准温度的固定偏高量，单位摄氏度
    predict python logger  # 登记内嵌 Python 预测入口 logger
```
import mp  # 读取当前候选偏高量与网格返回接口
def logger():  # 在标准仪器时标上生成带固定偏高的预测温度
    reference = [12, 15, 11, 18]  # 第 0、2、4、6 分钟的标准温度
    return mp.grid(0, 2, temp=[v + mp.bias for v in reference])  # 每两分钟一个预测节点
```
    fit temp = logger () align minute nearest on table ["Log"] [1:4]  # 最近邻对齐并只评分日志前四行
    loss mae  # 以摄氏度为单位求平均绝对偏差，减小大偏差的影响
    table "Log" (minute, temp) [  # 手持仪器分钟时标与温度读数，温度单位摄氏度
        0.2, 12.6  # 最近于第 0 分钟标准温度 12 摄氏度
        1.8, 15.6  # 最近于第 2 分钟标准温度 15 摄氏度
        3.0, 15.6  # 等距时取较早的 2 分钟节点
        5.7, 18.6  # 最近于第 6 分钟标准温度 18 摄氏度
        5.9, 50.0  # 维护哨兵值，位于 on 切片之后不参与评分
    ]  # 结束五行仪器日志表
    readout firstReading = 12 + bias  # 由估计偏高量复核首个有效匹配读数
    tune max_fe = 4000000  # 显式提供充足预算，覆盖 Python 预测与基准拟合

question "15 · 阀门阶梯流量的前值保持"
# 答案　每档流量系数为 1.5，正常运行七分钟总供水 60 升，前三段流量分别为 4.5、12、7.5 升每分钟。
# 题目　阀门第 0、2、5 分钟起分别调到 3、8、5 档，第 7 分钟结束。流量等于档位乘未知系数 k，0≤k≤4，单位升/分钟。切换时立即采用新档位。
# 要求　实测（分钟，流量）为 (1.9,4.5)、(2.0,12)、(4.8,12)、(5.2,7.5)、(6.0,0)。最后一行为检修数据，不参与估计。用前值保持对齐，以观测均方根缩放误差，求 k 和七分钟累计出水量。
# 核验　四行观测分别匹配 0、2、2、5 分钟节点，除以档位 3、8、8、5 均得 1.5。正常七分钟供水 1.5*(3*2+8*3+5*2)=60 升。
# 思路　Python 预测器以不等距节点返回阶梯曲线，align minute previous 使用不晚于观测时刻的最近节点，on 排除检修记录。
    real rate in [0, 4] start 1  # 每一档位对应的实际流量系数，单位升每分钟
    predict python valve  # 登记内嵌 Python 预测入口 valve
```
import mp  # 读取当前候选流量系数与不等距阶梯返回接口
def valve():  # 在切换时刻记录新档位对应的瞬时流量
    ticks = [0, 2, 5, 7]  # 切换时刻及覆盖完整测量期的末端时刻
    flows = [mp.rate*j for j in (3, 8, 5, 5)]  # 各时间段保持的流量，末段延续 5 档
    return mp.curve(ticks, flowrate=flows)  # 返回节点间距不等的阶梯预测曲线
```
    fit flowrate = valve () align minute previous on table ["Day"] [1:4]  # 前值保持对齐并仅评分前四条运行记录
    loss rms_sse  # 用实测流量的均方根作尺度，累加归一化残差平方
    table "Day" (minute, flowrate) [  # 运行分钟与流量观测，流量单位升每分钟
        1.9, 4.5  # 2 分钟切换前仍处于 3 档
        2.0,  12  # 恰在切换时刻进入 8 档
        4.8,  12  # 5 分钟切换前仍保持 8 档
        5.2, 7.5  # 切换后进入 5 档
        6.0,   0  # 检修关机记录，位于 on 切片之后不参与评分
    ]  # 结束五行阀门日志表
    readout litres = rate * (3 * 2 + 8 * 3 + 5 * 2)  # 按正常七分钟档位时长累加总供水量
    tune max_fe = 4000000  # 显式提供充足预算，覆盖 Python 预测与流量系数拟合

question "16 · 保温箱精确节点对齐"
# 答案　每小时保留 80% 温差，温差半衰期约 3.106284 小时，首次在整点降到初值温差一半以内为第 4 小时。
# 题目　保温箱起始 80 ℃，室温恒为 20 ℃。每小时末温差等于上小时温差乘保留率 k，0.2≤k≤0.99。第 1、3、4、5 小时读数为 68、50.72、44.576、39.6608 ℃。
# 要求　逐小时递推至第 5 小时，严格按整点取预测值，用 Python 返回加权残差平方和。估计 k，计算温差减半的连续时间，以及只看整点时首次降至 50 ℃ 或以下的小时数。
# 核验　1 小时温差 48 除以初值 60 得 0.8。逐时递推向 50.72、44.576、39.6608 摄氏度，故半衰期 log(0.5)/log(0.8)，向上取整为 4。
# 思路　Python 递推只需生成整点网格，align hour exact 只接受观测恰好命中节点，readout 再用对数与向上取整给出连续和整点指标。
    given room = 20  # 冷却箱外部环境温度，单位摄氏度
    real keep in [0.2, 0.99] start 0.6  # 每小时保留的箱内外温差比例，初值不取答案
    predict python cool  # 登记内嵌 Python 预测入口 cool
```
import mp  # 读取环境常量、当前候选保留比例与网格返回接口
def cool():  # 生成零至五小时的整点箱温递推
    values = [80.0]  # 初始箱温为 80 摄氏度
    for _ in range(1, 6):  # 依次推进第 1 至第 5 小时
        values.append(mp.room + (values[-1] - mp.room)*mp.keep)  # 环境温度加按比例保留的温差
    return mp.grid(0, 1, temp=values)  # 返回零起点、一小时步长的整点网格
def score(observed, predicted, weights):  # 评分时收到的是对齐后的实测、预测、权重向量
    delta = predicted - observed  # 正差表示预测温度过高
    return float((weights * delta**2).sum())  # 返回一个非负标量，可对照内置 sse
```
    fit temp = cool () align hour exact  # 要求每个观测时刻都精确落在预测节点上
    loss python score  # 调用上述自定义损失。若使用内置平方和，改为 loss sse 即可
    using powell  # 自定义损失返回标量，用无导数方法优化
    table (hour, temp) [  # 整点箱温观测，温度单位摄氏度
        1,      68  # 第 1 小时末箱温
        3,   50.72  # 第 3 小时末箱温
        4,  44.576  # 第 4 小时末箱温
        5, 39.6608  # 第 5 小时末箱温
    ]  # 结束四点箱温观测表
    readout halfTime = log (0.5) / log (keep)  # 将机械递推延拓为连续指数衰减后的半衰期
    readout firstHour = ceil ( log (0.5) / log (keep))  # 整点读数首次低于初值温差一半的时间
    tune max_fe = 4000000  # 显式提供充足预算，覆盖 Python 预测与比例拟合
