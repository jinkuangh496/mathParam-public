"""Searchable A-Z help index and selection context summaries.

The index is built from ``catalog.public_index`` so every shipped keyword and
mathematical function reaches the local help view. Detailed help remains in
``keyword_help.lookup`` and ``keyword_help.explain_selection``; this module
only supplies concise localized meanings and context rows for the current
question block.
"""
from __future__ import annotations

from functools import lru_cache
import re
from time import perf_counter

from .catalog import OUTPUT_NAMES, public_index
from .i18n import LANGUAGES
from .keyword_help_examples import ENTRIES
from .keyword_help import _help_lines, explain_selection, lookup, selected_entries
from .keyword_help_text import LANGUAGE_ORDER
from .logging_api import get_logger
from .model import Diagnostic
from .prediction_editor import masked_source

log = get_logger(__name__)

_LANGUAGE_POSITION = {code: pos for pos, code in enumerate(LANGUAGE_ORDER)}
_DISPLAY_NAMES = {
    **OUTPUT_NAMES,
    "fitrows": "fitRows", "fitwhere": "fitWhere",
    "groupplot": "groupPlot", "slotplot": "slotPlot",
    "curvereport": "curveReport", "historyplot": "historyPlot",
}
_EXTRA_DISPLAY_NAMES = {"sse": "SSE", "mse": "MSE", "rmse": "RMSE", "mae": "MAE"}
_TITLE_HEADS = frozenset(("question", "model", "问题", "模型"))
_PARAM_WORDS = frozenset(("param", "参数"))
_REQUIRE_WORDS = frozenset(("require", "约束"))
_EXTRA_KEYWORD_SYNTAX = {
    "input": '"Enter observations"',
    "note": '"Read the table headings"',
    "sheet": '"Sheet1"',
    "range": '"A1:C20"',
    "name": '"Trial A"',
    "source": '"data.csv"',
    "rows": "[2,4]",
    "rounding": "= round",
    "mask_response": "missing mask_response",
    "drop_row": "missing drop_row",
    "calibration": "calibration(1)",
    "mp": "import mp",
    "mp.curve": "mp.curve(axis, disp=d, mises=s)",
    "loss python": "loss python score",
    "sse": "loss sse",
    "mse": "loss mse",
    "rmse": "loss rmse",
    "mae": "loss mae",
    "std_sse": "loss std_sse",
    "range_sse": "loss range_sse",
    "rms_sse": "loss rms_sse",
    "pi": "π",
}
_OPERATOR_SYNTAX = {
    "+": "a + b", "-": "a - b", "*": "a * b", "/": "a / b",
    "^": "a ^ b", "@": "A @ B", "=": "a = b", "<=": "a <= b",
    ">=": "a >= b", "<": "a < b", ">": "a > b", "..": "a..b",
    "'": "q'", "#": "# comment", "[]": "[...]", "()": "(...)"
}
_CONTEXT_TABLEFILE_OPTIONS = frozenset(("sheet", "range", "name"))
_CONTEXT_TABLE_OPTIONS = frozenset(("source", "rows"))
_CONTEXT_LINE_HEADS = frozenset(("input", "note"))
_CONTEXT_MISSING_POLICIES = frozenset(("mask_response", "drop_row"))
_STOP = {
    "zh_CN": "。", "zh_TW": "。", "ja_JP": "。",
    "en_US": ".", "es_ES": ".", "de_DE": ".", "fr_FR": ".",
    "pt_BR": ".", "ko_KR": ".", "ru_RU": ".",
}
_CASE_LANGUAGES = frozenset(("en_US", "es_ES", "de_DE", "fr_FR", "pt_BR", "ru_RU"))
_LABEL = re.compile(
    r"^(?:含义|Meaning|含義|意味|Significado|Bedeutung|Signification|Sens|의미|Смысл)"
    r"\s*[:：]\s*",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"[。！？]|[.!?](?=\s|$)")
_SCIENTIFIC = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)

_CONTEXT_HEADINGS = {
    "zh_CN": "本题其他关键词与函数",
    "en_US": "Other keywords and functions in this question",
    "zh_TW": "本題其他關鍵字與函式",
    "ja_JP": "この問題の他のキーワードと関数",
    "es_ES": "Otras palabras clave y funciones de esta pregunta",
    "de_DE": "Weitere Schlüsselwörter und Funktionen in dieser Frage",
    "fr_FR": "Autres mots-clés et fonctions de cette question",
    "pt_BR": "Outras palavras-chave e funções desta questão",
    "ko_KR": "이 문제의 다른 키워드와 함수",
    "ru_RU": "Другие ключевые слова и функции в этой задаче",
}

