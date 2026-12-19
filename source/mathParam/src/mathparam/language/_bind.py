"""Whole-block name binding, data integrity and dimensional limits."""
from collections import defaultdict
from dataclasses import replace
from graphlib import CycleError, TopologicalSorter
from unicodedata import normalize

from ..data_blocks import bind_tables, verify_formula_columns
from ..logging_api import get_logger
from ..model import Diagnostic, Expr, Model, Parameter, Span
from ._expression import identifiers
from ._lex import (ARRAY_REDUCTIONS, CALCULUS, LOGICAL_OPS, LOGIC_REDUCTIONS, MAX_DEPTH,
                   PAIRED_REDUCTIONS, REDUCTIONS)
from ._syntax import Block, MAX_PARAMETERS

_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
log = get_logger(__name__)
_FOLD_CALLS = (REDUCTIONS | ARRAY_REDUCTIONS | PAIRED_REDUCTIONS | LOGIC_REDUCTIONS
               | LOGICAL_OPS | {"if", "min", "max"})


def _fold(name: str) -> str:
    return normalize("NFKC", name).translate(_LOWER)


def _one_edit(a: str, b: str) -> bool:
    """One substitution, insertion or deletion, without a quadratic distance matrix."""
    if len(a) > len(b):
        a, b = b, a
    for i, (left, right) in enumerate(zip(a, b)):
        if left != right:
            return a[i + (len(a) == len(b)):] == b[i+1:]
    return True


def _check_near(block: Block, inferred: dict[str, Span]) -> None:
    if not inferred:
        return
    by_size = defaultdict(dict)
    for name, origin in block.declarations.items():
        if name in block.names.spelling:
            folded = _fold(name)
            by_size[len(folded)].setdefault(folded, origin)
    remaining = 500_000
    for name, span in inferred.items():
        key = _fold(name)
        if len(key) > 1 and key in by_size[len(key)]:
            raise Diagnostic("E029", span, name, related=by_size[len(key)][key])
        if len(key) >= 3:
            for size in range(max(3, len(key)-1), len(key)+2):
                remaining -= len(by_size[size])
                if remaining < 0:
                    raise Diagnostic("E013", span)
                for other, origin in by_size[size].items():
                    if _one_edit(key, other):
                        raise Diagnostic("E029", span, name, related=origin)


def _validate_table(block: Block, missing: str):
    columns = {name: i for i, name in enumerate(block.columns)}
    for name, span in block.needed_columns.items():
        if name not in columns:
            raise Diagnostic("E021", span, name)
    if block.columns and block.task != "fit":
        raise Diagnostic("E025", block.task_span)
    if not block.columns and any(p.binding != "global" for p in block.parameters):
        raise Diagnostic("E021", block.task_span)

    tables = bind_tables(block, missing)
    groups = {columns[p.group] for p in block.parameters if p.binding == "group"}
    if block.fits and not tables:
        raise Diagnostic("E031", block.task_span)

    # Estimate the effective count before the model layer allocates per-row parameters.
    sizes = {idx: len({row[idx] for row in block.rows}) for idx in groups}
    count = bindings = choice_values = 0
    for p in block.parameters:
        before = count
        if p.binding != "global":
            bindings += len(block.rows)
        if p.binding == "row":
            count += len(block.rows)
        elif p.binding == "group":
            count += sizes[columns[p.group]]
        else:
            count += 1
        choice_values += (count-before) * len(p.choices)
        if count > MAX_PARAMETERS or bindings > 1_000_000 or (
                block.names.phase == "P7" and choice_values > 1_000_000):
            raise Diagnostic("E013", p.span)
    return count, tables


def _definitions(block: Block) -> tuple[tuple[str, Expr], ...]:
    depends = {}
    for name, expression in block.definitions.items():
        depends[name] = tuple(dict.fromkeys(
            n.value for n in identifiers(expression) if n.value in block.definitions
        ))
    try:
        names = tuple(TopologicalSorter(depends).static_order())
    except CycleError as exc:
        culprit, other = exc.args[1][:2]
        raise Diagnostic("E027", block.declarations[culprit], culprit,
                         related=block.declarations[other]) from None
    depth = {}
    for name in names:
        depth[name] = 1 + max((depth[d] for d in depends[name]), default=0)
        if depth[name] > MAX_DEPTH:
            raise Diagnostic("E013", block.declarations[name])
    return tuple((name, block.definitions[name]) for name in names)


