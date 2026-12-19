"""Select independent result worksheets using the recorded question and table IDs."""
from dataclasses import dataclass

from . import prediction_views, result_columns, tables
from .logging_api import get_logger

log = get_logger(__name__)
_FIT = {"table_data", "stats_metrics", "selection_stats", *result_columns.VIEWS}
_PREDICT = {prediction_views.POINTS, prediction_views.TRAJECTORY}


@dataclass(frozen=True)
class Page:
    block: dict
    number: int | None
    name: str

    @property
    def identity(self):
        return self.block["index"], self.number

    def label(self, t, include_model=True):
        prefix = f'{t("model")} {self.block["index"]}  ·  ' if include_model else ""
        if self.number is None:
            return prefix + t("all_table_total")
        suffix = f"  ·  {self.name}" if self.name else ""
        return f'{prefix}{t("table")} {self.number}{suffix}'

    def snapshot(self, key, language):
        row = self.block
        if key in result_columns.VIEWS:
            return result_columns.snapshot((row,), key, language, self.number)
        if key in _PREDICT:
            details = row["prediction_details"]
            selected = [d for d in details["table_details"] if d.get("table_id") == self.number]
            data = dict(row, prediction_details=dict(details, table_details=selected))
            return prediction_views.snapshot([data], (), key, language)
        if key == "selection_stats":
            records = [s for s in row.get(key, ()) if s["index"] == self.number]
            return tables.snapshot([dict(row, selection_stats=records)], (), key, language)
        if self.number is None:
            # The aggregate belongs to the entire question. Never repeat it on each table.
            return tables.snapshot([dict(row, plot_tables=())], (), "stats_metrics", language)
        selected = [tab for tab in row["plot_tables"] if tab["index"] == self.number]
        data = row if len(row["plot_tables"]) == 1 else dict(row, plot_tables=selected, fit_summary=None)
        return tables.snapshot([data], (), key, language)


def pages(blocks, key):
    """Only table-scoped views split. Model-wide summaries and call logs remain intact."""
    result = []
    if key not in _FIT | _PREDICT:
        return result
    for block in blocks:
        if key in _PREDICT:
            names = {}
            for detail in (block.get("prediction_details") or {}).get("table_details", ()):
                number = detail.get("table_id")
                if number is None:
                    return []  # Older snapshots may lack a table identifier.
                names.setdefault(number, detail.get("name") or "")
            result.extend(Page(block, number, name) for number, name in names.items())
            continue
        if key == "selection_stats" and not block.get(key):
            continue
        recorded = block.get("plot_tables") or ()
        if not recorded and key == "residuals" and (
                block.get("point") or block.get("best_candidate") or {}).get("observed"):
            return []  # Keep legacy residual rows that have no recorded tables.
        if key in result_columns.VIEWS:
            result.extend(Page(block, src.number, src.name) for src in result_columns.sources(block)
                          if result_columns.available(src, key))
            continue
        for tab in recorded:
            result.append(Page(block, tab["index"], tab.get("name") or ""))
        if key in ("table_data", "stats_metrics") and block.get("fit_summary") and len(recorded)>1:
            result.append(Page(block, None, ""))
    log.debug("result worksheets view=%s count=%d", key, len(result))
    return result
