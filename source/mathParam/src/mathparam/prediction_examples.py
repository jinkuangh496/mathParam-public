"""Ready-to-open prediction examples for the main window and help tests.

The scripts are stored in English so they can be checked, copied and run in
every UI language.  Only their dropdown titles are localized.
"""

from .i18n import LANGUAGES
from typing import NamedTuple


_SIGNAL_MODEL_SOURCE = '''"""Direct Python signal used by ``signal.mp`` and the help examples."""

from math import exp, sin


def signal(x, b1, b2, b3, b4):
    """Predict two exponentials plus a sine term at every supplied x."""
    return [
        exp(b1 * value) + exp(b2 * value) + b3 * sin(b4 * value)
        for value in x
    ]
'''


_SIGNAL_INLINE = r'''question "Python direct prediction"
predict python signal
```
import math


def signal(x, b1, b2, b3, b4):
    return [math.exp(b1*v) + math.exp(b2*v) + b3*math.sin(b4*v) for v in x]
```
real b1 in [-2, 0] start -0.9
real b2 in [-6, -1] start -3.8
real b3 in [-4, 4] start 1.5
real b4 in [2, 8] start 4.8
fit y = signal(x, b1, b2, b3, b4)
table (x, y) [
  0.00  2.0000000000
  0.09  2.3075523659
  0.18  2.5753455228
  0.27  2.6641323925
  0.36  2.4927602942
  0.45  2.0478441549
  0.54  1.3818811818
  0.63  0.5995998120
  0.72 -0.1651456905
  0.81 -0.7776184458
  0.90 -1.1301548061
]
tune max_fe = 2048
'''


_DECAY_INLINE = r'''question "Python dense curve"
# step_scale changes the internal grid spacing for step review.
predict python decay
```
import math


def decay(x, k, *, step_scale=1.0):
    h = 0.002 * step_scale
    count = int(round(0.08 / h))
    axis = [i*h for i in range(count + 1)]
    return {"axis": axis, "values": {"y": [math.exp(k*v) for v in axis]}}
```
real k in [-150, -20] start -70
fit y = decay(x, k) align x linear
table (x, y) [
  0.000  1.0000000000
  0.015  0.2231301601
  0.030  0.0497870684
  0.045  0.0111089965
  0.060  0.0024787522
  0.075  0.0005530844
]
tune max_fe = 1536
'''


_MULTI_INLINE = r'''question "Two responses with PCHIP"
predict python response
```
import math


def response(time, a, b):
    axis = [0.25*i for i in range(81)]
    return {
        "axis": axis,
        "values": {
            "disp": [1.0 - math.exp(-a*t) for t in axis],
            "mises": [50.0 + b*t for t in axis],
        },
    }
```
real a in [0.05, 3] start 0.5
real b in [-20, 20] start 2
fit disp, mises = response(time, a, b) align time pchip
loss std_sse
table (time, disp, mises) [
   0.17  0.12715737  50.51000000
   0.61  0.38614713  51.83000000
   1.37  0.66579477  54.11000000
   3.13  0.91824269  59.39000000
   8.77  0.99910259  76.31000000
  15.41  0.99999557  96.23000000
]
tune max_fe = 2048
'''


_CATALOG_INLINE = r'''question "Catalog, metadata and prepare"
predict python creep
```
def prepare(table):
    axes = {t.id: [0.5*i for i in range(41)] for t in table}
    return {"axes": axes}


def creep(table, rate, *, context=None):
    out = {}
    for t in table:
        axis = context["axes"][t.id]
        out[t.id] = {
            "values": {
                "disp": [t.meta["E"]*rate*v for v in axis],
            },
        }
    return out
```
real rate in [0, 0.001] start 0.00005
fit disp = creep(table, rate) align time linear
table "A" (time, disp) with (E=750) [
   2.25  0.168750
   7.75  0.581250
  13.25  0.993750
  18.75  1.406250
]
table "B" (time, disp) with (E=800) [
   2.25  0.180000
   7.75  0.620000
  13.25  1.060000
  18.75  1.500000
]
loss std_sse
tune max_fe = 1536
'''


_ON_INLINE = r'''question "Selected rows only"
predict python line
```
def line(x, a, b):
    return [a*v + b for v in x]
```
real a, b in [-10, 10] start 0
fit y = line(x, a, b) on table["Short"][1:3]
loss std_sse
table "Short" (x, y) [
  0   1
  1   3
  2   5
  3 100
]
tune max_fe = 1024
'''


_SIGNAL_EXTERNAL = r'''question "External Python signal"
# signal_model.py sits beside this file; relative paths use the saved .mp folder.
predict python signal from "signal_model.py"
real b1 in [-2, 0] start -0.9
real b2 in [-6, -1] start -3.8
real b3 in [-4, 4] start 1.5
real b4 in [2, 8] start 4.8
fit y = signal(x, b1, b2, b3, b4)
table (x, y) [
  0.00  2.0000000000
  0.09  2.3075523659
  0.18  2.5753455228
  0.27  2.6641323925
  0.36  2.4927602942
  0.45  2.0478441549
  0.54  1.3818811818
  0.63  0.5995998120
  0.72 -0.1651456905
  0.81 -0.7776184458
  0.90 -1.1301548061
]
tune max_fe = 2048
'''


_SCRIPTS = (
    _SIGNAL_INLINE,
    _DECAY_INLINE,
    _MULTI_INLINE,
    _CATALOG_INLINE,
    _ON_INLINE,
    _SIGNAL_EXTERNAL,
)

_MODEL_NAMES = (
    "inline_signal.mp",
    "inline_decay_linear.mp",
    "inline_multi_pchip.mp",
    "inline_catalog_prepare.mp",
    "inline_selected_rows.mp",
    "signal.mp",
)