# Each override has one complete sentence in LANGUAGE_ORDER. Keys not listed
# here reuse the first concise clause of the registered ten-language detailed
# help, with only its label and terminal punctuation normalized.
_SUMMARY_OVERRIDES = {
    "question": (
        "开始一个独立题目并设置标题。",
        "Start an independent question with a title.",
        "開始一個獨立題目並設定標題。",
        "独立した問題を開始し、タイトルを設定します。",
        "Inicia una pregunta independiente con un título.",
        "Beginnt eine eigenständige Aufgabe mit einem Titel.",
        "Commence une question indépendante avec un titre.",
        "Inicia uma questão independente com um título.",
        "제목과 함께 독립된 문제를 시작합니다.",
        "Начинает независимую задачу с заголовком.",
    ),
    "model": (
        "question 的别名，开始一个独立题目。",
        "Alias of question that starts an independent problem.",
        "question 的別名，開始一個獨立題目。",
        "question の別名で、独立した問題を開始します。",
        "Alias de question que inicia una pregunta independiente.",
        "Alias von question zum Beginnen einer eigenständigen Aufgabe.",
        "Alias de question qui commence une question indépendante.",
        "Alias de question que inicia uma questão independente.",
        "question의 별칭으로 독립된 문제를 시작합니다.",
        "Псевдоним question для начала независимой задачи.",
    ),
    "table": (
        "声明观测数据表，或提供预测表目录句柄。",
        "Declares an observed data table or exposes the table catalog.",
        "宣告觀測資料表，或提供預測表目錄句柄。",
        "観測データ表を宣言し、予測では表カタログを参照します。",
        "Declara una tabla observada o expone el catálogo de tablas.",
        "Deklariert eine Beobachtungstabelle oder den Tabellenkatalog.",
        "Déclare une table observée ou expose le catalogue des tables.",
        "Declara uma tabela observada ou expõe o catálogo de tabelas.",
        "관측 데이터 표를 선언하거나 예측 표 카탈로그를 제공합니다.",
        "Объявляет таблицу наблюдений или каталог таблиц для прогноза.",
    ),
    "real": (
        "声明可连续取值的实数参数，可设边界或量化。",
        "Declares a continuous real parameter with optional bounds or quantization.",
        "宣告可連續取值的實數參數，可設定邊界或量化。",
        "境界や量子化を指定できる連続実数パラメーターを宣言します。",
        "Declara un parámetro real continuo con límites o cuantización opcionales.",
        "Deklariert einen stetigen reellen Parameter mit optionalen Grenzen oder Quantisierung.",
        "Déclare un paramètre réel continu avec bornes ou quantification facultatives.",
        "Declara um parâmetro real contínuo com limites ou quantização opcionais.",
        "경계나 양자화를 지정할 수 있는 연속 실수 매개변수를 선언합니다.",
        "Объявляет непрерывный вещественный параметр с границами или квантованием.",
    ),
    "fit": (
        "声明拟合关系，由求解器调整参数使预测逼近观测。",
        "Declares a fitted relation whose parameters are tuned to match observations.",
        "宣告擬合關係，由求解器調整參數使預測逼近觀測。",
        "観測に合うよう求解器がパラメーターを調整する近似関係を宣言します。",
        "Declara una relación ajustada cuyos parámetros se optimizan frente a las observaciones.",
        "Deklariert eine Fit-Beziehung, deren Parameter an die Beobachtungen angepasst werden.",
        "Déclare une relation ajustée dont les paramètres sont optimisés face aux observations.",
        "Declara uma relação ajustada cujos parâmetros são otimizados pelas observações.",
        "관측에 맞도록 해가 매개변수를 조정하는 적합 관계를 선언합니다.",
        "Объявляет зависимость, параметры которой подбираются под наблюдения.",
    ),
    "whole": (
        "声明非负整数参数，上界必须给出。",
        "Declares a nonnegative integer parameter with a required upper bound.",
        "宣告非負整數參數，必須提供上界。",
        "上限を必須とする非負整数パラメーターを宣言します。",
        "Declara un parámetro entero no negativo con límite superior obligatorio.",
        "Deklariert einen nichtnegativen ganzzahligen Parameter mit Pflichtobergrenze.",
        "Déclare un paramètre entier positif ou nul avec une borne supérieure obligatoire.",
        "Declara um parâmetro inteiro não negativo com limite superior obrigatório.",
        "상한이 필수인 음이 아닌 정수 매개변수를 선언합니다.",
        "Объявляет неотрицательный целый параметр с обязательной верхней границей.",
    ),
    "binary": (
        "声明只取 0 或 1 的二元决策变量。",
        "Declares a binary decision variable restricted to 0 or 1.",
        "宣告只取 0 或 1 的二元決策變數。",
        "0 または 1 だけを取る二値決定変数を宣言します。",
        "Declara una variable binaria de decisión limitada a 0 o 1.",
        "Deklariert eine binäre Entscheidungsvariable mit den Werten 0 oder 1.",
        "Déclare une variable binaire de décision limitée à 0 ou 1.",
        "Declara uma variável binária de decisão restrita a 0 ou 1.",
        "0 또는 1만 취하는 이진 결정 변수를 선언합니다.",
        "Объявляет бинарную переменную решения со значениями 0 или 1.",
    ),
    "choice": (
        "声明只能从给定候选中选一个值的离散变量。",
        "Declares a discrete variable that takes one value from a candidate list.",
        "宣告只能從候選清單中選取一個值的離散變數。",
        "候補リストから 1 つの値を選ぶ離散変数を宣言します。",
        "Declara una variable discreta que toma un valor de una lista de candidatos.",
        "Deklariert eine diskrete Variable, die einen Wert aus einer Kandidatenliste annimmt.",
        "Déclare une variable discrète prenant une valeur dans une liste de candidats.",
        "Declara uma variável discreta que assume um valor de uma lista de candidatos.",
        "후보 목록에서 하나의 값을 고르는 이산 변수를 선언합니다.",
        "Объявляет дискретную переменную со значением из списка кандидатов.",
    ),
    "integer": (
        "声明可正可负的整数参数。",
        "Declares a signed integer parameter that may be negative.",
        "宣告可正可負的整數參數。",
        "正負の値を取れる整数パラメーターを宣言します。",
        "Declara un parámetro entero con signo que puede ser negativo.",
        "Deklariert einen vorzeichenbehafteten ganzzahligen Parameter, der negativ sein darf.",
        "Déclare un paramètre entier signé pouvant être négatif.",
        "Declara um parâmetro inteiro com sinal que pode ser negativo.",
        "음수가 될 수 있는 부호 있는 정수 매개변수를 선언합니다.",
        "Объявляет знаковый целый параметр, который может быть отрицательным.",
    ),
    "require": (
        "给目标、预测或方程施加问题级硬约束。",
        "Adds a problem-level hard constraint on the objective, prediction or equation.",
        "對目標、預測或方程施加問題級硬約束。",
        "目的関数、予測、方程式に問題レベルの厳格な制約を課します。",
        "Impone una restricción dura al objetivo, la predicción o la ecuación.",
        "Erzwingt eine harte Bedingung für Ziel, Vorhersage oder Gleichung.",
        "Impose une contrainte stricte à l’objectif, à la prédiction ou à l’équation.",
        "Impõe uma restrição rígida ao objetivo, à previsão ou à equação.",
        "목표, 예측 또는 방정식에 문제 수준의 경성 제약을 부여합니다.",
        "Задаёт жёсткое ограничение на цель, прогноз или уравнение.",
    ),
    "in": (
        "给参数或遍历变量指定闭区间或候选范围。",
        "Sets an inclusive range or candidate list for a parameter or loop variable.",
        "為參數或遍歷變數指定閉區間或候選範圍。",
        "パラメーターや反復変数に閉区間または候補範囲を設定します。",
        "Fija un intervalo inclusivo o una lista de candidatos para un parámetro.",
        "Setzt einen geschlossenen Bereich oder eine Kandidatenliste für einen Parameter.",
        "Fixe un intervalle inclusif ou une liste de candidats pour un paramètre.",
        "Define um intervalo inclusivo ou uma lista de candidatos para um parâmetro.",
        "매개변수나 반복 변수에 닫힌 구간 또는 후보 범위를 지정합니다.",
        "Задаёт включительный интервал или список кандидатов для параметра.",
    ),
    "search": (
        "为多起点方法提供初始搜索区间，不限制结果。",
        "Suggests a starting interval for multi-start methods without bounding results.",
        "為多起點方法提供初始搜尋區間，不限制結果。",
        "多起点法に初期探索区間を提示し、結果は制限しません。",
        "Sugiere un intervalo inicial para métodos multiarranque sin acotar resultados.",
        "Schlägt Mehrstartverfahren ein Startintervall vor, ohne Ergebnisse zu begrenzen.",
        "Propose un intervalle initial aux méthodes multi-départ sans borner le résultat.",
        "Sugere um intervalo inicial para métodos multi-início sem limitar resultados.",
        "다중 시작법에 초기 탐색 구간을 제안하며 결과를 제한하지 않습니다.",
        "Задаёт начальный интервал для многостартовых методов без ограничения результата.",
    ),
    "each": (
        "按索引或列表逐项展开计算。",
        "Expands a calculation over an index range or list.",
        "依索引或清單逐項展開計算。",
        "索引範囲またはリストに沿って計算を逐項展開します。",
        "Expande un cálculo sobre un índice o una lista.",
        "Entwickelt eine Berechnung elementweise über einen Indexbereich oder eine Liste.",
        "Développe un calcul sur une plage d’indices ou une liste.",
        "Expande um cálculo sobre um intervalo de índices ou uma lista.",
        "인덱스 범위나 목록을 따라 계산을 항목별로 전개합니다.",
        "Разворачивает вычисление по диапазону индексов или списку.",
    ),
    "for": (
        "each 的别名，按索引或列表逐项展开。",
        "Alias of each that expands a calculation item by item.",
        "each 的別名，依索引或清單逐項展開。",
        "each の別名で、索引範囲やリストを逐項展開します。",
        "Alias de each que expande un cálculo elemento por elemento.",
        "Alias von each für die elementweise Entwicklung einer Berechnung.",
        "Alias de each qui développe un calcul élément par élément.",
        "Alias de each que expande um cálculo item por item.",
        "each의 별칭으로 계산을 항목별로 전개합니다.",
        "Псевдоним each для поэлементного развёртывания вычисления.",
    ),
    "show": (
        "直接计算并显示结果，不建立优化任务。",
        "Evaluates and displays a result without creating an optimization task.",
        "直接計算並顯示結果，不建立最佳化任務。",
        "最適化タスクを作らず、結果を直接計算して表示します。",
        "Calcula y muestra un resultado sin crear una tarea de optimización.",
        "Berechnet und zeigt ein Ergebnis ohne Optimierungsaufgabe an.",
        "Calcule et affiche un résultat sans créer de tâche d’optimisation.",
        "Calcula e exibe um resultado sem criar uma tarefa de otimização.",
        "최적화 작업을 만들지 않고 결과를 직접 계산해 표시합니다.",
        "Вычисляет и показывает результат без создания задачи оптимизации.",
    ),
    "flow": (
        "声明状态随时间变化的一阶或二阶微分方程。",
        "Declares a first- or second-order differential equation for a state.",
        "宣告狀態隨時間變化的一階或二階微分方程。",
        "状態の時間変化を表す 1 階または 2 階微分方程式を宣言します。",
        "Declara una ecuación diferencial de primer o segundo orden para un estado.",
        "Deklariert eine Differentialgleichung erster oder zweiter Ordnung für einen Zustand.",
        "Déclare une équation différentielle du premier ou du second ordre pour un état.",
        "Declara uma equação diferencial de primeira ou segunda ordem para um estado.",
        "상태의 시간 변화를 나타내는 1계 또는 2계 미분 방정식을 선언합니다.",
        "Объявляет дифференциальное уравнение первого или второго порядка для состояния.",
    ),
    "initial": (
        "给出微分系统在起始时刻的状态值。",
        "Sets the state value at a specified time as an initial condition.",
        "為微分系統指定時刻的狀態設定初值條件。",
        "指定時刻の状態値を初期条件として設定します。",
        "Fija el valor del estado en un instante como condición inicial.",
        "Setzt den Zustandswert zu einem Zeitpunkt als Anfangsbedingung.",
        "Fixe la valeur d’un état à un instant comme condition initiale.",
        "Define o valor do estado em um instante como condição inicial.",
        "지정한 시각의 상태 값을 초기 조건으로 설정합니다.",
        "Задаёт значение состояния в указанный момент как начальное условие.",
    ),
    "using": (
        "为当前题目指定求解算法，覆盖自动选择。",
        "Selects the solver method for this question, overriding automatic choice.",
        "為目前題目指定求解演算法，覆寫自動選擇。",
        "この問題の解法を明示して自動選択を上書きします。",
        "Elige el método de resolución de esta pregunta y anula la selección automática.",
        "Wählt das Lösungsverfahren für diese Aufgabe und überschreibt die Automatik.",
        "Choisit la méthode de résolution de cette question au lieu de l’automatique.",
        "Escolhe o método de solução desta questão e substitui a escolha automática.",
        "이 문제의 해법을 지정하여 자동 선택을 대체합니다.",
        "Выбирает метод решения для этой задачи вместо автоматического выбора.",
    ),
    "tune": (
        "设置当前题目的求解或量化选项。",
        "Sets solver or quantization options for the current question.",
        "設定目前題目的求解或量化選項。",
        "現在の問題に求解または量子化のオプションを設定します。",
        "Configura opciones de resolución o cuantización para esta pregunta.",
        "Setzt Löser- oder Quantisierungsoptionen für die aktuelle Aufgabe.",
        "Fixe les options de résolution ou de quantification de la question.",
        "Define opções de solução ou quantização para a questão atual.",
        "현재 문제의 해법 또는 양자화 옵션을 설정합니다.",
        "Задаёт параметры решателя или квантования для текущей задачи.",
    ),
    "chain": (
        "按顺序串联多个求解阶段并沿用前段最佳点。",
        "Runs solver stages in order, seeding each stage with the previous best point.",
        "依序串聯多個求解階段，並以前段最佳點作為後段起點。",
        "複数の解法段階を順に実行し、前段の最良点を次段の開始点にします。",
        "Ejecuta etapas en orden y da a cada una el mejor punto anterior como inicio.",
        "Führt Lösungsstufen nacheinander aus und startet jede mit dem besten Punkt der vorigen.",
        "Enchaîne les étapes de résolution en reprenant le meilleur point de l’étape précédente.",
        "Executa etapas em ordem, usando o melhor ponto anterior como início da seguinte.",
        "여러 해법 단계를 순서대로 실행하며 이전 최적점을 다음 시작점으로 씁니다.",
        "Выполняет этапы решателя по порядку, передавая следующему лучшую точку предыдущего.",
    ),
    "patience": (
        "设置自适应搜索连续无改善的允许轮数。",
        "Sets how many stalled rounds adaptive search allows before switching windows.",
        "設定自適應搜尋連續無改善時可容忍的輪數。",
        "適応探索が改善なしで続けられる停滞ラウンド数を設定します。",
        "Fija cuántas rondas sin mejora tolera la búsqueda adaptativa antes de cambiar de ventana.",
        "Legt fest, wie viele Runden ohne Verbesserung die adaptive Suche duldet.",
        "Fixe le nombre de tours sans amélioration tolérés par la recherche adaptative.",
        "Define quantas rodadas sem melhoria a busca adaptativa tolera antes de trocar de janela.",
        "적응 탐색이 개선 없이 견딜 수 있는 연속 정체 라운드 수를 정합니다.",
        "Задаёт число раундов без улучшения, допускаемых адаптивным поиском.",
    ),
    "sweep": (
        "依次代入列表中的值并重复剩余计算。",
        "Assigns each listed value in turn and repeats the remaining calculation.",
        "依次代入清單中的值並重複剩餘計算。",
        "リストの各値を順に代入し、残りの計算を繰り返します。",
        "Asigna cada valor de la lista por turno y repite el cálculo restante.",
        "Weist jedem Listenwert der Reihe nach zu und wiederholt die übrige Berechnung.",
        "Affecte tour à tour chaque valeur de la liste et répète le reste du calcul.",
        "Atribui cada valor da lista por vez e repete o cálculo restante.",
        "목록의 각 값을 차례로 대입하고 나머지 계산을 반복합니다.",
        "Поочерёдно подставляет значения списка и повторяет оставшийся расчёт.",
    ),
    "missing": (
        "指定表格缺测值的处理策略。",
        "Chooses how missing table cells are handled.",
        "指定表格缺測值的處理策略。",
        "表の欠測セルの扱いを指定します。",
        "Elige cómo se tratan las celdas faltantes de una tabla.",
        "Legt fest, wie fehlende Tabellenzellen behandelt werden.",
        "Choisit le traitement des cellules manquantes d’une table.",
        "Escolhe como células ausentes da tabela são tratadas.",
        "표의 결측 셀 처리 방식을 지정합니다.",
        "Определяет способ обработки пропущенных ячеек таблицы.",
    ),
    "as": (
        "把名称或元数据绑定到右侧表达式。",
        "Binds a name or metadata entry to the expression on the right.",
        "把名稱或中繼資料繫結到右側運算式。",
        "名前やメタデータを右側の式にバインドします。",
        "Vincula un nombre o metadato a la expresión de la derecha.",
        "Bindet einen Namen oder Metadateneintrag an den Ausdruck rechts.",
        "Lie un nom ou une métadonnée à l’expression de droite.",
        "Vincula um nome ou metadado à expressão à direita.",
        "이름이나 메타데이터를 오른쪽 수식에 바인딩합니다.",
        "Связывает имя или метаданные с выражением справа.",
    ),
    "param require": (
        "在求值前限制参数向量自身的硬约束。",
        "Adds a hard constraint on the parameter vector before evaluation.",
        "在求值前限制參數向量本身的硬約束。",
        "評価前にパラメーター・ベクトル自体へ課す厳格な制約です。",
        "Impone una restricción dura al vector de parámetros antes de evaluar.",
        "Erzwingt eine harte Bedingung für den Parametervektor vor der Auswertung.",
        "Impose une contrainte stricte sur le vecteur de paramètres avant l’évaluation.",
        "Impõe uma restrição rígida ao vetor de parâmetros antes da avaliação.",
        "평가 전에 매개변수 벡터 자체에 경성 제약을 부여합니다.",
        "Задаёт жёсткое ограничение на вектор параметров до вычисления.",
    ),
    "paramNames": (
        "列出批量声明中的全部参数名。",
        "Lists all parameter names in a batch declaration.",
        "列出批次宣告中的全部參數名稱。",
        "一括宣言に含まれる全パラメーター名を列挙します。",
        "Enumera todos los nombres de parámetros de una declaración por lotes.",
        "Listet alle Parameternamen einer Sammeldeklaration auf.",
        "Énumère tous les noms de paramètres d’une déclaration groupée.",
        "Lista todos os nomes de parâmetros de uma declaração em lote.",
        "일괄 선언에 포함된 모든 매개변수 이름을 나열합니다.",
        "Перечисляет все имена параметров в пакетном объявлении.",
    ),
    "predict": (
        "在拟合前登记外部预测入口，以接收参数并返回预测。",
        "Registers an external prediction entry that receives parameters and returns predictions.",
        "在擬合前登記外部預測入口，接收參數並傳回預測。",
        "フィット前に外部予測入口を登録し、パラメーターを受け取って予測を返します。",
        "Registra una entrada de predicción externa que recibe parámetros y devuelve la predicción.",
        "Registriert vor dem Fit einen externen Vorhersageeingang für Parameter und Prognosen.",
        "Enregistre avant l’ajustement une entrée de prédiction qui reçoit les paramètres et renvoie le résultat.",
        "Registra uma entrada de previsão externa que recebe parâmetros e retorna previsões.",
        "적합 전에 외부 예측 진입점을 등록해 매개변수를 받고 예측을 반환합니다.",
        "Регистрирует внешний прогноз до подгонки, принимающий параметры и возвращающий прогноз.",
    ),
    "align": (
        "按观测坐标对齐预测曲线。",
        "Aligns predicted curves by an observed coordinate instead of row number.",
        "依觀測座標對齊預測曲線，而非逐行硬配。",
        "予測曲線を行番号ではなく観測座標で整合します。",
        "Alinea las curvas previstas por coordenada observada en vez de por fila.",
        "Richtet Vorhersagekurven an einer Beobachtungskoordinate statt an Zeilennummern aus.",
        "Aligne les courbes prédites sur une coordonnée observée plutôt que sur les lignes.",
        "Alinha curvas previstas por coordenada observada em vez de pelo número da linha.",
        "예측 곡선을 행 번호가 아닌 관측 좌표로 정렬합니다.",
        "Выравнивает прогнозные кривые по наблюдаемой координате, а не по номеру строки.",
    ),
    "on": (
        "把预测评估限定到指定表或连续行段。",
        "Restricts prediction scoring to a chosen table or contiguous row range.",
        "把預測評估限定到指定表或連續行段。",
        "予測評価を指定表または連続行範囲に限定します。",
        "Limita la evaluación de la predicción a una tabla o rango contiguo de filas.",
        "Beschränkt die Vorhersagebewertung auf eine Tabelle oder einen zusammenhängenden Zeilenbereich.",
        "Limite l’évaluation de la prédiction à une table ou à une plage contiguë de lignes.",
        "Limita a avaliação da previsão a uma tabela ou faixa contígua de linhas.",
        "예측 평가를 지정한 표나 연속 행 범위로 제한합니다.",
        "Ограничивает оценку прогноза выбранной таблицей или непрерывным диапазоном строк.",
    ),
    "python": (
        "声明预测入口使用普通 Python 模块。",
        "Declares that a prediction entry uses a Python module.",
        "宣告預測入口使用一般 Python 模組。",
        "予測入口に通常の Python モジュールを使うことを宣言します。",
        "Declara que una entrada de predicción usa un módulo de Python.",
        "Deklariert, dass ein Vorhersageeingang ein Python-Modul verwendet.",
        "Déclare qu’une entrée de prédiction utilise un module Python.",
        "Declara que uma entrada de previsão usa um módulo Python.",
        "예측 진입점이 일반 Python 모듈을 사용함을 선언합니다.",
        "Указывает, что прогнозный модуль написан на Python.",
    ),
    "linear": (
        "align 的默认分段线性插值方法。",
        "Default piecewise-linear interpolation method for align.",
        "align 的預設分段線性插值方法。",
        "align の既定である区分線形補間法です。",
        "Método predeterminado de interpolación lineal por tramos para align.",
        "Standardmäßige stückweise lineare Interpolationsmethode für align.",
        "Méthode d’interpolation linéaire par morceaux par défaut pour align.",
        "Método padrão de interpolação linear por partes para align.",
        "align의 기본 구간별 선형 보간 방법입니다.",
        "Метод кусочно-линейной интерполяции align по умолчанию.",
    ),
    "pchip": (
        "align 的保形分段三次插值方法。",
        "Shape-preserving piecewise cubic Hermite interpolation for align.",
        "align 的保形分段三次 Hermite 插值方法。",
        "align の形状保存区分三次 Hermite 補間法です。",
        "Interpolación cúbica de Hermite por tramos que conserva la forma en align.",
        "Formbewahrende stückweise kubische Hermite-Interpolation für align.",
        "Interpolation de Hermite cubique par morceaux conservant la forme pour align.",
        "Interpolação cúbica de Hermite por partes que preserva a forma em align.",
        "align의 형상 보존 구간별 3차 Hermite 보간법입니다.",
        "Формосохраняющая кусочно-кубическая интерполяция Эрмита для align.",
    ),
    "nearest": (
        "align 的最近邻取值方法。",
        "Nearest-neighbour sampling method for align.",
        "align 的最近鄰取值方法。",
        "align の最近傍サンプリング法です。",
        "Método de muestreo por vecino más cercano para align.",
        "Nächster-Nachbar-Abtastverfahren für align.",
        "Méthode d’échantillonnage au plus proche voisin pour align.",
        "Método de amostragem do vizinho mais próximo para align.",
        "align의 최근접 이웃 표본 방법입니다.",
        "Метод выбора ближайшего соседа для align.",
    ),
    "previous": (
        "align 的前值保持方法，以不大于观测时刻的最近节点取值。",
        "Previous-value hold method for align using the last node at or before each time.",
        "align 的前值保持方法，採用不大於觀測時刻的最近節點值。",
        "align の前値保持法で、観測時刻以前の直近ノード値を使います。",
        "Método de retención del valor anterior para align con el último nodo no posterior al tiempo.",
        "Vorwärtshalteverfahren für align mit dem letzten Knoten bis zur jeweiligen Zeit.",
        "Méthode de maintien de la valeur précédente pour align avec le dernier nœud antérieur.",
        "Método de retenção do valor anterior para align usando o último nó até cada instante.",
        "align의 이전 값 유지법으로 각 시각까지의 마지막 노드 값을 씁니다.",
        "Метод удержания предыдущего значения для align по последнему узлу до заданного момента.",
    ),
    "exact": (
        "align 的仅命中节点方法，不做插值。",
        "Node-hit-only alignment method that performs no interpolation.",
        "align 的僅命中節點方法，不進行插值。",
        "補間せず、予測ノードと一致した観測だけを認める align の方法です。",
        "Método de align que solo acepta coincidencia exacta con un nodo, sin interpolar.",
        "Ausrichtungsmethode für align, die nur exakte Knotentreffer ohne Interpolation zulässt.",
        "Méthode d’alignement qui exige une correspondance exacte avec un nœud, sans interpolation.",
        "Método de align que aceita apenas correspondência exata com um nó, sem interpolar.",
        "보간 없이 예측 노드와 정확히 일치하는 관측만 허용하는 align 방법입니다.",
        "Метод выравнивания align только по точному совпадению с узлом, без интерполяции.",
    ),
    "loss": (
        "选择拟合或预测残差的汇总方式。",
        "Chooses how fitting or prediction residuals are aggregated.",
        "選擇擬合或預測殘差的彙總方式。",
        "フィットや予測の残差を集計する方法を選びます。",
        "Elige cómo se agregan los residuos del ajuste o la predicción.",
        "Wählt die Aggregation der Residuen von Fit oder Vorhersage.",
        "Choisit l’agrégation des résidus d’ajustement ou de prédiction.",
        "Escolhe como os resíduos de ajuste ou previsão são agregados.",
        "적합 또는 예측 잔차를 합산하는 방식을 선택합니다.",
        "Выбирает способ агрегации остатков подгонки или прогноза.",
    ),
    "error": (
        "同 loss，用于选择误差指标，在 missing 后表示遇到缺测时报错。",
        "Alias of loss for the error metric, or report errors after missing.",
        "指定誤差指標，與 loss 同義；位於 missing 後表示缺測報錯。",
        "誤差指標の指定では loss の別名、missing の後では欠測時にエラーとします。",
        "Alias de loss para la métrica, o informe de error después de missing.",
        "Alias von loss für die Fehlermetrik oder Fehlerbericht nach missing.",
        "Alias de loss pour la métrique, ou signalement d’erreur après missing.",
        "Alias de loss para a métrica, ou informe de erro após missing.",
        "오차 지표에서는 loss의 별칭이며 missing 뒤에서는 결측 오류를 뜻합니다.",
        "Псевдоним loss для метрики ошибки или требование ошибки после missing.",
    ),
    "total": (
        "把向量或矩阵的全部元素相加。",
        "Adds every element of a vector or matrix.",
        "把向量或矩陣的全部元素相加。",
        "ベクトルまたは行列の全要素を合計します。",
        "Suma todos los elementos de un vector o matriz.",
        "Addiert alle Elemente eines Vektors oder einer Matrix.",
        "Additionne tous les éléments d’un vecteur ou d’une matrice.",
        "Soma todos os elementos de um vetor ou matriz.",
        "벡터나 행렬의 모든 원소를 더합니다.",
        "Суммирует все элементы вектора или матрицы.",
    ),
    "sum": (
        "total 的别名，把全部元素相加。",
        "Alias of total that adds every element.",
        "total 的別名，把全部元素相加。",
        "total の別名で、全要素を合計します。",
        "Alias de total que suma todos los elementos.",
        "Alias von total zum Addieren aller Elemente.",
        "Alias de total qui additionne tous les éléments.",
        "Alias de total que soma todos os elementos.",
        "total의 별칭으로 모든 원소를 더합니다.",
        "Псевдоним total для суммирования всех элементов.",
    ),
    "mean": (
        "计算向量或矩阵全部元素的算术平均。",
        "Computes the arithmetic mean of all elements in a vector or matrix.",
        "計算向量或矩陣全部元素的算術平均。",
        "ベクトルまたは行列の全要素の算術平均を計算します。",
        "Calcula la media aritmética de todos los elementos de un vector o matriz.",
        "Berechnet das arithmetische Mittel aller Elemente eines Vektors oder einer Matrix.",
        "Calcule la moyenne arithmétique de tous les éléments d’un vecteur ou d’une matrice.",
        "Calcula a média aritmética de todos os elementos de um vetor ou matriz.",
        "벡터나 행렬의 모든 원소에 대한 산술 평균을 계산합니다.",
        "Вычисляет среднее арифметическое всех элементов вектора или матрицы.",
    ),
    "average": (
        "mean 的别名，计算算术平均。",
        "Alias of mean that computes the arithmetic average.",
        "mean 的別名，計算算術平均。",
        "mean の別名で、算術平均を計算します。",
        "Alias de mean que calcula la media aritmética.",
        "Alias von mean zur Berechnung des arithmetischen Mittels.",
        "Alias de mean qui calcule la moyenne arithmétique.",
        "Alias de mean que calcula a média aritmética.",
        "mean의 별칭으로 산술 평균을 계산합니다.",
        "Псевдоним mean для вычисления среднего арифметического.",
    ),
    "count": (
        "统计数组中的数值元素个数。",
        "Counts numeric elements in an array, including zeros and negatives.",
        "統計陣列中的數值元素個數。",
        "ゼロや負数も含め、配列の数値要素を数えます。",
        "Cuenta los elementos numéricos de un arreglo, incluidos ceros y negativos.",
        "Zählt numerische Elemente eines Arrays einschließlich Null und negativer Werte.",
        "Compte les éléments numériques d’un tableau, y compris zéros et négatifs.",
        "Conta os elementos numéricos de uma matriz, incluindo zeros e negativos.",
        "0과 음수를 포함해 배열의 숫자 원소 개수를 셉니다.",
        "Считает числовые элементы массива, включая нули и отрицательные числа.",
    ),
    "countif": (
        "统计满足给定条件的元素个数。",
        "Counts elements that satisfy the given condition.",
        "統計符合指定條件的元素個數。",
        "指定条件を満たす要素の個数を数えます。",
        "Cuenta los elementos que cumplen una condición.",
        "Zählt Elemente, die eine Bedingung erfüllen.",
        "Compte les éléments qui satisfont une condition.",
        "Conta os elementos que satisfazem uma condição.",
        "주어진 조건을 만족하는 원소 개수를 셉니다.",
        "Считает элементы, удовлетворяющие заданному условию.",
    ),
    "min": (
        "返回最小值，或在双参数形式中逐项取较小值。",
        "Returns the minimum, or the smaller value elementwise with two arguments.",
        "傳回最小值，或在雙參數形式中逐項取較小值。",
        "最小値、または 2 引数形式では要素ごとの小さい方を返します。",
        "Devuelve el mínimo o, con dos argumentos, el menor elemento a elemento.",
        "Liefert das Minimum oder bei zwei Argumenten elementweise den kleineren Wert.",
        "Renvoie le minimum ou, avec deux arguments, le plus petit élément par élément.",
        "Retorna o mínimo ou, com dois argumentos, o menor valor elemento a elemento.",
        "최솟값을 반환하며 두 인수 형태에서는 원소별 작은 값을 구합니다.",
        "Возвращает минимум или при двух аргументах поэлементно меньшее значение.",
    ),
    "max": (
        "返回最大值，或在双参数形式中逐项取较大值。",
        "Returns the maximum, or the larger value elementwise with two arguments.",
        "傳回最大值，或在雙參數形式中逐項取較大值。",
        "最大値、または 2 引数形式では要素ごとの大きい方を返します。",
        "Devuelve el máximo o, con dos argumentos, el mayor elemento a elemento.",
        "Liefert das Maximum oder bei zwei Argumenten elementweise den größeren Wert.",
        "Renvoie le maximum ou, avec deux arguments, le plus grand élément par élément.",
        "Retorna o máximo ou, com dois argumentos, o maior valor elemento a elemento.",
        "최댓값을 반환하며 두 인수 형태에서는 원소별 큰 값을 구합니다.",
        "Возвращает максимум или при двух аргументах поэлементно большее значение.",
    ),
    "sumif": (
        "对满足条件的元素求和。",
        "Sums the values selected by a condition.",
        "對符合條件的元素求和。",
        "条件を満たす要素の値を合計します。",
        "Suma los valores seleccionados por una condición.",
        "Summiert die durch eine Bedingung ausgewählten Werte.",
        "Additionne les valeurs sélectionnées par une condition.",
        "Soma os valores selecionados por uma condição.",
        "조건을 만족하는 값들을 합합니다.",
        "Суммирует значения, отобранные условием.",
    ),
    "averageif": (
        "对满足条件的元素计算算术平均。",
        "Averages the values selected by a condition.",
        "對符合條件的元素計算算術平均。",
        "条件を満たす要素の値の算術平均を計算します。",
        "Calcula la media de los valores seleccionados por una condición.",
        "Mittelt die durch eine Bedingung ausgewählten Werte.",
        "Calcule la moyenne des valeurs sélectionnées par une condition.",
        "Calcula a média dos valores selecionados por uma condição.",
        "조건을 만족하는 값들의 산술 평균을 계산합니다.",
        "Вычисляет среднее значений, отобранных условием.",
    ),
    "all": (
        "要求所有条件都为真。",
        "Requires every condition to be true.",
        "要求所有條件都為真。",
        "すべての条件が真であることを要求します。",
        "Exige que todas las condiciones sean verdaderas.",
        "Verlangt, dass alle Bedingungen wahr sind.",
        "Exige que toutes les conditions soient vraies.",
        "Exige que todas as condições sejam verdadeiras.",
        "모든 조건이 참이어야 합니다.",
        "Требует истинности всех условий.",
    ),
    "any": (
        "只要任一条件为真即返回真。",
        "Returns true when at least one condition is true.",
        "只要任一條件為真即傳回真。",
        "少なくとも 1 つの条件が真なら真を返します。",
        "Devuelve verdadero si al menos una condición es verdadera.",
        "Liefert wahr, wenn mindestens eine Bedingung wahr ist.",
        "Renvoie vrai si au moins une condition est vraie.",
        "Retorna verdadeiro se ao menos uma condição for verdadeira.",
        "조건 중 하나라도 참이면 참을 반환합니다.",
        "Возвращает истину, если истинно хотя бы одно условие.",
    ),
    "and": (
        "逐项判断所有条件是否同时成立。",
        "Combines conditions elementwise and requires all to hold.",
        "逐項判斷所有條件是否同時成立。",
        "条件を要素ごとに組み合わせ、すべて成立するか判定します。",
        "Combina condiciones elemento a elemento y exige que todas se cumplan.",
        "Kombiniert Bedingungen elementweise und verlangt, dass alle gelten.",
        "Combine les conditions élément par élément en exigeant qu’elles soient toutes vraies.",
        "Combina condições elemento a elemento e exige que todas valham.",
        "조건들을 원소별로 결합하여 모두 성립하는지 판단합니다.",
        "Поэлементно объединяет условия и требует выполнения всех.",
    ),
    "or": (
        "逐项判断是否有任一条件成立。",
        "Combines conditions elementwise and accepts any that holds.",
        "逐項判斷是否有任一條件成立。",
        "条件を要素ごとに組み合わせ、いずれかが成立するか判定します。",
        "Combina condiciones elemento a elemento y acepta que se cumpla cualquiera.",
        "Kombiniert Bedingungen elementweise und akzeptiert jede erfüllte.",
        "Combine les conditions élément par élément en acceptant qu’une seule soit vraie.",
        "Combina condições elemento a elemento e aceita qualquer uma que valha.",
        "조건들을 원소별로 결합하여 하나라도 성립하는지 판단합니다.",
        "Поэлементно объединяет условия и допускает выполнение любого.",
    ),
    "not": (
        "逐项对条件取反。",
        "Negates each condition elementwise.",
        "逐項對條件取反。",
        "各条件を要素ごとに反転します。",
        "Niega cada condición elemento a elemento.",
        "Negiert jede Bedingung elementweise.",
        "Nie chaque condition élément par élément.",
        "Nega cada condição elemento a elemento.",
        "각 조건을 원소별로 부정합니다.",
        "Поэлементно отрицает каждое условие.",
    ),
    "if": (
        "按条件只计算并返回选中的分支。",
        "Evaluates and returns only the branch selected by the condition.",
        "依條件只計算並傳回選中的分支。",
        "条件に応じて選ばれた分岐だけを評価して返します。",
        "Evalúa y devuelve solo la rama elegida por la condición.",
        "Wertet nur den durch die Bedingung gewählten Zweig aus und liefert ihn.",
        "Évalue et renvoie uniquement la branche choisie par la condition.",
        "Avalia e retorna apenas o ramo escolhido pela condição.",
        "조건이 고른 분기만 계산하여 반환합니다.",
        "Вычисляет и возвращает только выбранную условием ветвь.",
    ),
    "iflt": (
        "比较 a<b，只计算并返回对应的分支。",
        "Tests a<b and evaluates only the selected branch.",
        "比較 a<b，只計算並傳回對應的分支。",
        "a<b を判定し、選ばれた分岐だけを評価して返します。",
        "Evalúa a<b y solo calcula la rama correspondiente.",
        "Prüft a<b und wertet nur den passenden Zweig aus.",
        "Teste a<b et n’évalue que la branche correspondante.",
        "Testa a<b e avalia apenas o ramo correspondente.",
        "a<b를 비교하여 선택된 분기만 계산해 반환합니다.",
        "Проверяет a<b и вычисляет только соответствующую ветвь.",
    ),
    "atan2": (
        "按 (y,x) 返回考虑象限的反正切角（弧度）。",
        "Returns the quadrant-aware arctangent of y and x in radians.",
        "依 (y,x) 傳回考慮象限的反正切角（弧度）。",
        "(y,x) の象限を考慮した逆正接をラジアンで返します。",
        "Devuelve el arco tangente de y y x en radianes, considerando el cuadrante.",
        "Liefert den quadrantbewussten Arkustangens von y und x im Bogenmaß.",
        "Renvoie l’arc tangente de y et x en radians en tenant compte du quadrant.",
        "Retorna o arco tangente de y e x em radianos, considerando o quadrante.",
        "(y,x)의 사분면을 고려한 아크탄젠트를 라디안으로 반환합니다.",
        "Возвращает арктангенс y и x в радианах с учётом квадранта.",
    ),
    "round": (
        "舍入到最近整数，中点取偶数。",
        "Rounds to the nearest integer, resolving ties to even.",
        "捨入到最近整數，中點取偶數。",
        "最も近い整数に丸め、ちょうど中間は偶数にします。",
        "Redondea al entero más cercano y resuelve empates hacia el par.",
        "Rundet auf die nächste ganze Zahl und löst Gleichstände zur geraden Zahl.",
        "Arrondit à l’entier le plus proche, avec les égalités vers le pair.",
        "Arredonda para o inteiro mais próximo, resolvendo empates para o par.",
        "가장 가까운 정수로 반올림하며 중간값은 짝수로 맞춥니다.",
        "Округляет до ближайшего целого, при равенстве выбирая чётное.",
    ),
    "norm": (
        "计算向量长度或矩阵的 Frobenius 范数。",
        "Computes vector length or the matrix Frobenius norm.",
        "計算向量長度或矩陣的 Frobenius 範數。",
        "ベクトルの長さまたは行列の Frobenius ノルムを計算します。",
        "Calcula la longitud de un vector o la norma de Frobenius de una matriz.",
        "Berechnet die Vektorlänge oder die Frobenius-Norm einer Matrix.",
        "Calcule la longueur d’un vecteur ou la norme de Frobenius d’une matrice.",
        "Calcula o comprimento de um vetor ou a norma de Frobenius de uma matriz.",
        "벡터 길이나 행렬의 Frobenius 노름을 계산합니다.",
        "Вычисляет длину вектора или норму Фробениуса матрицы.",
    ),
    "rateof": (
        "在微分方程右端引用状态当前变化率。",
        "Refers to a state’s current rate on the right side of a dynamic equation.",
        "在微分方程右端引用狀態目前的變化率。",
        "微分方程式の右辺で状態の現在変化率を参照します。",
        "Referencia la tasa actual de un estado en el lado derecho de una ecuación diferencial.",
        "Verweist in der rechten Seite einer Differentialgleichung auf die aktuelle Zustandsrate.",
        "Référence le taux actuel d’un état dans le membre droit d’une équation différentielle.",
        "Referencia a taxa atual de um estado no lado direito da equação diferencial.",
        "미분 방정식 오른쪽에서 상태의 현재 변화율을 참조합니다.",
        "Ссылается на текущую скорость состояния в правой части дифференциального уравнения.",
    ),
    "sumproduct": (
        "把两个同形数组对应元素相乘后求和。",
        "Multiplies matching elements of two equal-shape arrays and sums them.",
        "把兩個同形陣列對應元素相乘後求和。",
        "同形の 2 配列の対応要素を掛け合わせて合計します。",
        "Multiplica elementos correspondientes de dos arreglos de igual forma y los suma.",
        "Multipliziert entsprechende Elemente zweier gleich geformter Arrays und summiert sie.",
        "Multiplie les éléments correspondants de deux tableaux de même forme puis les additionne.",
        "Multiplica elementos correspondentes de dois arranjos de mesma forma e os soma.",
        "같은 형상인 두 배열의 대응 원소를 곱한 뒤 합산합니다.",
        "Перемножает соответствующие элементы двух массивов одной формы и суммирует их.",
    ),
}

