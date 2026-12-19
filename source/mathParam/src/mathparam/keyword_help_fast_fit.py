"""Global solver polishing and fast fitting shared by the ten F1 glossaries and handbooks."""
from dataclasses import dataclass


@dataclass(frozen=True)
class FastFitHelp:
    summary: str
    quick: str
    detail: str


SPELLINGS = "tune fast_fit = 5  ·  tune fastFit = 5  ·  设置 快速拟合 = 5"
HYBRID_SPELLINGS = "tune fast_refine = hybrid  ·  设置 精修方式 = 三阶段"
REFINE_SPELLINGS = (
    "tune fast_refine = local  ·  设置 精修方式 = 局部  ·  tune fast_refine = population  ·  "
    "tune fastRefine = population  ·  设置 精修方式 = 继承种群  ·  " + HYBRID_SPELLINGS
)
_METHODS = "mpde, jso, lshade, shade, nl_shade_lbc, l_srtde, cma_es_ipop"

POLISH_SPELLINGS = (
    "tune polish = on  ·  tune polish = off  ·  设置 局部精修 = 开  ·  设置 局部精修 = 关. "
    "on = true = 1  ·  off = false = 0"
)
POLISH = {
    "zh_CN": FastFitHelp(
        "普通拟合和极值问题中，所有全局算法默认追加局部精修。",
        "普通求解时，off 关闭这一步。全局搜索和精修共用总 FE。拟合使用全部有效拟合点。按可行性和目标优劣保留较好解。已达目标、已证最优、预算用尽或无可行解时跳过精修。局部算法不重复精修。",
        "启用 fast_fit 后，显式 fast_refine = local、population 或 hybrid 优先。省略 fast_refine 时默认 hybrid，tune polish = off 改为 population。省略算法时自动选 mpde。若指定算法不能传递种群且未指定精修方式，则回退 local。",
    ),
    "en_US": FastFitHelp(
        "All global solvers add local refinement by default for ordinary fits and optimization.",
        "For ordinary problems, off skips this step. Search and refinement share the total FE budget. Fits use all eligible points. The better solution is kept by feasibility and objective. Refinement is skipped if the target is met, optimality is proven, no FE remain or no feasible point exists. Local solvers do not repeat refinement.",
        "With fast_fit, an explicit fast_refine setting of local, population or hybrid takes precedence. Otherwise hybrid is the default and tune polish = off selects population. Omitting the algorithm selects mpde. If the chosen algorithm cannot transfer a population and fast_refine is omitted, the default falls back to local.",
    ),
    "zh_TW": FastFitHelp(
        "一般擬合與極值問題中，所有全域演算法預設追加局部精修。",
        "一般求解時，off 關閉這一步。全域搜尋與精修共用總 FE。擬合使用全部有效擬合點。依可行性與目標值保留較佳解。已達目標、已證明最優、預算耗盡或無可行解時跳過精修。局部演算法不重複精修。",
        "啟用 fast_fit 後，明確指定的 fast_refine = local、population 或 hybrid 優先。省略 fast_refine 時預設 hybrid，tune polish = off 改用 population。省略演算法時自動選 mpde。若指定演算法無法傳遞族群且未指定精修方式，則改用 local。",
    ),
    "ja_JP": FastFitHelp(
        "通常のフィットや最適化では、全大域探索法で既定の局所調整を行います。",
        "通常の求解では off でこの処理を無効にします。大域探索と局所調整は FE 予算を共有します。フィットには全対象点を使い、実行可能性と目的値でより良い解を残します。目標達成、最適性の証明、予算切れ、実行可能解なしの場合は省略します。局所探索法では繰り返しません。",
        "fast_fit では明示した fast_refine の local、population、hybrid が優先されます。省略時は既定の hybrid を使い、tune polish = off なら population を使います。アルゴリズム省略時は mpde です。指定した手法が集団を引き継げず fast_refine が未指定なら local に切り替えます。",
    ),
    "es_ES": FastFitHelp(
        "En ajustes y optimización normales, todos los métodos globales añaden refinamiento local por defecto.",
        "En problemas ordinarios, off desactiva este paso. Ambas fases comparten las FE. El ajuste usa todos los puntos aptos. Se conserva la mejor solución según factibilidad y objetivo. Se omite el refinamiento al alcanzar la meta, demostrar el óptimo, agotar las FE o no hallar solución factible. Los métodos locales no lo repiten.",
        "Con fast_fit prevalece el valor explícito de fast_refine, sea local, population o hybrid. Si se omite, se usa hybrid por defecto y tune polish = off elige population. Sin algoritmo explícito se usa mpde. Si el algoritmo elegido no puede transferir la población y se omite fast_refine, se usa local.",
    ),
    "de_DE": FastFitHelp(
        "Bei normaler Anpassung und Optimierung verfeinern alle globalen Verfahren standardmäßig lokal.",
        "Bei gewöhnlichen Problemen deaktiviert off diesen Schritt. Suche und Verfeinerung teilen das FE-Budget. Die Anpassung nutzt alle zulässigen Punkte. Zulässigkeit und Zielwert bestimmen die bessere Lösung. Bei erreichtem Ziel, bewiesenem Optimum, fehlendem Budget oder ohne zulässige Lösung entfällt die Verfeinerung. Lokale Verfahren wiederholen sie nicht.",
        "Mit fast_fit hat ein expliziter fast_refine-Wert local, population oder hybrid Vorrang. Sonst gilt hybrid als Standard und tune polish = off wählt population. Ohne Algorithmusangabe gilt mpde. Kann der gewählte Algorithmus keine Population übergeben und fehlt fast_refine, greift local.",
    ),
    "fr_FR": FastFitHelp(
        "En ajustement et optimisation ordinaires, tout algorithme global ajoute par défaut un affinage local.",
        "Pour les problèmes ordinaires, off désactive cette étape. Les deux phases partagent le budget de FE. L’ajustement utilise tous les points admissibles. La faisabilité et l’objectif déterminent la meilleure solution à garder. L’affinage est omis si la cible est atteinte, l’optimum prouvé, le budget épuisé ou si aucune solution réalisable n’existe. Les méthodes locales ne le répètent pas.",
        "Avec fast_fit, le choix explicite de fast_refine entre local, population et hybrid prime. Sinon hybrid est le mode par défaut et tune polish = off sélectionne population. Sans algorithme explicite, mpde est retenu. Si l’algorithme choisi ne peut pas transmettre sa population et que fast_refine est omis, local prend le relais.",
    ),
    "pt_BR": FastFitHelp(
        "Em ajustes e otimização comuns, todos os algoritmos globais adicionam refinamento local por padrão.",
        "Em problemas comuns, off desativa essa etapa. As fases compartilham o orçamento de FE. O ajuste usa todos os pontos elegíveis. A viabilidade e o objetivo determinam a melhor solução a manter. Pula-se o refinamento ao atingir a meta, provar o ótimo, esgotar as FE ou não achar solução viável. Métodos locais não o repetem.",
        "Com fast_fit, a escolha explícita de fast_refine entre local, population e hybrid tem prioridade. Caso contrário, o padrão é hybrid e tune polish = off seleciona population. Se o algoritmo for omitido, usa-se mpde. Se o algoritmo escolhido não puder transferir a população e fast_refine for omitido, usa-se local.",
    ),
    "ko_KR": FastFitHelp(
        "일반 피팅과 최적화에서 모든 전역 알고리즘은 기본적으로 국소 최적화를 추가합니다.",
        "일반 문제에서는 off로 이 단계를 끌 수 있습니다. 전역 탐색과 국소 최적화는 FE 예산을 공유합니다. 피팅에는 전체 유효 피팅 점을 사용하며 실행 가능성과 목적값에 따라 더 나은 해를 유지합니다. 목표 달성, 최적성 증명, 예산 소진 또는 실행 가능 해가 없는 경우 국소 최적화를 건너뜁니다. 국소 알고리즘에서는 반복하지 않습니다.",
        "fast_fit에서는 fast_refine에 명시한 local, population, hybrid가 우선합니다. 생략하면 기본값은 hybrid이며 tune polish = off이면 population입니다. 알고리즘을 생략하면 mpde를 선택합니다. 지정한 알고리즘이 개체군을 전달할 수 없고 fast_refine도 생략하면 local로 전환합니다.",
    ),
    "ru_RU": FastFitHelp(
        "При обычной подгонке и оптимизации все глобальные методы по умолчанию добавляют локальное уточнение.",
        "В обычных задачах off отключает этот этап. Поиск и уточнение делят бюджет FE. Подгонка использует все допустимые точки. Лучшее решение выбирают по допустимости и цели. Уточнение пропускают при достижении цели, доказанном оптимуме, исчерпанном бюджете или отсутствии допустимых решений. Локальные методы его не повторяют.",
        "С fast_fit явная настройка fast_refine со значением local, population или hybrid имеет приоритет. Иначе по умолчанию применяется hybrid, а tune polish = off выбирает population. Без указания алгоритма выбирается mpde. Если заданный алгоритм не передаёт популяцию и fast_refine не указан, применяется local.",
    ),
}

