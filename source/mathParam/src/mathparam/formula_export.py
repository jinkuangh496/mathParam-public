"""Render one selected mathParam formula. No evaluation, file access or clipboard calls."""
from dataclasses import replace
from time import perf_counter
from unicodedata import category

from .formula_export_code import render_code
from .formula_export_layout import render_layout
from .i18n import LANGUAGES
from .language._expression import Names
from .language._lex import (COMPARISON_OPS, CONSTANTS, FUNCTION_OPS, FUNCTIONS,
                            P7_FUNCTIONS, SYSTEM_WORDS, fence_regions, phrase_keyword, statements)
from .language._syntax import Block, Statement
from .logging_api import get_logger
from .model import Diagnostic, Expr

log = get_logger(__name__)

TARGETS = ("preview", "latex", "word", "word_linear", "mathtype", "matlab",
           "mathematica", "maple", "python", "mathml", "omml")
_ALIASES = {"word": "omml", "mathtype": "mathml"}
_HEADS = {"fit", "given", "let", "readout", "minimize", "maximize", "show",
          "solve", "require", "flow", "initial", "boundary"}
_RELATIONS = {"=", "<", ">", "<=", ">="}
_SPELLINGS = {**{zh: en for en, zh in SYSTEM_WORDS.items()}, "读出": "readout"}
_MAX_INPUT = 16_384
_MAX_OUTPUT = 1_048_576


class _SelectionReader(Statement):
    """Preserve the built-in toolbox spelling without enabling it or expanding its body."""

    def _function(self, token, depth, start):
        if token.keyword != "drift_reading":
            return super()._function(token, depth, start)
        args = []
        height = 0
        for index in range(5):
            if index:
                self.need(",", "E022")
            if self.token.kind in (",", ")", "end"):
                raise Diagnostic("E022", token.span, "drift_reading")
            argument, child_height = self._argument(depth + 1, start)
            height = max(height, child_height)
            args.append(argument)
        self.need(")", "E022")
        return Expr("drift_reading", args=tuple(args), span=token.span), height+1

    def constraint(self):
        """Let the statement grammar own aliases, scope and closed loop bounds."""
        self.read(first=False)
        self.finish()
        constraints = self.block.constraints or self.block.parameter_constraints
        if len(constraints) != 1:
            raise Diagnostic("E011", self.token.span, "relation")
        relation = constraints[0]
        left, right = relation.left, relation.right
        log.debug("formula constraint parsed loop=%s predicate=%s",
                  left.op == "_each", left.op == "_predicate")
        if left.op == "_predicate":
            return None, None, left.args[0]
        if left.op == "_each":
            # A suffix quantifies the complete comparison, including any
            # references to the same index on its right hand side.
            if right.op != "_each" or left.value != right.value or left.args[1:] != right.args[1:]:
                raise Diagnostic("E011", left.span, "relation")
            test = Expr(COMPARISON_OPS[relation.op], args=(left.args[0], right.args[0]), span=left.span)
            loop = replace(left, args=(test, *left.args[1:]))
            return None, None, Expr("all", args=(loop,), span=left.span)
        return left, relation.op, right


def _flow_rates(tokens):
    """Keep a velocity reference distinct from a quoted or user-defined name."""
    after_equal = False
    folded = []
    derivatives = set()
    for token in tokens:
        if token.kind == "'" and after_equal:
            if folded[-1].kind != "id" or folded[-1].span in derivatives:
                raise Diagnostic("E011", token.span, "derivative")
            derivatives.add(folded[-1].span)
            folded[-1] = replace(folded[-1], text=folded[-1].text + "'")
        else:
            folded.append(token)
        if token.kind == "=":
            after_equal = True
    return folded, derivatives


def _symbolic_predictor(text, issue):
    """A selected fit may refer to a predictor declared elsewhere in the notebook.

    Use the regular fit grammar for its arguments and suffixes. No external path
    is resolved, and this representation is never sent to a code generator.
    """
    from .language._prediction import PredictionState, ScannedPredictions
    lines = list(statements(text, phase="P7"))
    if len(lines) == 1:
        tokens = lines[0]
        if (len(tokens) == 5 and tokens[0].keyword == "given" and tokens[1].kind == "id"
                and (tokens[2].kind == "=" or tokens[2].keyword == "as") and tokens[3].kind == "string"):
            import json
            return (Expr("name", tokens[1].text), "=",
                    Expr("binding_text", json.dumps(tokens[3].text, ensure_ascii=False)), None, True)
    if len(lines) != 1 or lines[0][0].keyword != "fit":
        raise issue
    tokens = lines[0]
    equal = next((i for i,t in enumerate(tokens) if t.kind == "="), None)
    if equal is None or equal+2 >= len(tokens):
        raise issue
    fn = tokens[equal+1]
    if (fn.kind != "id" or fn.text.startswith("__") or tokens[equal+2].kind != "(" or fn.keyword in FUNCTIONS
            or fn.keyword in FUNCTION_OPS or fn.keyword in P7_FUNCTIONS or fn.keyword == "drift_reading"):
        raise issue
    state = PredictionState(ScannedPredictions((), (), ""))
    state.entries[state.entry_name(fn)] = None
    block = Block(Names("P7"), prediction=state)
    reader = Statement(tokens, block)
    reader.fit(reader.take())
    if not state.calls:
        raise issue
    # Retain only parsed tokens. Comments and other non-formula text must
    # never be copied from the original selection into the fallback display.
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    def binding(items):
        value = "".join(t.leading + lines[t.span.line-1][t.span.column-1:t.span.end_column-1]
                        for t in items)
        return Expr("binding_text", value.strip())

    return binding(tokens[1:equal]), "=", binding(tokens[equal+1:-1]), None, True