# New full-index entries whose raw first clause is too long, tautological or
# ambiguous (for example mp.curve shares mp's first sentence). Existing
# corrections above are never replaced.
_EXTRA_SUMMARY_OVERRIDES = {
    "rounding": (
        "设置量化候选的舍入模式，可为 round、trunc 或 floor。",
        "Sets quantization rounding to round, trunc or floor.",
        "設定量化候選的捨入模式，可為 round、trunc 或 floor。",
        "量子化候補の丸め方法を round、trunc、floor から設定します。",
        "Fija el redondeo de la cuantización en round, trunc o floor.",
        "Legt die Rundung der Quantisierung auf round, trunc oder floor fest.",
        "Fixe le mode d’arrondi de la quantification sur round, trunc ou floor.",
        "Define o arredondamento da quantização como round, trunc ou floor.",
        "양자화 반올림을 round, trunc, floor 중에서 설정합니다.",
        "Задаёт округление квантования: round, trunc или floor.",
    ),
    "loss python": (
        "用 Python 模块中的 score 函数作为自定义损失。",
        "Uses the Python module’s score function as a custom loss.",
        "以 Python 模組中的 score 函式作為自訂損失。",
        "Python モジュールの score 関数をカスタム損失として使います。",
        "Usa la función score del módulo Python como pérdida personalizada.",
        "Verwendet die score-Funktion des Python-Moduls als benutzerdefinierten Verlust.",
        "Utilise la fonction score du module Python comme perte personnalisée.",
        "Usa a função score do módulo Python como perda personalizada.",
        "Python 모듈의 score 함수를 사용자 정의 손실로 사용합니다.",
        "Использует функцию score из модуля Python как пользовательскую потерю.",
    ),
    "mp.curve": (
        "在 Python 中构造严格递增坐标的多响应预测曲线。",
        "Builds a multi-response prediction curve on strictly increasing coordinates.",
        "在 Python 中建構嚴格遞增座標的多響應預測曲線。",
        "Python で厳密に増加する座標の多応答予測曲線を作ります。",
        "Crea una curva de predicción multirrespuesta sobre coordenadas estrictamente crecientes.",
        "Erzeugt eine Mehrfachantwort-Kurve über streng steigende Koordinaten.",
        "Construit une courbe de prédiction multi-réponse sur des coordonnées strictement croissantes.",
        "Cria uma curva de previsão multirresposta sobre coordenadas estritamente crescentes.",
        "엄격히 증가하는 좌표에서 다중 응답 예측 곡선을 만듭니다.",
        "Строит многопараметрическую прогнозную кривую на строго возрастающих координатах.",
    ),
    "jso": (
        "带成功历史、加权变异与线性种群缩减的差分进化。",
        "Differential evolution with success history, weighted mutation and linear population reduction.",
        "帶成功歷史、加權變異與線性族群縮減的差分演化。",
        "成功履歴、重み付き変異、線形個体数削減を用いる差分進化です。",
        "Evolución diferencial con historial de éxito, mutación ponderada y reducción lineal de población.",
        "Differenzielle Evolution mit Erfolgsgedächtnis, gewichteter Mutation und linearer Populationsreduktion.",
        "Évolution différentielle à historique de succès, mutation pondérée et réduction linéaire de population.",
        "Evolução diferencial com histórico de sucesso, mutação ponderada e redução linear da população.",
        "성공 이력, 가중 변이, 선형 개체군 축소를 쓰는 차분 진화입니다.",
        "Дифференциальная эволюция с историей успеха, взвешенной мутацией и линейным сокращением популяции.",
    ),
    "lshade": (
        "带成功历史自适应与线性种群缩减的差分进化。",
        "Differential evolution with success-history adaptation and linear population reduction.",
        "帶成功歷史自適應與線性族群縮減的差分演化。",
        "成功履歴による適応と線形個体数削減を用いる差分進化です。",
        "Evolución diferencial con adaptación por historial de éxito y reducción lineal de población.",
        "Differenzielle Evolution mit Erfolgsgedächtnis-Anpassung und linearer Populationsreduktion.",
        "Évolution différentielle à adaptation par historique de succès et réduction linéaire de population.",
        "Evolução diferencial com adaptação por histórico de sucesso e redução linear da população.",
        "성공 이력 적응과 선형 개체군 축소를 쓰는 차분 진화입니다.",
        "Дифференциальная эволюция с адаптацией по истории успеха и линейным сокращением популяции.",
    ),
    "shade": (
        "带成功历史与外部档案、种群规模固定的差分进化。",
        "Success-history differential evolution with an external archive and fixed population size.",
        "帶成功歷史與外部檔案、族群規模固定的差分演化。",
        "成功履歴と外部アーカイブを用い、個体数を固定する差分進化です。",
        "Evolución diferencial con historial de éxito, archivo externo y población de tamaño fijo.",
        "Differenzielle Evolution mit Erfolgsgedächtnis, externem Archiv und fester Populationsgröße.",
        "Évolution différentielle à historique de succès, archive externe et taille de population fixe.",
        "Evolução diferencial com histórico de sucesso, arquivo externo e população de tamanho fixo.",
        "성공 이력과 외부 아카이브를 쓰며 개체군 크기를 고정하는 차분 진화입니다.",
        "Дифференциальная эволюция с историей успеха, внешним архивом и фиксированным размером популяции.",
    ),
    "cma_es_ipop": (
        "用自适应协方差和递增种群重启搜索连续参数。",
        "Searches continuous parameters with adaptive covariance and increasing-population restarts.",
        "以自適應共變異數和遞增族群重啟搜尋連續參數。",
        "適応共分散と個体数増加リスタートで連続パラメーターを探索します。",
        "Busca parámetros continuos con covarianza adaptativa y reinicios de población creciente.",
        "Sucht kontinuierliche Parameter mit adaptiver Kovarianz und Neustarts mit wachsender Population.",
        "Recherche des paramètres continus avec covariance adaptative et redémarrages à population croissante.",
        "Busca parâmetros contínuos com covariância adaptativa e reinícios de população crescente.",
        "적응 공분산과 증가하는 개체군 재시작으로 연속 매개변수를 탐색합니다.",
        "Ищет непрерывные параметры с адаптивной ковариацией и перезапусками с растущей популяцией.",
    ),
    "mpde": (
        "mathParam 改进差分进化，适用于实数、整数、混合参数和约束问题。",
        "Adaptive differential evolution for bounded, one-sided, unbounded, discrete, mixed and constrained problems.",
        "面向有限、單側無界或無界實數及混合變數、限制式的域感知自適應搜尋。",
        "有限・片側無界・無界の実数や混合変数、制約を扱う領域対応適応探索です。",
        "Búsqueda adaptativa por dominio para reales acotados o no acotados, variables mixtas y restricciones.",
        "Domänenbewusste adaptive Suche für beschränkte oder unbeschränkte reelle, gemischte und eingeschränkte Probleme.",
        "Recherche adaptative par domaine pour réels bornés ou non bornés, variables mixtes et contraintes.",
        "Busca adaptativa por domínio para reais limitados ou ilimitados, variáveis mistas e restrições.",
        "유한·무계 실수와 혼합 변수, 제약을 다루는 영역 인식 적응 탐색입니다.",
        "Адаптивный поиск по области для ограниченных или неограниченных, смешанных переменных и ограничений.",
    ),
    "mixed": (
        "离散组合较多时用差分进化寻找候选，再对每组拟合连续参数。",
        "Finds discrete candidates by differential evolution, then fits continuous parameters for each.",
        "離散組合較多時以差分演化尋找候選，再對每組擬合連續參數。",
        "離散候補を差分進化で探し、各候補について連続パラメーターをフィットします。",
        "Busca candidatos discretos con evolución diferencial y ajusta los parámetros continuos de cada uno.",
        "Sucht diskrete Kandidaten per Differenzieller Evolution und passt je Kandidat die reellen Parameter an.",
        "Cherche les candidats discrets par évolution différentielle, puis ajuste les paramètres continus de chacun.",
        "Busca candidatos discretos por evolução diferencial e ajusta os parâmetros contínuos de cada um.",
        "차분 진화로 이산 후보를 찾은 뒤 후보별 연속 매개변수를 적합합니다.",
        "Ищет дискретные кандидаты дифференциальной эволюцией, затем подбирает непрерывные параметры для каждого.",
    ),
    "oscillatory": (
        "针对单一非线性正弦或余弦相位目标，先搜索包络再核验原目标。",
        "Searches the envelope first, then checks the original objective, for one separable sine or cosine phase.",
        "針對單一非線性正弦或餘弦相位目標，先搜尋包絡再核驗原目標。",
        "分離可能な単一の非線形正弦・余弦位相に対し、包絡を探して元の目的関数を確認します。",
        "Busca primero la envolvente y luego verifica el objetivo original con una sola fase seno o coseno.",
        "Sucht zuerst die Einhüllende und prüft dann das Originalziel bei einer trennbaren Sinus- oder Kosinusphase.",
        "Recherche d’abord l’enveloppe puis vérifie l’objectif d’origine pour une phase sinusoïdale ou cosinusoïdale.",
        "Busca primeiro o envelope e depois verifica o objetivo original com uma fase seno ou cosseno.",
        "분리 가능한 단일 비선형 사인·코사인 위상에 대해 포락선을 찾고 원래 목적을 확인합니다.",
        "Сначала ищет огибающую, затем проверяет исходную цель при одной отделимой синусной или косинусной фазе.",
    ),
    "std_sse": (
        "按响应观测标准差缩放残差后求加权平方和。",
        "Weighted sum of squares of residuals scaled by each response’s standard deviation.",
        "依響應觀測標準差縮放殘差後求加權平方和。",
        "各応答の標準偏差で残差を拡大縮小し、重み付き平方和を求めます。",
        "Suma ponderada de cuadrados de residuos escalados por la desviación estándar de cada respuesta.",
        "Gewichtete Quadratsumme der mit der Standardabweichung jeder Antwort skalierten Residuen.",
        "Somme pondérée des carrés des résidus divisés par l’écart type de chaque réponse.",
        "Soma ponderada dos quadrados dos resíduos divididos pelo desvio padrão de cada resposta.",
        "각 응답의 표준편차로 잔차를 조정한 뒤 가중 제곱합을 구합니다.",
        "Взвешенная сумма квадратов остатков, делённых на стандартное отклонение каждого отклика.",
    ),
    "rms_sse": (
        "按响应观测均方根缩放残差后求加权平方和。",
        "Weighted sum of squares of residuals scaled by each response’s root mean square.",
        "依響應觀測均方根縮放殘差後求加權平方和。",
        "各応答の二乗平均平方根で残差を拡大縮小し、重み付き平方和を求めます。",
        "Suma ponderada de cuadrados de residuos escalados por la raíz cuadrática media de cada respuesta.",
        "Gewichtete Quadratsumme der mit dem Effektivwert jeder Antwort skalierten Residuen.",
        "Somme pondérée des carrés des résidus divisés par la valeur efficace de chaque réponse.",
        "Soma ponderada dos quadrados dos resíduos divididos pela raiz média quadrática de cada resposta.",
        "각 응답의 제곱평균제곱근으로 잔차를 조정한 뒤 가중 제곱합을 구합니다.",
        "Взвешенная сумма квадратов остатков, делённых на среднеквадратичное значение каждого отклика.",
    ),
    "milp": (
        "求解线性目标与线性约束下的混合整数问题。",
        "Solves mixed-integer problems with linear objectives and linear constraints.",
        "求解線性目標與線性限制式下的混合整數問題。",
        "線形目的関数と線形制約をもつ混合整数問題を解きます。",
        "Resuelve problemas enteros mixtos con objetivo y restricciones lineales.",
        "Löst gemischt-ganzzahlige Probleme mit linearem Ziel und linearen Nebenbedingungen.",
        "Résout les problèmes en nombres entiers mixtes à objectif et contraintes linéaires.",
        "Resolve problemas inteiros mistos com objetivo e restrições lineares.",
        "선형 목적과 선형 제약을 가진 혼합 정수 문제를 풉니다.",
        "Решает смешанные целочисленные задачи с линейной целью и линейными ограничениями.",
    ),
}


