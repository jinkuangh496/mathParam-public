"""Read-only result views and translations for external prediction models.

This module never evaluates a model.  It projects the frozen sampling
diagnostics into editable result tables and archive sheets while preserving the
existing tables for models without a prediction backend.
"""

from __future__ import annotations

from collections.abc import Mapping
from numbers import Integral

from . import tables
from .i18n import tr
from .model import Diagnostic

POINTS = "prediction_points"
TRAJECTORY = "prediction_trajectory"
CALLS = "prediction_calls"
VIEW_KEYS = (POINTS, TRAJECTORY, CALLS)


_ZH_CN = {
    "prediction_calls": "预测调用",
    "prediction_points": "逐点预测诊断",
    "prediction_trajectory": "预测轨迹",
    "prediction_call": "调用",
    "prediction_entry": "入口",
    "prediction_axis_column": "对齐轴列",
    "prediction_axis": "对齐坐标",
    "prediction_method": "对齐方法",
    "prediction_active": "参与评分",
    "prediction_left_index": "左节点下标（从0起）",
    "prediction_right_index": "右节点下标（从0起）",
    "prediction_left_axis": "左节点坐标",
    "prediction_right_axis": "右节点坐标",
    "prediction_fraction": "插值权重",
    "prediction_node": "预测节点",
    "prediction_value": "预测值",
    "prediction_kind": "轨迹类型",
    "prediction_table_ids": "表号",
    "prediction_outputs": "输出列",
    "prediction_source": "来源",
    "prediction_digest": "摘要",
    "prediction_step_scale": "步长复核",
    "prediction_runtime": "运行环境",
    "prediction_trajectory_kind": "轨迹",
    "prediction_sample_kind": "观测位置采样",
}

_ZH_TW = {
    "prediction_calls": "預測呼叫",
    "prediction_points": "逐點預測診斷",
    "prediction_trajectory": "預測軌跡",
    "prediction_call": "呼叫",
    "prediction_entry": "入口",
    "prediction_axis_column": "對齊軸欄",
    "prediction_axis": "對齊座標",
    "prediction_method": "對齊方法",
    "prediction_active": "參與評分",
    "prediction_left_index": "左節點索引（從0起）",
    "prediction_right_index": "右節點索引（從0起）",
    "prediction_left_axis": "左節點座標",
    "prediction_right_axis": "右節點座標",
    "prediction_fraction": "插值權重",
    "prediction_node": "預測節點",
    "prediction_value": "預測值",
    "prediction_kind": "軌跡類型",
    "prediction_table_ids": "表號",
    "prediction_outputs": "輸出欄",
    "prediction_source": "來源",
    "prediction_digest": "摘要",
    "prediction_step_scale": "步長複核",
    "prediction_runtime": "執行環境",
    "prediction_trajectory_kind": "軌跡",
    "prediction_sample_kind": "觀測位置取樣",
}

_EN_US = {
    "prediction_calls": "Prediction calls",
    "prediction_points": "Point prediction diagnostics",
    "prediction_trajectory": "Predicted trajectory",
    "prediction_call": "Call",
    "prediction_entry": "Entry",
    "prediction_axis_column": "Axis column",
    "prediction_axis": "Alignment coordinate",
    "prediction_method": "Interpolation method",
    "prediction_active": "Scored",
    "prediction_left_index": "Left index (0-based)",
    "prediction_right_index": "Right index (0-based)",
    "prediction_left_axis": "Left coordinate",
    "prediction_right_axis": "Right coordinate",
    "prediction_fraction": "Interpolation fraction",
    "prediction_node": "Prediction node",
    "prediction_value": "Predicted value",
    "prediction_kind": "Series kind",
    "prediction_table_ids": "Table IDs",
    "prediction_outputs": "Outputs",
    "prediction_source": "Source",
    "prediction_digest": "Digest",
    "prediction_step_scale": "Step review",
    "prediction_runtime": "Runtime",
    "prediction_trajectory_kind": "Trajectory",
    "prediction_sample_kind": "Sampled at observation",
}

