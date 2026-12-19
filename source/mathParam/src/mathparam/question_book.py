"""One question's table snapshots, address mapping, measured predictions and validated script edits."""
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
import ast
import math
import re

from . import tables, workbook_formulas as formulas
from .documents import _headers
from unicodedata import normalize
from .calculus import AnalysisWork
from .dynamics import RhsBudget
from .editor_actions import _split_comment
from .evaluation import Evaluator
from .fit_metrics import report
from .language._expression import Names
from .language._syntax import Block, Statement
from .logging_api import get_logger
from .model import Diagnostic
from .ode_input import compile_model
from .prediction_binding import roles
from .prediction_editor import safe_statements
from .solvers.adaptive_domain import prepare_mpde
from .tablefile import expand_tables, has_tables
from .worksheet import WorkingCopy, letters, predicate, sort_key

log = get_logger(__name__)


def _parsed_tables(source, model):
    """Keep all source rows, even those omitted by on table, drop_row or mask_response."""
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1]+len(line))
    parts = {}
    metadata = {}
    if model:
        for i,part in enumerate(model.data_blocks):
            spec = model.prediction.tables[i] if model.prediction else None
            key = spec.id if spec else part.index
            parts[key] = part
            if spec:
                metadata[key] = dict(spec.meta)
        if model.prediction:
            for spec,part in model.prediction.auxiliary:
                parts[spec.id] = part
                metadata[spec.id] = dict(spec.meta)
    for idx,ts in enumerate((s for s in safe_statements(source) if s[0].keyword=="table"),1):
        part = parts.get(idx)
        meta = metadata.get(idx,{})
        columns = tuple(part.columns) if part else ()
        responses = tuple(f.column for f in part.fits) if part else ()
        if ts[-2].kind != "]":
            if not part:
                raise Diagnostic("E050",ts[0].span,"bound_table")
            yield Page(idx,part.name,columns,part.rows,meta,responses,None)
            continue
        draft = Block(Names("P7"),allow_plan=True,prediction=object())
        Statement(ts,draft).read(first=True)
        raw = draft.tables[0]
        for c in raw.conditions:
            meta.setdefault(c.name,c.value)
        depth = 0
        for tok in reversed(ts[:-1]):
            depth += (tok.kind=="]")-(tok.kind=="[")
            if depth==0:
                break
        left = offsets[tok.span.line-1]+tok.span.end_column-1
        right = offsets[ts[-2].span.line-1]+ts[-2].span.column-1
        row_lines = [r[0].line-tok.span.line for r in raw.cell_spans]
        p = Page(idx,raw.name,tuple(raw.columns),raw.rows,meta,responses,(left,right,row_lines))
        start = 2 if ts[1].kind=="string" else 1
        if ts[start].kind=="(":
            p.header = tuple(offsets[s.end_line-1]+s.end_column-1 for s in raw.column_spans)
        else:
            p.header = ()
            p.header_pos = offsets[ts[start].span.line-1]+ts[start].span.column-1
        yield p


def _display(v):
    if type(v) is float and v.is_integer() and abs(v)<2**53:
        return str(int(v))
    return tables.display(v)


