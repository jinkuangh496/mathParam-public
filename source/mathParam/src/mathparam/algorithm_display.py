"""Localized names for MPDE in method selectors."""
from .i18n import LANGUAGES


MPDE = "mpde"

_ALGORITHM_LIST_LABELS = {
    "zh_CN": "改进差分进化算法",
    "en_US": "MPDE",
    "zh_TW": "改進差分進化演算法",
    "ja_JP": "改良差分進化法",
    "es_ES": "Evolución diferencial mejorada",
    "de_DE": "Verbesserte differentielle Evolution",
    "fr_FR": "Évolution différentielle améliorée",
    "pt_BR": "Evolução diferencial aprimorada",
    "ko_KR": "개선된 차분 진화",
    "ru_RU": "Улучшенная дифференциальная эволюция",
}

if set(_ALGORITHM_LIST_LABELS) != set(LANGUAGES):
    raise ValueError("algorithm display locale registry mismatch")
if not all(text.strip() for text in _ALGORITHM_LIST_LABELS.values()):
    raise ValueError("empty algorithm display label")


def algorithm_list_label(method_id, language):
    """Return a selector-only label, or None when the method name is unchanged."""
    if method_id != MPDE:
        return None
    if language not in _ALGORITHM_LIST_LABELS:
        raise KeyError(language)
    label = _ALGORITHM_LIST_LABELS[language]
    return label if language == "en_US" else f"MPDE · {label}"