_JA_JP = {
    "prediction_calls": "予測呼び出し",
    "prediction_points": "予測点ごとの診断",
    "prediction_trajectory": "予測軌跡",
    "prediction_call": "呼び出し",
    "prediction_entry": "エントリ",
    "prediction_axis_column": "整列軸の列",
    "prediction_axis": "整列座標",
    "prediction_method": "補間方法",
    "prediction_active": "評価対象",
    "prediction_left_index": "左インデックス（0始まり）",
    "prediction_right_index": "右インデックス（0始まり）",
    "prediction_left_axis": "左ノード座標",
    "prediction_right_axis": "右ノード座標",
    "prediction_fraction": "補間割合",
    "prediction_node": "予測ノード",
    "prediction_value": "予測値",
    "prediction_kind": "系列種別",
    "prediction_table_ids": "テーブル番号",
    "prediction_outputs": "出力列",
    "prediction_source": "ソース",
    "prediction_digest": "ダイジェスト",
    "prediction_step_scale": "刻み確認",
    "prediction_runtime": "実行環境",
    "prediction_trajectory_kind": "軌跡",
    "prediction_sample_kind": "観測位置のサンプル",
}

_ES_ES = {
    "prediction_calls": "Llamadas de predicción",
    "prediction_points": "Diagnóstico puntual de predicción",
    "prediction_trajectory": "Trayectoria predicha",
    "prediction_call": "Llamada",
    "prediction_entry": "Entrada",
    "prediction_axis_column": "Columna del eje",
    "prediction_axis": "Coordenada de alineación",
    "prediction_method": "Método de interpolación",
    "prediction_active": "Evaluado",
    "prediction_left_index": "Índice izquierdo (base 0)",
    "prediction_right_index": "Índice derecho (base 0)",
    "prediction_left_axis": "Coordenada izquierda",
    "prediction_right_axis": "Coordenada derecha",
    "prediction_fraction": "Fracción de interpolación",
    "prediction_node": "Nodo de predicción",
    "prediction_value": "Valor predicho",
    "prediction_kind": "Tipo de serie",
    "prediction_table_ids": "ID de tabla",
    "prediction_outputs": "Salidas",
    "prediction_source": "Origen",
    "prediction_digest": "Resumen",
    "prediction_step_scale": "Revisión de paso",
    "prediction_runtime": "Entorno",
    "prediction_trajectory_kind": "Trayectoria",
    "prediction_sample_kind": "Muestra en observación",
}

_DE_DE = {
    "prediction_calls": "Prognoseaufrufe",
    "prediction_points": "Punktweise Prognosediagnose",
    "prediction_trajectory": "Prognostizierte Trajektorie",
    "prediction_call": "Aufruf",
    "prediction_entry": "Einstieg",
    "prediction_axis_column": "Achsen-Spalte",
    "prediction_axis": "Ausrichtungskoordinate",
    "prediction_method": "Interpolationsmethode",
    "prediction_active": "Bewertet",
    "prediction_left_index": "Linker Index (0-basiert)",
    "prediction_right_index": "Rechter Index (0-basiert)",
    "prediction_left_axis": "Linke Koordinate",
    "prediction_right_axis": "Rechte Koordinate",
    "prediction_fraction": "Interpolationsanteil",
    "prediction_node": "Prognoseknoten",
    "prediction_value": "Prognosewert",
    "prediction_kind": "Reihenart",
    "prediction_table_ids": "Tabellen-IDs",
    "prediction_outputs": "Ausgaben",
    "prediction_source": "Quelle",
    "prediction_digest": "Prüfsumme",
    "prediction_step_scale": "Schrittprüfung",
    "prediction_runtime": "Laufzeit",
    "prediction_trajectory_kind": "Trajektorie",
    "prediction_sample_kind": "Abgriff an Beobachtung",
}

_FR_FR = {
    "prediction_calls": "Appels de prédiction",
    "prediction_points": "Diagnostic ponctuel de prédiction",
    "prediction_trajectory": "Trajectoire prédite",
    "prediction_call": "Appel",
    "prediction_entry": "Point d’entrée",
    "prediction_axis_column": "Colonne d’axe",
    "prediction_axis": "Coordonnée d’alignement",
    "prediction_method": "Méthode d’interpolation",
    "prediction_active": "Évalué",
    "prediction_left_index": "Indice gauche (base 0)",
    "prediction_right_index": "Indice droit (base 0)",
    "prediction_left_axis": "Coordonnée gauche",
    "prediction_right_axis": "Coordonnée droite",
    "prediction_fraction": "Fraction d’interpolation",
    "prediction_node": "Nœud de prédiction",
    "prediction_value": "Valeur prédite",
    "prediction_kind": "Type de série",
    "prediction_table_ids": "ID de table",
    "prediction_outputs": "Sorties",
    "prediction_source": "Source",
    "prediction_digest": "Empreinte",
    "prediction_step_scale": "Contrôle du pas",
    "prediction_runtime": "Environnement d’exécution",
    "prediction_trajectory_kind": "Trajectoire",
    "prediction_sample_kind": "Échantillon à l’observation",
}