_TITLES = {
    "zh_CN": (
        "内嵌 Python：双指数加正弦直接预测",
        "内嵌 Python：密集衰减曲线与线性插值",
        "内嵌 Python：双响应曲线与保形三次插值",
        "整表目录、工况元数据与固定预测网格",
        "用 on 限定行段并计算标准化误差",
        "外部 Python 文件：signal_model.py（同目录引用）",
    ),
    "en_US": (
        "Inline Python: two exponentials plus sine, direct prediction",
        "Inline Python: dense decay curve with linear interpolation",
        "Inline Python: two responses with shape-preserving interpolation",
        "Whole table catalog, metadata and fixed prediction axes",
        "Select a row range with on and score std_sse",
        "External Python file: signal_model.py (sibling module)",
    ),
    "zh_TW": (
        "內嵌 Python：雙指數加正弦直接預測",
        "內嵌 Python：密集衰減曲線與線性插值",
        "內嵌 Python：雙響應曲線與保形三次插值",
        "整表目錄、工況中繼資料與固定預測網格",
        "用 on 限定行段並計算標準化誤差",
        "外部 Python 檔案：signal_model.py（同目錄引用）",
    ),
    "ja_JP": (
        "インライン Python：二重指数と正弦の直接予測",
        "インライン Python：高密度減衰曲線と線形補間",
        "インライン Python：二応答と形状保存補間",
        "表カタログ全体、条件メタデータ、固定予測格子",
        "on で行範囲を限定し std_sse で評価",
        "外部 Python ファイル：signal_model.py（同じフォルダー参照）",
    ),
    "es_ES": (
        "Python incrustado: dos exponenciales y seno, predicción directa",
        "Python incrustado: curva de decaimiento densa con interpolación lineal",
        "Python incrustado: dos respuestas con interpolación que conserva la forma",
        "Catálogo completo de tablas, metadatos y ejes fijos",
        "Limitar filas con on y calcular std_sse",
        "Archivo Python externo: signal_model.py (módulo en la misma carpeta)",
    ),
    "de_DE": (
        "Inline-Python: zwei Exponentialterme und Sinus, direkte Vorhersage",
        "Inline-Python: dichte Abklingkurve mit linearer Interpolation",
        "Inline-Python: zwei Antworten mit formbewahrender Interpolation",
        "Gesamter Tabellenkatalog, Metadaten und feste Achsen",
        "Mit on einen Zeilenbereich wählen und std_sse bewerten",
        "Externe Python-Datei: signal_model.py (Modul im selben Ordner)",
    ),
    "fr_FR": (
        "Python intégré : deux exponentielles et sinus, prédiction directe",
        "Python intégré : courbe de décroissance dense et interpolation linéaire",
        "Python intégré : deux réponses et interpolation conservant la forme",
        "Catalogue complet des tables, métadonnées et axes fixes",
        "Limiter les lignes avec on et calculer std_sse",
        "Fichier Python externe : signal_model.py (module dans le même dossier)",
    ),
    "pt_BR": (
        "Python embutido: duas exponenciais e seno, previsão direta",
        "Python embutido: curva de decaimento densa com interpolação linear",
        "Python embutido: duas respostas com interpolação que preserva a forma",
        "Catálogo completo de tabelas, metadados e eixos fixos",
        "Limitar linhas com on e calcular std_sse",
        "Arquivo Python externo: signal_model.py (módulo na mesma pasta)",
    ),
    "ko_KR": (
        "인라인 Python: 두 지수와 사인의 직접 예측",
        "인라인 Python: 조밀 감쇠 곡선과 선형 보간",
        "인라인 Python: 두 응답과 형상 보존 보간",
        "전체 표 카탈로그, 조건 메타데이터와 고정 예측 격자",
        "on으로 행 범위를 제한하고 std_sse 계산",
        "외부 Python 파일: signal_model.py (같은 폴더 모듈)",
    ),
    "ru_RU": (
        "Встроенный Python: две экспоненты и синус, прямое предсказание",
        "Встроенный Python: плотная кривая затухания и линейная интерполяция",
        "Встроенный Python: два отклика и сохраняющая форму интерполяция",
        "Полный каталог таблиц, метаданные и фиксированные оси",
        "Ограничить строки через on и вычислить std_sse",
        "Внешний файл Python: signal_model.py (модуль в той же папке)",
    ),
}


def prediction_examples(lang="zh_CN"):
    """Return ``(localized_title, script)`` pairs for the prediction menu."""
    if lang not in LANGUAGES:
        raise KeyError("help_language")
    return tuple(zip(_TITLES[lang], _SCRIPTS, strict=True))


class PredictionExample(NamedTuple):
    """Read-only description of one dropdown example and its companion files."""

    title: str
    model_name: str
    script: str
    files: tuple[tuple[str, str], ...]


def prediction_example_bundles(lang="zh_CN"):
    """Return model text plus companion files without writing to the filesystem.

    Inline examples have an empty ``files`` tuple.  The external example carries
    ``(("signal_model.py", source),)`` and its model references that filename
    relatively, so a host may write ``model_name`` and every ``files`` entry into
    one temporary directory and then open the model normally.
    """
    if lang not in LANGUAGES:
        raise KeyError("help_language")
    bundles = []
    for index, (title, script) in enumerate(prediction_examples(lang)):
        files = (
            (("signal_model.py", _SIGNAL_MODEL_SOURCE),)
            if index == 5 else ()
        )
        bundles.append(PredictionExample(title, _MODEL_NAMES[index], script, files))
    return tuple(bundles)
