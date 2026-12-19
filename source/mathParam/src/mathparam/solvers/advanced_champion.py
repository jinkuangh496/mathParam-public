# -*- coding: utf-8 -*-
"""L-SHADE 家族算法的纯 NumPy 实现，供 mathParam 各入口共用。

引入依据
--------
* **L-SHADE** — CEC 2014 单目标实数优化竞赛冠军
  Tanabe & Fukunaga, "Improving the search performance of SHADE using linear
  population size reduction", IEEE CEC 2014, pp. 1658-1665.
* **jSO** — CEC 2017 竞赛冠军（University of Maribor 官方公布）
  Brest, Maučec & Bošković, "Single objective real-parameter optimization:
  Algorithm jSO", IEEE CEC 2017, pp. 1311-1318.

两者都是「success-history 自适应 DE + current-to-pbest/1 + 档案 + 线性种群缩减」。
jSO 在 L-SHADE 基础上加了带权重 Fw 的变异、分阶段的 F/CR 下界，以及
Lehmer 均值与旧记忆取算术平均的更新规则。

实现细节按 MIT 许可的 Minion 1.9.1（github.com/mrfikri-ai/_Minion_）与原始论文
校核：``minion/src/jso.cpp`` 的 ``adaptParameters``、``minion/src/lshade.cpp``
以及 ``minion/src/nlshadersp.cpp``。本文件是**独立重写**，仅使用 numpy，
便于随 mathParam 离线运行。

2026-12-16 核验记录：原始 Minion 仓库为
https://github.com/khoirulmuzakka/Minion/tree/v1.9.1 ，提交
``c3b4845c0bcbb3192facc4043c5e8c89ca795db5``；算法文件位于
``minion/algorithms/jso.cpp``、``lshade.cpp`` 等路径。其 MIT License 版权声明为
Copyright (c) 2024 Dr. Khoirul Faiq Muzakka (Forschungszentrum Jülich GmbH)。
完整许可正文与论文 DOI 见 ``resources/ALGORITHM-SOURCES.md``。

用法
----
```python
from mathparam.solvers.advanced_champion import jso, lshade
r = jso(cost, (lo, hi), max_fev=200000, seed=1000)
```
可选 ``batch(U)`` 参数：传入批量求值函数（返回长度为 len(U) 的数组）可显著加速，
省略时逐个调用 ``cost(x)``。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .advanced_transfer import handoff


@dataclass
class ChampionResult:
    """与 ``algos.Result`` 兼容的最小结果对象。"""

    x: np.ndarray
    fun: float
    nit: int = 0
    nfev: int = 0
    starts: int = 1
    extra: dict = None
    history_best: list = None
    early_stopped: bool = False

    def __post_init__(self):
        if self.extra is None:
            self.extra = {}
        if self.history_best is None:
            self.history_best = []


def _evaluate(cost, batch, X):
    """X: (m, D) → (m,) 目标值；优先批量。"""
    if batch is not None:
        return np.asarray(batch(np.asarray(X, dtype=float)), dtype=float)
    return np.array([float(cost(np.asarray(x, dtype=float))) for x in X],
                    dtype=float)


def _cauchy_positive(rng, loc, scale, size, max_tries=20):
    """从 Cauchy(loc, scale) 采样并重试到全部 > 0，最后截断到很小的正数。"""
    out = loc + scale * rng.standard_cauchy(size)
    for _ in range(max_tries):
        bad = out <= 0.0
        if not bad.any():
            break
        out[bad] = loc[bad] + scale * rng.standard_cauchy(int(bad.sum()))
    return np.maximum(out, 1e-8)


def _distinct(rng, lo, hi, forbidden, size, tries=12, excluded=None):
    """在 [lo, hi) 上抽 size 个整数，尽量避开 forbidden（同位置的索引）。"""
    out = rng.integers(lo, hi, size=size)
    for _ in range(tries):
        bad = out == forbidden
        if excluded is not None:
            bad |= out == excluded
        if not bad.any():
            break
        out[bad] = rng.integers(lo, hi, size=int(bad.sum()))
    bad = out == forbidden
    if excluded is not None:
        bad |= out == excluded
    for i in np.flatnonzero(bad):
        choices = [j for j in range(lo, hi)
                   if j != forbidden[i] and (excluded is None or j != excluded[i])]
        out[i] = rng.choice(choices)
    return out


def _lshade_family(cost, bounds, max_fev, seed, batch, variant, pop_init,
                   memory_size, archive_ratio, min_pop, x_tol, f_tol,
                   stop=None, progress=None, initial=None, max_iter=None, _session=None):
    lo = np.asarray(bounds[0], dtype=float)
    hi = np.asarray(bounds[1], dtype=float)
    dim = len(lo)
    rng = np.random.default_rng(seed)
    jso_mode = (variant == "jso")

    if pop_init is None:
        if jso_mode:
            # Minion jso.cpp: max(4, 25*ln(D)*sqrt(D))
            n0 = max(4, int(25.0 * math.log(dim) * math.sqrt(dim))) if dim > 1 else 18
        else:
            n0 = max(4, 18 * dim)  # L-SHADE 论文
    else:
        n0 = max(4, int(pop_init))
    if max_fev is None and (max_iter is None or int(max_iter) < 1):
        raise ValueError("max_iter must be positive when max_fev is unlimited")
    if max_fev is not None and int(max_fev) < 1:
        raise ValueError("max_fev must be positive")
    if max_fev is not None:
        n0 = min(n0, int(max_fev))
    save, data = handoff(variant, rng, max_fev, _session)
    if data is None:
        H = int(memory_size)
        M_CR = np.full(H, 0.8 if jso_mode else 0.5)
        M_F = np.full(H, 0.3 if jso_mode else 0.5)
        if jso_mode:
            M_CR[-1], M_F[-1] = 0.9, 0.9
        k_mem = 0
        pop = rng.uniform(lo, hi, size=(n0, dim))
        if initial is not None:
            pop[0] = np.clip(initial, lo, hi)
        arch = np.empty((0, dim), dtype=float)
        arch_max = int(archive_ratio * n0)
    else:
        pop, arch, arch_max = data["population"], data["archive"], data["arch_max"]
        M_CR, M_F, k_mem = data["mcr"], data["mf"], data["position"]
        n0, H = len(pop), len(M_CR)
    n_min = min(min_pop, n0)
    # Always establish the new objective's ranking and FE ledger from the whole population.
    fit = _evaluate(cost, batch, pop)
    nfev = int(n0)
    if save is not None:
        save(pop, archive=arch, arch_max=arch_max, mcr=M_CR, mf=M_F, position=k_mem)
    best_i = int(np.argmin(fit))
    best_x, best_f = pop[best_i].copy(), float(fit[best_i])
    history = [best_f]
    nit = 0

    while (max_fev is None or nfev < max_fev) and (max_iter is None or nit < max_iter):
        if stop is not None and stop():
            break
        n = len(pop)
        phase, total = (nit, max_iter) if max_fev is None else (nfev, float(max_fev))
        prog = min(1.0, phase / total)

        # ---- 线性种群缩减（L-SHADE / jSO 共用） ----
        n_new = n0 if variant == "shade" else max(n_min, int(round((n_min - n0) * prog + n0)))
        if n_new < n:
            keep = np.argsort(fit)[:n_new]
            pop, fit = pop[keep].copy(), fit[keep].copy()
            n = n_new
            arch_max = max(1, int(archive_ratio * n))
            if len(arch) > arch_max:
                arch = arch[rng.choice(len(arch), arch_max, replace=False)]
        # ---- 抽样 F / CR ----
        ridx = rng.integers(0, H, size=n)
        if jso_mode:
            CR = np.clip(rng.normal(M_CR[ridx], 0.1), 0.0, 1.0)
            F = np.clip(_cauchy_positive(rng, M_F[ridx], 0.1, n), 0.0, 1.0)
            # jSO 独有的阶段性下界/上界
            if phase < 0.25 * total:
                CR = np.maximum(CR, 0.7)
            if phase < 0.5 * total:
                CR = np.maximum(CR, 0.6)
            if phase < 0.6 * total:
                F = np.minimum(F, 0.7)
            Fw = 0.7 if phase < 0.2 * total else (0.8 if phase < 0.4 * total else 1.2)
            frac = 0.25 - 0.125 * prog
        else:
            CR = np.clip(rng.normal(M_CR[ridx], 0.1), 0.0, 1.0)
            F = np.clip(_cauchy_positive(rng, M_F[ridx], 0.1, n), 0.0, 1.0)
            Fw = 1.0
            frac = 0.11
        p = max(2, int(round(n * frac)))
        pool = np.argsort(fit)[:p]
        pbest = pool[rng.integers(0, len(pool), size=n)]

        # ---- 差分向量索引 ----
        ar = np.arange(n)
        r1 = _distinct(rng, 0, n, ar, n)
        union = np.vstack((pop, arch)) if len(arch) else pop
        r2 = _distinct(rng, 0, len(union), ar, n, excluded=r1)
        # current-to-pbest-w/1
        v = (pop + (Fw * F)[:, None] * (pop[pbest] - pop)
             + F[:, None] * (pop[r1] - union[r2]))

        # ---- 越界处理：越界坐标在盒内重采样 ----
        bad = (v < lo) | (v > hi)
        if bad.any():
            # 仅对越界坐标做盒内重采样（与 jSO/Minion 的 random 策略一致）
            v[bad] = rng.uniform(lo, hi, size=v.shape)[bad]

        # ---- 二项交叉 ----
        cross = rng.random((n, dim)) < CR[:, None]
        cross[ar, rng.integers(0, dim, size=n)] = True
        trial = np.where(cross, v, pop)

        # 不越过硬预算
        room = n if max_fev is None else max(0, int(max_fev) - nfev)
        if room < n:
            trial = trial[:room]
            ar = np.arange(len(trial))
            cross = cross[:room]
            r1, r2, pbest = r1[:room], r2[:room], pbest[:room]
            F, CR = F[:room], CR[:room]
        if len(trial) == 0:
            break
        ft = _evaluate(cost, batch, trial)
        nfev += len(trial)
        nit += 1

        # ---- 选择 / 成功记录 ----
        m = len(trial)
        f_old = fit[:m].copy()
        succ = ft < f_old
        with np.errstate(over="ignore"):
            delta = np.abs(f_old[succ] - ft[succ])
            # Invalid parents have infinite cost. A move back into the
            # numerical domain must not poison the history with inf / inf.
            if np.isinf(delta).any():
                delta = np.isinf(delta).astype(float)
            elif not np.isfinite(delta.sum()):
                delta = delta / delta.max()
        s_cr, s_f = CR[succ], F[succ]
        # 淘汰的父代进入档案
        if arch_max > 0 and succ.any():
            new_a = pop[:m][succ]
            arch = np.vstack((arch, new_a))
            if len(arch) > arch_max:
                arch = arch[rng.choice(len(arch), arch_max, replace=False)]
        pop[:m] = np.where(succ[:, None], trial, pop[:m])
        fit[:m] = np.where(succ, ft, f_old)

        # ---- 记忆更新（加权 Lehmer 均值） ----
        if succ.any() and delta.sum() > 0:
            w = delta / delta.sum()
            if np.sum(w * s_f) > 0:
                mean_f = float(np.sum(w * s_f ** 2) / np.sum(w * s_f))
            else:
                mean_f = 0.5
            if np.sum(w * s_cr) > 0:
                mean_cr = float(np.sum(w * s_cr ** 2) / np.sum(w * s_cr))
            else:
                mean_cr = -1.0
            if jso_mode:
                # jSO: 新旧取算术平均；最后一个记忆槽固定 0.9
                M_CR[k_mem] = (mean_cr + M_CR[k_mem]) / 2.0 if mean_cr >= 0 else 0.0
                M_F[k_mem] = (mean_f + M_F[k_mem]) / 2.0
                if k_mem == H - 1:
                    M_CR[k_mem], M_F[k_mem] = 0.9, 0.9
            else:
                M_CR[k_mem] = mean_cr if mean_cr >= 0 else 0.0
                M_F[k_mem] = mean_f
            k_mem = (k_mem + 1) % H

        cur = int(np.argmin(fit))
        if float(fit[cur]) < best_f:
            best_f, best_x = float(fit[cur]), pop[cur].copy()
        history.append(best_f)
        if save is not None:
            save(pop, archive=arch, arch_max=arch_max, mcr=M_CR, mf=M_F, position=k_mem)
        if progress is not None:
            progress(prog, {"jso": "jSO", "lshade": "L-SHADE", "shade": "SHADE"}[variant])

        # ---- 收敛判据（与 Minion 的默认 x_tol 对齐） ----
        if x_tol > 0 and n <= n_min + 1 and np.isfinite(fit).all():
            spread = float(np.max(np.std(pop, axis=0)))
            if spread < x_tol:
                break
        if f_tol > 0 and np.isfinite(fit).all():
            span = float(fit.max() - fit.min())
            if span <= f_tol * max(1.0, abs(float(fit.min()))):
                break

    extra = {"algorithm": {"jso": "jSO", "lshade": "L-SHADE", "shade": "SHADE"}[variant],
             "pop_init": n0, "memory": H, "final_pop": len(pop)}
    return ChampionResult(best_x, best_f, nit=nit, nfev=nfev,
                          extra=extra, history_best=history)


def jso(cost, bounds, max_fev=200000, seed=0, batch=None, pop_init=None,
        memory_size=5, archive_ratio=1.0, min_pop=4, x_tol=1e-8, f_tol=0.0,
        stop=None, progress=None, initial=None, *, max_iter=None, _session=None):
    """CEC 2017 冠军 jSO（L-SHADE 的加权变异改进版）。

    参数 ``batch`` 可传入批量目标函数 ``f(X)->(m,)``；生产路径（GUI）只需
    传普通的 ``cost(x)->float``。``max_fev`` 是硬预算。
    """
    return _lshade_family(cost, bounds, max_fev, seed, batch, "jso", pop_init,
                          memory_size, archive_ratio, min_pop, x_tol, f_tol,
                          stop, progress, initial, max_iter, _session)


def lshade(cost, bounds, max_fev=200000, seed=0, batch=None, pop_init=None,
           memory_size=6, archive_ratio=2.6, min_pop=4, x_tol=1e-8, f_tol=0.0,
           stop=None, progress=None, initial=None, *, max_iter=None, _session=None):
    """CEC 2014 冠军 L-SHADE（Tanabe & Fukunaga）。"""
    return _lshade_family(cost, bounds, max_fev, seed, batch, "lshade", pop_init,
                          memory_size, archive_ratio, min_pop, x_tol, f_tol,
                          stop, progress, initial, max_iter, _session)


def shade(cost, bounds, max_fev=200000, seed=0, batch=None, pop_init=None,
          memory_size=6, archive_ratio=1.4, min_pop=4, x_tol=0, f_tol=0,
          stop=None, progress=None, initial=None, *, max_iter=None, _session=None):
    """SHADE success-history DE with a constant population (no LPSR)."""
    return _lshade_family(cost, bounds, max_fev, seed, batch, "shade", pop_init,
                          memory_size, archive_ratio, min_pop, x_tol, f_tol,
                          stop, progress, initial, max_iter, _session)