def _language_position(language: str) -> int:
    if not isinstance(language, str) or language not in LANGUAGES:
        raise KeyError("help_language")
    return _LANGUAGE_POSITION[language]


def _auto_summary(description: str, language: str) -> str:
    first = description.splitlines()[0].removeprefix("• ").strip()
    label = _LABEL.match(first)
    stripped_label = label is not None
    if label is not None:
        first = first[label.end():].lstrip()
    first = " ".join(first.split())
    match = _SENTENCE_END.search(first)
    if match is not None:
        first = first[:match.end()].rstrip()
    first = first.rstrip("；;，,：:")
    if (stripped_label and language in _CASE_LANGUAGES
            and first and first[0].isalpha() and first[0].islower()):
        if not re.match(r"^[\w.\-]+\(", first):
            first = first[0].upper() + first[1:]
    if not first.endswith(("。", "！", "？", ".", "!", "?")):
        first += _STOP[language]
    return first


def _summary(name: str, language: str) -> str:
    override = _SUMMARY_OVERRIDES.get(name)
    if override is None:
        override = _EXTRA_SUMMARY_OVERRIDES.get(name)
    if override is not None:
        return override[_language_position(language)]
    entry = lookup(name, language)
    if entry is None:
        raise ValueError(f"help_index_missing_entry:{name}")
    return _auto_summary(entry.description, language)


