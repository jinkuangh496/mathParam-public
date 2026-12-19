"""Read-only, local keyword help for the editor. Selection never runs a model."""
from dataclasses import dataclass
from functools import lru_cache
from time import perf_counter
from types import MappingProxyType
from unicodedata import category

from .catalog import OUTPUT_NAMES
from .i18n import LANGUAGES
from .keyword_help_examples import ENTRIES
from .keyword_help_text import DESCRIPTIONS, LANGUAGE_ORDER, HEADINGS
from .language import _lex
from .language.editor import _scan, _ZH
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)

_DISPLAY = {"groupplot": "groupPlot", "slotplot": "slotPlot",
            "fitrows": "fitRows", "fitwhere": "fitWhere",
            "curvereport": "curveReport", "historyplot": "historyPlot",
            **OUTPUT_NAMES,
            "total": "total / sum", "mean": "mean / average", "each": "each / for",
            **{k: k.upper() for k in ("sse","mse","rmse","mae")}}


@dataclass(frozen=True, slots=True)
class HelpEntry:
    key: str
    title: str
    description: str
    example: str
    aliases: tuple[str, ...]
    category: str


def _fold(spelling: str) -> str:
    return spelling.strip().casefold()


def _valid(text):
    return (isinstance(text, str) and text.strip() and text == text.strip()
            and not any(c in "{}" or category(c) in ("Cc", "Cs", "Cf") for c in text))


def format_description(text: str) -> str:
    """Render each explanation as short bulleted clauses instead of a wall of text."""
    text = text.strip()
    if "\n" in text:
        return text
    clauses, buffer = [], []
    depth = 0
    quote = ""
    for index, char in enumerate(text):
        if quote:
            buffer.append(char)
            if char == quote and (index == 0 or text[index - 1] != "\\"):
                quote = ""
            continue
        if char in "\"'`":
            quote = char
            buffer.append(char)
            continue
        if char in "([{":
            depth += 1
        elif char in ")]}" and depth:
            depth -= 1
        boundary = depth == 0 and (
            char in ";；。！？" or
            (char == "." and (index + 1 == len(text) or text[index + 1].isspace()))
        )
        if boundary:
            if char in "。！？":
                buffer.append(char)
            clause = "".join(buffer).strip()
            if clause:
                clauses.append(clause)
            buffer = []
        else:
            buffer.append(char)
    tail = "".join(buffer).strip()
    if tail:
        clauses.append(tail)
    if not clauses:
        clauses = [text]
    return "\n".join("• " + clause.rstrip(";；") for clause in clauses)


def _validate(rows):
    """Check the whole bundle before any one locale can be used."""
    if set(LANGUAGE_ORDER) != set(LANGUAGES) or len(LANGUAGE_ORDER) != len(LANGUAGES):
        raise ValueError("help_language_set")
    if len(HEADINGS) != len(LANGUAGE_ORDER) or any(
            len(pair) != 2 or not all(map(_valid, pair)) for pair in HEADINGS):
        raise ValueError("help_headings")
    descriptions = {}
    for key, texts in rows:
        if key in descriptions or key not in ENTRIES:
            raise ValueError("help_duplicate_or_unknown_key")
        if len(texts) != len(LANGUAGE_ORDER) or not all(map(_valid, texts)):
            raise ValueError("help_incomplete_translation")
        descriptions[key] = texts
    if set(descriptions) != set(ENTRIES):
        raise ValueError("help_missing_key")
    return descriptions


@lru_cache(maxsize=1)
def _catalog():
    from .catalog import public_index
    from .language._syntax import DATA_HEADS, _LOSSES
    from .strategy import METHODS

    descriptions = _validate(DESCRIPTIONS)
    aliases = {}
    index = {}
    for key,(group,example,extra) in ENTRIES.items():
        if not isinstance(example, str) or not example.strip():
            raise ValueError("help_missing_example")
        spellings = (*extra, METHODS[key]) if group == "method" and key in METHODS else extra
        for word in (key, *spellings):
            if not word.strip() or aliases.setdefault(_fold(word), key) != key:
                raise ValueError("help_spelling_collision")
        for pos, code in enumerate(LANGUAGE_ORDER):
            title = _DISPLAY.get(key, key)
            index[code,key] = HelpEntry(key, title, format_description(descriptions[key][pos]),
                                        example, spellings, group)
    public = public_index()
    syntax = _ZH | {key: entry[0] for key,entry in public["statements"].items()}
    for en, zh in syntax.items():
        if _fold(en) not in aliases or aliases.get(_fold(zh)) != aliases[_fold(en)]:
            raise ValueError("help_missing_keyword")
    for spelling, canonical in (_lex.FUNCTION_OPS | _lex.LOOP_ALIASES).items():
        if aliases.get(_fold(spelling)) != canonical:
            raise ValueError("help_modeling_alias")
    for name in (_lex.FUNCTIONS | _lex.P7_FUNCTIONS | _lex.CONSTANTS | set(METHODS)
                 | set(public["functions"]) | DATA_HEADS | set(_LOSSES)):
        if _fold(name) not in aliases:
            raise ValueError("help_missing_term")
    for spelling,metric in _LOSSES.items():
        if aliases[_fold(spelling)] != metric:
            raise ValueError("help_metric_alias")
    return MappingProxyType(aliases), MappingProxyType(index)


