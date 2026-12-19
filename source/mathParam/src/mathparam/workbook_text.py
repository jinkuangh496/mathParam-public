"""Localized workbook captions and instructions for the editor, form and F1 guide."""
from .i18n import LANGUAGES, tr

_KEYS = "title sheet measured predicted errors compute open_book apply apply_current insert fill reset done conflict unsaved needs invalid".split()
_ROWS = {
    "zh_CN": "题目工作簿|工作表|观测值工作簿|预测值工作簿|误差工作簿|计算|查看题目工作簿|写回原变量列|写回当前观测列|插入空列|向下填充|重置参数|已写回当前题|脚本已更改，请重新打开工作簿|关闭将放弃未写回的修改和辅助公式。继续吗？|请先计算公式|检查单元格或参数",
    "en_US": "Question workbook|Sheet|Observations|Predictions|Errors|Calculate|View question workbook|Write original columns|Write observed columns|Insert column|Fill down|Reset parameters|Script updated|Script changed. Reopen the workbook.|Discard edits and temporary formulas?|Calculate formulas first|Check cell or parameter",
    "zh_TW": "題目活頁簿|工作表|觀測值活頁簿|預測值活頁簿|誤差活頁簿|計算|檢視題目活頁簿|寫回原變數欄|寫回目前觀測欄|插入空欄|向下填滿|重設參數|已寫回目前題目|指令碼已變更，請重開活頁簿|關閉將捨棄未寫回的修改和公式。繼續嗎？|請先計算公式|檢查儲存格或參數",
    "ja_JP": "問題ブック|シート|観測値|予測値|誤差|計算|問題ブックを表示|元の列を書き戻す|現在の観測列を書き戻す|列を挿入|下へコピー|初期化|反映しました|変更があります。開き直してください|未反映の編集と式を破棄しますか？|先に計算してください|セルとパラメーターを確認",
    "es_ES": "Libro del problema|Hoja|Observaciones|Predicciones|Errores|Calcular|Ver libro del problema|Escribir originales|Escribir observadas|Insertar columna|Rellenar abajo|Restablecer|Datos escritos|Vuelva a abrir el libro tras los cambios|¿Descartar cambios y fórmulas temporales?|Calcule primero|Revise celda o parámetro",
    "de_DE": "Arbeitsmappe|Blatt|Messwerte|Vorhersagen|Fehler|Berechnen|Aufgabenmappe öffnen|Originalspalten|Beobachtungsspalten|Spalte einfügen|Ausfüllen|Zurücksetzen|Daten übernommen|Skript geändert. Mappe neu öffnen.|Änderungen und Formeln verwerfen?|Zuerst berechnen|Zelle oder Parameter prüfen",
    "fr_FR": "Classeur du problème|Feuille|Observations|Prédictions|Erreurs|Calculer|Afficher le classeur|Colonnes initiales|Colonnes observées|Insérer colonne|Recopier|Réinitialiser|Données écrites|Script modifié. Rouvrez le classeur.|Abandonner les modifications et formules ?|Calculez les formules|Vérifiez la cellule ou le paramètre",
    "pt_BR": "Pasta do problema|Planilha|Observações|Previsões|Erros|Calcular|Ver pasta do problema|Gravar originais|Gravar observadas|Inserir coluna|Preencher|Redefinir|Dados gravados|Script alterado. Reabra a pasta.|Descartar edições e fórmulas?|Calcule primeiro|Verifique a célula ou o parâmetro",
    "ko_KR": "문제 통합 문서|시트|관측값|예측값|오차|계산|문제 통합 문서 보기|원래 열 쓰기|현재 관측 열 쓰기|열 삽입|아래로 채우기|초기화|반영 완료|스크립트가 변경되었습니다. 다시 여세요.|편집과 임시 수식을 버릴까요?|먼저 수식을 계산하세요|셀 또는 매개변수 확인",
    "ru_RU": "Книга задачи|Лист|Наблюдения|Прогнозы|Ошибки|Расчёт|Открыть книгу задачи|Исходные столбцы|Все наблюдения|Вставить столбец|Заполнить|Сбросить|Данные записаны|Скрипт изменён. Откройте книгу заново.|Отменить правки и формулы?|Сначала вычислите формулы|Проверьте ячейку или параметр",
}
_LABELS = {code:dict(zip(_KEYS, row.split("|"), strict=True)) for code,row in _ROWS.items()}
_GUIDE = {
    "zh_CN": "F8 打开当前题，按表名切换。F10 插入空题头。双击关键词后按 F1。\nA1 为表名，第 2、3 行为工况名和值，第 4 行为列名，第 5 行起为数据。mask=[[1,0]] 在第 2 行展开成两个单元格，仅传递数据。单层 [1,0] 仍按表号分配。\n观测页可编辑。单击单元格，在上方输入公式并回车。插入空列在当前列右侧添加辅助列。向下填充会覆盖本列下方的数据，按原始行号调整引用，$ 可固定行。Ctrl+F 查找，F3 继续，筛选可输入 >=2，Ctrl+C/X/V 复制、剪切、粘贴。\n计算会对所有表先计算辅助函数和公式，再用选定的参数试算一次。没有拟合记录时从初值开始。误差为预测减观测。未参与拟合的响应格留空。\n在当前题的 predict python 代码块内定义无参函数，返回与整张原表等长的一维数列。用 =PY(\"adjust\") 并向下填充。函数可用 mp.current.name 选择算法。仅授权并运行你信任的代码。\n按原始行号、英文逗号分隔。试算参数仅存于当前窗口。从数组或文件引用的数据请在来源处修改。主窗口可撤销写回。",
    "en_US": "F8 opens this question. F10 inserts a question. Double-click a term and press F1. Rows 1–4 show table, metadata names, values and columns. Edit observations from row 5. Fill down overwrites lower cells. PY calls a trusted zero-argument function returning one value per row. Errors are predicted minus observed. ",
    "zh_TW": "F8 開啟本題，F10 插入題頭。第 1 至 4 列為表名、條件名稱、值和欄名。從第 5 列編輯。填滿會覆寫下方內容。PY 呼叫可信的無參函式，逐列傳回數值。誤差為預測減觀測。",
    "ja_JP": "F8 で開き、F10 で問題を挿入。1～4 行は表名、条件名、値、列名です。5 行目から編集します。下へコピーは上書きします。PY は信頼できる引数なし関数から各行の値を取得します。誤差は予測値−観測値。",
    "es_ES": "F8 abre la hoja y F10 inserta una pregunta. Filas 1–4: tabla, condiciones, valores y columnas. Edite desde la fila 5. Rellenar sobrescribe. PY llama una función fiable sin argumentos con un valor por fila. Error = predicción − observación. ",
    "de_DE": "F8 öffnet die Mappe, F10 fügt eine Aufgabe ein. Zeilen 1–4 enthalten Tabelle, Bedingungen, Werte und Spaltennamen. Ab Zeile 5 bearbeiten. Ausfüllen überschreibt. PY ruft eine vertrauenswürdige Funktion ohne Argumente mit einem Wert je Zeile auf. Fehler = Prognose − Messwert. ",
    "fr_FR": "F8 ouvre le classeur, F10 insère une question. Lignes 1 à 4 pour le nom, les conditions, les valeurs et les colonnes. Modifiez dès la ligne 5. Recopier écrase les cellules. PY appelle une fonction fiable sans argument donnant une valeur par ligne. Erreur = prédiction − observation. ",
    "pt_BR": "F8 abre a pasta e F10 insere questão. Linhas 1–4 para tabela, condições, valores e colunas. Edite da linha 5 em diante. Preencher substitui valores. PY chama uma função confiável sem argumentos com um valor por linha. Erro = previsão − observação. ",
    "ko_KR": "F8은 통합 문서 열기, F10은 문제 삽입입니다. 1~4행은 표 이름, 조건, 값, 열 이름입니다. 5행부터 편집합니다. 채우기는 덮어씁니다. PY는 인수 없이 행별 값을 반환하는 신뢰할 수 있는 함수를 호출합니다. 오차는 예측값−관측값입니다. ",
    "ru_RU": "F8 открывает книгу, F10 вставляет задачу. В строках 1–4 имя, условия, значения и столбцы. Данные с 5-й строки. Заполнение заменяет значения. PY вызывает доверенную функцию без аргументов со значением для каждой строки. Ошибка = прогноз − наблюдение. ",
}
_WRITE = {
    "zh_CN": "写回原变量列只更新原数据列。写回当前观测列还会更新表头，保存辅助列的数值。在第 4 行输入新列名，有数据但未命名的列会自动命名为 aux1、aux2 等。空白列跳过。关闭后丢弃公式和未写回列，重开时重新读取脚本。",
    "en_US": "Write original columns to exclude helpers. Write observed columns to include their values and headers. Name helpers in row 4 or use automatic names such as aux1. Empty columns are skipped. Reopening reads the script without formulas or unsaved columns.",
    "zh_TW": "原欄模式只更新原資料欄。目前觀測欄模式也寫回輔助欄的數值與欄名。第 4 列可命名，未命名自動取 aux1 等，空欄略過。重開從指令碼讀取，公式及未寫回欄不保留。",
    "ja_JP": "元の列のみ、または補助列の値を含めて保存できます。4 行目に列名を入力します。空列は除外し、無名の列は aux1 等となります。再度開くとスクリプトを読み込み、式と未保存列は消えます。",
    "es_ES": "Las columnas originales excluyen las auxiliares. Las observadas incluyen sus valores. Escriba nombres en la fila 4 o use aux1. Se omiten columnas vacías. Al reabrir se lee el script sin fórmulas ni cambios pendientes.",
    "de_DE": "Originalspalten schließen Hilfswerte aus. Beobachtungsspalten enthalten auch Hilfswerte. Namen in Zeile 4 oder automatisch aux1. Leere Spalten entfallen. Beim Öffnen wird das Skript ohne Formeln und ungespeicherte Spalten gelesen.",
    "fr_FR": "Les colonnes observées incluent les valeurs auxiliaires. Saisir les noms en ligne 4 ou utiliser aux1. Les colonnes vides sont ignorées. La réouverture relit le script sans les formules ni les colonnes non enregistrées.",
    "pt_BR": "As colunas observadas incluem valores auxiliares. Dê nomes na linha 4 ou use aux1. Colunas vazias são ignoradas. Ao reabrir, o script é lido sem fórmulas ou colunas não gravadas.",
    "ko_KR": "원래 열만 쓰거나 보조 열의 값도 쓸 수 있습니다. 이름은 4행에 입력하며 없으면 aux1 등을 씁니다. 빈 열은 건너뜁니다. 다시 열 때는 스크립트를 읽고 수식 및 저장하지 않은 열은 유지하지 않습니다.",
    "ru_RU": "Наблюдения включают значения вспомогательных столбцов. Имена задаются в строке 4 или автоматически от aux1. Пустые столбцы пропускаются. При открытии читается скрипт без формул и несохранённых столбцов.",
}
assert set(_WRITE) == set(_ROWS) == set(_GUIDE) == set(LANGUAGES)


def message(lang,key):
    return _LABELS[lang][key] if key in _LABELS[lang] else tr(lang,key)


def guide(lang):
    return _GUIDE[lang].strip()+"\n"+_WRITE[lang]+ '\n\n=A5*$B$3   =AVERAGE(A5:A7)   =PARAM("p1")\n=IF(CONTAINS(TABLE_NAME,"K"),A5*2,A5)\n=PY("adjust")\n\nimport mp\ndef adjust():\n    x = mp.current["x"]\n    return x * mp.k if "K" in mp.current.name else x'
