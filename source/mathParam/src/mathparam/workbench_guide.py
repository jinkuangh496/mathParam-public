"""Localized editor, session and navigation section shared by both built-in guides."""
from .i18n import LANGUAGES, tr
from .keyword_help_fast_fit import FAST_FIT, FAST_REFINE, POLISH
from .keyword_help_selection import SELECTION
from .result_help_text import FIT_RESULTS, SAVE_OPTIONS

_TEXT = {
    "zh_CN": (
        "在空行打完 sensitivity、chart、predict 或 loss，用 ↑ ↓ 选带注释的模板，Tab 插入，Esc 取消。Ctrl+K 查语句，Ctrl+M 查函数。光标放在变量、路径或选项上按 F1。Ctrl+F1 打开可搜索和复制的中文手册。",
        "F9 执行当前行或所选声明。real 和 whole 使用显式初值，given 载入已知量。table 表头载入整列，数据行只载入当行。答案置顶，新增图自动定位。双击内存变量看元素，Alt+← 返回。估计值优先于初值。",
        "plotView 调整图形。saveResult、savePlot、saveTable 在正式运行完成后保存，检查和试算不写文件。"
        "默认保存到本地 base_dir 或当前 .mp 所在目录。"
        + SAVE_OPTIONS["zh_CN"]
        + "F9 使用已有结果。copyPlot 仅在桌面端按 F9 时复制，运行不改剪贴板。",
        "在结果表按题和原表切换。Excel 按用途分工作表。重绘时用原表观测值画散点，用完整预测轨迹画线。“保存本次结果”和 saveResult 导出的 Excel、Word 包含所选范围内已生成的全部图形，不会额外运行分析。",
        "F12 或 Ctrl+单击转到定义，Alt+← 返回。Ctrl+[ 折叠或展开。右击来源路径定位 .py 文件。排版保留内嵌 Python。显式 import 的同级模块随入口一同核对，只调试已审阅的可信源码。",
        "在报告下拉框按题名或时间回看本次会话。退出前从“结果”菜单保存所有结果，直接生成含代码、数据和图形的 DOCX。报告内的临时编辑不修改原始计算记录。",
    ),
    "en_US": (
        "Type sensitivity, chart, predict or loss on a new line. Use ↑ ↓ to choose a commented template, Tab to insert or Esc to cancel. Ctrl+K lists statements and Ctrl+M functions. F1 explains the current name, path or option. Ctrl+F1 opens the searchable Chinese manual.",
        "F9 runs the line or selected declarations. real and whole use explicit starts. given stores known values. A table header loads columns, a data row loads only its cells. Answers appear first. New plots receive focus. Double-click a variable for elements, Alt+← to return. Estimates take precedence.",
        "Use plotView to adjust the plot. saveResult, savePlot and saveTable save after a run finishes. Checks and trials write no files. "
        "The default folder is the local base_dir or the folder of the current .mp file. "
        + SAVE_OPTIONS["en_US"]
        + " F9 uses existing results. Only desktop F9 activates copyPlot. Running leaves the clipboard unchanged.",
        "Switch between questions and source tables in the results. Excel groups worksheets by purpose. Plot observations as points and the full predicted trajectory as a line. Save Current Results and saveResult include all plots already generated within the selected scope in Excel and Word. Saving starts no additional analyses.",
        "F12 or Ctrl+click opens a definition. Alt+← goes back. Ctrl+[ folds code. Right-click a .py path to reveal it. Formatting preserves embedded Python. Explicit sibling imports are checked together with the entry. Debug only trusted code.",
        "Find this session’s reports by title or time. Save all results from the Results menu before closing to create a DOCX with code, data and figures. Temporary report edits leave the calculation record intact.",
    ),
    "zh_TW": (
        "在空行輸入 sensitivity、chart、predict 或 loss。用 ↑ ↓ 選有註解的範本，Tab 插入，Esc 取消。Ctrl+K 查語句，Ctrl+M 查函式。F1 解釋游標處的名稱、路徑或選項。Ctrl+F1 開啟簡體中文手冊。",
        "F9 執行當前行或選定宣告。real 和 whole 使用明確初值，given 載入已知量。table 表頭載入整欄，資料列只載入該列。答案置頂，新圖自動定位。雙擊變數看元素，Alt+← 返回。估計值優先。",
        "plotView 調整圖形。saveResult、savePlot、saveTable 在正式執行完成後儲存，檢查和試算不寫入檔案。"
        "預設儲存至本機 base_dir 或目前 .mp 所在的資料夾。"
        + SAVE_OPTIONS["zh_TW"]
        + "F9 使用既有結果。copyPlot 僅在桌面版按 F9 時複製，執行不變更剪貼簿。",
        "在結果表依題目和原始表格切換。Excel 依用途分工作表。重繪時用原始觀測值畫散佈點，用完整預測軌跡畫線。「儲存本次結果」和 saveResult 匯出的 Excel、Word 包含所選範圍內已產生的所有圖形，儲存時不會另行執行分析。",
        "F12 或 Ctrl+按一下移至定義，Alt+← 返回。Ctrl+[ 摺疊程式碼。右鍵定位 .py 檔。排版保留內嵌 Python。同層顯式匯入的模組一併核對，僅偵錯可信程式。",
        "依題名或時間查閱本次報告。關閉前在結果選單儲存所有結果，產生含程式碼、資料與圖形的 DOCX。報告中的暫時編輯不影響原始計算。",
    ),
    "ja_JP": (
        "行頭に sensitivity、chart、predict または loss と入力。↑ ↓ でコメント付きテンプレートを選び、Tab で挿入、Esc で取消。Ctrl+K で文、Ctrl+M で関数を表示。F1 はカーソル位置の説明、Ctrl+F1 は中国語の手引きです。",
        "F9 で行または選択した宣言を実行。real と whole は指定初期値、given は既知量を使います。table の見出しは列全体、データ行はその行だけを読み込みます。答えは先頭、新しい図に移動。変数をダブルクリックで要素を表示し Alt+← で戻ります。推定値が優先です。",
        "plotView でグラフを調整します。saveResult、savePlot、saveTable は本実行の完了後に保存します。チェックや試算では書き込みません。"
        "既定の保存先はローカルの base_dir または現在の .mp ファイルと同じフォルダーです。"
        + SAVE_OPTIONS["ja_JP"]
        + "F9 は既存の結果を使用します。copyPlot はデスクトップ版の F9 専用で、実行時にクリップボードは変わりません。",
        "結果表では問題と元の表を切り替えられます。Excel のシートは用途別です。観測値を点で、予測軌跡全体を線で描きます。今回の結果を保存する場合も saveResult を使う場合も、Excel と Word には対象範囲内で作成済みのすべてのグラフが入ります。保存時に追加の解析は行いません。",
        "F12 または Ctrl+クリックで定義へ移動、Alt+← で戻り、Ctrl+[ で折りたたみます。右クリックで .py の場所を表示。整形しても埋め込み Python を保持します。明示した同じフォルダーのモジュールも確認し、信頼できるコードだけをデバッグしてください。",
        "今回のレポートを題名や時刻で検索できます。終了前に結果メニューですべてを DOCX に保存します。コード、データ、図を含み、一時的な編集は元の記録に影響しません。",
    ),
    "es_ES": (
        "Escriba sensitivity, chart, predict o loss al principio de una línea. ↑ ↓ elige una plantilla comentada, Tab inserta y Esc cancela. Ctrl+K muestra sentencias y Ctrl+M funciones. F1 explica el texto del cursor, Ctrl+F1 abre el manual chino.",
        "F9 ejecuta la línea o declaración. real y whole usan valores iniciales explícitos. given carga constantes. El encabezado table carga columnas y la fila solo sus celdas. La respuesta va al inicio y se enfoca el nuevo gráfico. Doble clic para ver elementos, Alt+← para volver. Prevalece la estimación.",
        "plotView ajusta el gráfico. saveResult, savePlot y saveTable guardan al terminar la ejecución. Las comprobaciones y pruebas no escriben archivos. "
        "Por defecto se usa el directorio local base_dir o la carpeta del .mp actual. "
        + SAVE_OPTIONS["es_ES"]
        + " F9 usa resultados existentes. Solo F9 en el escritorio activa copyPlot. La ejecución no cambia el portapapeles.",
        "En los resultados, cambie de pregunta y de tabla de origen. Excel separa las hojas por finalidad. Represente las observaciones con puntos y la trayectoria predicha completa con una línea. Al guardar el resultado actual desde el menú o con saveResult, Excel y Word incluyen todos los gráficos ya generados en el ámbito elegido. Guardar no inicia más análisis.",
        "F12 o Ctrl+clic va a la definición. Alt+← vuelve y Ctrl+[ pliega. Clic derecho para localizar el .py. Se conserva el Python integrado al dar formato. Revise también las importaciones locales explícitas. Depure solo código de confianza.",
        "Busque por título u hora. Antes de cerrar, guarde todos los resultados desde el menú de resultados en un DOCX con código, datos y gráficos. La edición temporal conserva el cálculo original.",
    ),
    "de_DE": (
        "Am Zeilenanfang sensitivity, chart, predict oder loss eingeben. ↑ ↓ wählt die kommentierte Vorlage, Tab fügt ein, Esc bricht ab. Ctrl+K zeigt Anweisungen, Ctrl+M Funktionen. F1 erklärt die Cursorposition, Ctrl+F1 öffnet das chinesische Handbuch.",
        "F9 führt die Zeile oder Auswahl aus. real und whole nutzen explizite Startwerte, given Konstanten. Der table-Kopf lädt Spalten, eine Zeile nur ihre Zellen. Antworten stehen oben, neue Diagramme werden angezeigt. Doppelklick zeigt Elemente, Alt+← geht zurück. Schätzwerte haben Vorrang.",
        "plotView passt das Diagramm an. saveResult, savePlot und saveTable speichern nach Abschluss des Laufs. Prüfungen und Probeläufe schreiben keine Dateien. "
        "Standardziel ist das lokale Verzeichnis base_dir oder der Ordner der aktuellen .mp-Datei. "
        + SAVE_OPTIONS["de_DE"]
        + " F9 verwendet vorhandene Ergebnisse. Nur F9 in der Desktop-App löst copyPlot aus. Der Lauf ändert die Zwischenablage nicht.",
        "Wechseln Sie in der Ergebnistabelle zwischen Aufgaben und Ausgangstabellen. Excel ordnet die Blätter nach Zweck. Zeichnen Sie Messwerte als Punkte und den gesamten Vorhersageverlauf als Linie. Beim Speichern des aktuellen Ergebnisses über das Menü oder mit saveResult enthalten Excel und Word alle im gewählten Umfang bereits erstellten Diagramme. Es starten keine weiteren Analysen.",
        "F12 oder Ctrl+Klick zur Definition, Alt+← zurück, Ctrl+[ zum Falten. Rechtsklick zeigt die .py-Datei im Ordner. Formatieren erhält eingebettetes Python. Explizite lokale Importe werden mitgeprüft. Nur vertrauenswürdigen Code debuggen.",
        "Nach Titel oder Zeit suchen. Vor dem Schließen alle Ergebnisse mit Code, Daten und Grafiken im Ergebnismenü als DOCX speichern. Temporäre Änderungen lassen die Berechnung unverändert.",
    ),
    "fr_FR": (
        "Saisissez sensitivity, chart, predict ou loss en début de ligne. ↑ ↓ choisit un modèle commenté, Tab insère et Esc annule. Ctrl+K affiche les instructions et Ctrl+M les fonctions. F1 explique la position du curseur, Ctrl+F1 ouvre le manuel chinois.",
        "F9 exécute la ligne ou la déclaration. real et whole prennent la valeur initiale spécifiée, given les constantes. L’en-tête table charge les colonnes et une ligne ses seules cellules. La réponse apparaît en haut et le nouveau graphique est sélectionné. Double-clic pour le détail, Alt+← pour revenir. L’estimation prime.",
        "plotView ajuste le graphique. saveResult, savePlot et saveTable enregistrent en fin de calcul. Les vérifications et essais ne créent aucun fichier. "
        "Par défaut, le dossier est le répertoire local base_dir ou celui du .mp actuel. "
        + SAVE_OPTIONS["fr_FR"]
        + " F9 utilise les résultats existants. Seule la touche F9 de l’application de bureau active copyPlot. Le calcul ne modifie pas le presse-papiers.",
        "Dans les résultats, changez de question et de tableau source. Excel sépare les feuilles par usage. Tracez les observations en points et la trajectoire prédite complète en ligne. En enregistrant le résultat actuel depuis le menu ou avec saveResult, vous obtenez dans Excel et Word tous les graphiques déjà créés pour la sélection. Aucune analyse supplémentaire ne démarre.",
        "F12 ou Ctrl+clic pour la définition, Alt+← pour revenir et Ctrl+[ pour replier. Clic droit pour localiser le .py. Le formatage conserve le Python intégré. Vérifiez les imports locaux explicites et ne déboguez que du code fiable.",
        "Recherchez par titre ou heure. Avant de fermer, enregistrez tous les résultats en DOCX dans le menu des résultats, avec code, données et figures. Les modifications provisoires ne changent pas le calcul.",
    ),
    "pt_BR": (
        "Digite sensitivity, chart, predict ou loss no início da linha. ↑ ↓ escolhe o modelo comentado, Tab insere e Esc cancela. Ctrl+K lista instruções e Ctrl+M funções. F1 explica o termo sob o cursor e Ctrl+F1 abre o manual em chinês.",
        "F9 executa a linha ou as declarações. real e whole usam valores iniciais explícitos e given usa constantes. O cabeçalho table carrega colunas e a linha apenas suas células. A resposta vem no topo e o novo gráfico ganha foco. Clique duas vezes para ver elementos e use Alt+← para voltar. A estimativa tem prioridade.",
        "plotView ajusta o gráfico. saveResult, savePlot e saveTable salvam ao fim da execução. Verificações e testes não gravam arquivos. "
        "Por padrão, usa-se o diretório local base_dir ou a pasta do .mp atual. "
        + SAVE_OPTIONS["pt_BR"]
        + " F9 usa os resultados existentes. Apenas F9 no aplicativo para desktop ativa copyPlot. A execução não altera a área de transferência.",
        "Nos resultados, alterne entre questões e tabelas de origem. O Excel separa as planilhas por finalidade. Represente as observações com pontos e a trajetória prevista completa com uma linha. Ao salvar o resultado atual pelo menu ou com saveResult, os arquivos do Excel e do Word incluem todos os gráficos já gerados no escopo escolhido. Salvar não inicia outras análises.",
        "F12 ou Ctrl+clique vai à definição. Alt+← volta e Ctrl+[ recolhe o código. Botão direito localiza o .py. A formatação preserva o Python embutido. Confira também as importações locais explícitas. Depure só código confiável.",
        "Pesquise pelo título ou pela hora. Antes de fechar, salve tudo em DOCX no menu de resultados, incluindo código, dados e gráficos. Edições provisórias não mudam o cálculo original.",
    ),
    "ko_KR": (
        "줄 시작에 sensitivity, chart, predict 또는 loss를 입력합니다. ↑ ↓로 주석 포함 서식을 고르고 Tab으로 삽입하거나 Esc로 취소합니다. Ctrl+K는 구문, Ctrl+M은 함수 목록입니다. F1은 커서 위치의 설명, Ctrl+F1은 중국어 설명서입니다.",
        "F9로 현재 줄이나 선언을 실행합니다. real과 whole은 지정한 초깃값을, given은 상수를 사용합니다. table 머리글은 전체 열을, 행은 해당 셀만 불러옵니다. 결과가 맨 위에 표시되고 새 그래프로 이동합니다. 변수를 두 번 눌러 요소를 보고 Alt+←로 돌아갑니다. 추정값이 우선입니다.",
        "plotView로 그래프를 조정합니다. saveResult, savePlot, saveTable은 정식 실행이 끝나면 저장합니다. 검사와 시험 계산에서는 파일을 쓰지 않습니다. "
        "기본 저장 위치는 로컬 base_dir 또는 현재 .mp 파일이 있는 폴더입니다. "
        + SAVE_OPTIONS["ko_KR"]
        + " F9는 기존 결과를 사용합니다. copyPlot은 데스크톱 앱에서 F9를 눌러야 복사하며 실행해도 클립보드는 바뀌지 않습니다.",
        "결과 표에서 문제와 원본 표를 전환합니다. Excel은 용도별로 시트를 나눕니다. 관측값은 점으로, 전체 예측 궤적은 선으로 그리세요. 메뉴에서 이번 결과를 저장하거나 saveResult를 사용하면 선택한 범위에서 이미 생성된 모든 그래프가 Excel과 Word에 포함됩니다. 저장할 때 추가 분석을 실행하지 않습니다.",
        "F12 또는 Ctrl+클릭으로 정의 이동, Alt+←로 복귀, Ctrl+[로 접습니다. 우클릭으로 .py 파일 위치를 엽니다. 서식 적용 시 내장 Python 코드는 보존됩니다. 명시적으로 가져온 같은 폴더의 모듈도 검토하고 신뢰하는 코드만 디버그하세요.",
        "제목이나 시간으로 보고서를 찾습니다. 닫기 전에 결과 메뉴에서 코드, 데이터 및 그래프를 포함한 전체 결과를 DOCX로 저장하세요. 임시 보고서 편집은 원래 계산을 바꾸지 않습니다.",
    ),
    "ru_RU": (
        "В начале строки введите sensitivity, chart, predict или loss. ↑ ↓ выбирает шаблон с комментариями, Tab вставляет, Esc отменяет. Ctrl+K показывает инструкции, Ctrl+M функции. F1 поясняет слово у курсора, Ctrl+F1 открывает китайское руководство.",
        "F9 выполняет строку или объявления. real и whole используют заданные начальные значения, given задаёт константы. Заголовок table загружает столбцы, строка только свои ячейки. Ответ выводится сверху, новый график становится активным. Двойной щелчок открывает элементы, Alt+← возвращает. Оценка имеет приоритет.",
        "plotView настраивает график. saveResult, savePlot и saveTable сохраняют файлы после завершения расчёта. Проверка и пробный расчёт ничего не записывают. "
        "По умолчанию используется локальный каталог base_dir или папка текущего файла .mp. "
        + SAVE_OPTIONS["ru_RU"]
        + " F9 использует готовые результаты. Только F9 в настольном приложении выполняет copyPlot. Расчёт не меняет буфер обмена.",
        "В результатах переключайтесь между задачами и исходными таблицами. Листы Excel разделены по назначению. Отметьте наблюдения точками, а полную траекторию прогноза проведите линией. При сохранении текущего результата через меню или с помощью saveResult в Excel и Word попадут все уже построенные графики в выбранном диапазоне. Сохранение не запускает дополнительные анализы.",
        "F12 или Ctrl+щелчок открывает определение, Alt+← возвращает, Ctrl+[ сворачивает код. Правый щелчок показывает файл .py в папке. Форматирование сохраняет встроенный Python. Проверяйте явные локальные импорты и отлаживайте только доверенный код.",
        "Ищите отчёты по заголовку или времени. До закрытия сохраните результаты через меню результатов в DOCX с кодом, данными и графиками. Временные правки не изменяют исходный расчёт.",
    ),
}
if set(_TEXT) != set(LANGUAGES) or not all(len(items) == 6 for items in _TEXT.values()):
    raise ValueError("workflow languages")