_PT_BR = {
    "prediction_calls": "Chamadas de predição",
    "prediction_points": "Diagnóstico pontual da predição",
    "prediction_trajectory": "Trajetória prevista",
    "prediction_call": "Chamada",
    "prediction_entry": "Entrada",
    "prediction_axis_column": "Coluna do eixo",
    "prediction_axis": "Coordenada de alinhamento",
    "prediction_method": "Método de interpolação",
    "prediction_active": "Avaliado",
    "prediction_left_index": "Índice esquerdo (base 0)",
    "prediction_right_index": "Índice direito (base 0)",
    "prediction_left_axis": "Coordenada esquerda",
    "prediction_right_axis": "Coordenada direita",
    "prediction_fraction": "Fração de interpolação",
    "prediction_node": "Nó de predição",
    "prediction_value": "Valor previsto",
    "prediction_kind": "Tipo de série",
    "prediction_table_ids": "IDs da tabela",
    "prediction_outputs": "Saídas",
    "prediction_source": "Origem",
    "prediction_digest": "Resumo",
    "prediction_step_scale": "Revisão do passo",
    "prediction_runtime": "Ambiente de execução",
    "prediction_trajectory_kind": "Trajetória",
    "prediction_sample_kind": "Amostra na observação",
}

_KO_KR = {
    "prediction_calls": "예측 호출",
    "prediction_points": "지점별 예측 진단",
    "prediction_trajectory": "예측 궤적",
    "prediction_call": "호출",
    "prediction_entry": "진입점",
    "prediction_axis_column": "정렬 축 열",
    "prediction_axis": "정렬 좌표",
    "prediction_method": "보간 방법",
    "prediction_active": "평가 대상",
    "prediction_left_index": "왼쪽 인덱스(0 기준)",
    "prediction_right_index": "오른쪽 인덱스(0 기준)",
    "prediction_left_axis": "왼쪽 노드 좌표",
    "prediction_right_axis": "오른쪽 노드 좌표",
    "prediction_fraction": "보간 비율",
    "prediction_node": "예측 노드",
    "prediction_value": "예측값",
    "prediction_kind": "계열 유형",
    "prediction_table_ids": "테이블 ID",
    "prediction_outputs": "출력 열",
    "prediction_source": "원본",
    "prediction_digest": "다이제스트",
    "prediction_step_scale": "스텝 점검",
    "prediction_runtime": "실행 환경",
    "prediction_trajectory_kind": "궤적",
    "prediction_sample_kind": "관측 위치 샘플",
}

_RU_RU = {
    "prediction_calls": "Вызовы прогноза",
    "prediction_points": "Поточечная диагностика прогноза",
    "prediction_trajectory": "Прогнозируемая траектория",
    "prediction_call": "Вызов",
    "prediction_entry": "Точка входа",
    "prediction_axis_column": "Столбец оси",
    "prediction_axis": "Координата выравнивания",
    "prediction_method": "Метод интерполяции",
    "prediction_active": "Учитывается",
    "prediction_left_index": "Левый индекс (с нуля)",
    "prediction_right_index": "Правый индекс (с нуля)",
    "prediction_left_axis": "Левая координата",
    "prediction_right_axis": "Правая координата",
    "prediction_fraction": "Доля интерполяции",
    "prediction_node": "Узел прогноза",
    "prediction_value": "Прогнозируемое значение",
    "prediction_kind": "Тип ряда",
    "prediction_table_ids": "ID таблиц",
    "prediction_outputs": "Выходные столбцы",
    "prediction_source": "Источник",
    "prediction_digest": "Контрольная сумма",
    "prediction_step_scale": "Проверка шага",
    "prediction_runtime": "Среда выполнения",
    "prediction_trajectory_kind": "Траектория",
    "prediction_sample_kind": "Выборка в наблюдении",
}

MESSAGES = {
    "zh_CN": _ZH_CN,
    "zh_TW": _ZH_TW,
    "en_US": _EN_US,
    "ja_JP": _JA_JP,
    "es_ES": _ES_ES,
    "de_DE": _DE_DE,
    "fr_FR": _FR_FR,
    "pt_BR": _PT_BR,
    "ko_KR": _KO_KR,
    "ru_RU": _RU_RU,
}


def text(language, key):
    """Resolve a new prediction label, falling back to the existing application catalog."""
    catalog = MESSAGES.get(language, _EN_US)
    if key in catalog:
        return catalog[key]
    return tr(language, key)


