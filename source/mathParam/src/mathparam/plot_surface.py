"""Shared drawing primitives for the designer canvas and an off-screen PNG or DIB."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO, StringIO
import math
import os
from pathlib import Path
import unicodedata

from . import documents, tables
from .plot_data import PlotIssue


@dataclass(slots=True)
class Mark:
    kind: str
    coords: tuple
    options: dict


class Scene:
    """Record geometry once. Image exports do not depend on desktop visibility or focus."""

    def __init__(self, canvas, width, height, family, background, scale):
        self.width = int(width)
        self.height = int(height)
        self.family = family
        self.background = background
        self.scale = scale
        self.items = []
        self.panel_tag = "plot"
        self._tk = getattr(canvas, "tk", None)
        self._widths = {}

    def _mark(self, kind, coords, tag, **options):
        options["tags"] = ("series", self.panel_tag, "plot-"+tag)
        self.items.append(Mark(kind, tuple(coords), options))

    def line(self, *coordinates, color, thickness=1, tag="line", dash=None):
        options = {"fill": color, "width": max(1., thickness*self.scale)}
        if dash:
            options["dash"] = tuple(max(1, round(n*self.scale)) for n in dash)
        self._mark("line", coordinates, tag, **options)

    def rect(self, box, fill, outline="", tag="rect", thickness=1):
        self._mark("rectangle", box.xyxy(), tag, fill=fill, outline=outline,
                   width=max(1., thickness*self.scale))

    def dot(self, x, y, radius, fill, outline="", tag="point", *, square=False, thickness=1):
        self._mark("rectangle" if square else "oval", (x-radius, y-radius, x+radius, y+radius),
                   tag, fill=fill, outline=outline, width=max(1., thickness*self.scale))

    def font(self, size, bold=False):
        return self.family, -max(8, round(size*self.scale)), "bold" if bold else "normal"

    def measure(self, value, size=12, bold=False):
        key = (value, size, bold)
        if key not in self._widths:
            if len(self._widths) > 1024:
                self._widths.clear()
            font = self.font(size, bold)
            if self._tk is not None:
                width = int(self._tk.call("font", "measure", font, value))
            else:
                units = sum(1 if unicodedata.east_asian_width(c) in ("W", "F") else .61 for c in value)
                width = math.ceil(units*abs(font[1]))
            self._widths[key] = width
        return self._widths[key]

    def fit(self, value, width, size=12, bold=False):
        value = " ".join(str(value).splitlines())
        if not value or width <= 0:
            return ""
        if self.measure(value, size, bold) <= width:
            return value
        if self.measure("…", size, bold) > width:
            return ""
        lo, hi = 0, len(value)
        while lo+1 < hi:
            mid = (lo+hi)//2
            if self.measure(value[:mid]+"…", size, bold) <= width:
                lo = mid
            else:
                hi = mid
        return value[:lo]+"…"

    def text(self, x, y, value, color, anchor="center", *, size=12, bold=False,
             width=None, tag="label"):
        value = self.fit(value, width if width is not None else self.width, size, bold)
        if value:
            self._mark("text", (x, y), tag, text=value, fill=color, anchor=anchor, font=self.font(size, bold))

    def draw(self, canvas):
        canvas.delete("series")
        for item in self.items:
            getattr(canvas, "create_"+item.kind)(*item.coords, **item.options)

    def image(self):
        if self.width <= 0 or self.height <= 0 or self.width*self.height > 16_000_000:
            raise PlotIssue("plot_export_limit")
        from PIL import Image, ImageDraw

        factor = 2 if self.width*self.height <= 4_000_000 else 1
        image = Image.new("RGB", (self.width*factor, self.height*factor), self.background)
        painter = ImageDraw.Draw(image)
        for item in self.items:
            xy = tuple(round(n*factor) for n in item.coords)
            options = item.options
            color = options["fill"] or None
            stroke = max(1, round(options.get("width", 1)*factor))
            if item.kind == "text":
                _text(painter, xy, options, factor)
            elif item.kind == "polygon":
                painter.polygon(xy, fill=color, outline=options.get("outline") or None, width=stroke)
            elif item.kind == "line":
                if "dash" in options:
                    _dashed(painter, xy, color, stroke, tuple(d*factor for d in options["dash"]))
                else:
                    painter.line(xy, fill=color, width=stroke, joint="curve")
            else:
                shape = painter.ellipse if item.kind == "oval" else painter.rectangle
                shape(xy, fill=color, outline=options.get("outline") or None, width=stroke)
        if factor == 1:
            return image
        return image.resize((self.width, self.height), Image.Resampling.LANCZOS)


def _dashed(draw, coords, color, width, pattern):
    phase = 0
    remain = pattern[0]
    for j in range(0, len(coords)-2, 2):
        x, y, xx, yy = coords[j:j+4]
        dx, dy = xx-x, yy-y
        length = math.hypot(dx, dy)
        step = 0.
        while step < length:
            advance = min(length-step, remain)
            if phase % 2 == 0:
                start, stop = step/length, (step+advance)/length
                draw.line((x+start*dx, y+start*dy, x+stop*dx, y+stop*dy), fill=color, width=width)
            step += advance
            remain -= advance
            if remain < 1e-8:
                phase = (phase+1) % len(pattern)
                remain = pattern[phase]


@lru_cache(maxsize=96)
def _font(family, size, bold, script):
    from PIL import ImageFont

    # Only known system font files. Neither model text nor the selected Tk family is used as a path.
    family = family.casefold()
    if script == "ko" or "malgun" in family or "맑은" in family:
        names = ["malgunbd.ttf" if bold else "malgun.ttf"]
    elif script == "ja" or "gothic" in family or "meiryo" in family:
        names = ["YuGothB.ttc" if bold else "YuGothM.ttc", "meiryo.ttc"]
    elif "jhenghei" in family or "微軟" in family:
        names = ["msjhbd.ttc" if bold else "msjh.ttc"]
    elif script == "cjk" or "yahei" in family or "微软雅黑" in family:
        names = ["msyhbd.ttc" if bold else "msyh.ttc"]
    else:
        names = []
    names += ["segoeuib.ttf" if bold else "segoeui.ttf", "arialbd.ttf" if bold else "arial.ttf",
              "msyh.ttc", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"]
    for name in names:
        try:
            if os.name == "nt":
                filename = Path(os.environ.get("WINDIR", r"C:\Windows"))/"Fonts"/name
            else:
                filename = name
            return ImageFont.truetype(str(filename), size=size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _text(painter, pos, options, scale):
    value = options["text"]
    family, pixels, weight = options["font"]
    script = ""
    if any("\uac00" <= c <= "\ud7a3" for c in value):
        script = "ko"
    elif any("\u3040" <= c <= "\u30ff" for c in value):
        script = "ja"
    elif any("\u3400" <= c <= "\u9fff" for c in value):
        script = "cjk"
    font = _font(family, abs(pixels)*scale, weight == "bold", script)
    anchor = options["anchor"]
    x, y = pos
    l, t, r, b = painter.textbbox((0, 0), value, font=font)
    if anchor == "center":
        anchor = ""
    x -= l if "w" in anchor else r if "e" in anchor else (l+r)/2
    y -= t if "n" in anchor else b if "s" in anchor else (t+b)/2
    painter.text((x, y), value, font=font, fill=options["fill"])


def encoded(scene, *, dib=False):
    stream = BytesIO()
    image = scene.image()
    image.save(stream, format="BMP" if dib else "PNG")
    data = stream.getvalue()
    # CF_DIB starts at the DIB header, immediately after the BITMAPFILEHEADER.
    return data[14:] if dib else data


def save_png(scene, path, *, overwrite=False):
    target = documents._local(path, {".png"})
    with documents._operation("plot export"):
        return documents._commit(target, encoded(scene), None, overwrite)


def copy_dib(canvas, data):
    """Transfer a moveable CF_DIB handle to the Windows clipboard exactly once."""
    if os.name != "nt":
        raise PlotIssue("plot_clipboard_error")
    import ctypes as ct
    from ctypes import wintypes as wt

    user = ct.WinDLL("user32", use_last_error=True)
    kernel = ct.WinDLL("kernel32", use_last_error=True)

    def function(dll, name, result, *arguments):
        call = getattr(dll, name)
        call.restype = result
        call.argtypes = arguments
        return call

    allocate = function(kernel, "GlobalAlloc", wt.HANDLE, wt.UINT, ct.c_size_t)
    free = function(kernel, "GlobalFree", wt.HANDLE, wt.HANDLE)
    lock = function(kernel, "GlobalLock", ct.c_void_p, wt.HANDLE)
    unlock = function(kernel, "GlobalUnlock", wt.BOOL, wt.HANDLE)
    begin = function(user, "OpenClipboard", wt.BOOL, wt.HWND)
    clear = function(user, "EmptyClipboard", wt.BOOL)
    put = function(user, "SetClipboardData", wt.HANDLE, wt.UINT, wt.HANDLE)
    end = function(user, "CloseClipboard", wt.BOOL)
    handle = allocate(2, len(data))  # GMEM_MOVEABLE
    if not handle:
        raise ct.WinError(ct.get_last_error())
    try:
        address = lock(handle)
        if not address:
            raise ct.WinError(ct.get_last_error())
        try:
            ct.memmove(address, data, len(data))
        finally:
            unlock(handle)
        if not begin(canvas.winfo_id()):
            raise ct.WinError(ct.get_last_error())
        try:
            if not clear() or not put(8, handle):
                raise ct.WinError(ct.get_last_error())
            handle = None
        finally:
            end()
    finally:
        if handle:
            free(handle)


def _numeric(values, index):
    if values is not None:
        value = float(values[index])
        return value if math.isfinite(value) else None
    return None


_PREDICTION_COLUMNS = (
    "prediction_kind", "prediction_call", "prediction_method",
    "prediction_left_index", "prediction_right_index",
    "prediction_left_axis", "prediction_right_axis", "prediction_fraction",
)


def _has_prediction_details(panels):
    for view in panels:
        for curve in view.curves:
            if getattr(curve, "kind", "response") == "trajectory":
                return True
            response = curve.response
            if response is not None and getattr(response, "diagnostics", None) is not None:
                return True
    return False


def _diagnostic_fields(curve, index, active, t):
    response = curve.response
    diagnostic = getattr(response, "diagnostics", None) if response is not None else None
    if diagnostic is None:
        return (None,) * 8
    return (
        t("prediction_sample_kind") if active else None,
        diagnostic.call + 1,
        diagnostic.methods[index],
        diagnostic.left_index[index],
        diagnostic.right_index[index],
        diagnostic.left_axis[index],
        diagnostic.right_axis[index],
        diagnostic.fraction[index],
    )


def iter_records(panels, t, selected, extended=False):
    """Yield complete source series before any visual sampling or viewport clipping."""
    for panel_index, view in enumerate(panels, 1):
        if selected and not view.selection:
            continue
        for curve in view.curves:
            mask = view.selection.get(curve.key) if selected else None
            if selected and mask is None:
                continue
            source, measured = curve.source, curve.response
            # Only labels can contain user text. Quote each one once per series.
            x_name = tables._safe(curve.x_label(t))
            name = tables._safe(curve.y_label(t))
            title = tables._safe(source.title(t))
            if getattr(curve, "kind", "response") == "trajectory":
                path = curve.trajectory
                y_name = tables._safe(t("prediction_trajectory"))
                for j in range(len(curve.primary)):
                    if selected and not mask[j]:
                        continue
                    active = bool(curve.active[j])
                    yield (
                        panel_index, title, j+1, name, x_name, _numeric(curve.x, j),
                        y_name, _numeric(curve.primary, j) if active else None,
                        None, _numeric(curve.primary, j) if active else None,
                        None, None, int(active),
                        *((t("prediction_trajectory_kind"), path.call+1 if path else None,
                           path.method if path else None, None, None, None, None, None)
                          if extended else ()),
                    )
                continue
            if view.mode == "residual":
                y_name = t("residual")
            elif measured and curve.primary is measured.predictions:
                y_name = t("predicted")
            elif measured and curve.primary is measured.observed:
                y_name = t("observed")
            else:
                y_name = name
            visible = curve.visible
            for j, number in enumerate(source.numbers):
                if selected and not mask[j]:
                    continue
                valid = bool(visible[j])
                row = (
                    panel_index, title, int(number), name, x_name, _numeric(curve.x, j),
                    y_name, _numeric(curve.primary, j) if valid else None,
                    _numeric(measured.observed, j) if measured else None,
                    _numeric(measured.predictions, j) if measured and valid else None,
                    _numeric(measured.residuals, j) if measured and valid else None,
                    _numeric(measured.weights, j) if measured else None, int(curve.active[j]),
                )
                yield row + (_diagnostic_fields(curve, j, valid, t) if extended else ())


def summary_tsv(row, t):
    point = row.get("point") or row.get("best_candidate")
    if row.get("diagnostic") or not point:
        raise PlotIssue("plot_no_data")
    names = row.get("parameter_names") or ()
    values = point.get("parameters") or ()
    if names and values:
        sheet = tables.Sheet((t("variable"), t("value")), tuple(zip(names, values, strict=True)))
    else:
        value = point.get("value")
        if value is None:
            value = point.get("objective")
        if value is None:
            raise PlotIssue("plot_no_data")
        sheet = tables.Sheet((t("value"),), ((value,),))
    return tables.delimited(sheet)


def tsv(panels, t, selected=False):
    stream = StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t", lineterminator="\r\n")
    extended = _has_prediction_details(panels)
    header = (t("plot_panel"), t("table"), t("plot_row_number"), t("plot_series"),
              t("plot_x_axis"), "X", t("plot_y_axis"), "Y", t("observed"), t("predicted"),
              t("residual"), t("weights"), t("plot_active"))
    if extended:
        header += tuple(t(key) for key in _PREDICTION_COLUMNS)
    writer.writerow(header)
    count = 0
    for row in iter_records(panels, t, selected, extended):
        writer.writerow(row)
        count += 1
        if stream.tell() > documents.MAX_BYTES:
            raise PlotIssue("plot_export_limit")
    if not count:
        raise PlotIssue("plot_select_data" if selected else "plot_no_data")
    text = stream.getvalue()
    if len(text.encode("utf-8-sig")) > documents.MAX_BYTES:
        raise PlotIssue("plot_export_limit")
    return text
