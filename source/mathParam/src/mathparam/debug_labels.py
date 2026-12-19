"""Labels for the Python model debugger. Identifiers and source remain verbatim."""
from string import Formatter

from .i18n import LANGUAGES


_KEYS = (
    "title", "step", "next", "continue", "stop", "previous", "more",
    "name", "scope", "type", "shape", "value", "index",
    "local", "module", "table", "inline", "line",
    "waiting", "paused", "running", "stopping", "finished", "offline", "error",
    "pick", "reading", "empty", "page",
)
_TEXT = {
    "zh_CN": (
        "Python 模型调试", "进入下一行", "单步跳过", "继续运行", "停止调试", "上一页", "下一页",
        "变量名", "作用域", "类型", "形状", "值", "索引",
        "局部", "模块", "表格", "内嵌源码", "第 {line} 行",
        "正在等待模型暂停…", "已暂停", "运行中…", "正在停止调试…", "调试结束",
        "请从模型编辑器启动调试。", "调试连接中断，请重新启动调试。",
        "选择数组或列表查看元素", "正在读取元素…", "没有元素", "第 {page}/{pages} 页 · 共 {total} 个元素",
    ),
    "zh_TW": (
        "Python 模型偵錯", "逐步執行", "逐步執行程序", "繼續執行", "停止偵錯", "上一頁", "下一頁",
        "變數名稱", "範圍", "型別", "形狀", "值", "索引",
        "區域", "模組", "表格", "內嵌原始碼", "第 {line} 行",
        "正在等候模型暫停…", "已暫停", "執行中…", "正在停止偵錯…", "偵錯結束",
        "請從模型編輯器啟動偵錯。", "偵錯連線中斷，請重新啟動偵錯。",
        "選取陣列或串列以檢視元素", "正在讀取元素…", "沒有元素", "第 {page}/{pages} 頁 · 共 {total} 個元素",
    ),
    "en_US": (
        "Python model debugger", "Step into", "Step over", "Continue", "Stop debugging", "Previous", "Next",
        "Variable", "Scope", "Type", "Shape", "Value", "Index",
        "Local", "Module", "Table", "Inline code", "Line {line}",
        "Waiting for the model to pause…", "Paused", "Running…", "Stopping…", "Debugging finished",
        "Start debugging from the model editor.", "Debugger disconnected. Restart debugging.",
        "Select an array or list to inspect elements", "Loading elements…", "No elements",
        "Page {page}/{pages} · {total} elements",
    ),
    "ja_JP": (
        "Python モデルのデバッグ", "ステップイン", "ステップオーバー", "続行", "デバッグ停止", "前へ", "次へ",
        "変数名", "スコープ", "型", "形状", "値", "添字",
        "ローカル", "モジュール", "テーブル", "埋め込みコード", "{line} 行目",
        "モデルの一時停止を待機中…", "一時停止中", "実行中…", "停止中…", "デバッグ終了",
        "モデルエディターからデバッグを開始してください。", "接続が切れました。デバッグを再開してください。",
        "配列またはリストを選択して要素を表示", "要素を読み込み中…", "要素なし",
        "{page}/{pages} ページ · 全 {total} 要素",
    ),
    "es_ES": (
        "Depurador de modelos Python", "Entrar", "Paso por encima", "Continuar", "Detener", "Anterior", "Siguiente",
        "Variable", "Ámbito", "Tipo", "Forma", "Valor", "Índice",
        "Local", "Módulo", "Tabla", "Código integrado", "Línea {line}",
        "Esperando la pausa del modelo…", "En pausa", "En ejecución…", "Deteniendo…", "Depuración finalizada",
        "Inicie la depuración desde el editor de modelos.", "Se perdió la conexión. Reinicie la depuración.",
        "Elija una matriz o lista para ver los elementos", "Cargando elementos…", "Sin elementos",
        "Página {page}/{pages} · {total} elementos",
    ),
    "de_DE": (
        "Python-Modelldebugger", "Einzelschritt", "Überspringen", "Fortsetzen", "Beenden", "Zurück", "Weiter",
        "Variable", "Bereich", "Typ", "Form", "Wert", "Index",
        "Lokal", "Modul", "Tabelle", "Eingebetteter Code", "Zeile {line}",
        "Warten auf Modellpause…", "Angehalten", "Läuft…", "Wird beendet…", "Debugging beendet",
        "Starten Sie das Debugging im Modelleditor.", "Verbindung getrennt. Starten Sie das Debugging erneut.",
        "Array oder Liste zur Ansicht der Elemente auswählen", "Elemente werden geladen…", "Keine Elemente",
        "Seite {page}/{pages} · {total} Elemente",
    ),
    "fr_FR": (
        "Débogueur de modèles Python", "Pas détaillé", "Pas principal", "Continuer", "Arrêter", "Précédente", "Suivante",
        "Variable", "Portée", "Type", "Forme", "Valeur", "Indice",
        "Locale", "Module", "Table", "Code intégré", "Ligne {line}",
        "En attente de la pause du modèle…", "En pause", "Exécution…", "Arrêt…", "Débogage terminé",
        "Lancez le débogage depuis l’éditeur de modèles.", "Connexion interrompue. Relancez le débogage.",
        "Sélectionnez un tableau ou une liste pour voir les éléments", "Chargement des éléments…", "Aucun élément",
        "Page {page}/{pages} · {total} éléments",
    ),
    "pt_BR": (
        "Depurador de modelos Python", "Entrar", "Passar por cima", "Continuar", "Parar", "Anterior", "Próxima",
        "Variável", "Escopo", "Tipo", "Forma", "Valor", "Índice",
        "Local", "Módulo", "Tabela", "Código embutido", "Linha {line}",
        "Aguardando a pausa do modelo…", "Em pausa", "Executando…", "Parando…", "Depuração concluída",
        "Inicie a depuração no editor de modelos.", "Conexão perdida. Reinicie a depuração.",
        "Selecione uma matriz ou lista para ver os elementos", "Carregando elementos…", "Nenhum elemento",
        "Página {page}/{pages} · {total} elementos",
    ),
    "ko_KR": (
        "Python 모델 디버거", "한 단계씩 실행", "프로시저 단위 실행", "계속", "디버깅 중지", "이전", "다음",
        "변수 이름", "범위", "형식", "모양", "값", "인덱스",
        "지역", "모듈", "테이블", "인라인 코드", "{line}행",
        "모델 일시 중지 대기 중…", "일시 중지됨", "실행 중…", "중지 중…", "디버깅 종료",
        "모델 편집기에서 디버깅을 시작하세요.", "연결이 끊어졌습니다. 디버깅을 다시 시작하세요.",
        "배열이나 목록을 선택하여 요소 보기", "요소를 읽는 중…", "요소 없음", "{page}/{pages}페이지 · 총 {total}개 요소",
    ),
    "ru_RU": (
        "Отладчик моделей Python", "Шаг с заходом", "Шаг с обходом", "Продолжить", "Остановить", "Назад", "Далее",
        "Переменная", "Область", "Тип", "Размеры", "Значение", "Индекс",
        "Локальная", "Модуль", "Таблица", "Встроенный код", "Строка {line}",
        "Ожидание паузы модели…", "Пауза", "Выполняется…", "Остановка…", "Отладка завершена",
        "Запустите отладку в редакторе моделей.", "Соединение прервано. Перезапустите отладку.",
        "Выберите массив или список для просмотра элементов", "Загрузка элементов…", "Нет элементов",
        "Страница {page}/{pages} · Всего элементов {total}",
    ),
}
_BREAKPOINTS = {
    "zh_CN": ("待赋值", "单击行号或按 F9 切换断点", "清除断点", "请在可执行的代码行设置断点", "命中断点"),
    "zh_TW": ("待賦值", "按一下行號或按 F9 切換中斷點", "清除中斷點", "請在可執行程式行設定中斷點", "到達中斷點"),
    "en_US": ("Not yet assigned", "Click a line number or press F9", "Clear breakpoints", "Choose an executable line", "Breakpoint hit"),
    "ja_JP": ("代入前", "行番号のクリックまたは F9 で切替", "すべて解除", "実行可能な行を選択してください", "ブレークポイント"),
    "es_ES": ("Sin asignar", "Pulse un número de línea o F9", "Quitar puntos", "Elija una línea ejecutable", "Punto de parada"),
    "de_DE": ("Noch nicht belegt", "Zeilennummer anklicken oder F9 drücken", "Punkte löschen", "Ausführbare Zeile wählen", "Haltepunkt erreicht"),
    "fr_FR": ("Pas encore affectée", "Cliquez sur un numéro de ligne ou F9", "Effacer les arrêts", "Choisissez une ligne exécutable", "Point d’arrêt atteint"),
    "pt_BR": ("Sem atribuição", "Clique no número da linha ou pressione F9", "Limpar pontos", "Escolha uma linha executável", "Ponto de parada"),
    "ko_KR": ("할당 전", "줄 번호 클릭 또는 F9로 중단점 전환", "중단점 지우기", "실행 가능한 줄을 선택하세요", "중단점 도달"),
    "ru_RU": ("Не присвоено", "Щёлкните по номеру строки или нажмите F9", "Снять точки", "Выберите исполняемую строку", "Точка останова"),
}
_KEYS += ("unassigned", "break_hint", "clear_breaks", "no_code", "break_hit")
_TEXT = {lang: messages + _BREAKPOINTS[lang] for lang, messages in _TEXT.items()}
_CONDITIONS = {
    "zh_CN": ("左击或 F9 切换断点，右击设条件", "断点条件", "保存", "取消",
              "留空恢复普通断点", "条件无效，请检查表达式", "变量尚无值或名称有误", "请使用可比较的标量", "条件运算出错"),
    "zh_TW": ("左鍵或 F9 切換中斷點，右鍵設條件", "中斷條件", "儲存", "取消",
              "留空還原一般中斷點", "請檢查條件運算式", "變數尚無值或名稱有誤", "請使用可比較的純量", "條件運算錯誤"),
    "en_US": ("Click or F9 to toggle · Right-click for a condition", "Condition", "Save", "Cancel",
              "Blank for a plain breakpoint", "Invalid condition", "Name unknown or not set yet", "Use comparable scalars", "Condition arithmetic error"),
    "ja_JP": ("クリックまたは F9 で切替、右クリックで条件設定", "停止条件", "保存", "取消",
              "空欄で通常の停止点に戻す", "条件式を確認してください", "名前が未定義です", "比較可能なスカラーを指定してください", "条件の計算エラー"),
    "es_ES": ("Clic o F9 para alternar · Clic derecho para condición", "Condición", "Guardar", "Cancelar",
              "Vacío para una parada normal", "Condición no válida", "Nombre sin definir", "Use escalares comparables", "Error de cálculo en la condición"),
    "de_DE": ("Klick oder F9 zum Umschalten · Rechtsklick für Bedingung", "Bedingung", "Speichern", "Abbrechen",
              "Leer für normalen Halt", "Ungültige Bedingung", "Name noch nicht definiert", "Vergleichbare Skalare verwenden", "Rechenfehler in der Bedingung"),
    "fr_FR": ("Clic ou F9 pour basculer · Clic droit pour la condition", "Condition", "Enregistrer", "Annuler",
              "Vide pour un arrêt simple", "Condition incorrecte", "Nom non défini", "Utilisez des scalaires comparables", "Erreur de calcul dans la condition"),
    "pt_BR": ("Clique ou F9 para alternar · Botão direito para condição", "Condição", "Salvar", "Cancelar",
              "Vazio para parada simples", "Condição inválida", "Nome não definido", "Use escalares comparáveis", "Erro de cálculo na condição"),
    "ko_KR": ("클릭 또는 F9로 전환 · 오른쪽 클릭으로 조건 설정", "중단 조건", "저장", "취소",
              "비우면 일반 중단점으로 복원", "조건식을 확인하세요", "이름이 정의되지 않았습니다", "비교 가능한 스칼라를 사용하세요", "조건 연산 오류"),
    "ru_RU": ("Щелчок или F9 для переключения · Правая кнопка для условия", "Условие", "Сохранить", "Отмена",
              "Пусто для обычной точки", "Проверьте условие", "Имя не определено", "Нужны сравнимые скаляры", "Ошибка вычисления условия"),
}
_KEYS += ("right_hint", "condition", "save", "cancel", "blank", "invalid", "unknown", "value_error", "arithmetic")
_TEXT = {lang: messages + _CONDITIONS[lang] for lang, messages in _TEXT.items()}
_NAVIGATION = {
    "zh_CN": "F12 或 Ctrl+点击：转到定义　·　Alt+Left：返回\n点击左侧三角或按 Ctrl+[ 折叠函数块，Ctrl+] 展开",
    "zh_TW": "F12 或 Ctrl+點擊：跳至定義　·　Alt+Left：返回\n點擊左側三角或按 Ctrl+[ 摺疊函式，Ctrl+] 展開",
    "en_US": "F12 or Ctrl+click: go to definition · Alt+Left: back\nClick the gutter triangle or press Ctrl+[ to fold a function; Ctrl+] expands",
    "ja_JP": "F12 または Ctrl+クリック：定義へ移動 · Alt+Left：戻る\n左の三角をクリック、または Ctrl+[ で関数を折りたたみ、Ctrl+] で展開",
    "es_ES": "F12 o Ctrl+clic: ir a la definición · Alt+Left: volver\nPulse el triángulo del margen o Ctrl+[ para plegar una función; Ctrl+] despliega",
    "de_DE": "F12 oder Strg+Klick: zur Definition · Alt+Left: zurück\nDreieck am Rand anklicken oder Strg+[ zum Einklappen; Strg+] klappt aus",
    "fr_FR": "F12 ou Ctrl+clic : aller à la définition · Alt+Left : revenir\nCliquez le triangle de marge ou Ctrl+[ pour replier une fonction ; Ctrl+] déplie",
    "pt_BR": "F12 ou Ctrl+clique: ir à definição · Alt+Left: voltar\nClique no triângulo da margem ou Ctrl+[ para recolher uma função; Ctrl+] expande",
    "ko_KR": "F12 또는 Ctrl+클릭: 정의로 이동 · Alt+Left: 뒤로\n왼쪽 삼각형을 클릭하거나 Ctrl+[로 함수 블록을 접고 Ctrl+]로 펼칩니다",
    "ru_RU": "F12 или Ctrl+щелчок: перейти к определению · Alt+Left: назад\nЩёлкните треугольник на полях или нажмите Ctrl+[ для свёртки функции; Ctrl+] разворачивает",
}
_KEYS += ("source_tips",)
_TEXT = {lang: messages + (_NAVIGATION[lang],) for lang, messages in _TEXT.items()}
if _TEXT.keys() != LANGUAGES.keys():
    raise ValueError("debug locale registry mismatch")
_MESSAGES = {lang: dict(zip(_KEYS, values, strict=True)) for lang, values in _TEXT.items()}
_FIELDS = {"line": {"line"}, "page": {"page", "pages", "total"}}
for _lang, _messages in _MESSAGES.items():
    for _key, _text in _messages.items():
        _names = {name for _, name, _, _ in Formatter().parse(_text) if name}
        if not _text.strip() or _names != _FIELDS.get(_key, set()):
            raise ValueError(f"invalid debug message {_lang}.{_key}")


def label(lang, key, **params):
    """Render debugger labels without translating names supplied by the model."""
    if params.keys() != _FIELDS.get(key, set()):
        raise ValueError(f"invalid debug arguments {lang}.{key}")
    return _MESSAGES[lang][key].format(**params)