def is_view(key):
    return key in VIEW_KEYS


def _rows(blocks):
    return tuple(block for block in blocks if isinstance(block, Mapping))


def _integer(value):
    if isinstance(value, bool) or not isinstance(value, Integral):
        return None
    return int(value)


def _details(block):
    value = block.get("prediction_details")
    if not isinstance(value, Mapping):
        return ()
    tables_ = value.get("table_details")
    if not isinstance(tables_, (tuple, list)):
        return ()
    return tuple(item for item in tables_ if isinstance(item, Mapping))


def _prediction(block):
    value = block.get("prediction")
    return value if isinstance(value, Mapping) else {}


def _calls(block):
    calls = _prediction(block).get("calls")
    return tuple(item for item in calls if isinstance(item, Mapping)) if isinstance(calls, (tuple, list)) else ()


def _prediction_tables(block):
    values = _prediction(block).get("tables")
    result = {}
    if isinstance(values, (tuple, list)):
        for item in values:
            table_id = _integer(item.get("id")) if isinstance(item, Mapping) else None
            if table_id is not None:
                result[table_id] = item
    if not result:
        for item in block.get("plot_tables") or ():
            table_id = _integer(item.get("index")) if isinstance(item, Mapping) else None
            if table_id is not None:
                result[table_id] = {"id": table_id, "name": item.get("name") or ""}
    return result


def view_keys(blocks):
    """Return only the prediction views supported by the supplied frozen blocks."""
    items = _rows(blocks)
    has_points = any(_details(block) for block in items)
    has_calls = any(_calls(block) for block in items)
    keys = []
    if has_points:
        keys.extend((POINTS, TRAJECTORY))
    if has_calls:
        keys.append(CALLS)
    return tuple(keys)


def extend_views(keys, blocks):
    """Insert prediction views before the history view while leaving ordinary views untouched."""
    extras = view_keys(blocks)
    if not extras:
        return tuple(keys)
    base = tuple(keys)
    if "history" in base:
        return tuple(key for key in base if key != "history") + extras + ("history",)
    return base + extras


def _sequence(value, size):
    if isinstance(value, (tuple, list)) and len(value) == size:
        return value
    return (None,) * size


def _points_rows(blocks, language):
    for block in _rows(blocks):
        model = block.get("index")
        metadata = _prediction_tables(block)
        for detail in _details(block):
            table_id = _integer(detail.get("table_id"))
            meta = metadata.get(table_id) or {}
            name = detail.get("name") or meta.get("name") or ""
            call = _integer(detail.get("call"))
            call_number = call + 1 if call is not None else None
            axis = detail.get("axis")
            observed_axis = detail.get("observed_axis")
            responses = detail.get("responses")
            if not isinstance(responses, Mapping):
                continue
            for response, channel in responses.items():
                if not isinstance(channel, Mapping):
                    continue
                active = channel.get("active")
                if not isinstance(active, (tuple, list)):
                    continue
                size = len(active)
                observed = _sequence(observed_axis, size)
                methods = _sequence(channel.get("methods"), size)
                predicted = _sequence(channel.get("predicted"), size)
                left_index = _sequence(channel.get("left_index"), size)
                right_index = _sequence(channel.get("right_index"), size)
                left_axis = _sequence(channel.get("left_axis"), size)
                right_axis = _sequence(channel.get("right_axis"), size)
                fraction = _sequence(channel.get("fraction"), size)
                measured = _sequence(channel.get("observed"), size)
                errors = _sequence(channel.get("residuals"), size)
                weights = _sequence(channel.get("weights"), size)
                contribution = _sequence(channel.get("contribution"), size)
                numbers = detail.get("row_numbers")
                if not isinstance(numbers, (tuple, list)) or len(numbers) != size:
                    numbers = tuple(range(1, size + 1))
                for i in range(size):
                    yield (
                        model, table_id, name, numbers[i], response, call_number, axis,
                        observed[i], methods[i], active[i], predicted[i], left_index[i],
                        right_index[i], left_axis[i], right_axis[i], fraction[i],
                        measured[i], errors[i], weights[i], channel.get("scale"), contribution[i],
                    )


