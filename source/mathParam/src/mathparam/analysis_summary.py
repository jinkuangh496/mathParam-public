"""Displayable curve-report, optimization-history and sensitivity summaries.

``lines(row, lang, details=False)`` yields ``(text, tag)`` pairs compatible with
``report.lines``. ``LABELS`` and ``label`` provide the ten-language vocabulary
for these summaries. Observed, predicted, aligned and residual columns are
summarized independently; no observed/predicted x-axis length pairing is assumed.
"""

from collections.abc import Iterable, Mapping, Sized
import math
import numbers
import unicodedata

from .logging_api import get_logger


log = get_logger(__name__)

_LANGUAGE_ORDER = (
    "zh_CN",
    "en_US",
    "zh_TW",
    "ja_JP",
    "es_ES",
    "de_DE",
    "fr_FR",
    "pt_BR",
    "ko_KR",
    "ru_RU",
)

_LABEL_ROWS = {
    "curve_data": (
        "曲线数据", "Curve data", "曲線資料", "曲線データ", "Datos de curvas",
        "Kurvendaten", "Données des courbes", "Dados das curvas", "곡선 데이터",
        "Данные кривых",
    ),
    "curve_report": (
        "曲线评价", "Curve evaluation", "曲線評價", "曲線評価",
        "Evaluación de curvas", "Kurvenauswertung", "Évaluation des courbes",
        "Avaliação das curvas", "곡선 평가", "Оценка кривых",
    ),
    "optimization_history": (
        "优化历史", "Optimization history", "最佳化歷程", "最適化履歴",
        "Historial de optimización", "Optimierungsverlauf",
        "Historique d’optimisation", "Histórico de otimização", "최적화 기록",
        "История оптимизации",
    ),
    "sensitivity": (
        "参数敏感性", "Parameter sensitivity", "參數敏感性", "パラメーター感度",
        "Sensibilidad de parámetros", "Parametersensitivität",
        "Sensibilité des paramètres", "Sensibilidade dos parâmetros",
        "매개변수 민감도", "Чувствительность параметров",
    ),
    "presentation": (
        "展示声明", "Presentation declarations", "展示宣告", "表示宣言",
        "Declaraciones de presentación", "Darstellungsdeklarationen",
        "Déclarations de présentation", "Declarações de apresentação",
        "표시 선언", "Объявления представления",
    ),
    "presentation_issues": (
        "展示诊断", "Presentation diagnostics", "展示診斷", "表示診断",
        "Diagnóstico de presentación", "Darstellungsdiagnose",
        "Diagnostics de présentation", "Diagnóstico da apresentação",
        "표시 진단", "Диагностика представления",
    ),
    "table": (
        "表", "Table", "表", "表", "Tabla", "Tabelle", "Tableau", "Tabela",
        "표", "Таблица",
    ),
    "kind": (
        "类型", "Kind", "類型", "種類", "Tipo", "Art", "Type", "Tipo",
        "종류", "Тип",
    ),
    "title": (
        "标题", "Title", "標題", "タイトル", "Título", "Titel", "Titre",
        "Título", "제목", "Заголовок",
    ),
    "lines": (
        "行", "Lines", "行", "行", "Líneas", "Zeilen", "Lignes", "Linhas",
        "줄", "Строки",
    ),
    "configuration": (
        "配置", "Configuration", "設定", "設定", "Configuración",
        "Einstellungen", "Configuration", "Configuração", "설정", "Настройки",
    ),
    "untitled": (
        "未命名", "Untitled", "未命名", "無題", "Sin título", "Ohne Titel",
        "Sans titre", "Sem título", "제목 없음", "Без названия",
    ),
    "empty": (
        "无", "None", "無", "なし", "Ninguno", "Keine", "Aucun", "Nenhum",
        "없음", "Нет",
    ),
    "used": (
        "已用", "Used", "已用", "使用", "Usada", "Verwendet", "Utilisée",
        "Usada", "사용", "Используется",
    ),
    "unused": (
        "未用", "Unused", "未用", "未使用", "Sin usar", "Nicht verwendet",
        "Non utilisée", "Não usada", "미사용", "Не используется",
    ),
    "yes": (
        "是", "Yes", "是", "はい", "Sí", "Ja", "Oui", "Sim", "예", "Да",
    ),
    "no": (
        "否", "No", "否", "いいえ", "No", "Nein", "Non", "Não", "아니요", "Нет",
    ),
    "fit": (
        "拟合", "Fit", "擬合", "適合", "Ajuste", "Anpassung", "Ajustement",
        "Ajuste", "적합", "Подгонка",
    ),
    "test": (
        "测试", "Test", "測試", "テスト", "Prueba", "Test", "Test", "Teste",
        "테스트", "Проверка",
    ),
    "all": (
        "全部", "All", "全部", "全体", "Todo", "Gesamt", "Tout", "Tudo",
        "전체", "Все",
    ),
    "group": (
        "组", "Group", "組", "グループ", "Grupo", "Gruppe", "Groupe", "Grupo",
        "그룹", "Группа",
    ),
    "response": (
        "响应", "Response", "響應", "応答", "Respuesta", "Antwort", "Réponse",
        "Resposta", "응답", "Отклик",
    ),
    "mre": (
        "MRE", "MRE", "MRE", "MRE", "MRE", "MRE", "MRE", "MRE", "MRE", "MRE",
    ),
    "r": ("R", "R", "R", "R", "R", "R", "R", "R", "R", "R"),
    "excel": (
        "Excel", "Excel", "Excel", "Excel", "Excel", "Excel", "Excel", "Excel",
        "Excel", "Excel",
    ),
    "nonzero": (
        "非零数", "Nonzero", "非零數", "非零数", "No nulos", "Nicht null",
        "Non nuls", "Não nulos", "비영 개수", "Ненулевые",
    ),
    "p0": ("p0", "p0", "p0", "p0", "p0", "p0", "p0", "p0", "p0", "p0"),
    "e0": ("e0", "e0", "e0", "e0", "e0", "e0", "e0", "e0", "e0", "e0"),
    "generation": (
        "代数", "Generation", "世代", "世代", "Generación", "Generation",
        "Génération", "Geração", "세대", "Поколение",
    ),
    "fe": ("FE", "FE", "FE", "FE", "FE", "FE", "FE", "FE", "FE", "FE"),
    "objective": (
        "目标", "Objective", "目標", "目的値", "Objetivo", "Zielfunktion",
        "Objectif", "Objetivo", "목표값", "Цель",
    ),
    "parameters": (
        "参数", "Parameters", "參數", "パラメーター", "Parámetros", "Parameter",
        "Paramètres", "Parâmetros", "매개변수", "Параметры",
    ),
    "stage": (
        "阶段", "Stage", "階段", "段階", "Etapa", "Phase", "Étape", "Etapa",
        "단계", "Этап",
    ),
    "best": (
        "最优", "Best", "最優", "最良", "Mejor", "Bestes", "Meilleur",
        "Melhor", "최선", "Лучшее",
    ),
    "records": (
        "记录", "Records", "記錄", "記録", "Registros", "Einträge",
        "Enregistrements", "Registros", "기록", "Записи",
    ),
    "samples": (
        "样本", "Samples", "樣本", "標本", "Muestras", "Stichproben",
        "Échantillons", "Amostras", "표본", "Выборки",
    ),
    "evaluations": (
        "求值数", "Evaluations", "求值數", "評価回数", "Evaluaciones",
        "Auswertungen", "Évaluations", "Avaliações", "평가 횟수", "Вычислений",
    ),
    "center": (
        "中心", "Center", "中心", "中心", "Centro", "Zentrum", "Centre",
        "Centro", "중심", "Центр",
    ),
    "rank": (
        "排名", "Rank", "排名", "順位", "Puesto", "Rang", "Rang", "Posição",
        "순위", "Ранг",
    ),
    "value": (
        "值", "Value", "值", "指標値", "Valor", "Wert", "Valeur", "Valor",
        "값", "Значение",
    ),
    "raw": (
        "原始值", "Raw", "原始值", "元の値", "Bruto", "Rohwert", "Brut",
        "Bruto", "원값", "Сырое значение",
    ),
    "valid": (
        "有效数", "Valid", "有效數", "有効数", "Válidos", "Gültig", "Valides",
        "Válidos", "유효 수", "Допустимые",
    ),
    "s1": ("S1", "S1", "S1", "S1", "S1", "S1", "S1", "S1", "S1", "S1"),
    "st": ("ST", "ST", "ST", "ST", "ST", "ST", "ST", "ST", "ST", "ST"),
    "total": (
        "总效应", "Total", "總效應", "総効果", "Total", "Gesamt", "Total",
        "Total", "총효과", "Полный эффект",
    ),
    "method": (
        "方法", "Method", "方法", "手法", "Método", "Methode", "Méthode",
        "Método", "방법", "Метод",
    ),
    "points": (
        "点数", "Points", "點數", "点", "Puntos", "Punkte", "Points", "Pontos",
        "점", "Точки",
    ),
    "path": (
        "路径", "Path", "路徑", "経路", "Ruta", "Pfad", "Chemin", "Caminho",
        "경로", "Путь",
    ),
    "state": (
        "状态", "State", "狀態", "状態", "Estado", "Zustand", "État", "Estado",
        "상태", "Состояние",
    ),
    "meta": (
        "元数据", "Meta", "中繼資料", "メタデータ", "Metadatos", "Metadaten",
        "Métadonnées", "Metadados", "메타데이터", "Метаданные",
    ),
    "observed": (
        "观测", "Observed", "觀測", "観測", "Observado", "Beobachtet",
        "Observé", "Observado", "관측", "Наблюдение",
    ),
    "predicted": (
        "预测", "Predicted", "預測", "予測", "Predicho", "Vorhergesagt",
        "Prédit", "Previsto", "예측", "Прогноз",
    ),
    "aligned": (
        "对齐", "Aligned", "對齊", "整列", "Alineado", "Ausgerichtet",
        "Aligné", "Alinhado", "정렬", "Выровнено",
    ),
    "residual": (
        "残差", "Residual", "殘差", "残差", "Residuo", "Residuum", "Résidu",
        "Resíduo", "잔차", "Невязка",
    ),
    "method_css": (
        "CSS", "CSS", "CSS", "CSS", "CSS", "CSS", "CSS", "CSS", "CSS", "CSS",
    ),
    "method_partial": (
        "偏微分", "Partial", "偏微分", "偏微分", "Parcial", "Partiell",
        "Partiel", "Parcial", "편미분", "Частный",
    ),
    "method_morris": (
        "局部相对敏感度（原 Morris）",
        "Local relative sensitivity (original Morris)",
        "局部相對敏感度（原 Morris）",
        "局所相対感度（従来 Morris）",
        "Sensibilidad relativa local (Morris original)",
        "Lokale relative Sensitivität (ursprünglicher Morris)",
        "Sensibilité relative locale (Morris d’origine)",
        "Sensibilidade relativa local (Morris original)",
        "국소 상대 민감도(기존 Morris)",
        "Локальная относительная чувствительность (исходный Morris)",
    ),
    "method_sobol": (
        "Sobol", "Sobol", "Sobol", "Sobol", "Sobol", "Sobol", "Sobol", "Sobol",
        "Sobol", "Sobol",
    ),
    "method_scipysobol": (
        "SciPy Sobol", "SciPy Sobol", "SciPy Sobol", "SciPy Sobol",
        "SciPy Sobol", "SciPy Sobol", "SciPy Sobol", "SciPy Sobol",
        "SciPy Sobol", "SciPy Sobol",
    ),
    "method_salibmorris": (
        "SALib Morris", "SALib Morris", "SALib Morris", "SALib Morris",
        "SALib Morris", "SALib Morris", "SALib Morris", "SALib Morris",
        "SALib Morris", "SALib Morris",
    ),
    "mu_star": (
        "原始 μ*", "Raw μ*", "原始 μ*", "元の μ*", "μ* bruto", "Roh-μ*",
        "μ* brut", "μ* bruto", "원본 μ*", "Исходная μ*",
    ),
    "mu": ("μ", "μ", "μ", "μ", "μ", "μ", "μ", "μ", "μ", "μ"),
    "sigma": ("σ", "σ", "σ", "σ", "σ", "σ", "σ", "σ", "σ", "σ"),
    "mu_star_conf": (
        "μ*置信半宽", "μ* CI half-width", "μ*信賴半寬", "μ* 信頼区間半幅",
        "Semi-ancho IC de μ*", "μ*-Konfidenzhalbbreite",
        "Demi-largeur IC de μ*", "Meia-largura IC de μ*",
        "μ* 신뢰구간 반폭", "Полуширина ДИ μ*",
    ),
    "normalized": (
        "归一化值", "Normalized value", "正規化值", "正規化値",
        "Valor normalizado", "Normalisierter Wert", "Valeur normalisée",
        "Valor normalizado", "정규화 값", "Нормированное значение",
    ),
    "trajectories": (
        "轨迹数", "Trajectories", "軌跡數", "軌跡数", "Trayectorias",
        "Trajektorien", "Trajectoires", "Trajetórias", "궤적 수", "Траектории",
    ),
    "levels": (
        "水平数", "Levels", "水準數", "水準数", "Niveles", "Stufen",
        "Niveaux", "Níveis", "수준 수", "Уровни",
    ),
    "valid_trajectories": (
        "有效轨迹数", "Valid trajectories", "有效軌跡數", "有効軌跡数",
        "Trayectorias válidas", "Gültige Trajektorien", "Trajectoires valides",
        "Trajetórias válidas", "유효 궤적 수", "Допустимые траектории",
    ),
    "declaration_chart": (
        "图表", "Chart", "圖表", "グラフ", "Gráfico", "Diagramm", "Graphique",
        "Gráfico", "차트", "График",
    ),
    "declaration_style": (
        "图样", "Style", "圖樣", "スタイル", "Estilo", "Stil", "Style",
        "Estilo", "스타일", "Стиль",
    ),
    "declaration_curvereport": (
        "曲线评价", "Curve report", "曲線評價", "曲線評価",
        "Informe de curvas", "Kurvenbericht", "Rapport de courbes",
        "Relatório de curvas", "곡선 보고서", "Отчёт по кривым",
    ),
    "declaration_historyplot": (
        "优化过程图", "History plot", "最佳化過程圖", "履歴図",
        "Gráfico del historial", "Verlaufsdiagramm",
        "Graphique d’historique", "Gráfico do histórico", "기록 그래프",
        "График истории",
    ),
    "declaration_sensitivity": (
        "参数敏感性", "Sensitivity", "參數敏感性", "感度", "Sensibilidad",
        "Sensitivität", "Sensibilité", "Sensibilidade", "민감도",
        "Чувствительность",
    ),
    "series": (
        "系列", "Series", "系列", "系列", "Serie", "Reihe", "Série", "Série",
        "계열", "Ряд",
    ),
    "min": (
        "最小", "Min", "最小", "最小", "Mín.", "Min.", "Min", "Mín.",
        "최소", "Мин.",
    ),
    "max": (
        "最大", "Max", "最大", "最大", "Máx.", "Max.", "Max", "Máx.",
        "최대", "Макс.",
    ),
    "reason": (
        "原因", "Reason", "原因", "理由", "Motivo", "Grund", "Raison",
        "Motivo", "이유", "Причина",
    ),
    "status_incomplete_design": (
        "设计不完整", "Incomplete design", "設計不完整", "設計が不完全",
        "Diseño incompleto", "Unvollständiges Design", "Plan incomplet",
        "Planejamento incompleto", "설계 불완전", "Неполный план",
    ),
    "status_ok": (
        "有效", "Valid", "有效", "有効", "Válido", "Gültig", "Valide",
        "Válido", "유효", "Допустимо",
    ),
    "status_partial": (
        "部分有效", "Partial", "部分有效", "一部有効", "Parcial", "Teilweise",
        "Partiel", "Parcial", "부분 유효", "Частично",
    ),
    "status_fixed": (
        "固定参数", "Fixed", "固定參數", "固定", "Fijo", "Fest", "Fixe",
        "Fixo", "고정", "Фиксированный",
    ),
    "status_zero_center": (
        "中心为零", "Zero center", "中心為零", "中心がゼロ", "Centro cero",
        "Zentrum null", "Centre nul", "Centro zero", "중심 0", "Нулевой центр",
    ),
    "status_degenerate": (
        "扰动退化", "Degenerate", "擾動退化", "退化", "Degenerado",
        "Entartet", "Dégénéré", "Degenerado", "퇴화", "Вырожденный",
    ),
    "status_no_valid_samples": (
        "无有效样本", "No valid samples", "無有效樣本", "有効標本なし",
        "Sin muestras válidas", "Keine gültigen Stichproben",
        "Aucun échantillon valide", "Sem amostras válidas",
        "유효 표본 없음", "Нет допустимых выборок",
    ),
    "status_center_invalid": (
        "中心无效", "Invalid center", "中心無效", "中心が無効",
        "Centro inválido", "Zentrum ungültig", "Centre invalide",
        "Centro inválido", "중심 무효", "Центр недопустим",
    ),
    "status_zero_objective": (
        "中心目标为零", "Zero center objective", "中心目標為零",
        "中心目的値がゼロ", "Objetivo central cero", "Zentrales Ziel null",
        "Objectif central nul", "Objetivo central zero", "중심 목표 0",
        "Нулевая цель в центре",
    ),
    "status_insufficient_valid": (
        "有效样本不足", "Insufficient samples", "有效樣本不足", "標本不足",
        "Muestras insuficientes", "Zu wenige Stichproben",
        "Échantillons insuffisants", "Amostras insuficientes", "표본 부족",
        "Недостаточно выборок",
    ),
    "status_zero_variance": (
        "总方差为零", "Zero variance", "總變異數為零", "分散がゼロ",
        "Varianza cero", "Varianz null", "Variance nulle", "Variância zero",
        "분산 0", "Нулевая дисперсия",
    ),
}

