"""Analysis presentation only. All values are taken from the working snapshot."""
from .analysis import sensitivity_rows
from .chart import _fraction, _limits
from .report import number


def group_name(group):
    title = " · ".join(str(v) for v in (group["table"], group["table_name"]) if v)
    return f'{title} · {group["response"]}'


def _scope(data, group, choice):
    groups = data["sensitivity_groups"]
    if group or choice or len(groups) == 1:
        return groups[max(0, group - 1)]
    return None


def _ranked(data, scope, metric):
    if scope:
        rows = sensitivity_rows(data["parameter_names"], data["parameters"],
                                scope["absolute_rms"], scope["normalized_rms"])
    else:
        rows = data["sensitivity"]
    if metric:
        return sorted(rows, key=lambda row: -row["absolute_rms"])
    return rows


def _observations(data, scope=None):
    for obs, jac in zip(data["observations"], data["jacobian"], strict=True):
        if scope and (obs.get("table", 1), obs["response"]) != (scope["table"], scope["response"]):
            continue
        yield obs, jac


def summary(data, t, choice=0, group=0, metric=0):
    yield f'{t("evaluations")}  {data["fe"]}       {t("analysis_count")}  {data["analysis_count"]}'
    if "candidates" in data:
        yield f'{t("training")}  {len(data["train_rows"])}     {t("validation")}  {len(data["validation_rows"])}'
        yield t("use_training")
        if data["candidates"]:
            chosen = data["candidates"][choice]
            yield ""
            yield chosen["formula"]
            yield f'{t("domain")}   {number(chosen["x_range"])}'
            yield ""
            for index, candidate in enumerate(data["candidates"]):
                marker = "›  " if index == choice else "   "
                yield f'{marker}{t(candidate["family"])}     {t("complexity")}  {candidate["complexity"]}'
                yield (f'   RMSE    {t("training")}  {number(candidate["train_rmse"], 6)}'
                       f'    {t("validation")}  {number(candidate["validation_rmse"], 6)}')
        for item in data["failures"]:
            yield t(item["family"]) + "   " + item["reason"]
        return
    if data["parameter_names"] and data["kind"] != "sensitivity":
        yield "   ".join(f"{n} = {number(v)}" for n, v in zip(data["parameter_names"], data["parameters"]))
    kind = data["kind"]
    if kind in ("sensitivity", "confidence"):
        yield f'{t("rank")}  {data["rank"]}    {t("dof")}  {data["dof"]}'
        if not data["identifiable"]:
            yield t("not_identifiable")
        scope = None
        if kind == "sensitivity":
            scope = _scope(data, group, choice)
            rows = _ranked(data, scope, metric)
            if scope:
                yield f'{group_name(scope)}    RMS({t("observed")}) = {number(scope["observed_rms"],8)}'
            if choice:
                name = data["parameter_names"][choice - 1]
                yield f'∂{scope["response"]} / ∂{name}    ·    {name} = {number(data["parameters"][choice-1])}'
            yield ""
            for i, row in enumerate(rows, 1):
                tag = "—" if not metric and row["rank"] is None else str(i)
                yield f'{tag}    {row["name"]} = {number(row["value"])}'
                yield (f'    {t("sens_normal")}   {number(row["normalized_rms"],8)}'
                       f'      {t("sens_absolute")}   {number(row["absolute_rms"],8)}')
            yield ""
            yield t("sens_scale")
            yield t("sens_units")
            if any(r["rank"] is None for r in rows) or (not scope and data["normalized_count"] < len(data["jacobian"])):
                yield t("sens_zero")
            if not scope and data["normalized_count"] < len(data["jacobian"]):
                yield f'{t("sens_normal")}    {data["normalized_count"]} / {len(data["jacobian"])}'
            yield t("sens_tip")
        if kind == "confidence":
            yield f'{data["level"]*100:g}%    {t("confidence_interval")}   ·   Student t'
            for row in data["intervals"]:
                yield f'{row["name"]}     [{number(row["lower"],8)}, {number(row["upper"],8)}]'
                yield f'{t("standard_error")}   {number(row["standard_error"],8)}'
        yield ""
        columns = range(len(data["parameter_names"]))
        if choice and kind == "sensitivity":
            columns = [choice - 1]
        yield "J    " + "    ".join((t("row"), *(data["parameter_names"][j] for j in columns)))
        for i, (obs, jac) in enumerate(_observations(data, scope)):
            if i == 500:
                yield f'… 500 / {scope["count"] if scope else len(data["observations"])}'
                break
            prefix = f'{t("table")} {obs["table"]}  ' if "table" in obs else ""
            yield (f'{prefix}{obs["row"]}  {obs["response"]}   ' +
                   "     ".join(number(jac[j], 7) for j in columns))
        return
    if kind == "predict":
        if data.get("fixed_inputs"):
            yield "   ".join(f"{k}={number(v)}" for k,v in data["fixed_inputs"].items())
        yield f'{t("value_range")}   {number(data["range"])}'
        yield "    ".join((data["input"], *data["responses"]))
        for item in data["samples"][:500]:
            values = [number(item["x"])] + [number(x, 9) for x in item["predictions"]]
            if item["extrapolated"]:
                values.append(t("extrapolation"))
            yield "    ".join(values)
    else:
        if data["fixed"]:
            yield "   ".join(f"{k}={number(v)}" for k, v in data["fixed"].items())
        yield f'{data["x_parameter"]}    {data.get("y_parameter","")}    {t("target")}'
        for item in data["samples"][:500]:
            values = [number(item["x"], 7)]
            if "y" in item:
                values.append(number(item["y"], 7))
            values.append(number(item["objective"], 7))
            if not item["feasible"]:
                values.append(t("feasible_no"))
            yield "     ".join(values)
    if len(data["samples"]) > 500:
        yield f'… 500 / {len(data["samples"])}'


