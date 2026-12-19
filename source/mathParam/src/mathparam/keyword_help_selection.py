"""Localized table options shared by F1 and the prediction handbooks."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SelectionHelp:
    short: str
    area: str
    detect: str
    rows: str
    where: str
    loss: str


SELECTION = {
    "zh_CN": SelectionHelp(
        "tablefile 用 range 和 detect 确定读入范围。table 和 tablefile 都能按 fitRows 行号与 fitWhere 条件的交集选点，可分响应设置。",
        'range "A1:B"、"A1:B?" 和 "A:B" 从第 1 行向下读 A、B 两列。"A5:" 或 "A5:?" 从 A5 自动确定列范围。"FitData" 可引用 Excel 结构化表或静态命名区域。',
        '指定 tablefile 动态区域在哪里结束。默认 detect block 遇到指定列全空的第一行就停。detect last 读至最后一个非空行，跳过全空行。detect column "A" 在工作表绝对 A 列首次遇空时停止。',
        "按行号选择参与拟合的观测。数据行从 1 起，两端都包含，表头不计。fitRows [1:100:5] 选第 1、6、11…96 行。[-20:] 取末 20 行。不知道末行时用 fitRows [1::5]，从第 1 行起每 5 行取一点。 fitRows source [3:6] 按原始行号选。",
        "按条件选择参与拟合的观测。fitWhere (x >= 0 and used == 1) 只允许引用数据列、常数与工况。与 fitRows 取交集，按原表顺序预测。可按响应分别写条件。",
        '单表预测用 t = mp.current，loss python 评分时可用 t = mp.table[1] 取第一张表。t.fit_mask["q"] 是只读布尔数组，True 对应参与评分的 q。无关辅助表的映射为空。score 只接收按表、行、响应排列的参与点。CSUH-Sand 的 score 已按此顺序处理。',
    ),
    "en_US": SelectionHelp(
        "Use range and detect to control what tablefile reads. In table and tablefile, a point must satisfy both fitRows and fitWhere. Each response can have its own rules.",
        'Use range "A1:B", "A1:B?" or "A:B" for columns A and B from row 1. "A5:" and "A5:?" infer the columns from A5. "FitData" can name an Excel table or a static named range.',
        'Choose where a dynamic tablefile range ends. The default detect block stops at the first row blank across the selected columns. detect last reads through the last nonblank row, skipping blank rows. detect column "A" stops at the first blank in absolute sheet column A.',
        "Select observations for fitting by row number. Data rows start at 1, excluding headers. Both ends count. fitRows [1:100:5] takes rows 1, 6, 11 through 96. [-20:] takes the last 20. Use fitRows [1::5] for every fifth row from the first through the end of the data. fitRows source [3:6] uses original row numbers.",
        "Select observations for fitting by condition. fitWhere (x >= 0 and used == 1) can use only data columns, constants and test conditions. Intersect with fitRows and predict in table order. Set conditions separately for each response if needed.",
        'In a single-table prediction use t = mp.current. In loss python use t = mp.table[1] for the first table. t.fit_mask["q"] is a read-only Boolean array marking q values used for scoring. Unrelated auxiliary tables have an empty mapping. score receives only participating points in table, row, response order. The CSUH-Sand score follows this order.',
    ),
    "zh_TW": SelectionHelp(
        "tablefile 用 range 和 detect 決定讀入範圍。table 和 tablefile 都能依 fitRows 列號與 fitWhere 條件的交集選點，可依應變數分別設定。",
        'range "A1:B"、"A1:B?" 和 "A:B" 從第 1 列往下讀 A、B 兩欄。"A5:" 或 "A5:?" 從 A5 自動判斷欄範圍。"FitData" 可參照 Excel 結構化表格或靜態命名範圍。',
        '指定 tablefile 動態範圍的終點。預設 detect block 遇到指定欄全部空白的第一列就停止。detect last 讀到最後一個非空列，跳過全空列。detect column "A" 在工作表絕對 A 欄遇到第一個空格時停止。',
        "依列號選取參與擬合的觀測值。資料列從 1 起算，包含兩端，不含標題列。fitRows [1:100:5] 選第 1、6、11…96 列。[-20:] 取最後 20 列。末列未知時可用 fitRows [1::5]，從第 1 列起每 5 列取一點。 fitRows source [3:6] 使用原始列號。",
        "依條件選取參與擬合的觀測值。fitWhere (x >= 0 and used == 1) 僅能參照資料欄、常數及工況。與 fitRows 取交集，依原表順序預測。可依應變數分別寫條件。",
        '單表預測用 t = mp.current，loss python 評分時可用 t = mp.table[1] 取第一張表。t.fit_mask["q"] 是唯讀布林陣列，True 表示 q 參與評分。無關輔助表的對應為空。score 僅接收依表格、資料列、應變數排列的參與點。CSUH-Sand 的 score 已依此順序處理。',
    ),
    "ja_JP": SelectionHelp(
        "tablefile の読込範囲は range と detect で決めます。table と tablefile では fitRows と fitWhere の両方を満たす点を応答ごとに選べます。",
        'range "A1:B"、"A1:B?"、"A:B" は 1 行目から A、B 列を読みます。"A5:" と "A5:?" は A5 から列範囲を自動判定します。"FitData" には Excel テーブル名または静的な範囲名を指定できます。',
        'tablefile の動的範囲の終端を指定します。既定の detect block は指定列がすべて空の最初の行で停止します。detect last は空行を飛ばして最終非空行まで読みます。detect column "A" はシート上の絶対列 A で最初の空白セルに達すると停止します。',
        "行番号で近似に使う観測点を選びます。見出しを除き 1 から数え、両端を含みます。fitRows [1:100:5] は 1、6、11…96 行目、[-20:] は末尾 20 行です。終了行が不明な場合は fitRows [1::5] で先頭から 5 行ごとに選びます。 fitRows source [3:6] は元の行番号を使います。",
        "条件で近似に使う観測点を選びます。fitWhere (x >= 0 and used == 1) にはデータ列、定数、試験条件のみ使えます。fitRows との共通部分を使い、予測は元の行順です。応答ごとに条件を設定できます。",
        '単一表の予測では t = mp.current、loss python の評価では t = mp.table[1] で最初の表を参照します。t.fit_mask["q"] は評価対象の q を示す読み取り専用の真偽値配列です。無関係な補助表のマッピングは空です。score は採用点だけを表、行、応答の順に受け取ります。CSUH-Sand の score もこの順序に対応しています。',
    ),
    "es_ES": SelectionHelp(
        "range y detect delimitan la lectura de tablefile. En table y tablefile se ajustan los puntos que cumplen tanto fitRows como fitWhere. Cada respuesta puede tener sus propias reglas.",
        'range "A1:B", "A1:B?" y "A:B" leen las columnas A y B desde la fila 1. "A5:" y "A5:?" detectan las columnas desde A5. "FitData" puede ser una tabla de Excel o un rango estático con nombre.',
        'Define el final de un rango dinámico de tablefile. Por defecto, detect block se detiene en la primera fila vacía en todas las columnas elegidas. detect last omite filas vacías y lee hasta la última con datos. detect column "A" se detiene en la primera celda vacía de la columna absoluta A de la hoja.',
        "Selecciona observaciones para el ajuste por número de fila. Los datos se cuentan desde 1, sin la cabecera y con ambos extremos incluidos. fitRows [1:100:5] toma las filas 1, 6, 11…96. [-20:] toma las 20 últimas. Si no conoce la última fila, fitRows [1::5] selecciona una de cada cinco desde la primera. fitRows source [3:6] usa los números originales.",
        "Selecciona observaciones para el ajuste por condición. fitWhere (x >= 0 and used == 1) solo admite columnas de datos, constantes y condiciones de ensayo. Se aplica la intersección con fitRows y se predice en el orden original. Puede definir condiciones por respuesta.",
        'Para predecir con una tabla use t = mp.current. En loss python, t = mp.table[1] da la primera tabla. t.fit_mask["q"] es un vector booleano de solo lectura que marca los valores de q evaluados. Las tablas auxiliares ajenas tienen un mapa vacío. score recibe solo los puntos incluidos, por tabla, fila y respuesta. El score de CSUH-Sand respeta ese orden.',
    ),
    "de_DE": SelectionHelp(
        "range und detect legen den Lesebereich von tablefile fest. Bei table und tablefile müssen Punkte sowohl fitRows als auch fitWhere erfüllen. Die Regeln können je Zielgröße variieren.",
        'range "A1:B", "A1:B?" und "A:B" lesen die Spalten A und B ab Zeile 1. "A5:" und "A5:?" ermitteln die Spalten ab A5 automatisch. "FitData" bezeichnet eine Excel-Tabelle oder einen statischen benannten Bereich.',
        'Legt das Ende eines dynamischen Bereichs in tablefile fest. Der Standard detect block stoppt an der ersten Zeile, die in allen gewählten Spalten leer ist. detect last überspringt Leerzeilen und liest bis zur letzten belegten Zeile. detect column "A" stoppt an der ersten leeren Zelle in der absoluten Blattspalte A.',
        "Wählt Messwerte für die Anpassung nach Zeilennummer aus. Datenzeilen zählen ab 1 ohne Kopfzeile, beide Grenzen zählen mit. fitRows [1:100:5] wählt die Zeilen 1, 6, 11…96. [-20:] nimmt die letzten 20. Bei unbekannter letzter Zeile wählt fitRows [1::5] ab der ersten jede fünfte Zeile. fitRows source [3:6] verwendet die ursprünglichen Zeilennummern.",
        "Wählt Messwerte für die Anpassung nach einer Bedingung aus. fitWhere (x >= 0 and used == 1) erlaubt nur Datenspalten, Konstanten und Versuchsbedingungen. Es gilt die Schnittmenge mit fitRows. Die Vorhersage folgt der ursprünglichen Reihenfolge. Bedingungen können je Zielgröße gelten.",
        'Bei Einzelprognosen gilt t = mp.current. In loss python liefert t = mp.table[1] die erste Tabelle. t.fit_mask["q"] ist ein schreibgeschütztes boolesches Array für die gewerteten q-Werte. Unbeteiligte Hilfstabellen haben eine leere Zuordnung. score erhält nur gewertete Punkte in der Reihenfolge Tabelle, Zeile, Zielgröße. Auch score in CSUH-Sand nutzt diese Reihenfolge.',
    ),
    "fr_FR": SelectionHelp(
        "range et detect délimitent la lecture de tablefile. Avec table et tablefile, les points retenus satisfont à la fois fitRows et fitWhere. Chaque réponse peut avoir ses propres règles.",
        'range "A1:B", "A1:B?" et "A:B" lisent les colonnes A et B dès la ligne 1. "A5:" et "A5:?" détectent les colonnes à partir de A5. "FitData" peut désigner un tableau Excel ou une plage nommée statique.',
        'Définit la fin d’une plage dynamique de tablefile. Par défaut, detect block s’arrête à la première ligne vide dans toutes les colonnes choisies. detect last ignore les lignes vides et lit jusqu’à la dernière ligne renseignée. detect column "A" s’arrête à la première cellule vide de la colonne absolue A de la feuille.',
        "Sélectionne les observations à ajuster par numéro de ligne. Les données se comptent à partir de 1, hors en-tête, bornes incluses. fitRows [1:100:5] prend les lignes 1, 6, 11…96. [-20:] prend les 20 dernières. Si la dernière ligne est inconnue, fitRows [1::5] prend une ligne sur cinq à partir de la première. fitRows source [3:6] utilise les numéros d’origine.",
        "Sélectionne les observations à ajuster selon une condition. fitWhere (x >= 0 and used == 1) admet uniquement les colonnes de données, constantes et conditions d’essai. On prend l’intersection avec fitRows et on prédit dans l’ordre initial. Les conditions peuvent varier par réponse.",
        'En prévision sur une table, utilisez t = mp.current. Dans loss python, t = mp.table[1] donne la première table. t.fit_mask["q"] est un tableau booléen en lecture seule qui marque les valeurs de q évaluées. Les tables auxiliaires non concernées ont un dictionnaire vide. score reçoit uniquement les points retenus dans l’ordre table, ligne, réponse. Le score de CSUH-Sand suit cet ordre.',
    ),
    "pt_BR": SelectionHelp(
        "range e detect delimitam a leitura de tablefile. Em table e tablefile, os pontos usados no ajuste atendem a fitRows e fitWhere ao mesmo tempo. Cada resposta pode ter suas próprias regras.",
        'range "A1:B", "A1:B?" e "A:B" leem as colunas A e B a partir da linha 1. "A5:" e "A5:?" detectam as colunas a partir de A5. "FitData" pode indicar uma tabela do Excel ou um intervalo nomeado estático.',
        'Define o fim de um intervalo dinâmico de tablefile. Por padrão, detect block para na primeira linha vazia em todas as colunas escolhidas. detect last pula linhas vazias e lê até a última linha preenchida. detect column "A" para na primeira célula vazia da coluna absoluta A da planilha.',
        "Seleciona observações para ajuste pelo número da linha. A contagem dos dados começa em 1, sem o cabeçalho e com ambos os limites incluídos. fitRows [1:100:5] usa as linhas 1, 6, 11…96. [-20:] usa as últimas 20. Se a última linha for desconhecida, fitRows [1::5] seleciona uma a cada cinco desde a primeira. fitRows source [3:6] usa os números originais.",
        "Seleciona observações para ajuste por condição. fitWhere (x >= 0 and used == 1) aceita apenas colunas de dados, constantes e condições de ensaio. Usa a interseção com fitRows e prevê na ordem original. Cada resposta pode ter uma condição própria.",
        'Na previsão de uma tabela use t = mp.current. Em loss python, t = mp.table[1] fornece a primeira tabela. t.fit_mask["q"] é um vetor booleano somente leitura que marca os valores de q avaliados. Tabelas auxiliares sem participação têm um mapa vazio. score recebe apenas os pontos incluídos na ordem de tabela, linha e resposta. O score do CSUH-Sand segue essa ordem.',
    ),
    "ko_KR": SelectionHelp(
        "range와 detect로 tablefile의 읽기 범위를 정합니다. table과 tablefile에서는 fitRows와 fitWhere를 모두 만족하는 점을 응답별로 선택할 수 있습니다.",
        'range "A1:B", "A1:B?", "A:B"는 1행부터 A열과 B열을 읽습니다. "A5:"와 "A5:?"는 A5부터 열 범위를 자동으로 찾습니다. "FitData"는 Excel 표나 이름이 지정된 정적 범위를 가리킵니다.',
        'tablefile의 동적 범위가 끝나는 위치를 정합니다. 기본값인 detect block은 선택한 열이 모두 빈 첫 행에서 멈춥니다. detect last는 빈 행을 건너뛰고 마지막 데이터 행까지 읽습니다. detect column "A"는 시트의 절대 열 A에서 처음 빈 셀을 만나면 멈춥니다.',
        "행 번호로 피팅할 관측값을 선택합니다. 머리글을 빼고 1부터 세며 양 끝을 포함합니다. fitRows [1:100:5]는 1, 6, 11…96행을, [-20:]는 마지막 20행을 선택합니다. 마지막 행을 모르면 fitRows [1::5]로 첫 행부터 다섯 행마다 선택합니다. fitRows source [3:6]은 원본 행 번호를 사용합니다.",
        "조건으로 피팅할 관측값을 선택합니다. fitWhere (x >= 0 and used == 1)에는 데이터 열, 상수, 실험 조건만 쓸 수 있습니다. fitRows와의 교집합을 사용하며 원본 순서대로 예측합니다. 응답마다 다른 조건을 지정할 수 있습니다.",
        '단일 표 예측에서는 t = mp.current를 사용하고 loss python 평가에서는 t = mp.table[1]로 첫 번째 표를 참조합니다. t.fit_mask["q"]는 평가에 참여하는 q를 표시하는 읽기 전용 불리언 배열입니다. 관련 없는 보조 표의 매핑은 비어 있습니다. score는 참여한 점만 표, 행, 응답 순서로 받습니다. CSUH-Sand의 score도 이 순서를 따릅니다.',
    ),
    "ru_RU": SelectionHelp(
        "range и detect задают область чтения tablefile. В table и tablefile для подгонки нужны точки, удовлетворяющие и fitRows, и fitWhere. Правила можно задать для каждого отклика.",
        'range "A1:B", "A1:B?" и "A:B" читают столбцы A и B со строки 1. "A5:" и "A5:?" определяют столбцы начиная с A5. "FitData" может быть именем таблицы Excel или статического диапазона.',
        'Задаёт конец динамического диапазона tablefile. По умолчанию detect block останавливается на первой строке, пустой во всех выбранных столбцах. detect last пропускает пустые строки и читает до последней непустой. detect column "A" останавливается на первой пустой ячейке в абсолютном столбце A листа.',
        "Выбирает наблюдения для подгонки по номеру строки. Строки данных нумеруются с 1 без заголовка, обе границы включены. fitRows [1:100:5] берёт строки 1, 6, 11…96. [-20:] берёт последние 20. Если последняя строка неизвестна, fitRows [1::5] берёт каждую пятую строку начиная с первой. fitRows source [3:6] использует исходные номера строк.",
        "Выбирает наблюдения для подгонки по условию. В fitWhere (x >= 0 and used == 1) допустимы только столбцы данных, константы и условия опыта. Берётся пересечение с fitRows, прогноз идёт в исходном порядке. Условия можно задать отдельно для каждого отклика.",
        'При прогнозе для одной таблицы используйте t = mp.current. В loss python первая таблица доступна как t = mp.table[1]. t.fit_mask["q"] — логический массив только для чтения, отмечающий учитываемые значения q. У непричастных вспомогательных таблиц словарь пуст. score получает только отобранные точки в порядке таблица, строка, отклик. В CSUH-Sand функция score учитывает этот порядок.',
    ),
}
