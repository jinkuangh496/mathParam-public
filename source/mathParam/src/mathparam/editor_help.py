"""Shared explanations for F1, the quick guide and the detailed handbook."""

from typing import NamedTuple

from .keyword_help_advanced import HELP, METHODS, OPEN_FIT


class Guide(NamedTuple):
    bounds: str
    hint: str
    both: str
    result: str
    methods: str
    gestures: str
    keys: str


GUIDES = {
    "zh_CN": Guide(
        "real x,y in [-4,4] 给 x 和 y 各设一对硬边界，允许取端点。可行解必须同时满足 −4 ≤ x ≤ 4 和 −4 ≤ y ≤ 4。",
        "real x,y search [-4,4] 只给支持该设置的方法提供起始区间。单独写 search 时两个实数仍然无界，最终结果可以超过 4 或小于 −4。",
        "可以合写 real x in [-10,10] search [-4,4] start 6。search 的两端必须有限且落在 in 内。start 指定一个起点，必须符合 in，可以在 search 之外。不写 start 时，常规局部求解器会根据区间生成初值，本例为 0。",
        "分别把前两条声明放在同一个目标 minimize (x-7)^2 + (y+6)^2 前。默认局部方法都从 (0,0) 出发。用 in 得到 (4,−4)，目标值 13。用 search 得到 (7,−6)，目标值 0。F4 可核对实际边界与起点。",
        "scout 用 search 生成探测点，局部精修可离开探测区间。mpde 根据实际参数域和显式初值工作。de、annealing、direct_search 仍要求所有自由参数都有有限的上下界。",
        "Alt + 鼠标左键拖动可矩形选择。Alt + 单击可保留原光标并增加编辑位置，再次点击同一位置可移除。输入会同时写入各处，Esc 或普通单击结束多位置编辑。",
        "Ctrl + 滚轮缩放模型文字，Ctrl+0 恢复默认字号。Ctrl+F 查找，Ctrl+H 替换，F3 查找下一个，Shift+F3 查找上一个。"),
    "en_US": Guide(
        "real x,y in [-4,4] sets inclusive bounds for each variable. A feasible solution must satisfy both −4 ≤ x ≤ 4 and −4 ≤ y ≤ 4.",
        "real x,y search [-4,4] suggests a starting interval to methods that use it. With search alone both real parameters remain unbounded. The solution may lie outside the interval.",
        "In real x in [-10,10] search [-4,4] start 6, both finite search endpoints must lie within in. An explicit start must respect in but can lie outside search. Without start the standard local method would choose 0 here.",
        "Try minimize (x-7)^2 + (y+6)^2 with each of the first two declarations in turn. The default local method starts at (0,0) in both cases. With in it finds (4,−4) at cost 13. With search it finds (7,−6) at cost 0. Check the actual bounds and starting point with F4.",
        "scout uses search for probes and can refine beyond it. mpde uses actual domains and explicit starts. de, annealing and direct_search still need finite lower and upper bounds on every free parameter.",
        "Alt + drag selects a rectangle. Alt + click adds a caret or removes an existing one. Type at all positions together. Press Esc or click normally to leave this mode.",
        "Ctrl + wheel zooms the model text. Ctrl+0 resets its size. Ctrl+F finds, Ctrl+H replaces, F3 moves forward and Shift+F3 moves back."),
    "zh_TW": Guide(
        "real x,y in [-4,4] 對 x 與 y 各設一對硬邊界，包含端點。可行解必須同時滿足 −4 ≤ x ≤ 4 和 −4 ≤ y ≤ 4。",
        "real x,y search [-4,4] 只給支援此設定的方法提供起始區間。單獨寫 search 時兩個實數仍無界，解可以超出區間。",
        "可以合寫 real x in [-10,10] search [-4,4] start 6。search 的兩端須有限且落在 in 內。start 須符合 in，但可在 search 外。省略 start 時，一般局部方法在此例會選 0。",
        "分別將前兩個宣告放在 minimize (x-7)^2 + (y+6)^2 前。預設局部方法都從 (0,0) 出發。用 in 得 (4,−4)，目標值 13。用 search 得 (7,−6)，目標值 0。F4 可檢查邊界與起點。",
        "scout 用 search 產生探測點，局部精修可離開該區間。mpde 使用實際參數域與指定初值。de、annealing、direct_search 仍要求每個自由參數都有有限的上下界。",
        "Alt + 拖曳滑鼠左鍵可選取矩形。Alt + 按一下可增加或移除游標，同時輸入到多個位置。按 Esc 或直接按一下即可結束。",
        "Ctrl + 滾輪縮放模型文字，Ctrl+0 還原。Ctrl+F 尋找，Ctrl+H 取代，F3 下一個，Shift+F3 上一個。"),
    "ja_JP": Guide(
        "real x,y in [-4,4] は両端を含む上下限を個別に設定します。実行可能解は −4 ≤ x ≤ 4 と −4 ≤ y ≤ 4 を同時に満たします。",
        "real x,y search [-4,4] は対応手法の初期探索区間です。search だけでは両実数は無制限で、解が区間外になることがあります。",
        "real x in [-10,10] search [-4,4] start 6 では有限な search の両端を in 内に置きます。start は in 内なら search の外でも指定できます。省略時の通常の局所法の初期値はこの例では 0 です。",
        "最初の二つの宣言にそれぞれ minimize (x-7)^2 + (y+6)^2 を続けます。既定の局所法は両方とも (0,0) から開始し、in では (4,−4) で 13、search では (7,−6) で 0 になります。F4 で範囲と初期値を確認できます。",
        "scout は search で探索点を作り、局所改良ではその外にも進めます。mpde は実際の定義域と明示初期値を使います。de、annealing、direct_search ではすべての自由パラメーターに有限の上下限が必要です。",
        "Alt + 左ドラッグで矩形選択、Alt + クリックでカーソルを追加または削除し、複数位置に同時に入力できます。Esc または通常のクリックで解除します。",
        "Ctrl + ホイールで文字を拡大縮小し、Ctrl+0 で戻します。Ctrl+F で検索、Ctrl+H で置換、F3 で次、Shift+F3 で前に移動します。"),
    "es_ES": Guide(
        "real x,y in [-4,4] fija límites inclusivos por separado. Toda solución factible cumple −4 ≤ x ≤ 4 y −4 ≤ y ≤ 4.",
        "real x,y search [-4,4] propone un intervalo inicial para los métodos compatibles. Con solo search ambos parámetros reales quedan sin límites y la solución puede salir del intervalo.",
        "En real x in [-10,10] search [-4,4] start 6, ambos extremos de search deben ser finitos y respetar in. El punto start debe respetar in y puede quedar fuera de search. Sin start el método local habitual elegiría 0 aquí.",
        "Pruebe minimize (x-7)^2 + (y+6)^2 con cada declaración. El método local predeterminado comienza en (0,0). Con in obtiene (4,−4) y valor 13. Con search obtiene (7,−6) y valor 0. F4 muestra los límites y el inicio.",
        "scout usa search para el sondeo y puede refinar fuera. mpde usa los dominios reales y los inicios explícitos. de, annealing y direct_search siguen exigiendo límites inferiores y superiores finitos para cada parámetro libre.",
        "Alt + arrastrar selecciona un rectángulo. Alt + clic añade o quita un cursor. Escriba en varias posiciones a la vez. Esc o un clic normal termina este modo.",
        "Ctrl + rueda cambia el tamaño del texto y Ctrl+0 lo restablece. Ctrl+F busca, Ctrl+H reemplaza, F3 avanza y Shift+F3 retrocede."),
    "de_DE": Guide(
        "real x,y in [-4,4] setzt einschließlich der Endpunkte eigene Grenzen für beide Variablen. Zulässige Lösungen erfüllen −4 ≤ x ≤ 4 und −4 ≤ y ≤ 4.",
        "real x,y search [-4,4] gibt unterstützenden Verfahren ein Startintervall vor. Mit search allein bleiben beide reellen Parameter unbeschränkt und die Lösung darf außerhalb liegen.",
        "Bei real x in [-10,10] search [-4,4] start 6 müssen beide Grenzen von search endlich sein und in einhalten. start muss in einhalten, darf aber außerhalb von search liegen. Ohne start wählt das übliche lokale Verfahren hier 0.",
        "Beide Deklarationen mit minimize (x-7)^2 + (y+6)^2 getrennt testen. Das lokale Standardverfahren beginnt bei (0,0). Mit in ergibt sich (4,−4) mit Wert 13, mit search (7,−6) mit Wert 0. F4 zeigt Grenzen und Startwerte.",
        "scout verwendet search für die ersten Proben und kann außerhalb verfeinern. mpde nutzt den tatsächlichen Bereich und explizite Startwerte. de, annealing und direct_search verlangen weiterhin für jeden freien Parameter endliche Unter- und Obergrenzen.",
        "Alt + Ziehen markiert ein Rechteck. Alt + Klick fügt eine Schreibmarke hinzu oder entfernt sie. Die Eingabe gilt für alle Positionen. Esc oder ein einfacher Klick beendet den Modus.",
        "Strg + Mausrad skaliert die Schrift. Strg+0 setzt sie zurück. Strg+F sucht, Strg+H ersetzt, F3 geht vor und Shift+F3 zurück."),
    "fr_FR": Guide(
        "real x,y in [-4,4] fixe des bornes inclusives pour chaque variable. Toute solution admissible respecte −4 ≤ x ≤ 4 et −4 ≤ y ≤ 4.",
        "real x,y search [-4,4] suggère un intervalle de départ aux méthodes compatibles. Avec search seul les deux paramètres réels restent libres et la solution peut sortir de cet intervalle.",
        "Dans real x in [-10,10] search [-4,4] start 6, les extrémités de search doivent être finies et respecter in. Le point start doit respecter in et peut dépasser search. Sans start la méthode locale habituelle choisirait ici 0.",
        "Essayez minimize (x-7)^2 + (y+6)^2 avec chaque déclaration. La méthode locale par défaut part de (0,0). Avec in on obtient (4,−4) pour 13. Avec search on obtient (7,−6) pour 0. F4 affiche les bornes et le départ.",
        "scout utilise search pour sonder puis peut affiner au-delà. mpde utilise les domaines réels et les départs explicites. de, annealing et direct_search exigent toujours deux bornes finies pour chaque paramètre libre.",
        "Alt + glisser sélectionne un rectangle. Alt + clic ajoute ou retire un curseur pour saisir à plusieurs positions. Échap ou un clic ordinaire quitte ce mode.",
        "Ctrl + molette règle la taille du texte. Ctrl+0 la rétablit. Ctrl+F recherche, Ctrl+H remplace, F3 avance et Shift+F3 recule."),
    "pt_BR": Guide(
        "real x,y in [-4,4] fixa limites inclusivos para cada variável. Toda solução viável satisfaz −4 ≤ x ≤ 4 e −4 ≤ y ≤ 4.",
        "real x,y search [-4,4] sugere um intervalo inicial aos métodos compatíveis. Apenas com search os parâmetros reais continuam ilimitados e a solução pode sair do intervalo.",
        "Em real x in [-10,10] search [-4,4] start 6, as extremidades de search devem ser finitas e respeitar in. O ponto start deve respeitar in e pode ficar fora de search. Sem start o método local usual escolheria 0 aqui.",
        "Experimente minimize (x-7)^2 + (y+6)^2 com cada declaração. O método local padrão começa em (0,0). Com in obtém (4,−4) com valor 13. Com search obtém (7,−6) com valor 0. F4 mostra limites e início.",
        "scout usa search para sondar e pode refinar fora dele. mpde usa os domínios reais e os inícios explícitos. de, annealing e direct_search ainda exigem limites inferior e superior finitos para cada parâmetro livre.",
        "Alt + arrastar seleciona um retângulo. Alt + clique adiciona ou remove um cursor para digitar em vários locais. Esc ou um clique normal encerra esse modo.",
        "Ctrl + roda do mouse ajusta o texto e Ctrl+0 restaura o tamanho. Ctrl+F pesquisa, Ctrl+H substitui, F3 avança e Shift+F3 volta."),
    "ko_KR": Guide(
        "real x,y in [-4,4]는 각 변수에 양 끝을 포함한 경계를 지정합니다. 가능한 해는 −4 ≤ x ≤ 4 및 −4 ≤ y ≤ 4 모두를 만족합니다.",
        "real x,y search [-4,4]는 지원하는 방법에 초기 탐색 구간을 제시합니다. search만 쓰면 두 실수 매개변수는 무제한이며 해가 구간 밖에 있을 수 있습니다.",
        "real x in [-10,10] search [-4,4] start 6에서 search의 양 끝은 유한하며 in 안에 있어야 합니다. start는 in 안에서 search 밖에 둘 수 있습니다. 생략하면 일반 지역 방법은 여기서 0을 선택합니다.",
        "두 선언 각각에 minimize (x-7)^2 + (y+6)^2를 적용하세요. 기본 지역 방법은 두 경우 모두 (0,0)부터 시작합니다. in은 (4,−4)에서 13, search는 (7,−6)에서 0을 얻습니다. F4에서 경계와 초기값을 확인하세요.",
        "scout는 search로 탐색점을 만들며 지역 개선은 구간 밖에서도 가능합니다. mpde은 실제 영역과 명시된 초기값을 사용합니다. de, annealing, direct_search는 모든 자유 매개변수에 유한한 상한과 하한을 요구합니다.",
        "Alt + 드래그로 직사각형을 선택합니다. Alt + 클릭으로 커서를 추가하거나 제거하고 여러 곳에 동시에 입력합니다. Esc 또는 일반 클릭으로 해제합니다.",
        "Ctrl + 휠로 글자 크기를 조절하고 Ctrl+0으로 복원합니다. Ctrl+F 찾기, Ctrl+H 바꾸기, F3 다음, Shift+F3 이전입니다."),
    "ru_RU": Guide(
        "real x,y in [-4,4] задаёт замкнутые границы для каждой переменной. Допустимое решение удовлетворяет условиям −4 ≤ x ≤ 4 и −4 ≤ y ≤ 4.",
        "real x,y search [-4,4] предлагает начальный интервал для поддерживающих его методов. При одном search оба вещественных параметра не ограничены и решение может выйти за этот интервал.",
        "В real x in [-10,10] search [-4,4] start 6 оба конца search должны быть конечными и лежать в пределах in. Значение start должно соблюдать in, но может лежать вне search. Без start обычный локальный метод здесь выберет 0.",
        "Проверьте каждое объявление с minimize (x-7)^2 + (y+6)^2. Локальный метод по умолчанию начинает с (0,0). С in получается (4,−4) и значение 13. С search получается (7,−6) и значение 0. F4 показывает границы и старт.",
        "scout использует search для проб и может уточнять решение за его пределами. mpde использует фактическую область и заданные начальные значения. Для de, annealing и direct_search по-прежнему нужны конечные нижняя и верхняя границы каждого свободного параметра.",
        "Alt + перетаскивание выделяет прямоугольник. Alt + щелчок добавляет или удаляет курсор для одновременного ввода. Esc или обычный щелчок завершает режим.",
        "Ctrl + колесо меняет размер шрифта. Ctrl+0 восстанавливает размер. Ctrl+F ищет, Ctrl+H заменяет, F3 переходит вперёд, Shift+F3 назад."),
}


