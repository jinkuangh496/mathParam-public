# 公式搜索与第三方组件

## PySR

Windows x64 离线环境采用 PySR 2.7.3 和 SymbolicRegression.jl 2.7.2。二者各自的 Apache 2.0 许可保留在压缩包内。Julia 1.10.11 运行时来自官方 Windows x64 构建，所含 920 个 Julia 文件与上游发布件逐项一致。Windows 7-Zip 实际版本为 25.01。

[PySR](https://github.com/MilesCranmer/PySR/tree/v2.7.3) · [SymbolicRegression.jl](https://github.com/MilesCranmer/SymbolicRegression.jl/tree/v2.7.2) · [Julia 许可与第三方组件](https://github.com/JuliaLang/julia/blob/v1.10.11/THIRDPARTY.md)

## AI Feynman

上游使用 [AI Feynman](https://github.com/SJ001/AI-Feynman/tree/a05bc4a5be23d6eb3e1d0b2f7eb1ab5b78a920ad) 的 MIT 版本。Windows 原生程序、依赖版本、工具链和库的说明见 ai_feynman/PROVENANCE.md 及同目录许可文件。

PyTorch 2.6.0 CPU Windows 包中的 libiomp5md.dll 和 libiompstubs5md.dll 与 [Intel OpenMP 2025.0.4](https://pypi.org/project/intel-openmp/2025.0.4/) Windows 包内相同。文件资源版本与发行包版本不同。Intel 许可只适用于相应组件。

## 许可与源码

安装目录内的 third-party 保存声明与对应第三方源码。离线库在独立进程运行，原有上游版权和许可有效。开源组件仍遵循各自许可。第三方源码仅供查阅和按其许可使用，不由软件自动执行。