def _all_display_name(name: str) -> str:
    return _DISPLAY_NAMES.get(name, _EXTRA_DISPLAY_NAMES.get(name, name))


@lru_cache(maxsize=len(LANGUAGE_ORDER))
def _index_rows(language: str) -> tuple[tuple[tuple[str, str, str], ...], tuple[tuple[str, str, str], ...]]:
    _language_position(language)
    index = public_index()
    keywords = []
    for name, (_, syntax) in index["statements"].items():
        display = _DISPLAY_NAMES.get(name, name)
        keywords.append((display, syntax, _summary(name, language)))
    functions = []
    for name, signature in index["functions"].items():
        display = _DISPLAY_NAMES.get(name, name)
        functions.append((display, signature, _summary(name, language)))
    keywords.sort(key=lambda row: (row[0].casefold(), row[0]))
    functions.sort(key=lambda row: (row[0].casefold(), row[0]))
    log.debug("help index completed language=%s keywords=%d functions=%d",
              language, len(keywords), len(functions))
    return tuple(keywords), tuple(functions)


def index_rows(language: str) -> tuple[tuple[tuple[str, str, str], ...], tuple[tuple[str, str, str], ...]]:
    """Return A-Z keyword and math-function rows for one registered language.

    Each row is ``(display English name, public_index syntax, localized one-sentence
    meaning)``. Both groups are sorted by English display name with ``casefold``.
    """
    return _index_rows(language)