FAST_FIT = {
    "zh_CN": FastFitHelp(
        "先抽样估计参数，再用全部有效拟合点精修。",
        "默认关闭。步长取整数 2..100000。table 和 tablefile 先按 fitRows、fitWhere 确定拟合范围。步长为 5 时，每表每响应先取第 1、6、11… 个有效拟合点，再用全部有效拟合点精修参数。验证点始终排除。",
        "第一阶段沿用原算法，最多用当次剩余 FE 的 1/3，向下取整，条件允许时至少 1 次。local 模式先用全部有效拟合点重评继承的最佳可行参数。若没有可行候选，则从原初值开始。随后只做局部精修，不重启全局搜索。剩余 FE 是上限，局部求解可提前停止。"
        "七种受支持的种群算法在抽样阶段还受 max(1024, 192*d) 次 FE 限制，d 为非固定参数的个数。两个上限取较小值，为全量目标留出探索预算。"
        "常规连续最小二乘用 TRF。带约束的连续问题或使用 Python 自定义损失、MAE 等标量损失的连续问题用 SLSQP。离散、整数或 decimals 量化参数用无导数局部模式搜索，检查相邻网格点。"
        "参数全固定、抽样没有减少点数或剩余不足 2 FE 时直接全量拟合。积分仍走完整加载路径，不保证加速或找到全局最优解。",
    ),
    "en_US": FastFitHelp(
        "Estimate parameters on a sample, then refine them on all eligible points.",
        "Off by default. Use an integer stride of 2..100000. In table and tablefile, fitRows and fitWhere define eligibility. With stride 5, sample eligible points 1, 6, 11… per table and response. Then refine on all eligible points. Validation points stay out.",
        "Stage 1 uses the original algorithm with at most 1/3 of the remaining FE, rounded down with a minimum of 1 when possible. In local mode, stage 2 first re-evaluates the best feasible parameters on all eligible points, using the original start if none were feasible. Only local refinement follows. Global search does not restart. The remaining FE are a ceiling and the solver may stop early. "
        "For the seven supported population methods, sampling is also capped at max(1024, 192*d) FE, where d counts non-fixed parameters. The lower cap leaves more budget for the full objective. "
        "TRF handles standard continuous least squares. SLSQP handles constrained continuous fits and continuous fits with scalar losses such as custom Python losses or MAE. Discrete, integer or decimals-quantized parameters use derivative-free local pattern search over neighboring grid points. "
        "Fit directly on all eligible points if all parameters are fixed, sampling removes no points or fewer than 2 FE remain. Integration preserves the full loading path. Neither a speedup nor a global optimum is guaranteed.",
    ),
    "zh_TW": FastFitHelp(
        "先抽樣估計參數，再用全部有效擬合點精修。",
        "預設關閉。步長取整數 2..100000。table 和 tablefile 先依 fitRows、fitWhere 決定擬合範圍。步長為 5 時，每張表每個應變數先取第 1、6、11… 個有效擬合點，再用全部有效擬合點精修參數。驗證點始終排除。",
        "第一階段沿用原演算法，最多用當次剩餘 FE 的 1/3，無條件捨去小數，條件允許時至少 1 次。local 模式先用全部有效擬合點重新評估繼承的最佳可行參數。若無可行候選，從原初值開始。接著只做局部精修，不重啟全域搜尋。剩餘 FE 是上限，可提前停止。"
        "七種支援的族群演算法在抽樣階段另受 max(1024, 192*d) 次 FE 限制，d 為非固定參數個數。取兩個上限中較小者，為完整目標保留探索預算。"
        "一般連續最小平方法用 TRF。有約束的連續問題或採用 Python 自訂損失、MAE 等純量損失的連續問題用 SLSQP。離散、整數或 decimals 量化參數採用無導數局部模式搜尋，檢查相鄰網格點。"
        "參數全固定、抽樣未減少點數或剩餘不足 2 FE 時直接全量擬合。積分仍保留完整載入歷程，不保證加速或找到全域最佳解。",
    ),
    "ja_JP": FastFitHelp(
        "標本で初期推定し、対象の全点でパラメーターを改善します。",
        "既定では無効です。間隔は整数 2..100000 です。table と tablefile では fitRows と fitWhere で対象を決めます。間隔 5 なら表と応答ごとに対象の 1、6、11…番目を使い、次に全対象点で最適化します。検証点は常に除外します。",
        "第 1 段階は元のアルゴリズムを使い、上限は残り FE の 1/3 を切り捨てた値で、可能なら最低 1 回です。local モードでは引き継いだ最良の実行可能なパラメーターを全対象点で再評価します。実行可能解がなければ元の初期値を使います。大域探索は再開せず、残り FE を上限に局所探索だけを行い、早期終了する場合があります。"
        "対応する 7 種の集団型手法では標本段階に max(1024, 192*d) FE の上限もあります。d は固定していないパラメーター数です。小さい方の上限を使い、全対象点での探索に予算を残します。"
        "通常の連続最小二乗には TRF、制約付き連続問題や Python の独自損失、MAE などのスカラー損失を使う連続問題には SLSQP を使います。離散値、整数、decimals による量子化では、導関数を使わない局所パターン探索で近傍の格子点を調べます。"
        "全パラメーターが固定、点数が減らない、または残りが 2 FE 未満なら最初から全対象点を使います。積分は載荷経路全体をたどります。高速化や大域最適解は保証されません。",
    ),
    "es_ES": FastFitHelp(
        "Estima parámetros con una muestra y los refina con todos los puntos aptos.",
        "Desactivado por defecto. Paso entero de 2..100000. En table y tablefile, fitRows y fitWhere fijan los puntos aptos. Con paso 5 se usan los puntos aptos 1, 6, 11… de cada respuesta de cada tabla. Después se reevalúan y refinan los parámetros con todos los aptos. Se excluye siempre la validación.",
        "La etapa 1 conserva el algoritmo original y usa como máximo 1/3 de las FE restantes, redondeando hacia abajo con un mínimo de 1 si es posible. En el modo local, la etapa 2 reevalúa los mejores parámetros factibles con todos los puntos aptos o parte de los valores iniciales si no hay candidato factible. Solo hace una búsqueda local, sin reiniciar la global. Las FE restantes son un límite y se puede terminar antes. "
        "Para los siete métodos de población, el muestreo tiene además un límite de max(1024, 192*d) FE, donde d es el número de parámetros no fijos. Se aplica el límite menor para reservar presupuesto al objetivo completo. "
        "TRF se aplica a los mínimos cuadrados continuos habituales. SLSQP se usa en problemas continuos con restricciones o con pérdidas escalares como MAE o una pérdida personalizada en Python. Para parámetros discretos, enteros o cuantizados con decimals, una búsqueda local por patrones sin derivadas explora los puntos vecinos de la malla. "
        "Se ajustan todos los puntos aptos directamente si todos los parámetros son fijos, la muestra no reduce los puntos o quedan menos de 2 FE. Se integra toda la trayectoria de carga. No se garantiza mayor velocidad ni un óptimo global.",
    ),
    "de_DE": FastFitHelp(
        "Schätzt Parameter an einer Stichprobe und verfeinert sie an allen zulässigen Punkten.",
        "Standardmäßig aus. Ganzzahlige Schrittweite 2..100000. In table und tablefile legen fitRows und fitWhere die zulässigen Punkte fest. Bei Schrittweite 5 zählen je Tabelle und Zielgröße zuerst die zulässigen Punkte 1, 6, 11… Danach werden die Parameter an allen zulässigen Punkten neu bewertet und verfeinert. Validierungspunkte bleiben ausgeschlossen.",
        "Stufe 1 nutzt den ursprünglichen Algorithmus mit höchstens 1/3 der verbleibenden FE, abgerundet und wenn möglich mindestens 1. Im Modus local bewertet Stufe 2 die besten zulässigen Parameter an allen zulässigen Punkten neu. Ohne zulässigen Kandidaten gelten die ursprünglichen Startwerte. Nur die lokale Suche folgt, ohne Neustart der globalen Suche. Die restlichen FE sind eine Obergrenze. Ein früheres Ende ist möglich. "
        "Bei den sieben Populationsverfahren gilt für die Stichprobe zusätzlich die Grenze max(1024, 192*d) FE. Dabei zählt d die nicht fixierten Parameter. Die kleinere Grenze lässt Budget für die vollständige Zielfunktion übrig. "
        "TRF löst gewöhnliche kontinuierliche Kleinste-Quadrate-Probleme. SLSQP übernimmt kontinuierliche Probleme mit Nebenbedingungen oder skalaren Verlusten wie MAE oder einer eigenen Python-Verlustfunktion. Bei diskreten, ganzzahligen oder mit decimals quantisierten Parametern prüft eine ableitungsfreie lokale Mustersuche benachbarte Gitterpunkte. "
        "Bei ausschließlich festen Parametern, unveränderter Punktzahl oder weniger als 2 FE erfolgt sofort die vollständige Anpassung. Die Integration behält den gesamten Lastpfad bei. Zeitgewinn und globales Optimum sind nicht garantiert.",
    ),
    "fr_FR": FastFitHelp(
        "Estime les paramètres sur un échantillon puis les affine sur tous les points admissibles.",
        "Désactivé par défaut. Pas entier de 2..100000. Pour table et tablefile, fitRows et fitWhere fixent les points admissibles. Avec un pas de 5, chaque réponse de chaque table utilise les points admissibles 1, 6, 11… Les paramètres sont ensuite réévalués et affinés sur tous les points admissibles. La validation reste exclue.",
        "La première étape conserve l’algorithme initial et utilise au plus 1/3 des FE restantes, arrondi à l’entier inférieur avec un minimum de 1 si possible. En mode local, la seconde étape réévalue les meilleurs paramètres réalisables sur tous les points admissibles ou reprend les valeurs initiales si aucun candidat ne convient. Seul un affinage local suit, sans relancer la recherche globale. Les FE restantes sont un plafond et le calcul peut finir plus tôt. "
        "Pour les sept méthodes à population, l’échantillonnage est aussi plafonné à max(1024, 192*d) FE, où d compte les paramètres non fixés. Le plus petit plafond réserve du budget à l’objectif complet. "
        "TRF traite les moindres carrés continus ordinaires. SLSQP traite les problèmes continus avec contraintes ou perte scalaire comme MAE ou une perte Python personnalisée. Pour les paramètres discrets, entiers ou quantifiés par decimals, une recherche locale par motifs sans dérivées explore les points voisins de la grille. "
        "L’ajustement complet est immédiat si tous les paramètres sont fixes, si aucun point n’est retiré ou s’il reste moins de 2 FE. L’intégration suit tout le trajet de chargement. Ni le gain de temps ni l’optimum global ne sont garantis.",
    ),
    "pt_BR": FastFitHelp(
        "Estima parâmetros em uma amostra e os refina com todos os pontos elegíveis.",
        "Desativado por padrão. Passo inteiro de 2..100000. Em table e tablefile, fitRows e fitWhere definem os pontos elegíveis. Com passo 5, cada resposta de cada tabela usa os pontos elegíveis 1, 6, 11… Depois, todos os elegíveis entram na reavaliação e no refinamento. A validação fica sempre de fora.",
        "A etapa 1 mantém o algoritmo original e usa no máximo 1/3 das FE restantes, arredondado para baixo, com mínimo de 1 quando possível. No modo local, a etapa 2 reavalia os melhores parâmetros viáveis com todos os pontos elegíveis ou usa os valores iniciais originais se não houver candidato viável. Segue apenas a busca local, sem reiniciar a global. As FE restantes são o limite e o cálculo pode terminar antes. "
        "Nos sete métodos populacionais, a amostragem também tem limite de max(1024, 192*d) FE, em que d é o número de parâmetros não fixos. Vale o menor limite para reservar orçamento ao objetivo completo. "
        "TRF trata mínimos quadrados contínuos comuns. SLSQP trata problemas contínuos com restrições ou perdas escalares como MAE ou uma perda personalizada em Python. Para parâmetros discretos, inteiros ou quantizados com decimals, a busca local por padrões sem derivadas verifica pontos vizinhos da grade. "
        "O ajuste completo é direto se todos os parâmetros forem fixos, se a amostra não reduzir os pontos ou se restarem menos de 2 FE. A integração mantém todo o trajeto de carga. Não há garantia de ganho de velocidade nem de ótimo global.",
    ),
    "ko_KR": FastFitHelp(
        "표본으로 매개변수를 추정한 뒤 전체 유효 피팅 점에서 최적화를 수행합니다.",
        "기본값은 꺼짐입니다. 간격은 2..100000 범위의 정수입니다. table과 tablefile에서 fitRows와 fitWhere로 피팅 대상을 정합니다. 간격이 5이면 표와 응답별로 유효한 피팅 점 중 1, 6, 11…번째를 먼저 사용하고 전체 피팅 점에서 재평가한 뒤 최적화를 수행합니다. 검증 점은 항상 제외됩니다.",
        "1단계에서는 원래 알고리즘을 사용합니다. 상한은 시작 시 남은 FE의 1/3에서 소수점을 버린 값이며 가능하면 최소 1회입니다. local 모드의 2단계에서는 최선의 실행 가능 매개변수를 전체 유효 피팅 점에서 재평가하고, 실행 가능한 후보가 없으면 원래 초기값으로 시작합니다. 전역 탐색을 다시 시작하지 않고 국소 탐색만 합니다. 남은 FE는 상한이며 조기 종료할 수 있습니다. "
        "지원하는 7가지 개체군 알고리즘의 표본 단계에는 max(1024, 192*d) FE 상한도 적용됩니다. d는 고정되지 않은 매개변수 수입니다. 두 상한 중 작은 값을 적용해 전체 목적함수 탐색에 쓸 예산을 남깁니다. "
        "일반 연속 최소제곱 문제에는 TRF를 사용합니다. 제약이 있거나 Python 사용자 정의 손실, MAE 등의 스칼라 손실을 쓰는 연속 문제에는 SLSQP를 사용합니다. 이산값, 정수 또는 decimals로 양자화한 매개변수는 도함수 없이 국소 패턴 탐색으로 이웃 격자점을 확인합니다. "
        "모든 매개변수가 고정되었거나 점 수가 줄지 않거나 남은 예산이 2 FE 미만이면 바로 전체 피팅을 합니다. 적분은 전체 하중 경로를 유지합니다. 속도 향상이나 전역 최적해는 보장되지 않습니다.",
    ),
    "ru_RU": FastFitHelp(
        "Оценивает параметры на выборке и уточняет их по всем допустимым точкам.",
        "По умолчанию отключено. Шаг — целое число 2..100000. В table и tablefile правила fitRows и fitWhere задают допустимые точки. При шаге 5 для каждого отклика каждой таблицы сначала берутся допустимые точки 1, 6, 11… Затем параметры повторно оцениваются и уточняются по всем допустимым точкам. Проверочные точки всегда исключены.",
        "Первый этап использует исходный алгоритм и максимум 1/3 оставшихся FE с округлением вниз, по возможности хотя бы 1. В режиме local второй этап заново оценивает лучшие допустимые параметры по всем допустимым точкам. Если подходящих кандидатов нет, берутся исходные начальные значения. Далее идёт только локальное уточнение без повторного глобального поиска. Остаток FE задаёт верхнюю границу, возможна досрочная остановка. "
        "Для семи популяционных методов этап выборки дополнительно ограничен max(1024, 192*d) FE, где d — число нефиксированных параметров. Меньший из двух пределов оставляет бюджет для поиска по полной целевой функции. "
        "TRF применяется для обычных непрерывных задач наименьших квадратов. SLSQP решает непрерывные задачи с ограничениями или скалярной функцией потерь, например MAE или пользовательской функцией Python. Для дискретных, целых и квантованных с помощью decimals параметров локальный поиск по образцу без производных проверяет соседние узлы сетки. "
        "При всех фиксированных параметрах, отсутствии сокращения выборки или остатке менее 2 FE сразу берутся все допустимые точки. Интегрирование учитывает весь путь нагружения. Ускорение и глобальный оптимум не гарантированы.",
    ),
}

