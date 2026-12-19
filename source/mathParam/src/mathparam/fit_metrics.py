"""Scoring transforms and diagnostics from the same active, metered observation pairs."""
from dataclasses import dataclass
import math

import numpy as np
from scipy.special import fdtrc

from .model import Diagnostic

SCALED = frozenset(("std_sse", "range_sse", "rms_sse"))
LOSSES = SCALED | {"sse", "mse", "rmse", "mae"}


def _number(value):
    return float(value) if value is not None and math.isfinite(value) else None


def _normalized_weights(weights):
    relative = weights/np.max(weights)
    return relative/np.sum(relative)


def _rms(values):
    peak = np.max(np.abs(values))
    if not peak:
        return 0.
    return float(peak*np.sqrt(np.mean((values/peak)**2)))


def _scale(values, kind):
    peak = np.max(np.abs(values))
    if not peak:
        return 1., "unit"
    bottom, top = float(np.min(values)), float(np.max(values))
    spread = top-bottom
    if kind == "range_sse":
        width = spread
    elif kind == "std_sse":
        # An exact translation avoids losing precision in observations with a
        # large common offset. Scaling first handles opposite, extreme signs.
        if not spread:
            width = 0.
        elif math.isfinite(spread):
            width = spread*float(np.std((values-bottom)/spread, ddof=0))
        else:
            width = float(peak)*float(np.std(values/peak, ddof=0))
    else:
        width = _rms(values)
    if not math.isfinite(width):
        raise Diagnostic("E056", detail="loss")
    if width:
        return width, None
    fallback = _rms(values)
    if not fallback:
        raise Diagnostic("E056", detail="loss")
    return fallback, "rms"


@dataclass(frozen=True)
class ResponseScale:
    value: float
    fallback: str | None = None


class FitScorer:
    """Prepare scale and weight factors once per table/response, without probing a parameter."""

    def __init__(self, loss, observed, weights, responses):
        if loss not in LOSSES and loss != "python":
            raise Diagnostic("E052", detail="loss")
        self.loss = loss
        self.observed = observed
        self.weights = weights
        self.scales = []
        self.divisors = None
        if loss in SCALED:
            self.divisors = np.empty_like(observed)
            for r in responses:
                index = r.destinations
                samples = observed[index[weights[index] > 0]]
                factor = ResponseScale(*_scale(samples, loss))
                self.divisors[index] = factor.value
                self.scales.append(factor)
        else:
            self.scales = [ResponseScale(1.)]*len(responses)
        if loss in ("mse", "rmse", "mae"):
            self.normalized = _normalized_weights(weights)
            self.sqrt_weights = np.sqrt(self.normalized)
        else:
            self.sqrt_weights = np.sqrt(weights)

    def transform(self, errors):
        """TRF sees the underlying weighted mean square for the monotone RMSE transform."""
        if self.loss == "mae":
            transformed = np.copysign(np.sqrt(np.abs(errors)), errors)*self.sqrt_weights
        elif self.divisors is not None:
            scaled = np.divide(errors, self.divisors, out=np.zeros_like(errors), where=self.weights > 0)
            transformed = scaled*self.sqrt_weights
        else:
            transformed = errors*self.sqrt_weights
        if self.loss == "mae":
            objective = float(np.dot(np.abs(errors), self.normalized))
        elif self.loss == "rmse":
            peak = np.max(np.abs(transformed))
            objective = float(peak*np.sqrt(np.sum((transformed/peak)**2))) if peak else 0.
        else:
            objective = float(np.dot(transformed, transformed))
        if not np.isfinite(transformed).all() or not math.isfinite(objective):
            raise Diagnostic("E056")
        return transformed, objective


def raw_weighted_sse(errors, weights):
    with np.errstate(over="ignore", invalid="ignore"):
        values = np.asarray(errors, dtype=float)*np.sqrt(weights)
        return _number(np.dot(values, values))