class Page(WorkingCopy):
    def __init__(self,idx,name,columns,data,meta,responses,region):
        self.index, self.title, self.columns = idx,name,columns
        self.header, self.header_pos = (), None
        self.responses, self.region, self.meta = responses, region, meta
        items = []
        for key,val in meta.items():
            if isinstance(val,(tuple,list)):
                items.extend((f"{key}[{i}]",v) for i,v in enumerate(val,1))
            else:
                items.append((key,val))
        width = max(len(items),len(columns),1)
        def line(values):
            return tuple(_display(v) for v in values)+("",)*(width-len(values))
        rows = [line([name]),line([k for k,v in items]),line([v for k,v in items]),line(columns)]
        rows.extend(line(r) for r in data)
        super().__init__(tables.Sheet(tuple(letters(j) for j in range(width)),tuple(rows)))
        self.mapping = list(range(len(columns)))
        self.original = tuple(tuple(r[j] for j in self.mapping) for r in self.rows[4:])
        self.raw = {}
        self.fields = {}
        self.ready = False

    def project(self):
        tests = [(j,predicate(q)) for j,q in self.filters.items()]
        body = [i for i,row in enumerate(self.rows) if i>=4 and all(
            any(fn(v) for v in row) if j<0 else fn(row[j]) for j,fn in tests)]
        if self.sort:
            j,desc = self.sort
            body.sort(key=lambda i:sort_key(self.rows[i][j]),reverse=desc)
        self.order = list(range(4))+body

    def insert_column(self,j):
        self.grow(1)
        for r,row in enumerate(self.rows):
            row.insert(j,row.pop())
            if r>=4:
                for col,v in enumerate(row):
                    row[col] = formulas.shift(v,insert=j)
        self.mapping = [i+(i>=j) for i in self.mapping]
        self.raw = {(i,k+(k>=j)):formulas.shift(v,insert=j) for (i,k),v in self.raw.items()}
        self.filters.clear()
        self.sort = None
        self.project()
        self.ready = False

    def matrix(self,mode):
        if mode==0:
            return self.rows
        rows = [r.copy() for r in self.rows]
        for key in self.responses:
            col = self.mapping[self.columns.index(key)]
            values = self.fields.get(key,{}).get("predictions" if mode==1 else "residuals",())
            for i,row in enumerate(rows[4:]):
                row[col] = _display(values[i]) if i<len(values) else ""
        return rows

    def write_layout(self,current,blocked=()):
        """Return the projected sheet columns and header edits in original script offsets."""
        if not current:
            return tuple(self.mapping), self.columns, []
        extras = [j for j in range(len(self.headers)) if j not in self.mapping and
                  (str(self.rows[3][j]).strip() or any(str(row[j]).strip() for row in self.rows[4:]))]
        if not extras:
            return tuple(self.mapping), self.columns, []
        if not self.region:
            raise Diagnostic("E050",detail="bound_table")
        labels = dict(zip(self.mapping,self.columns))
        taken = set(self.columns) | set(self.meta) | set(blocked)
        for j in extras:
            name = normalize("NFC",str(self.rows[3][j]).strip())
            if name:
                _headers((name,))
                if name in taken:
                    raise Diagnostic("E020",detail=name)
                labels[j] = name
                taken.add(name)
        serial = 1
        for j in extras:
            if j not in labels:
                while f"aux{serial}" in taken:
                    serial+=1
                labels[j]=f"aux{serial}"
                taken.add(labels[j])
        indices = tuple(sorted(labels))
        names = tuple(labels[j] for j in indices)
        _headers(names)

        def spelling(j):
            name=labels[j]
            return name if name.isidentifier() else chr(96)+name+chr(96)

        if not self.header:
            header = "("+", ".join(spelling(j) for j in indices)+") "
            edits = [(self.header_pos,self.header_pos,header)]
        else:
            # Retain quoted identifiers, comments, with clauses and original whitespace.
            edits=[]
            for i,pos in enumerate(self.header):
                end = self.mapping[i+1] if i+1<len(self.mapping) else len(self.headers)
                text = "".join(", "+spelling(j) for j in extras if self.mapping[i]<j<end)
                if text:
                    edits.append((pos,pos,text))
        return indices,names,edits

    def data(self,rows,indices=None):
        indices = self.mapping if indices is None else indices
        result = [tuple(str(row[j]).strip() for j in indices) for row in rows[4:]]
        while len(result)>len(self.original) and not any(result[-1]):
            result.pop()
        if not result:
            raise Diagnostic("E031")
        for i,row in enumerate(result,5):
            for j,item in enumerate(row):
                if not item:
                    continue
                try:
                    formulas.number(item)
                    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",item):
                        raise ValueError
                except ValueError:
                    raise ValueError(f"{self.index} · {letters(indices[j])}{i} #NUM!") from None
        return tuple(result)

    def update_body(self,source,values,*,commas=False):
        if values==self.original and (not commas or not self.region):
            return None
        if self.region is None:
            raise Diagnostic("E050",detail="bound_table")
        a,b,lines = self.region
        old = source[a:b].split("\n")
        if len(old)==1:
            if len(values)==1:
                return a,b,", ".join(values[0])
            return a,b,"\n"+"".join("    "+", ".join(row)+"\n" for row in values)
        for row,idx in enumerate(lines):
            line = old[idx]
            comment = _split_comment(line)[1]
            indent = line[:len(line)-len(line.lstrip())]
            text = ", ".join(values[row]) if row<len(values) else ""
            old[idx] = indent+text+("  "+comment if comment else "")
        indent = re.match(r"\s*",old[lines[0]])[0] if lines else "    "
        for row in values[len(lines):]:
            old.insert(-1,indent+", ".join(row))
        log.debug("workbook table=%d write rows=%d", self.index,len(values))
        return a,b,"\n".join(old)


