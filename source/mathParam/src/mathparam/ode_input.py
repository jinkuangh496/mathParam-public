"""First/second order scalar equations bound with the same lexer and expression reader."""
from dataclasses import replace

from .data_blocks import bind_tables
from .dynamics import Dynamics, validate_scalar
from .language import parse, read_scalar
from .language._bind import _definitions
from .language._expression import Names, identifiers
from .language._lex import SYSTEM_WORDS, statements
from .language._syntax import Block, DATA_HEADS, Statement
from .logging_api import get_logger
from .model import Diagnostic, Expr, Fit, Model, Relation

log = get_logger(__name__)
WORDS = {zh: key for key, zh in SYSTEM_WORDS.items()}


def _word(token):
    return WORDS.get(token.keyword, token.keyword)


def _name(reader, derivative=False):
    tok = reader.need("id")
    name = reader.names.record(tok)
    if derivative and reader.eat("'"):
        name += "'"
    return name, tok.span


def _scalar(reader):
    tokens = []
    for tok in reader.tokens[reader.pos:]:
        if tok.kind == "'":
            if not tokens or tokens[-1].kind != "id" or tokens[-1].text.endswith("'"):
                raise Diagnostic("E011", tok.span)
            tokens[-1] = replace(tokens[-1], text=tokens[-1].text + "'")
        else:
            tokens.append(tok)
    return read_scalar(tokens, reader.names)