FAST_REFINE = {
    "zh_CN": FastFitHelp(
        "选择抽样后的精修方式。",
        "须同时设置 fast_fit，例如 tune fast_fit = 5。local 做局部精修。population 继承实际种群和可用的自适应信息，在全量数据上继续全局搜索。hybrid 再加第三阶段局部精修。两种种群模式省略算法时自动选择 mpde。",
        f"population 和 hybrid 仅支持 {_METHODS}。两者按相同规则抽样，清空旧分数和停滞计数，用全部有效拟合点重评整群并重新排序。未形成种群或预算不足时退回 local。验证点始终排除。"
        "hybrid 三阶段共用总 FE。第二阶段为第三阶段预留预算，达到目标或没有可行解时可提前结束。第三阶段从第二阶段最佳可行解出发，在同一全量数据上局部精修。较差候选不会覆盖已测得的较优全量解。积分仍走完整加载路径，不保证参数逐项相同或一定更快。",
    ),
    "en_US": FastFitHelp(
        "Choose how to refine the fit after sampling.",
        "Also set fast_fit, for example tune fast_fit = 5. local refines the best sampled point. population carries over the actual population and available adaptation data for global search on all eligible points. hybrid adds a third stage of local refinement. Both population modes select mpde if no algorithm is specified.",
        f"population and hybrid support only {_METHODS}. Both sample the same way, reset scores and stagnation, then rescore and rank the entire population on all eligible points. If no population formed or the budget is insufficient, they fall back to local. Validation points stay out. "
        "All three hybrid stages share one FE budget. Stage 2 reserves FE for stage 3 and may end the run early if it reaches the target or finds no feasible point. Stage 3 refines the best feasible stage 2 solution locally on the same full data. A worse candidate cannot replace a better solution already evaluated on those data. Integration still follows the full loading path. Parameter values may differ and speedup is not guaranteed.",
    ),
    "zh_TW": FastFitHelp(
        "選擇抽樣後的精修方式。",
        "須同時設定 fast_fit，例如 tune fast_fit = 5。local 做局部精修。population 繼承實際族群和可用的自適應資訊，在全部有效擬合點上繼續全域搜尋。hybrid 再加第三階段局部精修。兩種族群模式省略演算法時自動選用 mpde。",
        f"population 與 hybrid 僅支援 {_METHODS}。兩者依相同規則抽樣，清除舊分數和停滯計數，用全部有效擬合點重評整個族群並重新排序。未形成族群或預算不足時改用 local。驗證點始終排除。"
        "hybrid 三階段共用總 FE。第二階段為第三階段預留預算，達到目標或沒有可行解時可提前結束。第三階段從第二階段最佳可行解出發，在同一批完整資料上局部精修。較差候選不會取代已評估的較佳全量解。積分仍保留完整載入歷程，不保證參數逐項相同或一定更快。",
    ),
    "ja_JP": FastFitHelp(
        "標本での推定後に使う調整方法を選びます。",
        "tune fast_fit = 5 などで fast_fit も設定します。local は局所探索です。population は実際の集団と利用可能な適応情報を引き継ぎ、全対象点で大域探索を続けます。hybrid は第 3 段階で局所探索を追加します。両集団モードではアルゴリズムを省略すると mpde を選びます。",
        f"population と hybrid が対応するのは {_METHODS} のみです。両者は同じ方法で標本を取り、評価値と停滞カウントを消去し、全対象点で集団全体を再評価して順位を付け直します。集団が未形成か予算が不足する場合は local に切り替えます。検証点は常に除外します。"
        "hybrid の 3 段階は FE 予算を共有します。第 2 段階は第 3 段階用の予算を残し、目標達成時や実行可能解がない場合には早期終了することがあります。第 3 段階は第 2 段階の最良の実行可能解から同じ全対象点で局所探索します。全点で得た良い解を悪い候補で置き換えません。積分は載荷経路全体をたどり、各パラメーターの一致や高速化は保証されません。",
    ),
    "es_ES": FastFitHelp(
        "Elige cómo refinar el ajuste tras el muestreo.",
        "Configure también fast_fit, por ejemplo tune fast_fit = 5. El modo local refina localmente. population hereda la población real y los datos de adaptación disponibles para continuar la búsqueda global con todos los puntos aptos. hybrid añade una tercera etapa local. Ambos modos poblacionales eligen mpde si se omite el algoritmo.",
        f"population e hybrid solo admiten {_METHODS}. Ambos muestrean igual, borran las puntuaciones y el contador de estancamiento y reevalúan y ordenan toda la población con todos los puntos aptos. Si no hay población o falta presupuesto, pasan a local. Se excluye siempre la validación. "
        "Las tres etapas de hybrid comparten el presupuesto de FE. La segunda reserva FE para la tercera y puede finalizar el proceso si alcanza el objetivo o no encuentra una solución factible. La tercera refina localmente la mejor solución factible de la segunda con los mismos datos completos. Se conserva la mejor solución ya evaluada con todos los datos si la candidata es peor. Se integra toda la trayectoria de carga. Los parámetros pueden diferir y no se garantiza mayor velocidad.",
    ),
    "de_DE": FastFitHelp(
        "Wählt die Verfeinerung nach der Stichprobe.",
        "Setzen Sie auch fast_fit, etwa mit tune fast_fit = 5. local verbessert den besten Stichprobenpunkt lokal. population übernimmt die tatsächliche Population und verfügbare Anpassungsdaten und setzt die globale Suche mit allen zulässigen Punkten fort. hybrid ergänzt eine dritte, lokale Stufe. Beide Populationsmodi wählen ohne Algorithmusangabe mpde.",
        f"population und hybrid unterstützen nur {_METHODS}. Beide ziehen dieselbe Art von Stichprobe, setzen Bewertungen und Stagnationszähler zurück und bewerten und sortieren die gesamte Population anhand aller zulässigen Punkte neu. Fehlt die Population oder reicht das Budget nicht, greift local. Validierungspunkte bleiben ausgeschlossen. "
        "Alle drei Stufen von hybrid teilen ein FE-Budget. Stufe 2 reserviert FE für Stufe 3 und kann bei Zielerreichung oder ohne zulässigen Punkt vorzeitig enden. Stufe 3 verfeinert die beste zulässige Lösung aus Stufe 2 lokal auf denselben vollständigen Daten. Schlechtere Kandidaten ersetzen keine bessere Lösung auf diesen Daten. Die Integration folgt dem gesamten Lastpfad. Gleiche Parameterwerte und Zeitgewinn sind nicht garantiert.",
    ),
    "fr_FR": FastFitHelp(
        "Choisit la méthode d’affinage après échantillonnage.",
        "Définissez aussi fast_fit, par exemple tune fast_fit = 5. Le mode local affine localement. population reprend la population réelle et les données d’adaptation disponibles pour poursuivre la recherche globale sur tous les points admissibles. hybrid ajoute une troisième étape locale. Sans algorithme explicite, ces deux modes choisissent mpde.",
        f"population et hybrid acceptent uniquement {_METHODS}. Les deux modes échantillonnent de la même manière, effacent les scores et remettent le compteur de stagnation à zéro avant de réévaluer et reclasser la population sur tous les points admissibles. Sans population ou avec un budget insuffisant, le mode local prend le relais. La validation reste exclue. "
        "Les trois étapes de hybrid partagent un budget de FE. La deuxième réserve des FE pour la troisième et peut clore le calcul si la cible est atteinte ou si aucune solution réalisable n’est trouvée. La troisième affine localement la meilleure solution réalisable de la deuxième sur les mêmes données complètes. Un candidat moins bon ne remplace pas une meilleure solution déjà évaluée sur ces données. L’intégration suit tout le trajet de chargement. Les paramètres peuvent varier et le gain de temps est incertain.",
    ),
    "pt_BR": FastFitHelp(
        "Escolhe como refinar o ajuste após a amostragem.",
        "Defina também fast_fit, por exemplo tune fast_fit = 5. O modo local faz o refinamento local. population herda a população real e os dados de adaptação disponíveis para continuar a busca global com todos os pontos elegíveis. hybrid acrescenta uma terceira etapa local. Sem algoritmo explícito, ambos os modos populacionais escolhem mpde.",
        f"population e hybrid aceitam apenas {_METHODS}. Ambos usam a mesma amostragem, descartam as pontuações e zeram o contador de estagnação antes de reavaliar e reordenar toda a população com todos os pontos elegíveis. Sem população ou com orçamento insuficiente, passam para local. A validação fica sempre de fora. "
        "As três etapas de hybrid compartilham o orçamento de FE. A segunda reserva FE para a terceira e pode encerrar o processo se atingir a meta ou não encontrar solução viável. A terceira refina localmente a melhor solução viável da segunda com os mesmos dados completos. Um candidato pior não substitui uma solução melhor já avaliada nesses dados. A integração mantém todo o trajeto de carga. Os parâmetros podem variar e não há garantia de ganho de velocidade.",
    ),
    "ko_KR": FastFitHelp(
        "표본 피팅 후의 최적화 방식을 선택합니다.",
        "tune fast_fit = 5와 같이 fast_fit도 설정합니다. local은 국소 최적화를 수행합니다. population은 실제 개체군과 사용 가능한 적응 정보를 이어받아 모든 유효 피팅 점에서 전역 탐색을 계속합니다. hybrid는 3단계 국소 최적화를 추가합니다. 두 개체군 모드에서 알고리즘을 생략하면 mpde를 선택합니다.",
        f"population과 hybrid는 {_METHODS}만 지원합니다. 두 모드 모두 같은 방식으로 표본을 선택하고 기존 점수와 정체 횟수를 초기화한 뒤 전체 유효 피팅 점에서 모든 개체의 점수와 순위를 다시 계산합니다. 개체군이 없거나 예산이 부족하면 local로 전환합니다. 검증 점은 항상 제외됩니다. "
        "hybrid의 세 단계는 FE 예산을 공유합니다. 2단계는 3단계 예산을 남겨 두며 목표를 달성하거나 실행 가능한 해가 없으면 일찍 종료할 수 있습니다. 3단계는 2단계의 최선의 실행 가능 해에서 시작하여 동일한 전체 데이터로 국소 최적화를 수행합니다. 더 나쁜 후보는 전체 데이터에서 이미 얻은 더 좋은 해를 대체하지 않습니다. 적분은 전체 하중 경로를 따릅니다. 매개변수별 일치나 속도 향상은 보장되지 않습니다.",
    ),
    "ru_RU": FastFitHelp(
        "Выбирает способ уточнения после подгонки на выборке.",
        "Задайте также fast_fit, например tune fast_fit = 5. Режим local выполняет локальное уточнение. population наследует фактическую популяцию и доступные данные адаптации для продолжения глобального поиска по всем допустимым точкам. hybrid добавляет третий этап локального уточнения. Если алгоритм не задан, оба популяционных режима выбирают mpde.",
        f"Режимы population и hybrid поддерживают только {_METHODS}. Оба режима одинаково формируют выборку, сбрасывают оценки и счётчик застоя, заново оценивают и ранжируют всю популяцию по всем допустимым точкам. Если популяции нет или бюджета недостаточно, включается local. Проверочные точки всегда исключены. "
        "Три этапа hybrid делят общий бюджет FE. Второй этап оставляет резерв для третьего и может завершить расчёт досрочно при достижении цели или отсутствии допустимых точек. На третьем этапе лучшее допустимое решение второго этапа локально уточняется на тех же полных данных. Худший кандидат не заменяет лучшее решение, уже оценённое на всех данных. Интегрирование охватывает весь путь нагружения. Совпадение каждого параметра и ускорение не гарантированы.",
    ),
}