@lru_cache(maxsize=len(LANGUAGE_ORDER))
def _all_index_rows(language: str) -> tuple[
        tuple[tuple[str, str, str], ...], tuple[tuple[str, str, str], ...],
        tuple[tuple[str, str, str], ...], tuple[tuple[str, str, str], ...]]:
    _language_position(language)
    original_keywords, functions = _index_rows(language)
    covered_keywords = set()
    for display, _, _ in original_keywords:
        entry = lookup(display, language)
        if entry is not None:
            covered_keywords.add(entry.key)
    keywords = list(original_keywords)
    methods = []
    operators = []
    for name, (category, _, _) in ENTRIES.items():
        if category in ("statement", "option", "constant", "metric"):
            if name in covered_keywords:
                continue
            syntax = _EXTRA_KEYWORD_SYNTAX.get(name)
            if syntax is None:
                raise ValueError(f"help_index_missing_syntax:{name}")
            display = _all_display_name(name)
            keywords.append((display, syntax, _summary(name, language)))
        elif category == "method":
            display = _all_display_name(name)
            syntax = "auto" if name == "auto" else f"using {name}"
            methods.append((display, syntax, _summary(name, language)))
        elif category == "operator":
            syntax = _OPERATOR_SYNTAX.get(name)
            if syntax is None:
                raise ValueError(f"help_index_missing_syntax:{name}")
            display = _all_display_name(name)
            operators.append((display, syntax, _summary(name, language)))
    keywords.sort(key=lambda row: (row[0].casefold(), row[0]))
    methods.sort(key=lambda row: (row[0].casefold(), row[0]))
    operators.sort(key=lambda row: (row[0].casefold(), row[0]))
    log.debug("full help index completed language=%s keywords=%d functions=%d methods=%d operators=%d",
              language, len(keywords), len(functions), len(methods), len(operators))
    return tuple(keywords), functions, tuple(methods), tuple(operators)