def _model_expressions(block: Block):
    for fit in block.fits:
        yield fit.expr
    if block.objective is not None:
        yield block.objective
    for relation in block.equations + block.constraints + block.parameter_constraints:
        yield relation.left
        yield relation.right


def _prediction_constants(block, definitions, conditions):
    """Prepare fixed scalar inputs only. Preserve original let nodes for the model."""
    roots = block.derived_names & (conditions | {arg.value for arg in block.prediction.argument_names()})
    if not roots:
        return definitions
    # Identify inputs whose definitions use the new operators, directly or
    # transitively. Keep the existing scalar path unchanged for all other inputs.
    extended = set()
    for name, expr in definitions:
        pending = [expr]
        while pending:
            node = pending.pop()
            if node.op in _FOLD_CALLS or (node.op == "name" and node.value in extended):
                extended.add(name)
                break
            pending.extend(node.args)
    roots &= extended
    if not roots:
        return definitions

    needed = set(roots)
    for name, expr in reversed(definitions):
        if name in needed:
            needed.update(node.value for node in identifiers(expr))
    inputs = [(name, expr) for name, expr in definitions if name in needed]
    # No model parameters, observation columns, scans or numerical analysis
    # enter the fixed-value path, even through an unselected branch.
    from ._science import _infer
    env = {}
    for name, expr in inputs:
        pending = [expr]
        while pending:
            node = pending.pop()
            if (node.op in CALCULUS or
                    (node.op == "name" and (node.value not in env or node.value in block.sweeps))):
                raise Diagnostic("E052", node.span, "prediction_constant")
            pending.extend(node.args)
        kind = env[name] = _infer(expr, env)
        if name in roots and (kind.shape or kind.complex):
            raise Diagnostic("E028", expr.span, name)

    # Use the same closed arithmetic and lazy masks as the numeric layer. No
    # user Python module, solver, table or objective is opened by this operation.
    import numpy as np
    from ..evaluation import _Formula, _compile
    targets = tuple(Expr("name", name, span=expr.span) for name, expr in inputs if name in roots)
    formula = _Formula(Expr("array", args=targets), [(name, _compile(expr)) for name, expr in inputs])
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            results = formula({})
    except Diagnostic as issue:
        if issue.code != "E051":
            raise
        raise Diagnostic("E026", issue.span, "prediction_constant") from None
    fixed = {node.value: Expr("number", float(value), span=node.span)
             for node, value in zip(targets, results, strict=True)}
    log.debug("bound fixed prediction inputs=%d", len(fixed))
    return tuple((name, fixed.get(name, expr)) for name, expr in definitions)