def verify_help() -> dict[str,int]:
    """Return the number of distinct entries in each UI language."""
    started = perf_counter()
    log.debug("keyword help validation started")
    try:
        _catalog.cache_clear()
        _, index = _catalog()
        counts = {code: sum(lang == code for lang, _ in index) for code in LANGUAGES}
    except Exception:
        log.exception("keyword help validation failed elapsed=%.6f", perf_counter()-started)
        raise
    log.debug("keyword help validation completed languages=%d entries=%d elapsed=%.6f",
              len(counts),len(index),perf_counter()-started)
    return counts


def _language(code):
    if not isinstance(code, str) or code not in LANGUAGES:
        raise KeyError("help_language")


def lookup(term: str, language: str = "zh_CN") -> HelpEntry | None:
    """Resolve a spelling, Chinese lookup term, or registered backend identifier."""
    _language(language)
    if not isinstance(term, str):
        return None
    term = _fold(term)
    if len(term) > 2 and term.endswith("()"):
        term = term[:-2].strip()
    aliases, index = _catalog()
    return index.get((language, aliases.get(term)))


def _help_lines(text, skip_numeric=None):
    """Keep output declarations as one term. Their option values are not model keywords."""
    start = depth = 0
    for line in text.splitlines(keepends=True):
        end = start + len(line)
        if not depth and skip_numeric and skip_numeric(line):
            start = end
            continue
        tokens = list(_scan(text, start, end))
        start = end
        if depth or (tokens and tokens[0].word in OUTPUT_NAMES):
            if not depth:
                yield tokens[:1]
            depth += sum((t.kind == "[") - (t.kind == "]") for t in tokens)
            depth = max(0, depth)
        elif tokens:
            yield tokens


def _find(text, aliases):
    words = {}
    operators = {}
    if "```" in text:
        from .prediction_editor import masked_source
        text = masked_source(text)
    # Use the editor's tolerant scanner to keep comments, numeric exponents
    # and quoted titles out of the term list even in an incomplete selection.
    skip = -1
    tokens = [token for line in _help_lines(text) for token in line]
    for index, token in enumerate(tokens):
        if token.start == skip or token.kind in ("string","quoted","number","comment","newline"):
            continue
        if token.raw.casefold() in ("param", "参数") and index + 1 < len(tokens):
            following = tokens[index + 1]
            if following.raw.casefold() in ("require", "约束"):
                key = aliases.get("param require")
                if key is not None:
                    words[key] = None
                skip = following.start
                continue
        spelling = token.raw
        if spelling in ("<",">") and text[token.end:token.end+1] == "=":
            skip = token.end
            spelling += "="
        key = aliases.get(_fold(spelling))
        if key is None:
            continue
        group = ENTRIES[key][0]
        (operators if group == "operator" else words)[key] = None
    return tuple(words or operators)


def selected_entries(text: str, language: str = "zh_CN") -> tuple[HelpEntry, ...]:
    """Resolve terms once in selection order. Plain formulas may yield only operators."""
    _language(language)
    if not isinstance(text, str) or not text.strip():
        return ()
    if len(text) > _lex.MAX_CHARS:
        raise Diagnostic("E053", detail="help_selection")
    direct = lookup(text, language)
    if direct:
        return (direct,)
    aliases,index = _catalog()
    return tuple(index[language,key] for key in _find(text, aliases))


def explain_selection(text: str, language: str = "zh_CN") -> str:
    """Explain every selected term, with English examples and a nonrecursive glossary."""
    start = perf_counter()
    log.debug("keyword help started chars=%d", len(text) if isinstance(text,str) else 0)
    try:
        terms = selected_entries(text,language)
        if not terms:
            log.debug("keyword help no match elapsed=%.6f",perf_counter()-start)
            return ""
        sample_heading, related_heading = HEADINGS[LANGUAGE_ORDER.index(language)]
        aliases,index = _catalog()
        explained = {entry.key for entry in terms}
        seen_examples = set()
        glossary = {}
        sections = []
        for entry in terms:
            sections.append(entry.title + "\n" + entry.description)
            if entry.key in ("loss", "error"):
                # All available objectives are useful when choosing a normalization.
                for name in ENTRIES:
                    option = index[language, name]
                    if option.category == "metric" and name not in explained:
                        glossary[name] = option
            if entry.example not in seen_examples:
                seen_examples.add(entry.example)
                sections.append(sample_heading + "\n" + entry.example)
                for key in _find(entry.example,aliases):
                    if key not in explained:
                        glossary[key] = index[language,key]
        if glossary:
            lines = [f"{entry.title}\n{entry.description}" for entry in glossary.values()]
            sections.append(related_heading + "\n" + "\n\n".join(lines))
        result = "\n\n".join(sections)
    except (KeyError, Diagnostic):
        log.debug("keyword help rejected elapsed=%.6f", perf_counter()-start)
        raise
    except Exception:
        log.exception("keyword help failed elapsed=%.6f", perf_counter()-start)
        raise
    log.debug("keyword help completed selected=%d related=%d elapsed=%.6f",
              len(terms),len(glossary),perf_counter()-start)
    return result