LABELS = {
    language: {
        key: translations[index] for key, translations in _LABEL_ROWS.items()
    }
    for index, language in enumerate(_LANGUAGE_ORDER)
}

_HISTORY_COMPACT_LIMIT = 12
_FIELD_ORDER = ("observed", "predicted", "aligned", "residual")
_META_ORDER = ("path", "p_iso", "e_iso", "mid")
_KIND_LABELS = {
    "chart": "declaration_chart",
    "style": "declaration_style",
    "curvereport": "declaration_curvereport",
    "historyplot": "declaration_historyplot",
    "sensitivity": "declaration_sensitivity",
}
_METHOD_LABELS = {
    "css": "method_css",
    "partial": "method_partial",
    "morris": "method_morris",
    "sobol": "method_sobol",
    "scipysobol": "method_scipysobol",
    "salibmorris": "method_salibmorris",
}
_STATUS_LABELS = {
    "incomplete_design": "status_incomplete_design",
    "ok": "status_ok",
    "partial": "status_partial",
    "fixed": "status_fixed",
    "zero_center": "status_zero_center",
    "degenerate": "status_degenerate",
    "no_valid_samples": "status_no_valid_samples",
    "center_invalid": "status_center_invalid",
    "zero_objective": "status_zero_objective",
    "insufficient_valid": "status_insufficient_valid",
    "zero_variance": "status_zero_variance",
}