def guide(lang):
    heading = tr(lang, "settings")+" → "+tr(lang,"language")+"     "+tr(lang,"help")+" → "+tr(lang,"switch_examples")
    hints = tr(lang,"settings")+" → "+tr(lang,"hint_settings")+"    ·    "+tr(lang,"hint_explain")
    return "\n".join(("**"+heading+"**", "• "+hints,
                      "• "+tr(lang,"file")+" → "+tr(lang,"open_script_folder"),
                      "• "+tr(lang,"result_table")+"    "+tr(lang,"result_table_page"),
                      "• "+SELECTION[lang].short,
                      "• tune polish = on  ·  tune polish = off    "+POLISH[lang].summary,
                      "• tune fast_fit = 5    "+FAST_FIT[lang].quick,
                      "• tune fast_refine = population  ·  tune fast_refine = hybrid    "+FAST_REFINE[lang].quick,
                      "• "+POLISH[lang].detail,
                      "  F4 → F5    ·    CLI --check → --run    ·    SDK sdk.check → sdk.run",
                      "• "+FIT_RESULTS[lang],
                      "• "+tr(lang,"parts_title")+"   PySR · AI Feynman · MP Python    "+tr(lang,"parts_tip"),
                      "• "+tr(lang,"analysis_title")+"  ·  "+tr(lang,"analysis_edit_help")+" "+tr(lang,"analysis_restore_help"), *("• "+item for item in _TEXT[lang]),
                      "Ctrl+Shift+V    "+tr(lang,"memory"), tr(lang,"outputs_menu")+" → "+tr(lang,"save_all"),
                      "using mpde    ·    "+tr(lang,"method_adaptive"),
                      "• "+tr(lang, "curve_help")))