def guide(lang, detailed):
    note = GUIDES[lang]
    advanced = HELP[lang]
    from .workbench_guide import guide as workbench_guide
    lines = [workbench_guide(lang), "", "**in · search · start**", "• " + note.bounds, "• " + note.hint]
    if detailed:
        lines.extend("• " + s for s in (note.both, note.result, note.methods))
    lines.extend(("", "**" + " · ".join(METHODS) + "**",
                  "• " + advanced.domains, "• " + advanced.initial))
    if detailed:
        lines.extend(("• " + advanced.capabilities,
                      "• " + advanced.dimensions,
                      "", OPEN_FIT, "using jso",
                      "• " + advanced.example))
    lines.extend(("", "**Alt · Ctrl**", "• " + note.gestures, "• " + note.keys))
    lines.append("• " + _REPORT[lang])
    from .workbook_text import message, guide as book_guide
    lines.extend(("", "**F8 · " + message(lang,"title") + '    F10 · question ""**'))
    if detailed:
        lines.append(book_guide(lang))
    return "\n".join(lines)


_REPORT = {
    "zh_CN": "模型和报告可分别缩放、查找、替换和多位置编辑。先单击目标框。报告编辑只改当前显示，重新生成报告时覆盖，不修改模型或计算记录。帮助和计算进度只读。",
    "en_US": "Click the model or report for independent zoom, search, replace and multi-edit. Report edits last only until refresh. Help and live progress are read-only.",
    "zh_TW": "按一下模型或報告可分別縮放、查找、取代及多點編輯。報告重新整理後清除編輯，說明和執行進度唯讀。",
    "ja_JP": "モデルとレポートで個別に拡大、検索、置換、複数編集ができます。更新するとレポート編集は消えます。ヘルプと進行状況は読み取り専用です。",
    "es_ES": "Seleccione modelo o informe para zoom, búsqueda, reemplazo y edición múltiple. Los cambios del informe duran hasta actualizar. Ayuda y progreso son de solo lectura.",
    "de_DE": "Modell und Bericht separat zoomen, durchsuchen, ersetzen und mehrfach bearbeiten. Berichtsänderungen gelten bis zur Aktualisierung. Hilfe und Fortschritt sind schreibgeschützt.",
    "fr_FR": "Cliquez dans le modèle ou le rapport pour zoomer, chercher, remplacer ou modifier en plusieurs points. Le rapport est réinitialisé à l’actualisation. Aide et progression en lecture seule.",
    "pt_BR": "Clique no modelo ou relatório para ampliar, buscar, substituir e editar vários pontos. Alterações no relatório duram até atualizar. Ajuda e progresso são somente leitura.",
    "ko_KR": "모델과 보고서에서 확대, 검색, 바꾸기 및 다중 편집을 따로 사용하세요. 보고서 편집은 새로 고치면 사라집니다. 도움말과 진행 상황은 읽기 전용입니다.",
    "ru_RU": "Щёлкните в модели или отчёте для масштаба, поиска, замены и множественного редактирования. Правки отчёта действуют до обновления. Справка и ход работы доступны только для чтения.",
}