def label(lang, key):
    """Return one localized summary label for a supported project language ID."""
    return LABELS.get(lang, LABELS["en_US"])[key]


def _number(value, digits=12):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, numbers.Integral):
        return str(int(value))
    if not isinstance(value, numbers.Real):
        return str(value)
    number = float(value)
    if not math.isfinite(number):
        return "—"
    if number == 0.0:
        return "0"
    return format(number, f".{digits}g")


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _one_line(value):
    return " ".join(str(value).splitlines())


def _items(value):
    if isinstance(value, (str, bytes, bytearray, Mapping)):
        return None
    if isinstance(value, Iterable) and isinstance(value, Sized):
        return value
    return None


def _yes_no(value, lang):
    if value is None:
        return "—"
    return label(lang, "yes" if value else "no")


def _display_width(text):
    width = 0
    for char in text:
        if unicodedata.combining(char):
            continue
        width += 2 if unicodedata.east_asian_width(char) in "WF" else 1
    return width


def _pad(text, width, *, right=False):
    gap = max(0, width - _display_width(text))
    return (" " * gap + text) if right else (text + " " * gap)


def _table_widths(headers, rows):
    widths = [_display_width(value) for value in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], _display_width(cell))
    return widths


def _aligned_row(cells, widths, right=()):
    return "   ".join(
        _pad(cell, widths[index], right=index in right)
        for index, cell in enumerate(cells)
    ).rstrip()