def all_index_rows(language: str) -> tuple[
        tuple[tuple[str, str, str], ...], tuple[tuple[str, str, str], ...],
        tuple[tuple[str, str, str], ...], tuple[tuple[str, str, str], ...]]:
    """Return A-Z keywords, functions, methods and operators for one language.

    Rows use the same ``(display English name, syntax, localized one-sentence
    meaning)`` shape as :func:`index_rows`. The first two groups extend the
    original index, while methods and operators cover the remaining registered
    help entries. Every group is sorted by English ``casefold``.
    """
    return _all_index_rows(language)


def _numeric_only(line: str) -> bool:
    if "#" in line or '"' in line or "`" in line:
        return False
    return _LETTER.search(_SCIENTIFIC.sub("", line)) is None


@lru_cache(maxsize=len(LANGUAGE_ORDER))
def _context_rows(language: str) -> tuple[
        dict[str, str], dict[str, tuple[str, str]], frozenset[str],
        dict[str, tuple[str, str]], frozenset[str], frozenset[str]]:
    _language_position(language)
    index = public_index()
    public_names = tuple(index["statements"]) + tuple(index["functions"])
    public_by_fold = {}
    rows = {}
    public_canonicals = set()
    for name in public_names:
        folded = name.casefold()
        if folded in public_by_fold:
            raise ValueError("help_index_spelling_collision")
        public_by_fold[folded] = name
        entry = lookup(name, language)
        if entry is None:
            raise ValueError(f"help_index_missing_entry:{name}")
        public_canonicals.add(entry.key)
        display = _DISPLAY_NAMES.get(name, name)
        rows[name] = (display, _summary(name, language))
    extra_rows = {}
    method_keys = set()
    metric_keys = set()
    for name, (category, _, _) in ENTRIES.items():
        if category == "method":
            method_keys.add(name)
        elif category == "metric":
            metric_keys.add(name)
        if name in public_canonicals or category == "operator":
            continue
        extra_rows[name] = (_all_display_name(name), _summary(name, language))
    return (public_by_fold, rows, frozenset(public_canonicals), extra_rows,
            frozenset(method_keys), frozenset(metric_keys))


