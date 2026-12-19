"""Shared parameter domain wording for six population methods."""

from typing import NamedTuple


METHODS = ("jso", "lshade", "shade", "nl_shade_lbc", "l_srtde", "cma_es_ipop")
OPEN_FIT = """real a in [0,] search [1,2] start 3
real b
fit y = a*x + b
table (x, y) [
  0 -1
  1  3
  2  7
]"""


class DomainHelp(NamedTuple):
    domains: str
    initial: str
    capabilities: str
    dimensions: str
    example: str

    def describe(self, method: str) -> str:
        return " ".join((self.domains, self.initial, self.capabilities, self.dimensions))


HELP = {
    "zh_CN": DomainHelp(
        "支持无界、单侧与双侧边界。 real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search 只提供初始搜索尺度，结果可以超出该区间。start 指定初值，不会补上缺失的边界。search 的两个端点必须有限，端点和 start 都要满足 in，初值可在 search 之外。",
        "支持整数、二元和离散变量，动态系统拟合及闭约束。 fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "展开后最多 4096 个参数。超过 200 个活动维度时 CMA-ES/IPOP 用对角协方差。",
        "上例中 a 只能取非负值，b 没有上下界。初值 3 位于 search [1,2] 之外，仍满足下界。代入 a=4、b=−1，三个点的 SSE 为 0。若必须限制 a≤2，应将声明改为 real a in [0,2] start 1。",
    ),
    "en_US": DomainHelp(
        "Supports unbounded, one-sided and finite bounds. real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search suggests an initial scale. Results can lie outside that interval. start sets an initial value and adds no bounds. Both search endpoints must be finite. The interval and start must respect in, but start can lie outside search.",
        "Supports integers, binary and discrete variables, dynamic fits and closed constraints. fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "4096 expanded parameters. CMA-ES/IPOP uses diagonal covariance above 200 active dimensions.",
        "Here a must be nonnegative and b is unbounded. The start value 3 lies outside search [1,2] and satisfies the lower bound. At a=4 and b=−1 the three points give SSE 0. To enforce a≤2 change the declaration to real a in [0,2] start 1.",
    ),
    "zh_TW": DomainHelp(
        "支援無界、單側與雙側邊界。 real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search 只提供初始搜尋尺度，結果可以超出區間。start 指定初值，不會補上缺少的邊界。search 兩端必須有限，端點和 start 都要符合 in，初值可在 search 之外。",
        "支援整數、二元、離散變數、動態擬合及閉限制式。 fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "展開後最多 4096 個參數。超過 200 個活動維度時 CMA-ES/IPOP 用對角共變異數。",
        "上例中 a 只能取非負值，b 無上下界。初值 3 位於 search [1,2] 之外，仍符合下界。代入 a=4、b=−1，三點的 SSE 為 0。若必須限制 a≤2，請改成 real a in [0,2] start 1。",
    ),
    "ja_JP": DomainHelp(
        "無制限、片側・両側境界に対応。 real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search は初期探索の尺度の目安で、結果は区間外にも出られます。start は初期値を指定し、境界を追加しません。search の両端は有限で、区間と start は in を満たす必要があります。start は search の外でもかまいません。",
        "整数、二値、離散変数、動的モデルと閉制約に対応。 fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "展開後 4096 変数まで。CMA-ES/IPOP は 200 次元超で対角共分散を使用。",
        "この例で a は非負、b は無制限です。初期値 3 は search [1,2] の外ですが下限を満たします。a=4、b=−1 で 3 点の SSE は 0 です。a≤2 を厳守するには real a in [0,2] start 1 に変更します。",
    ),
    "es_ES": DomainHelp(
        "Límites abiertos, unilaterales o finitos. real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search orienta la escala inicial y el resultado puede salir de ese intervalo. start fija un valor inicial sin añadir límites. Ambos extremos de search deben ser finitos y respetar in, al igual que start. El inicio puede quedar fuera de search.",
        "Admite enteros, variables binarias y discretas, modelos dinámicos y restricciones cerradas. fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "4096 parámetros. CMA-ES/IPOP usa covarianza diagonal por encima de 200 dimensiones activas.",
        "En el ejemplo a es no negativo y b no tiene límites. El valor inicial 3 está fuera de search [1,2] y cumple el mínimo. Con a=4 y b=−1 los tres puntos dan SSE 0. Para exigir a≤2 escriba real a in [0,2] start 1.",
    ),
    "de_DE": DomainHelp(
        "Ohne Grenzen, mit einer oder zwei Grenzen. real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search liefert einen anfänglichen Maßstab. Das Ergebnis darf außerhalb des Intervalls liegen. start legt den Anfangswert fest und ergänzt keine Grenzen. Beide Endpunkte von search müssen endlich sein und wie start die Grenzen von in einhalten. start darf außerhalb von search liegen.",
        "Unterstützt ganze, binäre und diskrete Variablen, dynamische Modelle und geschlossene Nebenbedingungen. fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "4096 Parameter. Ab 201 aktiven Dimensionen nutzt CMA-ES/IPOP diagonale Kovarianz.",
        "Hier gilt a≥0 und b ist unbeschränkt. Der Startwert 3 liegt außerhalb von search [1,2] und erfüllt die Untergrenze. Für a=4 und b=−1 liefern die drei Punkte SSE 0. Um a≤2 zu erzwingen, schreiben Sie real a in [0,2] start 1.",
    ),
    "fr_FR": DomainHelp(
        "Bornes absentes, simples ou doubles. real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search indique une échelle initiale et le résultat peut sortir de cet intervalle. start fixe une valeur initiale sans ajouter de borne. Les deux extrémités de search doivent être finies et respecter in, tout comme start. Le départ peut être hors de search.",
        "Accepte les variables entières, binaires et discrètes, les modèles dynamiques et contraintes fermées. fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "4096 paramètres. CMA-ES/IPOP utilise une covariance diagonale au-delà de 200 dimensions actives.",
        "Dans cet exemple a est positif ou nul et b est sans bornes. Le départ 3 se situe hors de search [1,2] et respecte la borne inférieure. Avec a=4 et b=−1 les trois points donnent une SSE de 0. Pour imposer a≤2, écrivez real a in [0,2] start 1.",
    ),
    "pt_BR": DomainHelp(
        "Sem limites, com um ou dois limites. real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search sugere a escala inicial e o resultado pode sair do intervalo. start define o valor inicial sem criar limites. As duas extremidades de search devem ser finitas e respeitar in, assim como start. O início pode ficar fora de search.",
        "Aceita inteiros, variáveis binárias e discretas, modelos dinâmicos e restrições fechadas. fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "4096 parâmetros. CMA-ES/IPOP usa covariância diagonal acima de 200 dimensões ativas.",
        "Aqui a é não negativo e b não tem limites. O início 3 fica fora de search [1,2] e respeita o mínimo. Para a=4 e b=−1, os três pontos fornecem SSE 0. Para impor a≤2, escreva real a in [0,2] start 1.",
    ),
    "ko_KR": DomainHelp(
        "무제한, 단측 및 양측 경계를 지원합니다. real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search는 초기 탐색 규모의 참고값이며 결과가 구간 밖으로 나갈 수 있습니다. start는 초기값을 지정하며 경계를 추가하지 않습니다. search 양 끝은 유한해야 하고 두 끝점과 start는 in을 만족해야 합니다. start는 search 밖에 있어도 됩니다.",
        "정수, 이진 및 이산 변수와 동적 모델 및 폐제약을 지원합니다. fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "최대 4096개 매개변수. 활성 차원이 200을 넘으면 CMA-ES/IPOP는 대각 공분산을 씁니다.",
        "위 예에서 a는 0 이상이고 b는 경계가 없습니다. 초기값 3은 search [1,2] 밖에 있지만 하한을 만족합니다. a=4, b=−1이면 세 점의 SSE는 0입니다. a≤2가 필수라면 real a in [0,2] start 1로 변경하세요.",
    ),
    "ru_RU": DomainHelp(
        "Без границ, с одной или двумя границами. real x · real x in [0,] · real x in [,5] · real x in [-4,4].",
        "search задаёт ориентир для начального масштаба поиска. Результат может выйти за этот интервал. start задаёт начальное значение без добавления границ. Оба конца search должны быть конечными и вместе со start удовлетворять in. Начальная точка может лежать вне search.",
        "Поддерживаются целые, бинарные и дискретные переменные, динамические модели и замкнутые ограничения. fit · minimize · maximize · solve · require · param require · tune patience = 100 · tune min_delta = 0.",
        "4096 параметров. При более чем 200 активных измерениях CMA-ES/IPOP использует диагональную ковариацию.",
        "В примере a неотрицателен, а b не ограничен. Начальное значение 3 лежит вне search [1,2] и удовлетворяет нижней границе. При a=4 и b=−1 три точки дают SSE 0. Чтобы обеспечить a≤2, напишите real a in [0,2] start 1.",
    ),
}
