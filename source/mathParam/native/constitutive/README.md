# Windows x64 土体正演内核

本目录的 curve.c 是 [soil.py](../../docs/mathParam/examples/constitutive/soil.py) 中等向预压、路径应变推进和曲线输出的手写 C 实现。编译器只在开发机使用。项目内的独立预测进程使用固定的 DLL，调用者无需安装编译器。没有模型数据、优化算法、脚本加载或许可证逻辑进入 DLL。

## 运行约定

- 在用户已授权的预测进程内，只有单一且与已审核内容一致的 simulate 模块才有资格使用该实现。根据实际解码文本计算 SHA-256，仅统一 CRLF 至 LF。其他源码、多模块和调试会话执行原 Python 定义。模块顶层、参数映射、步长、评分、硬约束及 FE 记账保留原流程。
- 只从已验证 worker 同目录加载 constitutive_x64.dll。打开期间禁止写入和删除，校验文件摘要，限制加载依赖的搜索目录。资源不可用时回退 Python。模型目录、变量和脚本均不提供 DLL 位置。
- mp_curve_v1 接收模型族、路径、按原顺序排列的标量参数、初始工况和一至两条长度为 n−1 的步长数组。n 含初态。Python 调用端分配连续的 6×n 个 double。成功时返回有效列数，各行是轴向应变、q 或 σ₁、p、体积应变、孔压和孔隙比。无效输入、未夹住目标压力、浮点异常或未覆盖观测上限时返回 0，由原实现给出该次候选的结果或诊断。
- 内核以 binary64 严格顺序计算。禁止快速数学、近似倒数和收缩运算。非等距网格沿用 Python 生成的数列。每条曲线重新初始化状态，只缓存不可变步长数组。不共用不同参数的预压结果。

## 重建与核实

在主工程根目录使用安装了 MSVC x64 和 Windows SDK 的环境运行以下命令。产物只写入仓库 build/mathParam/native/constitutive，不覆盖运行资源。

```powershell
.\.venv\Scripts\python.exe -B native/constitutive/build_kernel.py
.\.venv\Scripts\python.exe -B -m unittest tests.test_constitutive_acceleration tests.test_constitutive
```

本次工具链为 MSVC 14.44.35207、Windows SDK 10.0.26100.0。使用 /MD 动态链接，依赖 Windows 系统库、UCRT 和当前 Python 运行环境的 VCRUNTIME140。相同工具链重建的 SHA-256 为 `1849a40a9affd1b8ab7064a05845a6250ff5acf88a6888b652311f07ece2f7c6`。

更新计算式时先独立比对原始 Python 与新产物的有效节点、异常、最终误差和求解轨迹。更换已核实的资源时，同步 worker 中的源码与 DLL 摘要、宿主中的 worker 摘要、资源清单和工程来源表。不要仅靠文件名、旧版清单或同数量的节点放行新内核。
