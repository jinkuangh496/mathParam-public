"""Ten-language labels for the read-only memory variable view."""
from .i18n import LANGUAGES

_ORDER = ("zh_CN", "zh_TW", "en_US", "ja_JP", "es_ES", "de_DE",
          "fr_FR", "pt_BR", "ko_KR", "ru_RU")
if set(_ORDER) != set(LANGUAGES):
    raise RuntimeError("memory view language registry differs from the application")

_TEXT = {
    "memory_variables": (
        "内存变量", "記憶體變數", "Memory variables", "メモリ変数", "Variables en memoria",
        "Speichervariablen", "Variables en mémoire", "Variáveis em memória", "메모리 변수",
        "Переменные памяти",
    ),
    "variable_contents": (
        "变量内容", "變數內容", "Variable contents", "変数の内容", "Contenido de variables",
        "Variableninhalt", "Contenu des variables", "Conteúdo das variáveis", "변수 내용",
        "Содержимое переменных",
    ),
    "column_block": (
        "块", "區塊", "Block", "ブロック", "Bloque", "Block", "Bloc", "Bloco", "블록", "Блок",
    ),
    "column_variable": (
        "变量名", "變數名", "Variable", "変数名", "Variable", "Variable", "Variable", "Variável",
        "변수명", "Переменная",
    ),
    "column_role": (
        "作用", "作用", "Role", "役割", "Función", "Rolle", "Rôle", "Função", "역할", "Роль",
    ),
    "column_type": (
        "类型", "類型", "Type", "型", "Tipo", "Typ", "Type", "Tipo", "유형", "Тип",
    ),
    "column_meaning": (
        "含义", "含義", "Meaning", "意味", "Significado", "Bedeutung", "Signification",
        "Significado", "의미", "Назначение",
    ),
    "column_range_initial": (
        "范围/初始值", "範圍/初始值", "Range / initial", "範囲/初期値", "Rango / inicial",
        "Bereich / Startwert", "Plage / valeur initiale", "Intervalo / inicial",
        "범위/초기값", "Диапазон / начальное значение",
    ),
    "column_preview": (
        "当前内容预览", "目前內容預覽", "Current preview", "現在の内容プレビュー",
        "Vista previa actual", "Aktuelle Vorschau", "Aperçu actuel", "Prévia atual",
        "현재 내용 미리보기", "Текущий просмотр",
    ),
    "column_elements": (
        "元素数", "元素數", "Elements", "要素数", "Elementos", "Elemente", "Éléments",
        "Elementos", "요소 수", "Элементов",
    ),
    "column_source": (
        "来源", "來源", "Source", "出典", "Origen", "Quelle", "Source", "Origem", "출처", "Источник",
    ),
    "column_index": (
        "下标", "下標", "Index", "添字", "Índice", "Index", "Indice", "Índice", "인덱스", "Индекс",
    ),
    "column_value": (
        "值", "值", "Value", "値", "Valor", "Wert", "Valeur", "Valor", "값", "Значение",
    ),
    "block_word": (
        "块", "區塊", "Block", "ブロック", "Bloque", "Block", "Bloc", "Bloco", "블록", "Блок",
    ),
    "table_word": (
        "表", "表", "Table", "表", "Tabla", "Tabelle", "Table", "Tabela", "표", "Таблица",
    ),
    "scope_point": (
        "当前解点", "目前解點", "current solution point", "現在の解点", "punto de solución actual",
        "aktueller Lösungspunkt", "point de solution actuel", "ponto de solução atual",
        "현재 해 점", "текущая точка решения",
    ),
    "scope_overall": (
        "全部表格", "全部表格", "all tables", "全テーブル", "todas las tablas", "alle Tabellen",
        "tous les tableaux", "todas as tabelas", "전체 표", "все таблицы",
    ),
    "scope_table": (
        "表 {table}", "表 {table}", "table {table}", "表 {table}", "tabla {table}",
        "Tabelle {table}", "tableau {table}", "tabela {table}", "표 {table}", "таблица {table}",
    ),
    "scope_response": (
        "表 {table} · 响应 {response}", "表 {table} · 回應 {response}",
        "table {table} · response {response}", "表 {table} · 応答 {response}",
        "tabla {table} · respuesta {response}", "Tabelle {table} · Antwort {response}",
        "tableau {table} · réponse {response}", "tabela {table} · resposta {response}",
        "표 {table} · 응답 {response}", "таблица {table} · отклик {response}",
    ),
    "role_parameter": (
        "参数", "參數", "Parameter", "パラメーター", "Parámetro", "Parameter", "Paramètre",
        "Parâmetro", "매개변수", "Параметр",
    ),
    "role_constant": (
        "常量", "常數", "Constant", "定数", "Constante", "Konstante", "Constante", "Constante",
        "상수", "Константа",
    ),
    "role_table_column": (
        "表格列", "表格欄", "Table column", "表の列", "Columna de tabla", "Tabellenspalte",
        "Colonne du tableau", "Coluna da tabela", "표 열", "Столбец таблицы",
    ),
    "role_observation": (
        "观测", "觀測", "Observation", "観測", "Observación", "Beobachtung", "Observation",
        "Observação", "관측", "Наблюдение",
    ),
    "role_prediction": (
        "预测", "預測", "Prediction", "予測", "Predicción", "Vorhersage", "Prédiction", "Previsão",
        "예측", "Прогноз",
    ),
    "role_residual": (
        "残差", "殘差", "Residual", "残差", "Residuo", "Residuum", "Résidu", "Resíduo", "잔차",
        "Невязка",
    ),
    "role_weight": (
        "权重", "權重", "Weight", "重み", "Peso", "Gewicht", "Poids", "Peso", "가중치", "Вес",
    ),
    "role_active": (
        "有效标记", "有效標記", "Active flag", "有効フラグ", "Marca activa", "Aktivmarkierung",
        "Indicateur actif", "Marcador ativo", "활성 표시", "Флаг активности",
    ),
    "role_metric": (
        "指标", "指標", "Metric", "指標", "Métrica", "Kennzahl", "Indicateur", "Métrica", "지표",
        "Показатель",
    ),
    "role_target": (
        "目标", "目標", "Target", "目的関数", "Objetivo", "Zielwert", "Objectif", "Objetivo", "목표",
        "Цель",
    ),
    "role_state": (
        "状态", "狀態", "State", "状態", "Estado", "Zustand", "État", "Estado", "상태", "Состояние",
    ),
    "role_derived": (
        "派生值", "衍生值", "Derived value", "派生値", "Valor derivado", "Abgeleiteter Wert",
        "Valeur dérivée", "Valor derivado", "파생값", "Производное значение",
    ),
    "role_history": (
        "优化历史", "最佳化歷史", "Optimization history", "最適化履歴", "Historial de optimización",
        "Optimierungsverlauf", "Historique d'optimisation", "Histórico de otimização",
        "최적화 이력", "История оптимизации",
    ),
    "role_session": (
        "F9 会话变量", "F9 工作階段變數", "F9 session variable", "F9 セッション変数",
        "Variable de sesión F9", "F9-Sitzungsvariable", "Variable de session F9",
        "Variável de sessão F9", "F9 세션 변수", "Переменная сеанса F9",
    ),
    "role_session_answer": (
        "F9 单句结果", "F9 單句結果", "F9 statement result", "F9 文の結果",
        "Resultado de sentencia F9", "F9-Anweisungsergebnis", "Résultat de l'instruction F9",
        "Resultado da instrução F9", "F9 문장 결과", "Результат инструкции F9",
    ),
    "role_equation": (
        "方程", "方程", "Equation", "方程式", "Ecuación", "Gleichung", "Équation", "Equação",
        "방정식", "Уравнение",
    ),
    "role_constraint": (
        "约束", "約束", "Constraint", "制約", "Restricción", "Bedingung", "Contrainte", "Restrição",
        "제약", "Ограничение",
    ),
    "role_metadata": (
        "运行信息", "執行資訊", "Run information", "実行情報", "Información de ejecución",
        "Ausführungsinformationen", "Informations d'exécution", "Informações da execução",
        "실행 정보", "Сведения о запуске",
    ),
    "role_analysis": (
        "分析结果", "分析結果", "Analysis result", "解析結果", "Resultado de análisis",
        "Analyseergebnis", "Résultat d'analyse", "Resultado da análise", "분석 결과",
        "Результат анализа",
    ),
    "role_solution": (
        "解集", "解集", "Solution set", "解集合", "Conjunto de soluciones", "Lösungsmenge",
        "Ensemble de solutions", "Conjunto de soluções", "해 집합", "Множество решений",
    ),
    "role_scan": (
        "扫描", "掃描", "Scan", "スキャン", "Barrido", "Scan", "Balayage", "Varredura", "스캔",
        "Сканирование",
    ),
    "source_solved": (
        "已求解", "已求解", "Solved", "求解済み", "Resuelto", "Gelöst", "Résolu", "Resolvido",
        "해결됨", "Решено",
    ),
    "source_model": (
        "模型声明", "模型宣告", "Model declaration", "モデル宣言", "Declaración del modelo",
        "Modelldeklaration", "Déclaration du modèle", "Declaração do modelo", "모델 선언",
        "Объявление модели",
    ),
    "source_constant": (
        "模型常量", "模型常數", "Model constant", "モデル定数", "Constante del modelo",
        "Modellkonstante", "Constante du modèle", "Constante do modelo", "모델 상수",
        "Константа модели",
    ),
    "source_table": (
        "表格数据", "表格資料", "Table data", "表データ", "Datos de tabla", "Tabellendaten",
        "Données du tableau", "Dados da tabela", "표 데이터", "Данные таблицы",
    ),
    "source_point": (
        "结果点", "結果點", "Result point", "結果点", "Punto de resultado", "Ergebnispunkt",
        "Point de résultat", "Ponto de resultado", "결과 점", "Точка результата",
    ),
    "source_metric": (
        "拟合指标", "擬合指標", "Fit metric", "適合指標", "Métrica de ajuste", "Anpassungskennzahl",
        "Indicateur d'ajustement", "Métrica de ajuste", "적합 지표", "Показатель подгонки",
    ),
    "source_derived": (
        "模型读出", "模型讀出", "Model readout", "モデル出力", "Lectura del modelo",
        "Modellausgabe", "Lecture du modèle", "Leitura do modelo", "모델 판독값",
        "Вывод модели",
    ),
    "source_history": (
        "优化记录", "最佳化記錄", "Optimization record", "最適化記録", "Registro de optimización",
        "Optimierungsprotokoll", "Journal d'optimisation", "Registro de otimização",
        "최적화 기록", "Запись оптимизации",
    ),
    "source_session": (
        "F9 会话", "F9 工作階段", "F9 session", "F9 セッション", "Sesión F9", "F9-Sitzung",
        "Session F9", "Sessão F9", "F9 세션", "Сеанс F9",
    ),
    "source_answer": (
        "F9 单句", "F9 單句", "F9 statement", "F9 文", "Sentencia F9", "F9-Anweisung",
        "Instruction F9", "Instrução F9", "F9 문장", "Инструкция F9",
    ),
    "source_analysis": (
        "分析结果", "分析結果", "Analysis result", "解析結果", "Resultado de análisis",
        "Analyseergebnis", "Résultat d'analyse", "Resultado da análise", "분석 결과",
        "Результат анализа",
    ),
    "type_scalar": (
        "标量", "純量", "Scalar", "スカラー", "Escalar", "Skalar", "Scalaire", "Escalar", "스칼라",
        "Скаляр",
    ),
    "type_vector": (
        "向量[{n}]", "向量[{n}]", "vector[{n}]", "ベクトル[{n}]", "vector[{n}]", "Vektor[{n}]",
        "vecteur[{n}]", "vetor[{n}]", "벡터[{n}]", "вектор[{n}]",
    ),
    "type_matrix": (
        "矩阵[{rows}×{cols}]", "矩陣[{rows}×{cols}]", "matrix[{rows}×{cols}]",
        "行列[{rows}×{cols}]", "matriz[{rows}×{cols}]", "Matrix[{rows}×{cols}]",
        "matrice[{rows}×{cols}]", "matriz[{rows}×{cols}]", "행렬[{rows}×{cols}]",
        "матрица[{rows}×{cols}]",
    ),
    "type_text": (
        "文本", "文字", "Text", "テキスト", "Texto", "Text", "Texte", "Texto", "텍스트", "Текст",
    ),
    "type_boolean": (
        "布尔", "布林", "Boolean", "論理値", "Booleano", "Boolesch", "Booléen", "Booleano",
        "불리언", "Логический",
    ),
    "type_complex": (
        "复数", "複數", "Complex", "複素数", "Complejo", "Komplex", "Complexe", "Complexo",
        "복소수", "Комплексное",
    ),
    "type_object": (
        "结构[{n}]", "結構[{n}]", "object[{n}]", "構造[{n}]", "objeto[{n}]", "Objekt[{n}]",
        "objet[{n}]", "objeto[{n}]", "구조[{n}]", "структура[{n}]",
    ),
    "type_empty": (
        "空", "空", "Empty", "空", "Vacío", "Leer", "Vide", "Vazio", "비어 있음", "Пусто",
    ),
    "type_missing": (
        "缺测", "缺測", "Missing", "欠測", "Faltante", "Fehlend", "Manquant", "Ausente",
        "결측", "Пропуск",
    ),
    "type_unavailable": (
        "未求解", "未求解", "Unavailable", "未求解", "No disponible", "Nicht verfügbar",
        "Indisponible", "Indisponível", "미계산", "Недоступно",
    ),
    "kind_real": (
        "实数", "實數", "real", "実数", "real", "reell", "réel", "real", "실수", "вещественный",
    ),
    "kind_whole": (
        "非负整数", "非負整數", "nonnegative integer", "非負整数", "entero no negativo",
        "nichtnegative Ganzzahl", "entier non négatif", "inteiro não negativo", "음이 아닌 정수",
        "неотрицательное целое",
    ),
    "kind_integer": (
        "整数", "整數", "integer", "整数", "entero", "Ganzzahl", "entier", "inteiro", "정수",
        "целое",
    ),
    "kind_binary": (
        "二元", "二元", "binary", "二値", "binario", "binär", "binaire", "binário", "이진",
        "двоичный",
    ),
    "kind_choice": (
        "离散候选", "離散候選", "choice", "選択候補", "opción discreta", "Auswahl",
        "choix discret", "escolha discreta", "이산 선택", "дискретный выбор",
    ),
    "kind_batch": (
        "批量参数", "批次參數", "batch parameters", "一括パラメーター", "parámetros por lote",
        "Batch-Parameter", "paramètres groupés", "parâmetros em lote", "일괄 매개변수",
        "пакетные параметры",
    ),
    "kind_given": (
        "给定常量", "已知常數", "given constant", "既知定数", "constante dada", "gegebene Konstante",
        "constante donnée", "constante fornecida", "주어진 상수", "заданная константа",
    ),
    "kind_let": (
        "定义表达式", "定義運算式", "definition expression", "定義式", "expresión de definición",
        "Definitionsausdruck", "expression de définition", "expressão de definição", "정의 식",
        "определяющее выражение",
    ),
    "kind_table": (
        "表格", "表格", "table", "表", "tabla", "Tabelle", "tableau", "tabela", "표", "таблица",
    ),
    "kind_table_row": (
        "表行", "表列", "table row", "表の行", "fila de tabla", "Tabellenzeile", "ligne du tableau",
        "linha da tabela", "표 행", "строка таблицы",
    ),
    "kind_table_rows": (
        "表行集", "表列集", "table rows", "表の行集合", "filas de tabla", "Tabellenzeilen",
        "lignes du tableau", "linhas da tabela", "표 행 집합", "строки таблицы",
    ),
    "meaning_parameter": (
        "反演/优化参数（{kind}）", "反演/最佳化參數（{kind}）", "inverse/optimization parameter ({kind})",
        "逆解析・最適化パラメーター（{kind}）", "parámetro de inversión/optimización ({kind})",
        "Inversions-/Optimierungsparameter ({kind})", "paramètre d'inversion/optimisation ({kind})",
        "parâmetro de inversão/otimização ({kind})", "역산/최적화 매개변수({kind})",
        "параметр обращения/оптимизации ({kind})",
    ),
    "meaning_inferred": (
        "推断参数（{kind}）", "推斷參數（{kind}）", "inferred parameter ({kind})",
        "推定パラメーター（{kind}）", "parámetro inferido ({kind})", "abgeleiteter Parameter ({kind})",
        "paramètre déduit ({kind})", "parâmetro inferido ({kind})", "추론 매개변수({kind})",
        "выведенный параметр ({kind})",
    ),
    "meaning_constant": (
        "模型中的固定常量", "模型中的固定常數", "fixed constant in the model",
        "モデル内の固定定数", "constante fija del modelo", "feste Konstante im Modell",
        "constante fixe du modèle", "constante fixa no modelo", "모델의 고정 상수",
        "фиксированная константа модели",
    ),
    "meaning_objective": (
        "当前目标值", "目前目標值", "current objective value", "現在の目的関数値",
        "valor objetivo actual", "aktueller Zielwert", "valeur d'objectif actuelle",
        "valor objetivo atual", "현재 목표값", "текущее значение цели",
    ),
    "meaning_value": (
        "计算任务结果", "計算任務結果", "calculation result", "計算結果", "resultado del cálculo",
        "Berechnungsergebnis", "résultat du calcul", "resultado do cálculo", "계산 결과",
        "результат расчёта",
    ),
    "meaning_feasible": (
        "当前点是否可行", "目前點是否可行", "whether the current point is feasible",
        "現在の点が実行可能か", "si el punto actual es factible", "ob der aktuelle Punkt zulässig ist",
        "si le point actuel est réalisable", "se o ponto atual é viável", "현재 점의 실행 가능 여부",
        "допустима ли текущая точка",
    ),
    "meaning_is_root": (
        "当前点是否满足方程", "目前點是否滿足方程", "whether the current point solves the equations",
        "現在の点が方程式を満たすか", "si el punto actual satisface las ecuaciones",
        "ob der aktuelle Punkt die Gleichungen erfüllt",
        "si le point actuel vérifie les équations", "se o ponto atual satisfaz as equações",
        "현재 점의 방정식 충족 여부", "удовлетворяет ли точка уравнениям",
    ),
    "meaning_history": (
        "优化代数、FE、目标与参数快照", "最佳化代數、FE、目標與參數快照",
        "optimization generation, FE, objective and parameter snapshots",
        "最適化世代・FE・目的関数・パラメーターの記録", "instantáneas de generación, FE, objetivo y parámetros",
        "Schnappschüsse von Generation, FE, Zielwert und Parametern",
        "instantanés de génération, FE, objectif et paramètres",
        "instantâneos de geração, FE, objetivo e parâmetros", "최적화 세대·FE·목표·매개변수 스냅샷",
        "снимки поколения, FE, цели и параметров",
    ),
    "meaning_session": (
        "F9 在当前上下文中产生的变量", "F9 在目前內容中產生的變數",
        "variable produced by F9 in the current context", "F9 が現在の状況で生成した変数",
        "variable producida por F9 en el contexto actual",
        "von F9 im aktuellen Kontext erzeugte Variable",
        "variable produite par F9 dans le contexte actuel",
        "variável produzida pelo F9 no contexto atual", "F9가 현재 문맥에서 만든 변수",
        "переменная, созданная F9 в текущем контексте",
    ),
    "meaning_session_conflict": (
        "F9 变量（与已解值 {name} 重名）", "F9 變數（與已解值 {name} 同名）",
        "F9 variable (same name as solved value {name})", "F9 変数（求解値 {name} と同名）",
        "variable F9 (mismo nombre que el valor resuelto {name})",
        "F9-Variable (gleicher Name wie gelöster Wert {name})",
        "variable F9 (même nom que la valeur résolue {name})",
        "variável F9 (mesmo nome do valor resolvido {name})", "F9 변수(해결값 {name}과 이름 충돌)",
        "переменная F9 (совпадает с решённым значением {name})",
    ),
    "meaning_session_answer": (
        "最近一次 F9 单句求值结果", "最近一次 F9 單句求值結果", "latest F9 statement value",
        "最新の F9 文の評価結果", "último valor de sentencia F9", "letzter F9-Anweisungswert",
        "dernière valeur d'instruction F9", "último valor da instrução F9", "최근 F9 문장 결과",
        "последний результат инструкции F9",
    ),
    "meaning_roots": (
        "方程求解得到的解集", "方程求解得到的解集", "solutions found for the equations",
        "方程式から得られた解集合", "soluciones encontradas para las ecuaciones",
        "für die Gleichungen gefundene Lösungen", "solutions trouvées pour les équations",
        "soluções encontradas para as equações", "방정식에서 찾은 해 집합",
        "найденные решения уравнений",
    ),
    "meaning_scan": (
        "参数扫描结果", "參數掃描結果", "parameter scan results", "パラメータースキャン結果",
        "resultados del barrido de parámetros", "Ergebnisse der Parametersuche",
        "résultats du balayage des paramètres", "resultados da varredura de parâmetros",
        "매개변수 스캔 결과", "результаты сканирования параметров",
    ),
    "meaning_plan": (
        "运行计划与参数初值", "執行計畫與參數初值", "run plan and parameter starts",
        "実行計画とパラメーター初期値", "plan de ejecución e inicios de parámetros",
        "Ausführungsplan und Startwerte", "plan d'exécution et valeurs initiales",
        "plano de execução e valores iniciais", "실행 계획 및 초기 매개변수",
        "план запуска и начальные значения параметров",
    ),
    "meaning_analysis": (
        "分析任务返回的数据", "分析任務傳回的資料", "data returned by the analysis task",
        "分析タスクが返したデータ", "datos devueltos por la tarea de análisis",
        "von der Analyseaufgabe zurückgegebene Daten", "données renvoyées par l'analyse",
        "dados retornados pela tarefa de análise", "분석 작업이 반환한 데이터",
        "данные, возвращённые задачей анализа",
    ),
    "meaning_curve_report": (
        "曲线评价汇总", "曲線評價彙總", "curve evaluation summary", "曲線評価の集計",
        "resumen de evaluación de curvas", "Zusammenfassung der Kurvenbewertung",
        "résumé d'évaluation des courbes", "resumo da avaliação das curvas", "곡선 평가 요약",
        "сводка оценки кривых",
    ),
    "meaning_fe": (
        "本次求解消耗的求值次数", "本次求解消耗的求值次數", "number of evaluations used by this run",
        "この実行で使用した評価回数", "evaluaciones utilizadas en esta ejecución",
        "in diesem Lauf verwendete Auswertungen", "évaluations utilisées par cette exécution",
        "avaliações usadas nesta execução", "이번 실행의 평가 횟수",
        "число вычислений в этом запуске",
    ),
    "meaning_analysis_count": (
        "分析调用次数", "分析呼叫次數", "number of analysis calls", "分析呼び出し回数",
        "número de llamadas de análisis", "Anzahl der Analyseaufrufe", "nombre d'appels d'analyse",
        "número de chamadas de análise", "분석 호출 횟수", "число вызовов анализа",
    ),
    "meaning_rhs_count": (
        "右端函数调用次数", "右端函式呼叫次數", "number of right-hand-side calls",
        "右辺関数の呼び出し回数", "número de llamadas al lado derecho",
        "Anzahl der Aufrufe der rechten Seite", "nombre d'appels du membre de droite",
        "número de chamadas do lado direito", "우변 함수 호출 횟수", "число вызовов правой части",
    ),
    "meaning_weighted": (
        "加权残差", "加權殘差", "weighted residual", "重み付き残差", "residuo ponderado",
        "gewichtetes Residuum", "résidu pondéré", "resíduo ponderado", "가중 잔차",
        "взвешенная невязка",
    ),
    "meaning_margins": (
        "约束裕量", "約束裕量", "constraint margin", "制約余裕", "margen de restricción",
        "Bedingungsspielraum", "marge de contrainte", "margem de restrição", "제약 여유",
        "запас ограничения",
    ),
    "meaning_violations": (
        "约束违背量", "約束違背量", "constraint violation", "制約違反量", "violación de restricción",
        "Bedingungsverletzung", "violation de contrainte", "violação de restrição", "제약 위반량",
        "нарушение ограничения",
    ),
    "meaning_equation_left": (
        "方程左端", "方程左端", "equation left side", "方程式の左辺", "lado izquierdo de la ecuación",
        "linke Gleichungsseite", "membre gauche de l'équation", "lado esquerdo da equação",
        "방정식 좌변", "левая часть уравнения",
    ),
    "meaning_equation_right": (
        "方程右端", "方程右端", "equation right side", "方程式の右辺", "lado derecho de la ecuación",
        "rechte Gleichungsseite", "membre droit de l'équation", "lado direito da equação",
        "방정식 우변", "правая часть уравнения",
    ),
    "meaning_equation_residual": (
        "方程残差", "方程殘差", "equation residual", "方程式の残差", "residuo de la ecuación",
        "Gleichungsresiduum", "résidu de l'équation", "resíduo da equação", "방정식 잔차",
        "невязка уравнения",
    ),
    "meaning_declared_column": (
        "表列 {column}（尚无运行数据）", "表欄 {column}（尚無執行資料）",
        "table column {column} (no run data yet)", "表の列 {column}（実行データなし）",
        "columna {column} (sin datos de ejecución)", "Tabellenspalte {column} (noch keine Laufdaten)",
        "colonne {column} (aucune donnée d'exécution)", "coluna {column} (sem dados de execução)",
        "표 열 {column}(실행 데이터 없음)", "столбец {column} (данных запуска пока нет)",
    ),
    "meaning_history_parameters": (
        "历史参数矩阵", "歷史參數矩陣", "history parameter matrix", "履歴パラメーター行列",
        "matriz de parámetros del historial", "Parameterhistorie", "matrice des paramètres historiques",
        "matriz de parâmetros do histórico", "이력 매개변수 행렬", "матрица параметров истории",
    ),
    "meaning_state_time": (
        "状态轨迹时间轴", "狀態軌跡時間軸", "state trajectory time axis", "状態軌跡の時間軸",
        "eje temporal de la trayectoria de estados", "Zeitachse der Zustandstrajektorie",
        "axe temporel de la trajectoire d'état", "eixo temporal da trajetória de estados",
        "상태 궤적 시간축", "ось времени траектории состояний",
    ),
    "meaning_state_trajectory": (
        "模型状态 {name} 的轨迹", "模型狀態 {name} 的軌跡", "trajectory of model state {name}",
        "モデル状態 {name} の軌跡", "trayectoria del estado del modelo {name}",
        "Trajektorie des Modellzustands {name}", "trajectoire de l'état du modèle {name}",
        "trajetória do estado do modelo {name}", "모델 상태 {name}의 궤적",
        "траектория состояния модели {name}",
    ),
    "fmt_initial": (
        "初始值", "初始值", "initial", "初期値", "inicial", "Startwert", "valeur initiale", "inicial",
        "초기값", "начальное",
    ),
    "fmt_fixed": (
        "固定", "固定", "fixed", "固定", "fijo", "fest", "fixe", "fixo", "고정", "фиксировано",
    ),
    "fmt_choices": (
        "候选", "候選", "choices", "候補", "opciones", "Auswahl", "choix", "escolhas", "선택",
        "варианты",
    ),
    "fmt_search": (
        "搜索区间", "搜尋區間", "search", "探索範囲", "búsqueda", "Suche", "recherche", "busca",
        "탐색 범위", "поиск",
    ),
    "fmt_decimals": (
        "小数位", "小數位", "decimals", "小数桁", "decimales", "Dezimalstellen", "décimales",
        "casas decimais", "소수 자릿수", "знаков после запятой",
    ),
    "fmt_definition": (
        "定义", "定義", "definition", "定義", "definición", "Definition", "définition", "definição",
        "정의", "определение",
    ),
    "value_unavailable": (
        "—", "—", "—", "—", "—", "—", "—", "—", "—", "—",
    ),
    "value_missing": (
        "缺测", "缺測", "missing", "欠測", "faltante", "fehlend", "manquant", "ausente", "결측",
        "пропуск",
    ),
}

keys = tuple(_TEXT)
MESSAGES = {
    language: {key: values[index] for key, values in _TEXT.items()}
    for index, language in enumerate(_ORDER)
}


def text(language, key, **params):
    """Render one memory-view label in the registered application language."""
    if language not in MESSAGES:
        raise KeyError(language)
    template = MESSAGES[language][key]
    return template.format(**params) if params else template