def _bind_system(lines, missing):
    block = Block(Names("P7"), allow_plan=True)
    table = Block(block.names, allow_plan=True)
    states, rhs, conditions, observations = [], [], [], []
    timeline = None
    for index, tokens in enumerate(lines):
        word, position = _word(tokens[0]), tokens[0].span
        reader = Statement(tokens, block)
        if word in ("readout", "读出") or word in DATA_HEADS:
            reader.read(first=index == 0)
            continue
        if word in ("model", "given", "real", "sweep", "扫描", "input", "待补", "note", "说明",
                    "missing", "缺测", "tune", "设置", "using", "选用"):
            reader.read(first=index == 0)
            if block.arrays:
                raise Diagnostic("E050", position, "system_scalar")
            continue
        if word == "table":
            Statement(tokens, table).read(first=False)
            continue
        if word in ("require", "solve"):
            fields = []
            for tok in tokens:
                if tok.kind == "'":
                    if not fields or fields[-1].kind != "id" or fields[-1].text.endswith("'"):
                        raise Diagnostic("E011", tok.span)
                    fields[-1] = replace(fields[-1], text=fields[-1].text+"'")
                else:
                    fields.append(tok)
            Statement(fields, block).read(first=index == 0)
            continue
        reader.take()
        if word == "timeline":
            if timeline is not None:
                raise Diagnostic("E025", position)
            time, pos = _name(reader)
            block.reserve(time, pos)
            reader.need("=")
            start = reader.signed()
            reader.need("..")
            stop = reader.signed()
            if _word(reader.take()) != "step":
                raise Diagnostic("E011", position)
            step = reader.signed()
            timeline = (time, start, stop, step)
        elif word == "flow":
            name, pos = _name(reader)
            block.reserve(name, pos)
            states.append(name)
            reader.need("'")
            if reader.eat("'"):
                velocity = name + "'"
                block.reserve(velocity, pos)
                rhs.append(Expr("name", velocity, span=pos))
                states.append(velocity)
            reader.need("=")
            rhs.append(_scalar(reader))
            continue
        elif word in ("initial", "boundary"):
            name, pos = _name(reader, derivative=True)
            reader.need("(")
            t = reader.signed()
            reader.need(")")
            reader.need("=")
            conditions.append((word, name, t, _scalar(reader), pos))
            continue
        elif word == "observe":
            while True:
                name, pos = _name(reader, derivative=True)
                mark = table.tables[-1].fit_mark if table.tables else 0
                if any(f.column == name for f in table.fits[mark:]):
                    raise Diagnostic("E020", pos, name)
                if len(table.fits) >= 512:
                    raise Diagnostic("E013", pos)
                if name not in observations:
                    observations.append(name)
                weight = reader.column() if reader.word("weight") else None
                table.fits.append(Fit(name, Expr("name", name, span=pos), weight))
                if not reader.eat(","):
                    break
        elif word == "let":
            name, pos = _name(reader)
            block.reserve(name, pos)
            reader.need("=")
            block.definitions[name] = _scalar(reader)
            continue
        else:
            raise Diagnostic("E025", position)

        reader.finish()

    if block.missing_policy and missing not in ("error", block.missing_policy):
        raise Diagnostic("E052", detail="missing_conflict")
    missing = block.missing_policy or missing
    if block.missing_policy and not table.columns:
        raise Diagnostic("E025", detail="missing_without_table")
    if not table.columns and any(f.weight for f in table.fits):
        raise Diagnostic("E025", detail="table_fit")
    if not timeline or not states:
        raise Diagnostic("E025")
    time, start, stop, step = timeline
    parameters = {p.name for p in block.parameters}
    available = parameters | {time}
    definitions = _definitions(block)
    # Compute required symbols for initial and boundary expressions without evaluating them.
    leaves = {}

    def variables(expr):
        validate_scalar(expr)
        required = set()
        for node in identifiers(expr):
            if node.value not in block.declarations:
                raise Diagnostic("E021", node.span, node.value)
            required.update(leaves.get(node.value, (node.value,)))
        return required

    for name, expr in definitions:
        leaves[name] = variables(expr)
    used = set()
    for expr in rhs:
        used.update(variables(expr))
    initial, boundary = {}, []
    for kind, name, t, expr, span in conditions:
        if name not in states:
            raise Diagnostic("E021", span, name)
        required = variables(expr)
        if not required <= (available if kind == "initial" else available | set(states)):
            raise Diagnostic("E021", span, name)
        used.update(required)
        if kind == "initial":
            if t != start or name in initial:
                raise Diagnostic("E026", span, name)
            initial[name] = expr
        else:
            if t not in (start, stop):
                raise Diagnostic("E026", span, name)
            boundary.append((name, "start" if t == start else "stop", expr))
    if (boundary and initial) or (not boundary and initial.keys() != set(states)):
        raise Diagnostic("E026", detail="initial")
    if table.columns and (not observations or time not in table.columns):
        raise Diagnostic("E021", detail=time)
    samples = {}

    def sampled(expr):
        if expr.op == "sample_at":
            state, pos = expr.args
            if state.op != "name" or state.value not in states:
                raise Diagnostic("E021", state.span, "sample_state")
            sign = 1
            if pos.op in ("+", "-") and len(pos.args) == 1:
                sign = -1 if pos.op == "-" else 1
                pos = pos.args[0]
            if pos.op != "number" or not min(start, stop) <= sign*pos.value <= max(start,stop):
                raise Diagnostic("E026", pos.span, "sample_time")
            name = samples.setdefault((state.value, sign*pos.value), f"@time{len(samples)}")
            if len(samples) > 4096:
                raise Diagnostic("E053", state.span, "samples")
            return Expr("name", name, span=expr.span)
        if expr.op == "name":
            dependencies = leaves.get(expr.value,{expr.value})
            if not set(dependencies) <= parameters:
                raise Diagnostic("E021", expr.span, expr.value)
            used.update(dependencies)
        if not expr.args:
            return expr
        return replace(expr, args=tuple(sampled(v) for v in expr.args))

    equations, constraints = [], []
    if table.columns and block.equations:
        raise Diagnostic("E025", detail="fit_solve")
    for relation in (*block.equations, *block.constraints):
        converted = Relation(sampled(relation.left), relation.op, sampled(relation.right))
        if not table.columns and relation.op == "=":
            equations.append(converted)
        else:
            constraints.append(converted)
    if not table.columns and parameters and not (equations or constraints):
        raise Diagnostic("E025", detail="observation_table_required")
    outputs = []
    for name in observations:
        if name not in set(states) | block.definitions.keys() or (table.columns and name not in table.columns):
            raise Diagnostic("E021", detail=name)
        expression = Expr("name", name)
        outputs.append((name, expression))
        used.update(variables(expression))
    for p in block.parameters:
        if p.name not in used:
            raise Diagnostic("E024", p.span, p.name)
    table.loss, table.loss_span = block.loss, block.loss_span
    table.plot_spec, table.plot_span = block.plot_spec, block.plot_span
    table.definitions = block.definitions
    table.derived_names = block.derived_names
    tables = bind_tables(table, missing, dynamic=time)
    system = Dynamics(time, start, stop, step, tuple(states), tuple(rhs),
                      tuple(initial[k] for k in states) if initial else (), tuple(outputs), tuple(boundary),
                      tuple((key, state, t) for (state,t),key in samples.items()))
    fits = tuple(table.fits) if table.columns else ()
    task = "fit" if fits else ("solve" if equations else ("feasible" if constraints else "simulation"))
    return Model(task=task, parameters=tuple(block.parameters), title=block.title,
                 equations=tuple(equations), constraints=tuple(constraints),
                 columns=tuple(table.columns), rows=tuple(table.rows), definitions=definitions, fits=fits,
                 missing=missing, dynamics=system, strategy=block.strategy, sweeps=tuple(block.sweeps.items()),
                 readouts=tuple(block.readouts.items()), tables=tables, loss=block.loss or "sse",
                 plot_spec=block.plot_spec)


def compile_model(source, missing="error", *, disabled_toolboxes=(), base_dir=None):
    # Only a complete registered statement head can select the dynamics grammar.
    # Ordinary identifiers, strings and comments do not trigger it.
    if ("```" not in source or not any(w in source.lower() for w in ("predict", "预测入口"))) and (
            "时轴" in source or "timeline" in source.lower()):
        lines = list(statements(source, phase="P7"))
        if any(_word(line[0]) == "timeline" for line in lines):
            log.debug("binding system statements=%d", len(lines))
            return _bind_system(lines, missing)
    return parse(source, phase="P10", missing=missing, disabled_toolboxes=disabled_toolboxes, base_dir=base_dir)