def _read(text: str):
    if not isinstance(text, str):
        raise Diagnostic("E052", detail="formula_text")
    if len(text) > _MAX_INPUT:
        raise Diagnostic("E053", detail="formula")
    if any(category(c) in ("Cf", "Cs") or ord(c) in (0xFFFE, 0xFFFF) for c in text):
        raise Diagnostic("E001", detail="formula_character")
    if "```" in text and fence_regions(text):
        raise Diagnostic("E035", detail="formula_target")
    it = statements(text, phase="P7")
    tokens = next(it, None)
    if not tokens:
        raise Diagnostic("E011", detail="empty_formula")
    second = next(it, None)
    if second:
        raise Diagnostic("E011", second[0].span, "one_formula")
    if any(t.kind == "string" for t in tokens):
        raise Diagnostic("E011", detail="string")
    word = _SPELLINGS.get(tokens[0].keyword, tokens[0].keyword)
    head = word if word in _HEADS and tokens[1].kind != "=" else ""
    derivatives = set()
    if head == "flow":
        tokens, derivatives = _flow_rates(tokens)
    reader = _SelectionReader(tokens, Block(Names("P7")))
    constraint = head == "require" or phrase_keyword(*tokens[:2]) == "parameter_require"
    if head and not constraint:
        reader.take()
    weight = None
    relation = None
    left = None
    if head in ("flow", "initial", "boundary"):
        symbol = reader.need("id")
        name = reader.names.record(symbol)
        primes = 0
        if reader.eat("'"):
            primes = 1
            if head == "flow" and reader.eat("'"):
                primes += 1
        if head == "flow":
            if not primes:
                raise Diagnostic("E011", symbol.span, "derivative")
            left = Expr("prime", name, (Expr("number", primes),), symbol.span)
        else:
            reader.need("(")
            time = Expr("number", reader.signed())
            reader.need(")")
            left = Expr("condition", name, (Expr("number", primes), time), symbol.span)
        relation = reader.need("=").kind
    elif head in ("fit", "given", "let", "readout"):
        if reader.token.kind not in ("id", "quoted"):
            raise Diagnostic("E011", reader.token.span)
        left = reader.reference(reader.take())
        if head != "fit" and reader.word("as"):
            relation = "="
        else:
            relation = reader.need("=").kind

    if constraint:
        left, relation, right = reader.constraint()
    else:
        right = reader.expression(weight_suffix=head == "fit")
    if head == "fit" and reader.word("weight"):
        if reader.token.kind not in ("id", "quoted"):
            raise Diagnostic("E011", reader.token.span)
        weight = reader.reference(reader.take())
    if not relation and head in ("", "solve") and reader.token.kind in _RELATIONS:
        left, relation = right, reader.take().kind
        right = reader.expression()
    if head == "solve" and relation != "=":
        raise Diagnostic("E011", reader.token.span, "equation")
    reader.finish()
    # Reader stores a numeric value for pi. Restore the symbolic constant only at its own token.
    constants = {t.span for t in tokens if t.keyword in CONSTANTS}

    def restore(node):
        if not node:
            return None
        if node.op == "number" and node.span in constants:
            return Expr("pi", span=node.span)
        if node.op == "name" and node.span in derivatives:
            return Expr("prime", node.value[:-1], (Expr("number", 1),), node.span)
        return replace(node, args=tuple(restore(child) for child in node.args)) if node.args else node

    assignment = relation == "=" and not constraint and head not in ("solve", "initial", "boundary") and (
        left.op in ("name", "prime") or (left.op == "_index" and head in ("let", "given"))
    )
    return restore(left), relation, restore(right), weight, assignment


def export_formula(text: str, target: str, *, language: str = "zh_CN") -> str:
    """Format one expression or relation. A Diagnostic signals an unsupported or ambiguous export."""
    start = perf_counter()
    log.debug("formula export started chars=%d", len(text) if isinstance(text, str) else 0)
    try:
        if not isinstance(language, str) or language not in LANGUAGES or not isinstance(target, str):
            raise Diagnostic("E052", detail="formula_option")
        name = target.strip().lower()
        if name not in TARGETS:
            raise Diagnostic("E035", detail="formula_target")
        name = _ALIASES.get(name, name)
        try:
            parts = _read(text)
        except Diagnostic as issue:
            if (name in ("python", "matlab", "mathematica", "maple")
                    or issue.code not in ("E011", "E022")):
                raise
            parts = _symbolic_predictor(text, issue)
        if name in ("python", "matlab", "mathematica", "maple"):
            result = render_code(name, *parts)
        else:
            result = render_layout(name, *parts)
        if len(result) > _MAX_OUTPUT:
            raise Diagnostic("E053", detail="formula_output")
    except Diagnostic as issue:
        log.debug("formula export rejected code=%s elapsed=%.6f", issue.code, perf_counter()-start)
        raise
    except RecursionError:
        raise Diagnostic("E013", detail="formula_depth") from None
    except Exception:
        log.exception("formula export failed elapsed=%.6f", perf_counter()-start)
        raise
    log.debug("formula export complete target=%s chars=%d elapsed=%.6f", name, len(result), perf_counter()-start)
    return result