def _trajectory_rows(blocks):
    for block in _rows(blocks):
        model = block.get("index")
        metadata = _prediction_tables(block)
        for detail in _details(block):
            table_id = _integer(detail.get("table_id"))
            meta = metadata.get(table_id) or {}
            name = detail.get("name") or meta.get("name") or ""
            path = detail.get("trajectory")
            if not isinstance(path, Mapping):
                continue
            values = path.get("values")
            if not isinstance(values, Mapping):
                continue
            axis_values = path.get("axis")
            call = _integer(detail.get("call"))
            call_number = call + 1 if call is not None else None
            method = detail.get("method")
            for output, series in values.items():
                if not isinstance(series, (tuple, list)):
                    continue
                nodes = len(series)
                axes = axis_values if isinstance(axis_values, (tuple, list)) and len(axis_values) == nodes else (None,) * nodes
                for i, value in enumerate(series):
                    yield (
                        model, table_id, name, call_number, output, i + 1,
                        detail.get("axis"), axes[i], method, value,
                    )


def _calls_rows(blocks):
    for block in _rows(blocks):
        model = block.get("index")
        prediction = _prediction(block)
        calls = _calls(block)
        if not calls:
            continue
        sources = prediction.get("sources")
        by_entry = {}
        if isinstance(sources, (tuple, list)):
            for source in sources:
                if isinstance(source, Mapping) and source.get("entry"):
                    by_entry[source["entry"]] = source
        global_step = prediction.get("step_scale")
        runtime = prediction.get("runtime")
        for i, call in enumerate(calls, 1):
            name = call.get("name") or ""
            source = by_entry.get(name, {})
            axis = call.get("axis") or ""
            method = call.get("method") or ("linear" if axis else "direct")
            table_ids = call.get("table_ids") or ()
            outputs = call.get("outputs") or ()
            yield (
                model, i, name,
                ", ".join(str(value) for value in table_ids),
                ", ".join(str(value) for value in outputs),
                axis or None,
                method,
                source.get("filename"),
                source.get("sha256"),
                source.get("step_scale", global_step),
                runtime,
            )


def _sheet(headers, rows):
    collected = []
    width = len(headers)
    for row in rows:
        if len(collected) >= 500_000:
            raise Diagnostic("E053", detail="rows")
        if (len(collected) + 2) * width > 20_000_000:
            raise Diagnostic("E053", detail="columns")
        collected.append(tuple(row))
    return tables.Sheet(tuple(headers), tuple(collected))


def snapshot(blocks, history, key, language, *, digest=None):
    """Produce a frozen ``tables.Sheet`` for one prediction result view."""
    if key not in VIEW_KEYS:
        raise Diagnostic("E052")
    if key == POINTS:
        headers = (
            tr(language, "model"),
            tr(language, "table_number"),
            tr(language, "table"),
            tr(language, "source_row"),
            tr(language, "output_column"),
            text(language, "prediction_call"),
            text(language, "prediction_axis_column"),
            text(language, "prediction_axis"),
            text(language, "prediction_method"),
            text(language, "prediction_active"),
            text(language, "prediction_value"),
            text(language, "prediction_left_index"),
            text(language, "prediction_right_index"),
            text(language, "prediction_left_axis"),
            text(language, "prediction_right_axis"),
            text(language, "prediction_fraction"),
            tr(language, "observed"), tr(language, "residual"), tr(language, "weights"),
            tr(language, "scale_factor"), tr(language, "loss_value") + " (i)",
        )
        return _sheet(headers, _points_rows(blocks, language))
    if key == TRAJECTORY:
        headers = (
            tr(language, "model"),
            tr(language, "table_number"),
            tr(language, "table"),
            text(language, "prediction_call"),
            tr(language, "output_column"),
            text(language, "prediction_node"),
            text(language, "prediction_axis_column"),
            text(language, "prediction_axis"),
            text(language, "prediction_method"),
            text(language, "prediction_value"),
        )
        return _sheet(headers, _trajectory_rows(blocks))
    if key == CALLS:
        headers = (
            tr(language, "model"),
            text(language, "prediction_call"),
            text(language, "prediction_entry"),
            text(language, "prediction_table_ids"),
            text(language, "prediction_outputs"),
            text(language, "prediction_axis_column"),
            text(language, "prediction_method"),
            text(language, "prediction_source"),
            text(language, "prediction_digest"),
            text(language, "prediction_step_scale"),
            text(language, "prediction_runtime"),
        )
        return _sheet(headers, _calls_rows(blocks))
    raise Diagnostic("E052")


def archive_sheets(blocks, language):
    """Return labeled prediction sheets for text, Word and Excel result archives."""
    items = _rows(blocks)
    result = []
    for key in view_keys(items):
        sheet = snapshot(items, (), key, language)
        if sheet.rows:
            result.append((text(language, key), sheet))
    return tuple(result)