def bind(block: Block, missing: str) -> Model:
    if block.missing_policy and missing not in ("error", block.missing_policy):
        raise Diagnostic("E052", detail="missing_conflict")
    missing = block.missing_policy or missing
    if block.missing_policy and not block.columns:
        raise Diagnostic("E025", detail="missing_without_table")
    if block.names.phase == "P7":
        from ._science import expand
        expand(block)
    prediction_needed = set()
    if block.prediction is not None:
        definitions = _definitions(block)
        prediction_needed.update(condition.value for table in block.tables for condition in table.conditions
                                 if condition.kind == "name")
        inputs = _prediction_constants(block, definitions, prediction_needed)
        block.prediction.finalize(block if inputs is definitions else replace(block, definitions=dict(inputs)))
    count, tables = _validate_table(block, missing)
    if block.prediction is None:
        definitions = _definitions(block)
    verify_formula_columns(block, tables, definitions)
    used = []
    for expression in _model_expressions(block):
        used.extend(identifiers(expression))
    if block.prediction is not None:
        explicit_parameters = {parameter.name for parameter in block.parameters}
        if block.prediction.use_mp:
            # A predictor can look up any declared symbol dynamically, including
            # indexed parameters and dependencies reached only through mp.derived.
            prediction_needed.update(explicit_parameters)
            prediction_needed.update(block.definitions)
        if block.prediction.strings:
            def check_numeric(nodes):
                for node in nodes:
                    if node.value in block.prediction.strings:
                        raise Diagnostic("E028", node.span, node.value, related=block.declarations[node.value])

            check_numeric(used)
            for expression in (*block.definitions.values(), *block.readouts.values()):
                check_numeric(identifiers(expression))
        for node in block.prediction.argument_names():
            name = node.value
            if block.prediction.is_entry_name(name):
                raise Diagnostic("E020", node.span, name,
                                 related=block.prediction.entry_span(name))
            if name in block.columns:
                continue
            if name in block.arrays:
                prediction_needed.add(name)
                continue
            if name in block.declarations and name not in explicit_parameters:
                prediction_needed.add(name)
                continue
            used.append(node)
        for parameter in block.parameters:
            if block.prediction.is_entry_name(parameter.name):
                raise Diagnostic("E020", parameter.span, parameter.name,
                                 related=block.prediction.entry_span(parameter.name))
    needed = {expr.value for expr in used} | prediction_needed
    for key, expr in reversed(definitions):
        if key in needed:
            deps = list(identifiers(expr))
            needed.update(node.value for node in deps)
            used.extend(deps)
    responses = {fit.column for fit in block.fits}
    inferred = {}
    for node in sorted(used, key=lambda n: (n.span.line, n.span.column)):
        name = node.value
        if name in block.arrays or (name in block.names.indexed and
                                    (name not in block.declarations or name in block.columns)):
            raise Diagnostic("E028", node.span, name, related=block.declarations.get(name.partition("[")[0]))
        if name in block.names.quoted and name not in block.columns:
            raise Diagnostic("E021", block.names.quoted[name], name)
        if name in responses and len(tables) <= 1:
            raise Diagnostic("E023", node.span, name, related=block.needed_columns.get(name))
        if name not in block.declarations:
            if block.task == "calculate":
                raise Diagnostic("E021", node.span, name)
            inferred.setdefault(name, node.span)
            if count + len(inferred) > MAX_PARAMETERS:
                raise Diagnostic("E013", node.span)
    for param in block.parameters:
        if param.name not in needed:
            # Two distinct one-letter variables are normal in a formula. In "a*x+bb"
            # the relevant occurrence for an unused b is bb, not every other letter.
            matches = [pos for key, pos in inferred.items() if max(len(key), len(param.name)) > 1
                       and abs(len(key)-len(param.name)) <= 1 and _one_edit(key, param.name)]
            raise Diagnostic("E024", param.span, param.name, related=matches[0] if len(matches) == 1 else None)
    _check_near(block, inferred)
    # Readout labels are not declarations. An output can use existing
    # definitions and fitted parameters, never create a free parameter.
    extra = {node.value for expr in block.readouts.values() for node in identifiers(expr)}
    for name, expr in reversed(definitions):
        if name in extra:
            extra.update(node.value for node in identifiers(expr))
    # An unreachable derived expression must not introduce phantom parameters or
    # leave invalid dependencies to be evaluated later.
    for name, expr in definitions:
        if name not in needed and name not in extra and next(identifiers(expr), None) is not None:
            raise Diagnostic("E024", block.declarations[name], name)

    if block.names.phase == "P7":
        from ._science import validate_shapes
        validate_shapes(block, definitions)
    parameters = block.parameters + [Parameter(name, inferred=True, span=pos) for name, pos in inferred.items()]
    prediction = (block.prediction.build_spec(block, tables, parameters, inputs)
                  if block.prediction is not None else None)
    return Model(task=block.task, parameters=tuple(parameters), title=block.title,
                 columns=tuple(block.columns), rows=tuple(block.rows), definitions=definitions,
                 fits=tuple(block.fits), objective=block.objective, equations=tuple(block.equations),
                 constraints=tuple(block.constraints), missing=missing, strategy=block.strategy,
                 toolbox=block.names.toolbox, sweeps=tuple(block.sweeps.items()),
                 readouts=tuple(block.readouts.items()), tables=tables,
                 loss=block.loss or "sse", plot_spec=block.plot_spec,
                 parameter_constraints=tuple(block.parameter_constraints),
                 warnings=tuple(block.warnings), prediction=prediction)