def _table_lines(headers, rows, right=()):
    rows = [[_one_line(cell) for cell in row] for row in rows]
    headers = [_one_line(cell) for cell in headers]
    widths = _table_widths(headers, rows)
    result = [_aligned_row(headers, widths, right)]
    result.extend(_aligned_row(row, widths, right) for row in rows)
    return result


def _config_value(value):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, numbers.Integral):
        return str(int(value))
    if isinstance(value, numbers.Real):
        return _number(value)
    if isinstance(value, str):
        return value if value else '""'
    if isinstance(value, Mapping):
        return "{" + ", ".join(
            f"{key}={_config_value(item)}" for key, item in value.items()
        ) + "}"
    if _items(value) is not None:
        return "[" + ", ".join(_config_value(item) for item in value) + "]"
    return str(value)


def _config_item(key, value, kind):
    if kind == "sensitivity" and key == "range" and isinstance(value, numbers.Real):
        return f"{key}={_number(value)}%"
    return f"{key}={_config_value(value)}"


def _normalized_spec(spec):
    return {str(key).lower(): value for key, value in spec.items()}


def _series_line(series, lang):
    data = _normalized_spec(series)
    source = str(data.get("source", ""))
    source_label = (
        label(lang, source)
        if source in ("observed", "predicted", "aligned", "residual")
        else source
    )
    table = _config_value(data.get("table", "—"))
    x_value = _config_value(data.get("x", "—"))
    y_value = _config_value(data.get("y", "—"))
    options = [
        f"{key}={_config_value(value)}"
        for key, value in data.items()
        if key not in ("source", "table", "x", "y")
    ]
    text_value = f'  {source_label}("{table}", {x_value}, {y_value})'
    if options:
        text_value += "   " + "   ".join(options)
    return text_value