def _scan_block_terms(block_text: str, language: str, excluded: frozenset[str]) -> list[tuple[str, str]]:
    (public_by_fold, rows, public_canonicals, extra_rows,
     method_keys, metric_keys) = _context_rows(language)
    seen_public: dict[str, set[str]] = {}
    seen_extra: dict[str, tuple[str, str]] = {}

    def add_public(raw: str) -> None:
        entry = lookup(raw, language)
        if entry is None or entry.key not in public_canonicals or entry.key in excluded:
            return
        public_name = public_by_fold.get(raw.casefold())
        if public_name is None:
            public_name = entry.key if entry.key in rows else None
        if public_name is None:
            return
        seen_public.setdefault(entry.key, set()).add(public_name)

    def add_extra(key: str) -> None:
        row = extra_rows.get(key)
        if row is not None and key not in excluded:
            seen_extra[key] = row

    source = masked_source(block_text) if "```" in block_text else block_text
    for tokens in _help_lines(source, _numeric_only):
        first = tokens[0]
        if first.kind == "id" and first.raw.casefold() in _TITLE_HEADS:
            continue
        pending_param = False
        await_using = False
        in_chain = False
        await_loss = False
        await_tune = False
        await_rounding_value = False
        await_toolbox = False
        await_missing = False
        line_tablefile = False
        line_table = False
        paren_depth = 0
        is_first = True
        for token in tokens:
            current_is_first = is_first
            is_first = False
            if token.kind != "id":
                if pending_param:
                    add_public("param require")
                    pending_param = False
                if token.kind == "(":
                    paren_depth += 1
                elif token.kind == ")" and paren_depth:
                    paren_depth -= 1
                continue
            raw = token.raw
            folded = raw.casefold()
            entry = lookup(raw, language)
            key = entry.key if entry is not None else None
            if pending_param:
                if folded in _REQUIRE_WORDS:
                    add_public("param require")
                    pending_param = False
                    continue
                add_public("param require")
                pending_param = False
            if folded in _PARAM_WORDS:
                pending_param = True
                continue
            if await_rounding_value:
                await_rounding_value = False
                continue
            if await_using:
                await_using = False
                if key in method_keys:
                    add_extra(key)
                continue
            if await_tune:
                await_tune = False
                if key == "rounding":
                    add_extra("rounding")
                    await_rounding_value = True
                    continue
            if await_toolbox:
                await_toolbox = False
                if key == "calibration":
                    add_extra("calibration")
                    continue
            if await_missing:
                await_missing = False
                if key in _CONTEXT_MISSING_POLICIES:
                    add_extra(key)
                    continue
            if await_loss:
                if key == "python":
                    add_extra("loss python")
                    await_loss = False
                elif key in metric_keys:
                    add_extra(key)
                    await_loss = False
                    continue
                else:
                    await_loss = False
            if key == "loss python":
                add_extra(key)
            if current_is_first and key in _CONTEXT_LINE_HEADS:
                add_extra(key)
            if key == "using":
                await_using = True
            elif key == "chain":
                in_chain = True
            elif key in ("loss", "error"):
                await_loss = True
            elif key == "tune":
                await_tune = True
            elif key == "toolbox":
                await_toolbox = True
            elif key == "missing":
                await_missing = True
            elif key == "tablefile":
                line_tablefile = True
            elif key == "table":
                line_table = True
            if in_chain and key in method_keys:
                add_extra(key)
            if paren_depth == 0 and line_tablefile and key in _CONTEXT_TABLEFILE_OPTIONS:
                add_extra(key)
            if paren_depth == 0 and line_table and key in _CONTEXT_TABLE_OPTIONS:
                add_extra(key)
            if key == "pi":
                add_extra("pi")
            if key in public_canonicals:
                add_public(raw)
        if pending_param:
            add_public("param require")

    result = []
    for canonical, names in seen_public.items():
        chosen = canonical if canonical in names else min(names, key=str.casefold)
        display, meaning = rows[chosen]
        result.append((display, meaning))
    result.extend(seen_extra.values())
    result.sort(key=lambda row: (row[0].casefold(), row[0]))
    return result


def context_help(selection: str, block_text: str, language: str = "zh_CN") -> str:
    """Explain a selection in full, then briefly list other terms from its question.

    The selected explanation is the unchanged F1 detail from ``explain_selection``.
    Other indexed keywords, functions, explicitly selected algorithms, error
    metrics and contextual options are deduplicated, sorted by English name with
    ``casefold``, and scanned only from DSL outside comments, title lines and
    fenced Python code.
    """
    started = perf_counter()
    selected_text = selection if isinstance(selection, str) else ""
    log.debug("help context started language=%s selection_chars=%d block_chars=%d",
              language, len(selected_text), len(block_text) if isinstance(block_text, str) else 0)
    try:
        position = _language_position(language)
        selected_keys = frozenset(
            entry.key for entry in selected_entries(selected_text, language)
        ) if selected_text.strip() else frozenset()
        detailed = explain_selection(selected_text, language) if selected_text.strip() else ""
        related = _scan_block_terms(block_text, language, selected_keys) \
            if isinstance(block_text, str) and block_text.strip() else []
        sections = []
        if detailed:
            sections.append(detailed)
        if related:
            heading = _CONTEXT_HEADINGS[LANGUAGE_ORDER[position]]
            lines = [f"{name}    {meaning}" for name, meaning in related]
            sections.append(heading + "\n" + "\n".join(lines))
        result = "\n\n".join(sections)
    except (KeyError, Diagnostic):
        log.debug("help context rejected language=%s elapsed=%.6f",
                  language, perf_counter() - started)
        raise
    except Exception:
        log.exception("help context failed language=%s elapsed=%.6f",
                      language, perf_counter() - started)
        raise
    log.debug("help context completed language=%s selected=%d related=%d elapsed=%.6f",
              language, len(selected_keys), len(related), perf_counter() - started)
    return result


__all__ = ("index_rows", "all_index_rows", "context_help")