class QuestionBook:
    def __init__(self,source,base_dir=None,missing="error",record=None,*,disabled=()):
        self.disabled = disabled
        self.source, self.base_dir, self.missing = source,base_dir,missing
        self.external = has_tables(source)
        self.text = expand_tables(source,base_dir).source if self.external else source
        self.issue = self.model = None
        self.cache = None
        self.names, self.initial, self.best = (),(),()
        self.constants = {}
        try:
            self.model = self.compile(self.text)
        except Diagnostic as exc:
            self.issue = exc
            log.info("workbook data-only mode reason=%s",exc.code)
        self.pages = list(_parsed_tables(self.text,self.model))
        if not self.pages:
            raise Diagnostic("E031",detail="table")
        if self.model:
            m = self.model
            self.constants = roles(m)["constants"]
            self.names = m.parameter_names
            self.initial = prepare_mpde(replace(m,strategy=replace(
                m.strategy,stages=(),target=None),constraints=(),parameter_constraints=())).initial
            if record and record.get("fingerprint")==m.fingerprint:
                point = record.get("point") or record.get("best_feasible")
                if point and len(point["parameters"])==len(self.names):
                    self.best = tuple(point["parameters"])
                    self.publish(record.get("plot_tables",()))
        self.trust = self.identity(self.model)
        log.info("workbook opened tables=%d parameters=%d best=%s",len(self.pages),len(self.names),bool(self.best))

    @staticmethod
    def identity(model):
        if not model or not model.prediction:
            return ""
        return sha256(repr([(s.name,s.digest,s.filename) for s in model.prediction.sources]).encode()).hexdigest()

    def compile(self,text):
        return compile_model(text,missing=self.missing,base_dir=self.base_dir,disabled_toolboxes=self.disabled)

    def projection(self,matrices,*,commas=False):
        source = self.text
        for page,rows in reversed(list(zip(self.pages,matrices,strict=True))):
            change = page.update_body(self.text,page.data(rows),commas=commas)
            if change:
                a,b,body = change
                source = source[:a]+body+source[b:]
        return source

    def write_plan(self, *, current=False):
        """Validate the entire change before letting the editor make a single undoable edit."""
        if self.external:
            raise Diagnostic("E050",detail="bound_table")
        blocked = set(self.names) | set(self.constants)
        if self.model:
            blocked.update(k for k,_ in self.model.definitions)
        edits,expected = [],[]
        for p in self.pages:
            mapping,names,header_edits = p.write_layout(current,blocked)
            if not p.ready and (any(j in mapping for _,j in p.raw)
                                or any(str(row[j]).strip().startswith("=")
                                       for row in p.rows[4:] for j in mapping)):
                raise Diagnostic("E052",detail="calculate_first")
            data = p.data(p.rows,mapping)
            expected.append((mapping,names,data))
            edits.extend(header_edits)
            change = p.update_body(self.text,data,commas=True)
            if change:
                edits.append(change)
        text = self.text
        for a,b,part in sorted(edits,reverse=True):
            text = text[:a]+part+text[b:]
        if text==self.text:
            return text,None,expected
        fresh = QuestionBook(text,self.base_dir,self.missing,disabled=self.disabled)
        if self.model and fresh.issue:
            raise fresh.issue
        if fresh.trust!=self.trust or len(fresh.pages)!=len(expected):
            raise Diagnostic("E041")

        def numeric(rows):
            return tuple(tuple(float(x) if x else None for x in row) for row in rows)

        for page,(_,names,data) in zip(fresh.pages,expected,strict=True):
            if page.columns!=names or (page.original!=data and numeric(page.original)!=numeric(data)):
                raise Diagnostic("E030")
        log.info("validated workbook write current=%s tables=%d edits=%d",current,len(expected),len(edits))
        return text,fresh,expected

    def updated(self, *, current=False):
        return self.write_plan(current=current)[0]

    def rebase(self,fresh,expected):
        """Only saved columns become script columns. Keep formula text in this window alone."""
        for p,q,(mapping,names,_) in zip(self.pages,fresh.pages,expected,strict=True):
            p.region,p.original = q.region,q.original
            p.header,p.header_pos = q.header,q.header_pos
            p.mapping,p.columns = list(mapping),names
            for j,name in zip(mapping,names):
                p.rows[3][j] = name
        self.source,self.text = fresh.source,fresh.text
        self.model,self.issue,self.cache = fresh.model,fresh.issue,None
        self.initial,self.names,self.constants = fresh.initial,fresh.names,fresh.constants
        self.best = ()

    def publish(self,plots):
        for p in self.pages:
            p.fields = {}
        for i,table in enumerate(plots):
            spec = self.model.prediction.tables[i] if self.model.prediction else None
            page = self.pages[(spec.id if spec else table["index"])-1]
            start = spec.start-1 if spec else 0
            for field in table["responses"]:
                page.fields[field["column"]] = {
                    k:[None]*start+list(field[k]) for k in ("predictions","residuals")}

    def calculate(self,point,*,trusted="",cancel=None):
        """Evaluate only on user request. Reuse compiled data while text is unchanged."""
        if self.identity(self.model)!=self.trust or (self.trust and self.trust!=trusted):
            raise Diagnostic("E040",detail="trust_python")
        if len(point)!=len(self.names) or not all(math.isfinite(v) for v in point):
            raise Diagnostic("E026")
        if self.model:
            for x,p in zip(point,self.model.expanded_parameters,strict=True):
                if ((p.lower is not None and x<p.lower) or (p.upper is not None and x>p.upper)
                        or (p.kind in ("integer","binary","whole") and x!=int(x))
                        or (p.kind=="choice" and x not in p.choices)):
                    raise Diagnostic("E026",p.span,p.name)
        params = {**self.constants,**dict(zip(self.names,point))}
        matrices = []
        for p in self.pages:
            rows = [r.copy() for r in p.rows]
            for (i,j),formula in p.raw.items():
                rows[i][j] = formula
            while len(rows)>len(p.original)+4 and not any(rows[-1]):
                rows.pop()
            matrices.append(rows)
        columns = self.python_columns(matrices,point,cancel)
        values = [formulas.calculate(rows,{**params,**p.meta},p.title,columns.get(p.index,{}))
                  for p,rows in zip(self.pages,matrices)]
        text = self.projection(values)
        plots,objective = (),None
        if self.model and self.model.fits:
            if self.cache is None or self.cache[0]!=text:
                model = self.model if text==self.text else self.compile(text)
                if self.identity(model)!=self.trust or tuple(model.parameter_names)!=tuple(self.names):
                    raise Diagnostic("E041")
                self.cache = (text,Evaluator(model))
            ev = self.cache[1]
            predictor = ev.predictor
            vector = ev.quantize(point)
            if not ev.parameter_check(vector)[0]:
                raise Diagnostic("E026")
            with (predictor.authorized(cancel) if predictor else nullcontext()):
                sample = ev(vector,work=AnalysisWork(cancel=cancel,rhs=RhsBudget(200000,cancel)))
                objective = sample.objective
                result = report(ev, sample)
                if predictor and result.get("selection_stats"):
                    predictor.report(result, sample)
                plots = result["plot_tables"]
        log.info("workbook calculation tables=%d model=%s objective=%s",len(values),bool(plots),objective)
        return matrices,values,plots,objective

    def accept(self,result):
        matrices,values,plots,objective = result
        for page,raw,calculated in zip(self.pages,matrices,values):
            page.raw = {(i,j):v for i,row in enumerate(raw) if i>=4 for j,v in enumerate(row)
                        if str(v).strip().startswith("=")}
            page.rows = calculated
            page.ids = page.ids[:len(page.rows)]
            page.ready = True
            page.project()
        self.publish(plots)

    def python_columns(self,matrices,point,cancel):
        """PY("fn") calls a top-level vector function in the same trusted prediction module."""
        todo = {}
        for p,rows in zip(self.pages,matrices):
            for _,_,key in formulas.python_cells(rows):
                todo.setdefault(key,set()).add(p.index)
        if not todo:
            return {}
        if not self.trust:
            raise Diagnostic("E050",detail="predict")
        import numpy as np
        from .prediction_runtime import PredictionSession
        from .prediction_schema import PredictionCall, PredictionSpec, PredictionTable
        model = self.model
        sources,calls,meta,data = [],[],[],[]
        for key,ids in todo.items():
            matches = [s for s in model.prediction.sources if s.role == "entry" and any(
                isinstance(fn,ast.FunctionDef) and fn.name==key for fn in ast.parse(s.code).body)]
            if len(matches)!=1:
                raise ValueError(f"PY · {key} #NAME?")
            sources.append(replace(matches[0],name=key))
            calls.append(PredictionCall(key,(),("value",),tuple(sorted(ids))))
        for p,rows in zip(self.pages,matrices):
            size = len(rows)-4
            cols = {}
            for name,j in zip(p.columns,p.mapping):
                def original(i):
                    x = str(rows[i+4][j]).strip()
                    if x.startswith("="):
                        x = p.original[i][p.mapping.index(j)] if i<len(p.original) else ""
                    return float(x) if x else np.nan
                cols[name] = np.array([original(i) for i in range(size)])
            meta.append(PredictionTable(p.index,tuple(p.meta.items()),total=size))
            data.append(dict(id=p.index,name=p.title,meta=p.meta,columns=cols,
                             row_numbers=np.arange(1,size+1),positions=np.arange(1,size+1)))
        sources.extend(s for s in model.prediction.sources if s.role == "dependency")
        spec = PredictionSpec(tuple(sources),tuple(calls),tuple(meta),use_mp=True,
                              context_params=tuple(self.names),context_title=model.title,
                              context_constants=tuple({**self.constants,**dict(model.prediction.strings)}.items()))
        result = {}
        with PredictionSession(spec,data,cancel=cancel) as session:
            raw = session.evaluate(dict(zip(self.names,point)))
            for call,by_table in zip(calls,raw,strict=True):
                for idx in call.table_ids:
                    a = by_table[idx]["values"]["value"]
                    if len(a)!=len(self.pages[idx-1].rows)-4:
                        raise Diagnostic("E028",detail="PY")
                    result.setdefault(idx,{})[call.name]=a
        return result