def _presentation_summary(spec, lang, *, details=False):
    kind = str(spec.get("kind", "")).lower()
    if details:
        items = [
            _config_item(key, value, kind)
            for key, value in spec.items()
            if key not in ("kind", "title", "line", "end_line", "series")
        ]
    else:
        if kind == "chart":
            keys = ("tables", "path", "x", "y", "style", "start")
        elif kind == "style":
            keys = (
                "colors", "markers", "observed", "predicted", "aligned",
                "residual", "linewidth", "markersize", "markerfill", "label",
            )
        elif kind == "curvereport":
            keys = (
                "metrics", "include", "excelreference", "trajectory", "axis",
                "outputs",
            )
        elif kind == "historyplot":
            keys = ("x", "y", "style", "grid", "xscale", "yscale", "start")
        elif kind == "sensitivity":
            keys = (
                "method", "range", "samples", "sampling", "metric", "penalty",
                "run", "plots", "absolute", "seed", "center", "normalize",
            )
        else:
            keys = tuple(
                key for key in spec
                if key not in ("kind", "title", "line", "end_line", "series")
            )
        items = [
            _config_item(key, spec[key], kind)
            for key in keys
            if key in spec and spec[key] is not None
        ]
        series = _items(spec.get("series"))
        if series:
            items.append(f"series={len(series)}")
    return "   ".join(items) if items else label(lang, "empty")


def _excel_reference_enabled(row):
    presentation = _items(row.get("presentation"))
    if presentation is None:
        return False
    for raw in presentation:
        if not isinstance(raw, Mapping):
            continue
        spec = _normalized_spec(raw)
        if (
            str(spec.get("kind", "")).lower() == "curvereport"
            and bool(spec.get("excelreference"))
        ):
            return True
    return False


def _issue_text(item, lang):
    if isinstance(item, Mapping):
        try:
            from .report import describe_issue

            if "code" in item:
                return describe_issue(item, lang)
        except Exception:
            pass
        return str(item)
    text = str(item)
    try:
        from .i18n import has_message, tr

        if has_message(text, plain=True):
            return tr(lang, text)
    except Exception:
        pass
    return text


def _presentation_issues_lines(row, lang):
    raw = _items(row.get("presentation_issues"))
    if raw is None:
        return []
    issues = []
    for item in raw:
        if item is None:
            continue
        text = _issue_text(item, lang)
        if str(text).strip():
            issues.append(text)
    if not issues:
        return []
    result = [(label(lang, "presentation_issues"), "heading")]
    result.extend((issue, "error") for issue in issues)
    return result


def _curve_report_lines(row, lang, details):
    report = row.get("curve_report")
    if not isinstance(report, Mapping):
        return []
    raw_rows = _items(report.get("rows"))
    rows = (
        [entry for entry in raw_rows if isinstance(entry, Mapping)]
        if raw_rows is not None else []
    )
    aggregates = [
        key for key in ("fit", "test", "all") if report.get(key) is not None
    ]
    if not rows and not aggregates:
        return []

    result = [(label(lang, "curve_report"), "heading")]
    if aggregates:
        result.append((
            "   ".join(
                f'{label(lang, "mre")} {label(lang, key)} = {_number(report.get(key))}'
                for key in ("fit", "test", "all")
            ),
            "answer",
        ))
    if not rows:
        result.append((label(lang, "empty"), "muted"))
        return result

    include_excel = _excel_reference_enabled(row) or any(
        entry.get("excel") is not None for entry in rows
    )
    headers = [
        label(lang, "group"),
        label(lang, "response"),
        label(lang, "used"),
        label(lang, "mre"),
        label(lang, "r"),
        label(lang, "nonzero"),
    ]
    if include_excel:
        headers.append(label(lang, "excel"))
    headers.extend((label(lang, "p0"), label(lang, "e0")))

    table_rows = []
    tags = []
    for entry in rows:
        values = [
            _one_line(entry.get("name", "—")),
            _one_line(entry.get("response", "—")),
            _yes_no(entry.get("used"), lang),
            _number(entry.get("mre")),
            _number(entry.get("r")),
            _number(entry.get("count")),
        ]
        if include_excel:
            values.append(_number(entry.get("excel")))
        values.extend((_number(entry.get("p0")), _number(entry.get("e0"))))
        table_rows.append(values)
        tags.append("muted" if entry.get("used") is False else "body")

    numeric_start = 3
    right = set(range(numeric_start, len(headers)))
    formatted = _table_lines(headers, table_rows, right)
    result.append((formatted[0], "muted"))
    result.extend(zip(formatted[1:], tags, strict=True))
    return result