def _ols_dof(model, responses, scorer, residuals):
    """Check an explicit affine design with an intercept. Never request residual probes."""
    params = model.expanded_parameters
    weights = scorer.weights
    n, p = len(weights), len(params)
    if (len(model.fits) != 1 or model.dynamics or model.prediction or model.constraints or len(set(scorer.scales)) != 1
            or model.loss == "mae" or not n > p > 0 or n*p > 200_000 or p > 128
            or not np.all(weights == weights[0]) or weights[0] <= 0
            or any(v.kind != "real" or v.lower is not None or v.upper is not None or v.binding != "global"
                   for v in model.parameters)):
        return None
    variables = set(model.parameter_names)
    aliases = dict(model.definitions)
    remaining = max(64, 2_000_000//n)

    def terms(node, level=0):
        nonlocal remaining
        remaining -= 1
        if level > 64 or remaining < 0:
            raise ValueError
        if node.op == "name":
            if node.value in variables:
                return {node.value: 1.}
            if node.value in aliases:
                return terms(aliases[node.value], level+1)
            if len(responses) == 1:
                return {None: responses[0].columns[node.value]}
            return {None: np.concatenate([r.columns[node.value] for r in responses])}
        if node.op == "number":
            return {None: node.value}
        if node.op not in ("+", "-", "*", "/", "^"):
            raise ValueError
        parts = [terms(child, level+1) for child in node.args]
        if node.op in ("+", "-"):
            merged = {}
            for i, part in enumerate(parts):
                sign = -1 if node.op == "-" and i == len(parts)-1 else 1
                for name, vector in part.items():
                    merged[name] = merged.get(name, 0.) + sign*vector
            return merged
        left, right = parts
        if node.op == "^" and not (left.keys() | right.keys()) - {None}:
            return {None: np.power(left[None], right[None])}
        if node.op == "*" and left.keys() <= {None}:
            left, right = right, left
        if right.keys() <= {None} and node.op in ("*", "/"):
            factor = right[None] if node.op == "*" else 1./right[None]
            return {key: vector*factor for key, vector in left.items()}
        raise ValueError

    try:
        with np.errstate(all="raise"):
            vectors = terms(model.fits[0].expr)
            if set(vectors) - {None} != variables or np.ptp(np.asarray(vectors.get(None, 0.))) != 0.:
                return None
            design = np.column_stack([np.broadcast_to(vectors[key], (n,)) for key in model.parameter_names])
            if (not np.isfinite(design).all() or not np.any(np.ptp(design, axis=0) == 0.)
                    or np.linalg.matrix_rank(design) != p):
                return None
            # A final point supplied by a custom optimizer need not be a least-squares
            # solution. Only report inference for residuals orthogonal to this design.
            peak = float(np.max(np.abs(residuals)))
            if peak and peak > np.max(np.abs(scorer.observed))*1.e-12:
                normal = design / np.max(np.abs(design),axis=0)
                errors = residuals / peak
                limit = 1.e-6 * np.linalg.norm(normal,axis=0) * np.linalg.norm(errors)
                if np.any(np.abs(normal.T @ errors) > limit):
                    return None
            return n-p
    except (ArithmeticError, ValueError, TypeError, KeyError, np.linalg.LinAlgError):
        return None


def _shape_statistics(obs, predicted, residuals, dof):
    """Pearson r and unweighted R² are different quantities, including for biased fits."""
    if len(obs) < 2 or np.min(obs) == np.max(obs):
        return None, None, None

    def centered(values):
        low = float(np.min(values))
        spread = float(np.max(values))-low
        if math.isfinite(spread):
            v = (values-low)/spread
        else:
            spread = float(np.max(np.abs(values)))
            v = values/spread
        return v-np.mean(v), spread

    center, scale = centered(obs)
    denominator = np.dot(center, center)
    if not denominator:
        return None, None, None
    normalized = residuals/scale
    r2 = _number(1.-np.dot(normalized, normalized)/denominator)
    adjusted = _number(1.-(1.-r2)*(len(obs)-1)/dof) if dof and r2 is not None else None
    cor = None
    if np.min(predicted) != np.max(predicted):
        dev, _ = centered(predicted)
        norm = np.sqrt(np.dot(dev, dev)*denominator)
        if norm:
            cor = _number(np.clip(np.dot(center, dev)/norm, -1., 1.))
    return cor, r2, adjusted


def _metrics(scorer, selected, predicted, residuals, *, scale=None, comparable=False, dof=None):
    weights = scorer.weights[selected]
    obs = scorer.observed[selected]
    nonzero = obs != 0
    output = dict(loss=scorer.loss, n=len(obs), positive_weight=int(np.count_nonzero(weights > 0)),
                  weight_sum=_number(np.sum(weights)),
                  scale=scale.value if scale else None, scale_fallback=scale.fallback if scale else None,
                  dof=dof, mape_n=int(np.count_nonzero(nonzero)))
    for key in ("objective", "sse", "weighted_sse", "mse", "rmse", "mae", "bias", "max_abs_error",
                "pearson_r", "r2", "adjusted_r2", "mape", "regression_df",
                "residual_se", "f_statistic", "f_probability"):
        output[key] = None
    if predicted is None:
        return output
    pred = predicted[selected]
    err = residuals[selected]
    peak = np.max(np.abs(err))
    scaled = err/peak if peak else err
    mae = _number(peak*np.mean(np.abs(scaled)))
    rms = _rms(err)
    weighted = raw_weighted_sse(err, weights)
    objective = weighted
    if scorer.divisors is not None:
        terms = np.divide(err, scorer.divisors[selected], out=np.zeros_like(err), where=weights > 0)
        objective = raw_weighted_sse(terms, weights)
    elif scorer.loss in ("mse", "rmse", "mae"):
        factors = _normalized_weights(weights)
        if scorer.loss == "mae":
            objective = _number(peak*np.dot(factors, np.abs(scaled)))
        else:
            wrms = float(peak*np.sqrt(np.dot(factors, scaled*scaled)))
            objective = _number(wrms if scorer.loss == "rmse" else wrms*wrms)
    cor, r2, adj = _shape_statistics(obs, pred, err, dof) if comparable else (None, None, None)
    if dof and comparable:
        df = len(obs) - dof - 1
        output.update(regression_df=df, residual_se=_number(rms * math.sqrt(len(obs)/dof)))
        if df > 0 and r2 is not None and 0. <= r2 < 1.:
            f_value = r2 * dof / ((1. - r2) * df)
            output.update(f_statistic=_number(f_value), f_probability=_number(fdtrc(df,dof,f_value)))
    mape = _number(100.*np.mean(np.abs(err[nonzero]/obs[nonzero]))) if np.any(nonzero) else None
    # A user loss may couple rows and responses. Only the full, measured
    # objective has a defined value; do not substitute per-table SSE.
    output.update(objective=None if scorer.loss == "python" else objective,
                  sse=_number(np.dot(err, err)), weighted_sse=weighted,
                  mse=_number(rms*rms), rmse=_number(rms), mae=mae, bias=_number(peak*np.mean(scaled)),
                  max_abs_error=float(peak), pearson_r=cor, r2=r2, adjusted_r2=adj, mape=mape)
    return output


def report(evaluator, point=None, *, basis=None):
    """Return source-aligned values from a stored point. No FE, RHS or integration calls."""
    model = evaluator.model
    scorer = evaluator.scorer
    predicted = np.asarray(point.predictions) if point is not None else None
    residuals = np.asarray(point.residuals) if point is not None else None
    with np.errstate(all="ignore"):
        dof = _ols_dof(model, evaluator._responses, scorer, residuals) if basis == "point" else None
        local_dof = dof if len(model.data_blocks) == 1 else None
        tables = []
        response_number = start = 0
        for table in model.data_blocks:
            stop = start
            fields = []
            for fit in table.fits:
                response = evaluator._responses[response_number]
                scale = scorer.scales[response_number]
                response_number += 1
                selected = response.destinations
                stop += len(selected)
                metrics = _metrics(scorer, selected, predicted, residuals, scale=scale, comparable=True, dof=local_dof)
                j = table.columns.index(fit.column)
                w = table.columns.index(fit.weight) if fit.weight else None
                length = len(table.rows)
                obs = [row[j] for row in table.rows]
                weight = [row[w] for row in table.rows] if w is not None else [1.]*length
                active = [False]*length
                fitted = [None]*length
                errors = [None]*length
                indices = [None]*length
                for k, position in zip(response.local_rows.tolist(), selected.tolist(), strict=True):
                    active[k] = True
                    indices[k] = position+1
                    if point is not None:
                        fitted[k] = point.predictions[position]
                        errors[k] = point.residuals[position]
                fields.append(dict(column=fit.column, weight_column=fit.weight, observed=obs,
                                   predictions=fitted, residuals=errors, weights=weight, active=active,
                                   point_indices=indices, metrics=metrics))
            metrics = (fields[0]["metrics"].copy() if len(fields) == 1 else
                       _metrics(scorer, slice(start, stop), predicted, residuals))
            tables.append(dict(index=table.index, name=table.name, source=table.source,
                               start_line=table.start_line, source_lines=table.source_lines,
                               columns=table.columns, rows=table.rows, row_numbers=table.row_numbers,
                               responses=fields, metrics=metrics))
            start = stop
        if len(tables) == 1:
            overall = tables[0]["metrics"].copy()
        else:
            compatible = (all(len(t.fits) == 1 for t in model.data_blocks)
                          and len({t.fits[0].column for t in model.data_blocks}) == 1)
            overall = _metrics(scorer, slice(None), predicted, residuals, comparable=compatible, dof=dof)
        if point is not None:
            overall["objective"] = point.objective
        overall.update(basis=basis, tables=len(tables), responses=response_number)
    result = dict(fit_summary=overall, plot_tables=tables)
    if any(table.fit_masks for table in model.data_blocks):
        from .selection_results import attach
        attach(evaluator, result, point)
    if model.plot_spec is not None:
        result["plot_spec"] = dict(kind=model.plot_spec.kind, columns=model.plot_spec.columns)
    return result