def bar_capacity(canvas):
    scale = canvas.winfo_fpixels("1i") / 96
    return max(1, int((canvas.winfo_height()/scale-62) // 28))


def _bars(canvas, data, t, text, colors, group, metric, offset):
    rows = _ranked(data, _scope(data, group, 0), metric)
    key = "absolute_rms" if metric else "normalized_rms"
    peak = max((row[key] or 0.0) for row in rows) or 1.0
    width, height = canvas.winfo_width(), canvas.winfo_height()
    scale = canvas.winfo_fpixels("1i") / 96
    limit = bar_capacity(canvas)
    first = min(offset, max(0, len(rows)-limit))
    visible = rows[first:first+limit]
    text(width/2, 19*scale, t("sens_absolute" if metric else "sens_normal"))
    left, right = min(125*scale, width*.31), width-min(90*scale, width*.30)
    pitch = min(42*scale, (height-60*scale)/len(visible))
    name_length = max(3, int((left-18*scale)/(12*scale)))
    for i, row in enumerate(visible):
        y = 34*scale + pitch*(i+.5)
        name = row["name"]
        text(7*scale, y, name if len(name)<=name_length else name[:name_length-1]+"…", "w")
        value = row[key]
        bar = dict(outline="", tags="analysis")
        half = min(pitch*.26, 9*scale)
        canvas.create_rectangle(left, y-half, right, y+half, fill=colors.border, **bar)
        if value is not None:
            canvas.create_rectangle(left, y-half, left+(right-left)*(value/peak), y+half,
                                    fill=colors.primary if metric else colors.success, **bar)
        text(width-6*scale, y, number(value, 5), "e")
    if len(rows) > limit:
        text(width/2, height-14*scale, f'{first+1}–{first+len(visible)} / {len(rows)}   {t("sens_scroll")}')


def plot(canvas, data, t, colors, font, choice=0, group=0, metric=0, offset=0):
    canvas.delete("analysis")
    width, height = canvas.winfo_width(), canvas.winfo_height()
    if width < 180 or height < 120:
        return
    scale = canvas.winfo_fpixels("1i") / 96
    style = dict(tags="analysis")

    def text(x, y, value, anchor="center"):
        canvas.create_text(x, y, text=value, font=(font, 9), anchor=anchor, fill=colors.fg, **style)

    def line(x, y, xx, yy, color, thickness=1):
        canvas.create_line(x, y, xx, yy, fill=color, width=thickness*scale, **style)

    if not data:
        text(width/2, height/2, t("result_hint"))
        return
    kind = data.get("kind")
    if kind == "surface":
        _surface(canvas, data, width, height, text, line, colors, t)
        return
    if kind == "confidence":
        intervals = data["intervals"]
        lo, hi = _limits([i[k] for i in intervals for k in ("lower", "upper")])
        left, right = width*.22, width*.9
        text(width/2, 22*scale, f'{data["level"]*100:g}%    {t("confidence_interval")}')
        count = min(int(height/(32*scale)), len(intervals))
        for idx, row in enumerate(intervals[:count]):
            y = height * (.15+.7*(idx+.5)/count)
            text(8, y, row["name"][:12], "w")
            a, m, b = [left+(right-left)*_fraction(row[k], lo, hi) for k in ("lower","estimate","upper")]
            line(a,y,b,y,colors.primary,2)
            for x in (a,b):
                line(x,y-6,x,y+6,colors.primary)
            canvas.create_oval(m-5,y-5,m+5,y+5,fill=colors.success,outline=colors.bg,**style)
        text(left, height-15*scale, number(lo,5))
        text(right, height-15*scale, number(hi,5))
        return
    series = []
    if kind == "sensitivity":
        if not choice:
            _bars(canvas, data, t, text, colors, group, metric, offset)
            return
        scope = _scope(data, group, choice)
        pairs = [(obs.get("x", obs["row"]), jac[choice-1]) for obs, jac in _observations(data, scope)]
        label = (f'∂{scope["response"]} / ∂{data["parameter_names"][choice-1]}'
                 f'    ·    {scope["input"] or t("row")}')
    elif kind == "predict":
        columns = [choice-1] if choice else range(len(data["responses"]))
        palette = (colors.success, colors.primary, colors.warning, colors.danger, colors.info, colors.secondary)
        for j in columns:
            points = [(r["x"], r["predictions"][j]) for r in data["samples"]]
            series.append((points, palette[j % len(palette)]))
        pairs = series[0][0]
        label = f'{data["responses"][choice-1 if choice else 0]}    ·    {data["input"]}'
    elif kind == "slice":
        pairs = [(r["x"], r["objective"]) for r in data["samples"] if r["objective"] is not None]
        label = t("target") + "    ·    " + data["x_parameter"]
    elif data.get("candidates"):
        c = data["candidates"][choice]
        pairs = [(x, y) for name in ("train_curve", "validation_curve")
                 for x, y in zip(c[name]["x"], c[name]["predicted"])]
        label = t(c["family"])
    else:
        text(width/2, height/2, t("plot_unavailable"))
        return
    if not pairs:
        return
    if len(series) > 1:
        width_per = max(60*scale, width/len(series))
        for j, (_, color) in enumerate(series):
            x = (j+.5)*width_per
            if x+width_per/2 > width+1:
                text(width-10*scale, 19*scale, "…", "e")
                break
            name = data["responses"][j]
            limit = max(2, int((width_per-23*scale)/(12*scale)))
            canvas.create_text(x, 19*scale, text=name if len(name)<=limit else name[:limit-1]+"…",
                               font=(font, 9, "bold"), fill=color, **style)
    else:
        text(width/2, 19*scale, label)
    if not series:
        series = [(pairs, colors.success)]
    observations = []
    if data.get("candidates"):
        for group, color in (("train_curve", colors.primary), ("validation_curve", colors.warning)):
            observations.extend((x, y, color) for x, y in zip(c[group]["x"], c[group]["observed"]))
    lo, hi = _limits([p[0] for p in pairs])
    ordinates = [p[1] for curve, _ in series for p in curve] + [p[1] for p in observations]
    if kind == "sensitivity":
        # A zero baseline shows the sign and keeps roundoff on a constant slope
        # from filling the entire plot with spurious peaks.
        ordinates.append(0.0)
    ylo, yhi = _limits(ordinates)
    x0, x1, y0, y1 = 70*scale, width-25*scale, 41*scale, height-40*scale

    def locate(x, y):
        return x0+_fraction(x,lo,hi)*(x1-x0), y1-_fraction(y,ylo,yhi)*(y1-y0)

    for k in range(5):
        f = k/4
        y = y1-(y1-y0)*f
        line(x0,y,x1,y,colors.border)
        text(x0-6*scale,y,number((1-f)*ylo+f*yhi,4),"e")
        text(x0+(x1-x0)*f,y1+15*scale,number((1-f)*lo+f*hi,4))
    if kind == "sensitivity" and ylo < 0 < yhi:
        baseline = locate(lo, 0)[1]
        line(x0, baseline, x1, baseline, colors.secondary)
    for curve, color in series:
        points = sorted(curve, key=lambda pair: pair[0])
        # Every requested coordinate contributes to the line. Bound the Tcl
        # call size, sharing the join vertex so even isolated peaks survive.
        for first in range(0, len(points)-1, 1024):
            coords = [x for pair in points[first:first+1025] for x in locate(*pair)]
            canvas.create_line(*coords, fill=color, width=2*scale, **style)
        if not data.get("candidates") and len(points) <= (1500 if len(series) == 1 else 150):
            observations.extend((x,y,color) for x,y in points)
    for x,y,color in observations:
        a,b = locate(x,y)
        radius = scale*(3 if len(observations)<100 else 1.5)
        canvas.create_oval(a-radius, b-radius, a+radius, b+radius, fill=color, outline="", **style)


def _surface(canvas, data, w, h, text, line, colors, t):
    """Orthographic projection of the actual grid, not a fitted or re-sampled function."""
    xs, ys = data["x"], data["y"]
    rows = data["samples"]
    if min(len(xs), len(ys)) < 2 or any(r["objective"] is None for r in rows):
        text(w/2, h/2, t("plot_unavailable"))
        return
    xmin, xmax = _limits(xs)
    ymin, ymax = _limits(ys)
    zmin, zmax = _limits([r["objective"] for r in rows])

    def project(x, y, z):
        return w*(.5+.4*(x-y)), h*(.46+.21*(x+y)-.35*z)

    def channel(hex_value):
        return tuple(v//257 for v in canvas.winfo_rgb(hex_value))

    cool, hot = channel(colors.primary), channel(colors.success)
    # Draw only actual sampled vertices, far side to near side. Full grid remains in JSON.
    ix = sorted(set(range(0,len(xs),max(1,(len(xs)+59)//60))) | {len(xs)-1}, key=xs.__getitem__)
    iy = sorted(set(range(0,len(ys),max(1,(len(ys)+59)//60))) | {len(ys)-1}, key=ys.__getitem__)
    polys = []
    for i, ii in zip(ix, ix[1:]):
        for j, jj in zip(iy, iy[1:]):
            vertices = [rows[k*len(xs)+p] for p,k in ((i,j),(ii,j),(ii,jj),(i,jj))]
            values = [(_fraction(r["x"],xmin,xmax),_fraction(r["y"],ymin,ymax),
                       _fraction(r["objective"],zmin,zmax)) for r in vertices]
            xy = [v for point in values for v in project(*point)]
            shade = sum(p[2] for p in values)/4
            color = "#" + "".join(f"{round((1-shade)*a+shade*b):02x}" for a,b in zip(cool,hot))
            if any(not r["feasible"] for r in vertices):
                color = colors.secondary
            polys.append((sum(p[0]+p[1] for p in values), xy, color))
    for _, xy, color in sorted(polys):
        canvas.create_polygon(*xy, fill=color, outline=colors.bg, width=1, tags="analysis")
    text(w/2, h*.04, t("target")+f"   {number(zmin,5)} … {number(zmax,5)}")
    text(w*.18, h*.94, data["y_parameter"])
    text(w*.82, h*.94, data["x_parameter"])