def _series_cell(mapping):
    if not isinstance(mapping, Mapping) or not mapping:
        return "—"
    parts = []
    for column, values in mapping.items():
        sequence = _items(values)
        count = len(sequence) if sequence is not None else (0 if values is None else 1)
        parts.append(f"{_one_line(column)}×{count}")
    return ", ".join(parts)


def _curve_data_lines(row, lang, details):
    data = row.get("curve_data")
    if not isinstance(data, Mapping) or not data:
        return []
    entries = [
        (_one_line(name), entry)
        for name, entry in data.items()
        if isinstance(entry, Mapping)
    ]
    result = [(label(lang, "curve_data"), "heading")]
    if not entries:
        result.append((label(lang, "empty"), "muted"))
        return result

    def has_key(field, key):
        return any(
            isinstance(entry.get(field), Mapping) and key in entry[field]
            for _, entry in entries
        )

    state_keys = [key for key in ("p0", "e0") if has_key("state", key)]
    meta_keys = [key for key in _META_ORDER if has_key("meta", key)]
    field_keys = [
        field for field in _FIELD_ORDER
        if any(isinstance(entry.get(field), Mapping) for _, entry in entries)
    ]

    headers = [label(lang, "table"), label(lang, "used")]
    headers.extend(state_keys)
    headers.extend(meta_keys)
    headers.extend(label(lang, field) for field in field_keys)
    numeric_columns = set()
    column = 2
    for _ in state_keys:
        numeric_columns.add(column)
        column += 1
    for key in meta_keys:
        if key != "path":
            numeric_columns.add(column)
        column += 1

    table_rows = []
    tags = []
    for name, entry in entries:
        meta = entry.get("meta") if isinstance(entry.get("meta"), Mapping) else {}
        state = entry.get("state") if isinstance(entry.get("state"), Mapping) else {}
        used = entry.get("used")
        if used is None:
            used = meta.get("used")
        values = [name, _yes_no(used, lang)]
        for key in state_keys:
            values.append(_number(state.get(key)))
        for key in meta_keys:
            value = meta.get(key)
            values.append(_one_line(value) if isinstance(value, str) else _number(value))
        for field in field_keys:
            values.append(_series_cell(entry.get(field)))
        table_rows.append(values)
        tags.append("muted" if used is False or used == 0 else "body")

    formatted = _table_lines(headers, table_rows, numeric_columns)
    result.append((formatted[0], "muted"))
    result.extend(zip(formatted[1:], tags, strict=True))

    if details:
        for name, entry in entries:
            for field in _FIELD_ORDER:
                mapping = entry.get(field)
                if not isinstance(mapping, Mapping):
                    continue
                for column, values in mapping.items():
                    sequence = _items(values)
                    if sequence is None:
                        result.append((
                            f"{name}   {label(lang, field)}   {_one_line(column)}   —",
                            "muted",
                        ))
                        continue
                    count = len(sequence)
                    numbers_only = [_finite(value) for value in sequence]
                    finite = [value for value in numbers_only if value is not None]
                    if finite:
                        low, high = min(finite), max(finite)
                        span = _number(low) if low == high else f"{_number(low)} … {_number(high)}"
                        result.append((
                            f"{name}   {label(lang, field)}   {_one_line(column)}"
                            f"   n={count}   [{span}]",
                            "muted",
                        ))
                    else:
                        result.append((
                            f"{name}   {label(lang, field)}   {_one_line(column)}"
                            f"   n={count}   —",
                            "muted",
                        ))
    return result


def _history_entries(row):
    raw = _items(row.get("optimization_history"))
    if raw is None:
        return []
    return [entry for entry in raw if isinstance(entry, Mapping)]


def _even_pick(items, count):
    if count <= 0 or not items:
        return []
    if count >= len(items):
        return list(items)
    if count == 1:
        return [items[len(items) // 2]]
    last = len(items) - 1
    return [items[(slot * last) // (count - 1)] for slot in range(count)]


def _history_selection(entries, limit, best_index):
    count = len(entries)
    if count <= limit:
        return list(range(count))
    edge = max(1, limit // 3)
    chosen = set(range(edge)) | set(range(count - edge, count))
    remaining = max(0, limit - len(chosen))
    if best_index is not None and best_index not in chosen and remaining:
        chosen.add(best_index)
        remaining -= 1
    transitions = []
    for index in range(1, count):
        if entries[index].get("stage") != entries[index - 1].get("stage"):
            transitions.append(index)
    transitions = [index for index in transitions if index not in chosen]
    chosen.update(_even_pick(transitions, remaining))
    remaining = max(0, limit - len(chosen))
    if remaining:
        middle = [
            index for index in range(edge, count - edge)
            if index not in chosen
        ]
        chosen.update(_even_pick(middle, remaining))
    return sorted(chosen)


def _history_parameters(entry, row, details):
    raw = _items(entry.get("parameters"))
    if raw is None:
        return "—"
    values = list(raw)
    names = _items(row.get("parameter_names"))
    names = list(names) if names is not None and len(names) == len(values) else None
    limit = len(values) if details else 6
    shown = values[:limit]
    truncated = len(shown) < len(values)
    if names is not None:
        text_value = ", ".join(
            f"{_one_line(name)}={_number(value)}"
            for name, value in zip(names[:limit], shown, strict=True)
        )
        if truncated:
            text_value += ", …"
        return text_value
    text_value = "[" + ", ".join(_number(value) for value in shown)
    if truncated:
        text_value += ", …"
    return text_value + "]"


def _optimization_history_lines(row, lang, details):
    entries = _history_entries(row)
    if not entries:
        return []
    maximize = str(row.get("task", "")).casefold() == "maximize"
    best_index = None
    best_value = None
    for index, entry in enumerate(entries):
        value = _finite(entry.get("objective"))
        if value is None:
            continue
        if best_value is None or (value > best_value if maximize else value < best_value):
            best_index = index
            best_value = value

    result = [(label(lang, "optimization_history"), "heading")]
    summary_parts = [f'{label(lang, "records")} = {len(entries)}']
    if best_index is not None:
        best = entries[best_index]
        summary_parts.append(
            f'{label(lang, "best")} {label(lang, "objective")} = {_number(best_value)}'
        )
        if best.get("generation") is not None:
            summary_parts.append(
                f'{label(lang, "generation")} = {_number(best.get("generation"))}'
            )
        if best.get("fe") is not None:
            summary_parts.append(f'{label(lang, "fe")} = {_number(best.get("fe"))}')
    result.append(("   ".join(summary_parts), "body"))

    headers = [
        label(lang, "generation"),
        label(lang, "fe"),
        label(lang, "objective"),
        label(lang, "parameters"),
        label(lang, "stage"),
    ]
    indices = (
        list(range(len(entries)))
        if details
        else _history_selection(entries, _HISTORY_COMPACT_LIMIT, best_index)
    )
    rendered_rows = []
    for index in indices:
        entry = entries[index]
        rendered_rows.append([
            _number(entry.get("generation")),
            _number(entry.get("fe")),
            _number(entry.get("objective")),
            _history_parameters(entry, row, details),
            _one_line(entry.get("stage")) if entry.get("stage") not in (None, "") else "—",
        ])
    widths = _table_widths(headers, rendered_rows)
    right = {0, 1, 2}
    result.append((_aligned_row(headers, widths, right), "muted"))
    previous = None
    for index, cells in zip(indices, rendered_rows, strict=True):
        if previous is not None and index > previous + 1:
            omitted = index - previous - 1
            result.append((f'…   {omitted} {label(lang, "records")}', "muted"))
        result.append((_aligned_row(cells, widths, right), "body"))
        previous = index
    return result


def _sensitivity_entries(row):
    raw = row.get("sensitivities")
    if not isinstance(raw, Mapping):
        return []
    return [
        (str(title), value)
        for title, value in raw.items()
        if isinstance(value, Mapping)
    ]


def _method_label(method, lang):
    key = str(method or "").lower()
    if key in _METHOD_LABELS:
        return label(lang, _METHOD_LABELS[key])
    return str(method) if method not in (None, "") else "—"


def _status_label(status, lang):
    if status is None or status == "":
        return "—"
    key = _STATUS_LABELS.get(str(status).lower())
    return label(lang, key) if key is not None else str(status)


def _ranked_indices(indices, method_key="value"):
    positioned = []
    missing = []
    for position, entry in enumerate(indices):
        if not isinstance(entry, Mapping):
            continue
        if method_key == "salibmorris":
            value = _finite(entry.get("mu_star"))
            if value is None:
                value = _finite(entry.get("raw"))
        else:
            value = _finite(entry.get("value"))
        if value is None:
            missing.append((None, entry))
        else:
            positioned.append((position, entry, value))
    positioned.sort(key=lambda item: (-item[2], item[0]))
    ranked = [(rank, entry) for rank, (_, entry, _) in enumerate(positioned, 1)]
    ranked.extend(missing)
    return ranked


def _sensitivity_lines(row, lang, details):
    entries = _sensitivity_entries(row)
    if not entries:
        return []
    result = [(label(lang, "sensitivity"), "heading")]
    for title, analysis in entries:
        method = analysis.get("method")
        method_key = str(method or "").lower()
        display_title = _one_line(title) if title else label(lang, "untitled")
        result.append((
            f'{display_title}    ·    {_method_label(method, lang)}',
            "body",
        ))
        if method_key == "salibmorris":
            metadata = (
                f'{label(lang, "evaluations")} = {_number(analysis.get("count"))}'
                f'   {label(lang, "trajectories")} = '
                f'{_number(analysis.get("trajectories"))}'
                f'   {label(lang, "levels")} = {_number(analysis.get("levels"))}'
                f'   {label(lang, "center")} = {_number(analysis.get("center"))}'
            )
        else:
            samples = _items(analysis.get("samples"))
            sample_count = len(samples) if samples is not None else 0
            metadata = (
                f'{label(lang, "evaluations")} = {_number(analysis.get("count"))}'
                f'   {label(lang, "samples")} = {sample_count}'
                f'   {label(lang, "center")} = {_number(analysis.get("center"))}'
            )
        result.append((metadata, "muted"))

        raw_indices = _items(analysis.get("indices"))
        ranked = _ranked_indices(raw_indices or (), method_key)
        if not ranked:
            result.append((label(lang, "empty"), "muted"))
            continue

        show_reason = any("status" in entry for _, entry in ranked)
        if method_key == "salibmorris":
            headers = [
                label(lang, "rank"),
                label(lang, "parameters"),
                label(lang, "mu_star"),
                label(lang, "mu"),
                label(lang, "sigma"),
                label(lang, "mu_star_conf"),
                label(lang, "normalized"),
                label(lang, "valid_trajectories"),
            ]
            if show_reason:
                headers.append(label(lang, "reason"))
            table_rows = []
            for rank, entry in ranked:
                raw_mu_star = entry.get("mu_star")
                if raw_mu_star is None:
                    raw_mu_star = entry.get("raw")
                cells = [
                    str(rank) if rank is not None else "—",
                    _one_line(entry.get("name", "—")),
                    _number(raw_mu_star),
                    _number(entry.get("mu")),
                    _number(entry.get("sigma")),
                    _number(entry.get("mu_star_conf")),
                    _number(entry.get("value")),
                    _number(entry.get("valid")),
                ]
                if show_reason:
                    cells.append(_status_label(entry.get("status"), lang))
                table_rows.append(cells)
        else:
            is_sobol = method_key in ("sobol", "scipysobol")
            include_raw = not is_sobol or any(
                entry.get("raw") is not None for _, entry in ranked
            )
            include_total = is_sobol or any(
                entry.get("total") is not None for _, entry in ranked
            )
            value_label = label(lang, "s1" if is_sobol else "value")
            total_label = label(lang, "st" if is_sobol else "total")
            headers = [label(lang, "rank"), label(lang, "parameters"), value_label]
            if include_raw:
                headers.append(label(lang, "raw"))
            if include_total:
                headers.append(total_label)
            headers.append(label(lang, "valid"))
            if show_reason:
                headers.append(label(lang, "reason"))

            table_rows = []
            for rank, entry in ranked:
                cells = [
                    str(rank) if rank is not None else "—",
                    _one_line(entry.get("name", "—")),
                    _number(entry.get("value")),
                ]
                if include_raw:
                    cells.append(_number(entry.get("raw")))
                if include_total:
                    cells.append(_number(entry.get("total")))
                cells.append(_number(entry.get("valid")))
                if show_reason:
                    cells.append(_status_label(entry.get("status"), lang))
                table_rows.append(cells)

        left = {1}
        if show_reason:
            left.add(len(headers) - 1)
        right = {index for index in range(len(headers)) if index not in left}
        formatted = _table_lines(headers, table_rows, right)
        result.append((formatted[0], "muted"))
        for row_index, line in enumerate(formatted[1:]):
            rank = ranked[row_index][0]
            result.append((line, "body" if rank is not None else "muted"))
    return result


def _presentation_lines(row, lang, details):
    raw = _items(row.get("presentation"))
    if not raw or not any(isinstance(item, Mapping) for item in raw):
        return []
    result = [(label(lang, "presentation"), "heading")]
    headers = [
        label(lang, "kind"),
        label(lang, "title"),
        label(lang, "lines"),
        label(lang, "configuration"),
    ]
    records = []
    for raw_spec in raw:
        if not isinstance(raw_spec, Mapping):
            continue
        spec = _normalized_spec(raw_spec)
        kind = str(spec.get("kind", "")).lower()
        kind_label = (
            label(lang, _KIND_LABELS[kind])
            if kind in _KIND_LABELS
            else (kind or "—")
        )
        title = _one_line(spec.get("title", ""))
        title = title if title else label(lang, "untitled")
        start = _finite(spec.get("line"))
        end = _finite(spec.get("end_line"))
        if start is not None and end is not None:
            start_i, end_i = int(start), int(end)
            span = f"L{start_i}" if start_i == end_i else f"L{start_i}–{end_i}"
        elif start is not None:
            span = f"L{int(start)}"
        else:
            span = "—"
        configuration = _presentation_summary(spec, lang, details=details)
        records.append(([kind_label, title, span, configuration], spec))

    if not records:
        result.append((label(lang, "empty"), "muted"))
        return result
    widths = _table_widths(headers, [row_cells for row_cells, _ in records])
    result.append((_aligned_row(headers, widths), "muted"))
    for cells, spec in records:
        result.append((_aligned_row(cells, widths), "body"))
        if details:
            series = _items(spec.get("series"))
            if series:
                for item in series:
                    if isinstance(item, Mapping):
                        result.append((_series_line(item, lang), "muted"))
    return result


def lines(row, lang, details=False):
    """Yield localized ``(text, tag)`` summary lines for one recorded result row."""
    if not isinstance(row, Mapping):
        return
    sources = (
        lambda: _presentation_issues_lines(row, lang),
        lambda: _curve_report_lines(row, lang, details),
        lambda: _curve_data_lines(row, lang, details),
        lambda: _optimization_history_lines(row, lang, details),
        lambda: _sensitivity_lines(row, lang, details),
        lambda: _presentation_lines(row, lang, details),
    )
    emitted = False
    count = 0
    for source in sources:
        section = source()
        if not section:
            continue
        if emitted:
            yield "", "body"
        else:
            emitted = True
        yield from section
        count += 1
    log.debug(
        "analysis summary formatted locale=%s details=%s sections=%d",
        lang,
        bool(details),
        count,
    )
