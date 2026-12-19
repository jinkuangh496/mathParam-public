"""Read-only Python model examples and localized text for F1 and both handbooks."""

from typing import NamedTuple


LINE = '''question "Line"
predict python line
```
import mp

def line():
    return mp.k * mp.x
```
real k in [0, 2] start 0.5
fit y = line()
table (x, y) [
  1  1
  2  2
]'''

INLINE = '''question "Two tests"
predict python creep
```
import mp

def creep():
    t = mp.current
    end = mp.derived["v"] * t.meta["E"]
    return mp.grid(0.0, 1.0, disp=[0.0, end])
```
real k in [0, 2] start 0.5
given title = "Calibration"
let v = 2*k
fit disp = creep() align time linear
table "K01" (time, disp) with (E=2, tag="A") [
  0.0  0
  0.5  2
  1.0  4
]
table "K02" (time, disp) with (E=3, tag="B") [
  0.0  0
  0.5  3
  1.0  6
]
loss sse'''

EXTERNAL = '''question "Weighted absolute error"
predict python creep from "mp_model.py"
real k in [0, 2] start 0.5
fit disp weight w, mises = creep() align time linear
table "K01" (time, disp, mises, w) with (E=2) [
  0.5  1  2  2
  1.0  2  4  1
]
loss python score'''

MODULE = '''import mp


def creep():
    axis = [0.0, 1.0]
    end = mp.params["k"] * mp.meta["E"]
    return mp.curve(axis, disp=[0.0, end], mises=[0.0, 2*end])


def score(observed, predicted, weights):
    return float((weights * abs(predicted - observed)).sum())'''

# F1 examples must work when pasted without any companion files.
CUSTOM = EXTERNAL.replace(' from "mp_model.py"', "\n```\n" + MODULE + "\n```")

PATIENCE = """real x in [-3, 3] start 0
minimize (x-1)^2
using mpde
tune patience = 100
tune max_fe = 5000"""


class Guide(NamedTuple):
    heading: str
    entry: str
    scope: str
    columns: str
    constants: str
    names: str
    curve: str
    result: str
    builtin: str
    custom: str
    contract: str
    scores: str
    generate: str
    debug: str
    patience: str


GUIDES = {
    "zh_CN": Guide(
        "在预测函数中用 import mp 读取模型",
        "在内嵌 Python 或外部 .py 文件中写 import mp。用 fit disp = creep() align time linear 绑定零参入口。每组参数对每张拟合表调用一次，fit 左侧必须写响应名。 Python 局部变量、循环下标、数组和子函数不必在 MP 声明。只有需要由优化器改变且仅在 Python 中出现的 k 才须在 MP 声明为参数，例如 real k。声明是必要条件，单独声明并不充分，还须在预测或损失中实际使用 mp.k 或传入的 k。固定值可写 given k = 2，也可以直接在 Python 写 k = 2。F4 检查参数表，不会扫描 Python 局部变量来猜参数。",
        "在函数内读取 mp.current 和 mp.params[\"k\"]，表和参数都可能随调用变化。若改为显式传入整个目录 creep(table)，一次处理多表，按表号返回结果，此时没有当前表。",
        "t = mp.current 表示当前表。用 t.id、t.name、t.row_numbers 查原始表号、名称和行号。mp.table[1] 和 mp.table[\"K01\"] 按一基表号或唯一名称取表。t[\"time\"][:2] 取前两个输入值。mp.obs[\"disp\"] 是观测值，只用于核对，不要把它当作预测结果。",
        "given title = \"Calibration\" 为整题保存固定字符串，用 mp.given[\"title\"] 读取。表头后的 with (E=2, tag=\"A\") 只描述这张表，mp.meta[\"E\"] 等同于 t.meta[\"E\"]。文字可用来判断工况，不能参与数值运算。",
        "let v = 2*k 的值随参数变化，用 mp.derived[\"v\"] 读取。mp.k 和 mp.names[\"k\"] 可简写参数访问，mp.x 读取当前输入列 x。名称与模块属性冲突时，用 mp.params[\"k\"] 等分类映射。请将这些视图视为只读。",
        "逐行返回向量时省略 align。mp.curve(axis, disp=d, mises=s) 适用于严格递增的坐标。mp.grid(start, step, disp=d) 生成等距轴，第 i 点位于 start + i*step，i 从 0 开始，step 必须为正。响应名、长度要匹配，坐标须覆盖观测。",
        "初值 k=0.5 时 v=1。两表的终点分别为 2 和 3，time=0.5 处线性插值得 1 和 1.5。两表的平方误差和分别为 5 和 11.25，总 SSE=16.25。k=1 时两表都吻合。两次预测调用合计为一次联合求值。",
        "每题只选一个损失。默认 loss sse 累加加权平方误差。量级差别大的响应可用 loss std_sse 按各表各响应的观测标准差缩放。还可选 mse、rmse、mae、range_sse、rms_sse。",
        "用 loss python score 时，在预测入口所在模块顶层定义 def score(observed, predicted, weights):。三个只读一维数组已完成对齐和缺测筛选，按表、行、响应排列。函数自行应用权重，返回要最小化的有限非负标量。",
        "score 收到全题的有效观测，此时没有 mp.current。只用传入的三组数组计分，无须再次插值或填补缺测。不要返回残差向量、布尔值、NaN 或负数。两个文件保存在同一目录，先检查再授权。",
        "k=0.5 时依次比较每行的 disp 和 mises。观测为 [1, 2, 2, 4]，预测为 [0.5, 1, 1, 2]，权重为 [2, 1, 1, 1]。加权绝对误差和为 1 + 1 + 1 + 2 = 5。改用 loss sse 得 6.5。k=1 时均为 0。",
        "先写参数、fit 和 table，选“模型 → 生成 Python 代码”。按生成的变量名补全计算和 return，替换 raise NotImplementedError。若声明了自定义损失，也要实现 score。",
        "“求解 → 单步调试 Python”在初始点试算一次。单步进入可跟进子函数，单步跳过执行当前行，继续可恢复执行，停止可中止试算。在变量表查看类型、形状与元素。F4 静态检查为 0 FE，执行前仍需确认本次代码摘要。",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience 取整数 1–100000，默认 100。每轮只按实际最优可行目标判断。连续 101 轮无有效改善触发停滞，tune patience = 20 对应 21 轮。自适应算法当前窗口结束后仍可重启。目标命中、内部收敛或 tune max_fe 可能先结束。每轮可能消耗多次 FE。 tune patience = 100. tune min_delta = 0 最小改进量按原目标的绝对差计算，必须非负，默认 0，任何严格改善都有效。tune min_delta = 1e-6 表示相对于上次重置计数时的最优值，累计降低超过 0.000001 才重置，最大化时看累计增加。恰好相等不重置，微小改善仍保留在最优解中。它不改变约束容差、参数小数位或求根精度。",
    ),
    "en_US": Guide(
        "Read model data with import mp",
        "Write import mp in the inline module or external .py file. Bind a zero-argument entry with fit disp = creep() align time linear. Each candidate calls it once per fitted table. Always name the response on the left of fit. Python locals, arrays and loop indices need no MP declaration. For k used only in Python, declare real k only to optimize it. Also use mp.k in the model. A fixed k can be given k = 2 or a Python assignment.",
        "Read mp.current and mp.params[\"k\"] inside the function because both can change between calls. Passing the whole directory to creep(table) instead calls it once for all bound tables. Return results by table ID in that mode, where there is no current table.",
        "Set t = mp.current. Inspect t.id, t.name and t.row_numbers for the original ID, name and row numbers. mp.table[1] and mp.table[\"K01\"] select by one-based ID or unique name. t[\"time\"][:2] gives the first two input values. Use mp.obs[\"disp\"] to inspect observations and keep them separate from predictions.",
        "given title = \"Calibration\" sets a fixed string for the question. Read it with mp.given[\"title\"]. After the column names, with (E=2, tag=\"A\") sets conditions for one table. mp.meta[\"E\"] reads the same value as t.meta[\"E\"]. Use text for labels or branches and numeric values for arithmetic.",
        "let v = 2*k varies with the candidate. Read it with mp.derived[\"v\"]. mp.k and mp.names[\"k\"] access k directly. mp.x reads the current input column x. For a name that clashes with a module attribute use the specific mapping such as mp.params[\"k\"]. Treat all views as read-only.",
        "Omit align for a row-by-row vector. Use mp.curve(axis, disp=d, mises=s) for strictly increasing coordinates. mp.grid(start, step, disp=d) puts point i at start + i*step from i=0 with a positive step. Match response names and lengths and cover all observed coordinates.",
        "At k=0.5, v=1. The two endpoints are 2 and 3. Linear interpolation at time=0.5 gives 1 and 1.5. The tables contribute 5 and 11.25, so SSE=16.25. At k=1 both tables match exactly. Two predictor calls count as one joint evaluation.",
        "Choose one loss per question. The default loss sse sums weighted squared errors. For different response scales use loss std_sse to scale each response by its observed standard deviation within each table. Other choices are mse, rmse, mae, range_sse and rms_sse.",
        "For loss python score define def score(observed, predicted, weights): at the top level of the prediction module. The three read-only 1D arrays are aligned and masked in table, row, response order. Apply weights in the function and return a finite nonnegative scalar to minimize.",
        "score receives all valid observations together. There is no mp.current here. Use the three arguments directly without interpolating again or filling in missing values. Avoid residual vectors, booleans, NaN and negative scores. Save both files in one folder and check before granting trust.",
        "At k=0.5 each row contributes disp then mises. Observed values are [1, 2, 2, 4], predictions [0.5, 1, 1, 2] and weights [2, 1, 1, 1]. The weighted absolute error sums to 1 + 1 + 1 + 2 = 5. Switching to loss sse gives 6.5. Both are 0 at k=1.",
        "Write the parameters, fit and table, then choose Model → Generate Python code. Use the generated names to replace raise NotImplementedError with the calculation and return statement. Implement score too if you requested a custom loss.",
        "Solve → Step through Python runs one trial at the initial point. Step into follows a call, Step over executes the line, Continue resumes execution and Stop ends the trial. Inspect types, shapes and elements in the variables table. F4 costs 0 FE. Confirm the current code digest before execution.",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience is an integer from 1–100000, the default is 100. After 101 stalled rounds search can stop or restart its window. With tune patience = 20 this takes 21 rounds. A round can consume multiple FE. Other convergence checks or tune max_fe can stop it earlier. tune patience = 100. tune min_delta = 0 Minimum absolute gain since the last reset. Default 0. Only a strictly larger gain resets patience. Smaller gains still update the best point.",
    ),
    "zh_TW": Guide(
        "在預測函式中用 import mp 讀取模型",
        "在內嵌 Python 或外部 .py 檔中寫 import mp。以 fit disp = creep() align time linear 繫結無引數的入口。每組參數對每張擬合表各呼叫一次。fit 左側必須寫出響應名稱。 Python 區域變數、陣列與迴圈索引無須在 MP 宣告。僅在 Python 出現且需最佳化的 k 須宣告 real k，並實際使用 mp.k。固定值可用 given k = 2 或直接在 Python 賦值。",
        "在函式內讀取 mp.current 和 mp.params[\"k\"]，表與參數都可能隨呼叫改變。若改成將整個目錄傳給 creep(table)，一次處理多表，依表號回傳結果，此時沒有目前的表。",
        "t = mp.current 代表目前的表。以 t.id、t.name、t.row_numbers 查看原始表號、名稱與列號。mp.table[1] 與 mp.table[\"K01\"] 依從 1 起算的表號或唯一名稱取表。t[\"time\"][:2] 取前兩個輸入值。mp.obs[\"disp\"] 是供核對的觀測值，請勿當成預測結果。",
        "given title = \"Calibration\" 為整題設定固定字串，以 mp.given[\"title\"] 讀取。欄名後的 with (E=2, tag=\"A\") 只描述這張表，mp.meta[\"E\"] 等同於 t.meta[\"E\"]。文字可用於判斷工況，不能參與數值運算。",
        "let v = 2*k 的值隨參數改變，以 mp.derived[\"v\"] 讀取。mp.k 和 mp.names[\"k\"] 可直接讀取 k，mp.x 讀取目前的輸入欄 x。名稱與模組屬性衝突時，請用 mp.params[\"k\"] 等分類對照表。這些檢視僅供讀取。",
        "逐列回傳向量時省略 align。mp.curve(axis, disp=d, mises=s) 適用於嚴格遞增的座標。mp.grid(start, step, disp=d) 建立等距軸，第 i 點為 start + i*step，i 從 0 起算，step 須為正。響應名稱、長度要相符，座標須涵蓋觀測。",
        "初值 k=0.5 時 v=1。兩表的終點分別為 2 和 3，在 time=0.5 線性內插得到 1 和 1.5。各表平方誤差和為 5 和 11.25，合計 SSE=16.25。k=1 時兩表均吻合。兩次預測呼叫合計一次聯合求值。",
        "每題只選一項損失。預設 loss sse 加總加權平方誤差。響應量級相差大時可用 loss std_sse 依各表各響應的觀測標準差縮放。另可選 mse、rmse、mae、range_sse、rms_sse。",
        "使用 loss python score 時，在預測模組最外層定義 def score(observed, predicted, weights):。三個唯讀一維陣列已對齊並套用缺測遮罩，依表、資料列、響應排列。請在函式中套用權重，回傳要最小化的有限非負純量。",
        "score 一次收到全題的有效觀測，此時沒有 mp.current。直接用三個引數計分，無須再次內插或填補缺值。請勿回傳殘差向量、布林值、NaN 或負數。兩個檔案放在相同資料夾，先檢查再授權。",
        "k=0.5 時每列先比較 disp 再比較 mises。觀測為 [1, 2, 2, 4]，預測為 [0.5, 1, 1, 2]，權重為 [2, 1, 1, 1]。加權絕對誤差和為 1 + 1 + 1 + 2 = 5。改用 loss sse 得 6.5。k=1 時均為 0。",
        "先寫參數、fit 和 table，選「模型 → 產生 Python 程式碼」。依產生的變數名稱補上計算與 return，取代 raise NotImplementedError。若宣告了自訂損失，也要實作 score。",
        "「求解 → 單步偵錯 Python」會在初始點試算一次。逐步執行可進入子函式，逐步跳過會執行目前這一行，繼續可恢復執行，停止可中止試算。在變數表檢視型別、形狀和元素。F4 靜態檢查為 0 FE，執行前仍須確認本次程式碼摘要。",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience 是 1–100000 的整數，預設 100。連續 101 輪無改善可停止或重啟視窗。tune patience = 20 對應 21 輪。一輪可消耗多次 FE，內部收斂或 tune max_fe 可提前結束。 tune patience = 100. tune min_delta = 0 自上次重設後的累計絕對改善量須嚴格大於門檻才重設 patience。預設 0，微小改善仍保存。",
    ),
    "ja_JP": Guide(
        "import mp で予測関数からモデルを読み取る",
        "埋め込みコードまたは外部 .py ファイルに import mp と書きます。fit disp = creep() align time linear は引数なしの関数を各候補につき当てはめ対象の表ごとに 1 回呼びます。fit の左辺に応答名を明記します。 Python の局所変数や配列に MP 宣言は不要です。Python だけに現れる k を最適化する場合は real k と宣言し、計算で mp.k を使います。定数は given k = 2 または Python で設定します。",
        "表とパラメーターは呼び出しごとに変わるため、関数内で mp.current と mp.params[\"k\"] を読みます。表の一覧を creep(table) に渡す場合は全表を一括処理し、表番号ごとに結果を返します。この場合、現在の表はありません。",
        "t = mp.current と置くと、t.id、t.name、t.row_numbers で元の表番号、名前、行番号を確認できます。mp.table[1] と mp.table[\"K01\"] は 1 始まりの表番号または一意の名前で表を選びます。t[\"time\"][:2] は最初の入力 2 個です。mp.obs[\"disp\"] は確認用の観測値なので予測値として返さないでください。",
        "given title = \"Calibration\" は問題全体で固定の文字列です。mp.given[\"title\"] で読みます。列名の後の with (E=2, tag=\"A\") はその表の条件で、mp.meta[\"E\"] と t.meta[\"E\"] は同じ値です。文字列は条件分岐に使い、数値計算には数値を使います。",
        "let v = 2*k は候補に応じて変わり、mp.derived[\"v\"] で読みます。mp.k と mp.names[\"k\"] は k の短い参照方法です。mp.x は現在の入力列 x を指します。モジュール属性と名前が重なる場合は mp.params[\"k\"] などの専用マップを使います。各ビューは読み取り専用です。",
        "観測行順のベクトルでは align を省略します。厳密な昇順の座標には mp.curve(axis, disp=d, mises=s) を使います。mp.grid(start, step, disp=d) の i 番目の点は start + i*step で、i は 0 始まり、step は正です。応答名と長さを合わせ、観測範囲を覆います。",
        "初期値 k=0.5 で v=1 です。各表の終点は 2 と 3、time=0.5 の線形補間値は 1 と 1.5 です。二乗誤差和は 5 と 11.25 で合計 SSE=16.25 です。k=1 なら両表とも一致します。予測を 2 回呼んで全体の評価 1 回です。",
        "損失は問題ごとに 1 つ選びます。既定の loss sse は重み付き二乗誤差の和です。尺度が違う場合は loss std_sse で表と応答ごとの観測標準偏差を使って標準化できます。ほかに mse、rmse、mae、range_sse、rms_sse があります。",
        "loss python score では予測モジュールのトップレベルに def score(observed, predicted, weights): を定義します。読み取り専用の 1 次元配列 3 本は整列と欠測マスク適用後の表、行、応答の順です。関数内で重みを適用し、最小化する有限の非負スカラーを返します。",
        "score には全表の有効な観測が一度に渡され、mp.current はありません。再補間や欠測の補完は不要です。残差ベクトル、真偽値、NaN、負の値は返せません。両ファイルを同じフォルダーに保存し、確認してから実行を許可します。",
        "k=0.5 で各行の disp、mises の順に並べると、観測は [1, 2, 2, 4]、予測は [0.5, 1, 1, 2]、重みは [2, 1, 1, 1] です。重み付き絶対誤差の和は 1 + 1 + 1 + 2 = 5 です。loss sse に変えると 6.5 です。k=1 ではどちらも 0 です。",
        "パラメーター、fit、table を書き、「モデル → Python コードを生成」を選びます。生成された変数名に合わせて raise NotImplementedError を計算と return に置き換えます。独自の損失を指定した場合は score も実装します。",
        "「求解 → Python をステップ実行」で初期点を 1 回試算します。ステップインは関数内に入り、ステップオーバーは現在行を実行します。続行で再開、停止で終了します。変数表で型、形状、要素を確認します。F4 は 0 FE です。実行前に今回のコードのダイジェストを確認します。",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience は整数 1–100000、既定値 100。改善が 101 回続けて無いと停止または再開します。tune patience = 20 なら 21 回です。各回で複数の FE を使い、収束や tune max_fe で先に停止することもあります。 tune patience = 100. tune min_delta = 0 前回リセットからの絶対改善量がしきい値を超えた場合のみ patience をリセットします。既定値は 0 で小さな改善も保存します。",
    ),
    "es_ES": Guide(
        "Leer el modelo con import mp",
        "Escriba import mp en el módulo incrustado o en el archivo .py externo. fit disp = creep() align time linear llama a la función sin argumentos una vez por tabla ajustada y por candidato. Indique la respuesta a la izquierda de fit. Las variables locales de Python no requieren declaración en MP. Para optimizar k si solo aparece en Python, declare real k y utilice mp.k. Para una constante use given k = 2 o asígnela en Python.",
        "Lea mp.current y mp.params[\"k\"] dentro de la función porque cambian entre llamadas. Si pasa el directorio completo a creep(table), la función procesa todas las tablas en una llamada y devuelve resultados por número de tabla. En ese caso no hay tabla actual.",
        "Con t = mp.current consulte t.id, t.name y t.row_numbers para ver el número original, el nombre y las filas. mp.table[1] y mp.table[\"K01\"] seleccionan por número desde 1 o por nombre único. t[\"time\"][:2] toma las dos primeras entradas. Use mp.obs[\"disp\"] para comprobar las observaciones y manténgalas separadas de las predicciones.",
        "given title = \"Calibration\" fija un texto para todo el problema. Se lee con mp.given[\"title\"]. Tras las columnas, with (E=2, tag=\"A\") define condiciones de una tabla. mp.meta[\"E\"] equivale a t.meta[\"E\"]. Use texto para distinguir casos y números para calcular.",
        "let v = 2*k cambia con cada candidato. Se lee con mp.derived[\"v\"]. mp.k y mp.names[\"k\"] dan acceso a k. mp.x contiene la columna de entrada x actual. Si un nombre coincide con un atributo del módulo, use el grupo correspondiente, como mp.params[\"k\"]. Las vistas son de solo lectura.",
        "Omita align si devuelve un vector por filas. Use mp.curve(axis, disp=d, mises=s) con coordenadas estrictamente crecientes. En mp.grid(start, step, disp=d) el punto i está en start + i*step desde i=0, con paso positivo. Respete nombres y longitudes y cubra las coordenadas observadas.",
        "Con k=0.5, v=1. Los extremos valen 2 y 3. La interpolación lineal en time=0.5 da 1 y 1.5. Las tablas aportan 5 y 11.25, en total SSE=16.25. Con k=1 ambas coinciden. Dos llamadas de predicción forman una evaluación conjunta.",
        "Elija una pérdida por problema. Por defecto loss sse suma los errores cuadrados ponderados. Si las escalas difieren, loss std_sse usa la desviación típica observada de cada respuesta por tabla. También existen mse, rmse, mae, range_sse y rms_sse.",
        "Para loss python score defina def score(observed, predicted, weights): en el nivel superior del módulo de predicción. Los tres vectores de solo lectura ya están alineados y filtrados, en orden de tabla, fila y respuesta. Aplique los pesos en la función y devuelva un escalar finito no negativo que se minimizará.",
        "score recibe todas las observaciones válidas juntas. No hay mp.current. Use los tres argumentos sin volver a interpolar ni rellenar datos ausentes. Evite vectores de residuos, booleanos, NaN y valores negativos. Guarde ambos archivos en la misma carpeta y compruébelos antes de autorizar la ejecución.",
        "Con k=0.5, cada fila aporta primero disp y luego mises. Las observaciones son [1, 2, 2, 4], las predicciones [0.5, 1, 1, 2] y los pesos [2, 1, 1, 1]. La suma ponderada de errores absolutos es 1 + 1 + 1 + 2 = 5. Con loss sse resulta 6.5. Ambas dan 0 con k=1.",
        "Escriba los parámetros, fit y table y elija Modelo → Generar código Python. Use los nombres generados para sustituir raise NotImplementedError por el cálculo y return. Si pidió una pérdida propia, implemente también score.",
        "Resolver → Depurar Python paso a paso ejecuta una prueba en el punto inicial. Paso a paso por instrucciones entra en la función, el paso por procedimientos ejecuta la línea, Continuar reanuda y Detener finaliza la prueba. Consulte tipos, formas y elementos en la tabla de variables. F4 cuesta 0 FE. Confirme el resumen del código actual antes de ejecutar.",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience es un entero de 1–100000, por defecto 100. Tras 101 rondas sin mejora se puede detener o reiniciar. Con tune patience = 20 son 21 rondas. Cada ronda consume varias FE y tune max_fe puede detener antes. tune patience = 100. tune min_delta = 0 Ganancia absoluta desde el último reinicio. Por defecto 0. Solo una ganancia estrictamente mayor reinicia patience. Se conserva el mejor punto.",
    ),
    "de_DE": Guide(
        "Modelldaten mit import mp lesen",
        "Schreiben Sie import mp in das eingebettete Modul oder die externe .py-Datei. fit disp = creep() align time linear ruft die Funktion ohne Argumente je Kandidat einmal pro angepasster Tabelle auf. Nennen Sie die Antwort links von fit. Lokale Python-Variablen brauchen keine MP-Deklaration. Um ein nur in Python vorkommendes k zu optimieren, real k deklarieren und mp.k verwenden. Konstanten mit given k = 2 oder direkt in Python setzen.",
        "Lesen Sie mp.current und mp.params[\"k\"] innerhalb der Funktion, da sich beide von Aufruf zu Aufruf ändern können. Bei creep(table) wird das gesamte Verzeichnis auf einmal verarbeitet. Geben Sie die Ergebnisse nach Tabellennummer zurück. In diesem Fall gibt es keine aktuelle Tabelle.",
        "Mit t = mp.current liefern t.id, t.name und t.row_numbers die ursprüngliche Nummer, den Namen und die Zeilennummern. mp.table[1] und mp.table[\"K01\"] wählen nach Nummer ab 1 oder eindeutigem Namen. t[\"time\"][:2] liefert die ersten zwei Eingaben. Prüfen Sie Messwerte über mp.obs[\"disp\"] und halten Sie sie getrennt von den Vorhersagen.",
        "given title = \"Calibration\" legt eine feste Zeichenkette für die Aufgabe fest. Lesen Sie sie mit mp.given[\"title\"]. Nach den Spalten setzt with (E=2, tag=\"A\") Bedingungen für eine Tabelle. mp.meta[\"E\"] entspricht t.meta[\"E\"]. Nutzen Sie Text zur Fallunterscheidung und Zahlen zum Rechnen.",
        "let v = 2*k ändert sich mit dem Kandidaten. Lesen Sie v über mp.derived[\"v\"]. mp.k und mp.names[\"k\"] greifen direkt auf k zu. mp.x liefert die aktuelle Eingabespalte x. Bei Namenskonflikten mit Modulattributen verwenden Sie gezielt etwa mp.params[\"k\"]. Alle Ansichten sind schreibgeschützt.",
        "Lassen Sie align bei einem Vektor in Zeilenreihenfolge weg. Verwenden Sie mp.curve(axis, disp=d, mises=s) für streng steigende Koordinaten. Bei mp.grid(start, step, disp=d) liegt Punkt i bei start + i*step ab i=0 mit positiver Schrittweite. Namen und Längen müssen passen und die Achse muss alle Messpunkte abdecken.",
        "Bei k=0.5 ist v=1. Die Endwerte sind 2 und 3. Lineare Interpolation bei time=0.5 ergibt 1 und 1.5. Die Tabellen tragen 5 und 11.25 bei, zusammen SSE=16.25. Bei k=1 stimmen beide Tabellen genau überein. Zwei Modellaufrufe ergeben eine gemeinsame Auswertung.",
        "Wählen Sie einen Verlust pro Aufgabe. Standardmäßig summiert loss sse die gewichteten Fehlerquadrate. Bei verschiedenen Skalen verwendet loss std_sse die beobachtete Standardabweichung je Tabelle und Antwort. Weitere Optionen sind mse, rmse, mae, range_sse und rms_sse.",
        "Definieren Sie für loss python score die Funktion def score(observed, predicted, weights): auf oberster Ebene des Vorhersagemoduls. Die drei schreibgeschützten eindimensionalen Arrays sind bereits ausgerichtet und maskiert, geordnet nach Tabelle, Zeile und Antwort. Wenden Sie die Gewichte selbst an und liefern Sie einen endlichen nichtnegativen Skalar zur Minimierung.",
        "score erhält alle gültigen Messwerte gemeinsam. Hier gibt es kein mp.current. Verwenden Sie die Argumente direkt ohne erneute Interpolation oder Ersetzung fehlender Werte. Geben Sie weder Residuenvektoren noch Wahrheitswerte, NaN oder negative Werte zurück. Speichern Sie beide Dateien im selben Ordner und prüfen Sie sie vor der Freigabe.",
        "Bei k=0.5 liefert jede Zeile erst disp, dann mises. Messwerte [1, 2, 2, 4], Vorhersagen [0.5, 1, 1, 2] und Gewichte [2, 1, 1, 1] ergeben die gewichtete absolute Fehlersumme 1 + 1 + 1 + 2 = 5. Mit loss sse ergibt sich 6.5. Bei k=1 sind beide Werte 0.",
        "Schreiben Sie Parameter, fit und table und wählen Sie Modell → Python-Code erzeugen. Ersetzen Sie raise NotImplementedError anhand der erzeugten Namen durch Berechnung und return. Implementieren Sie bei eigenem Verlust auch score.",
        "Lösen → Python schrittweise debuggen führt einen Test am Startpunkt aus. Einzelschritt führt in die Funktion, Überspringen führt die Zeile aus, Fortsetzen setzt den Test fort und Stopp beendet ihn. Prüfen Sie Typen, Formen und Elemente in der Variablentabelle. F4 kostet 0 FE. Bestätigen Sie vor der Ausführung die aktuelle Prüfsumme.",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience ist ganzzahlig von 1–100000, Standard 100. Nach 101 Runden ohne Verbesserung kann die Suche enden oder neu starten. Bei tune patience = 20 sind es 21 Runden. Jede Runde benötigt mehrere FE, tune max_fe kann früher stoppen. tune patience = 100. tune min_delta = 0 Absoluter Gewinn seit dem letzten Zurücksetzen. Standard 0. Nur ein größerer Gewinn setzt patience zurück. Der Bestwert bleibt erhalten.",
    ),
    "fr_FR": Guide(
        "Lire le modèle avec import mp",
        "Écrivez import mp dans le module intégré ou le fichier .py externe. fit disp = creep() align time linear appelle la fonction sans argument une fois par table ajustée et par candidat. Nommez la réponse à gauche de fit. Les variables locales Python ne demandent aucune déclaration MP. Pour optimiser k présent seulement dans Python, déclarez real k et utilisez mp.k. Pour une constante, utilisez given k = 2 ou une affectation Python.",
        "Lisez mp.current et mp.params[\"k\"] dans la fonction car ils peuvent changer entre deux appels. Si vous passez le répertoire complet à creep(table), un appel traite toutes les tables. Renvoyez les résultats par numéro de table. Ce mode n’a pas de table courante.",
        "Avec t = mp.current, t.id, t.name et t.row_numbers donnent le numéro, le nom et les lignes d’origine. mp.table[1] et mp.table[\"K01\"] sélectionnent une table par numéro à partir de 1 ou par nom unique. t[\"time\"][:2] donne les deux premières entrées. Réservez mp.obs[\"disp\"] au contrôle des observations, séparément des prévisions.",
        "given title = \"Calibration\" fixe un texte pour toute la question. Lisez-le avec mp.given[\"title\"]. Après les colonnes, with (E=2, tag=\"A\") décrit les conditions de cette table. mp.meta[\"E\"] équivaut à t.meta[\"E\"]. Utilisez le texte pour distinguer les cas et les nombres pour les calculs.",
        "let v = 2*k varie avec le candidat. Lisez cette valeur avec mp.derived[\"v\"]. mp.k et mp.names[\"k\"] donnent accès à k. mp.x lit la colonne d’entrée x courante. En cas de conflit avec un attribut du module, utilisez la catégorie précise, par exemple mp.params[\"k\"]. Ces vues sont en lecture seule.",
        "Omettez align pour un vecteur dans l’ordre des lignes. Utilisez mp.curve(axis, disp=d, mises=s) pour des coordonnées strictement croissantes. mp.grid(start, step, disp=d) place le point i à start + i*step dès i=0 avec un pas positif. Respectez noms et longueurs et couvrez toutes les observations.",
        "Pour k=0.5, v=1. Les valeurs finales sont 2 et 3. L’interpolation linéaire à time=0.5 donne 1 et 1.5. Les tables contribuent à hauteur de 5 et 11.25, soit SSE=16.25. Pour k=1 les deux tables concordent. Deux appels de prévision comptent pour une évaluation conjointe.",
        "Choisissez une perte par question. Par défaut loss sse somme les carrés pondérés des erreurs. Pour des échelles différentes, loss std_sse utilise l’écart type observé par table et par réponse. Les autres choix sont mse, rmse, mae, range_sse et rms_sse.",
        "Pour loss python score définissez def score(observed, predicted, weights): au premier niveau du module de prévision. Les trois vecteurs en lecture seule sont alignés et filtrés dans l’ordre table, ligne, réponse. Appliquez les poids dans la fonction et renvoyez un scalaire fini positif ou nul à minimiser.",
        "score reçoit ensemble toutes les observations valides. Il n’y a pas de mp.current. Utilisez les arguments sans nouvelle interpolation ni remplacement des données manquantes. Évitez les vecteurs de résidus, les booléens, NaN et les valeurs négatives. Enregistrez les deux fichiers dans le même dossier et vérifiez-les avant d’autoriser l’exécution.",
        "Pour k=0.5, chaque ligne fournit disp puis mises. Les observations [1, 2, 2, 4], les prévisions [0.5, 1, 1, 2] et les poids [2, 1, 1, 1] donnent une somme pondérée des erreurs absolues de 1 + 1 + 1 + 2 = 5. Avec loss sse on obtient 6.5. Les deux valent 0 pour k=1.",
        "Écrivez les paramètres, fit et table, puis sélectionnez Modèle → Générer le code Python. Utilisez les noms générés pour remplacer raise NotImplementedError par le calcul et return. Implémentez aussi score si vous avez demandé une perte personnalisée.",
        "Résolution → Déboguer Python pas à pas lance un essai au point initial. Le pas détaillé entre dans la fonction, le pas principal exécute la ligne, Continuer reprend et Arrêter termine l’essai. Consultez les types, les dimensions et les éléments dans la table des variables. F4 coûte 0 FE. Confirmez l’empreinte du code avant exécution.",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience est un entier de 1–100000, par défaut 100. Après 101 tours sans progrès, arrêt ou redémarrage. Avec tune patience = 20, il faut 21 tours. Un tour consomme plusieurs FE et tune max_fe peut arrêter avant. tune patience = 100. tune min_delta = 0 Gain absolu depuis la dernière remise à zéro. Par défaut 0. Seul un gain strictement supérieur réinitialise patience. Le meilleur point est conservé.",
    ),
    "pt_BR": Guide(
        "Ler o modelo com import mp",
        "Escreva import mp no módulo embutido ou no arquivo .py externo. fit disp = creep() align time linear chama a função sem argumentos uma vez por tabela ajustada e por candidato. Nomeie a resposta à esquerda de fit. Variáveis locais de Python dispensam declaração em MP. Para otimizar k usado apenas em Python, declare real k e use mp.k no cálculo. Fixe constantes com given k = 2 ou diretamente em Python.",
        "Leia mp.current e mp.params[\"k\"] dentro da função porque podem mudar entre chamadas. Ao passar o diretório inteiro para creep(table), uma chamada processa todas as tabelas. Retorne os resultados por número da tabela. Nesse modo não há tabela atual.",
        "Com t = mp.current, consulte t.id, t.name e t.row_numbers para ver o número, o nome e as linhas de origem. mp.table[1] e mp.table[\"K01\"] selecionam por número a partir de 1 ou por nome único. t[\"time\"][:2] traz as duas primeiras entradas. Use mp.obs[\"disp\"] para conferir as observações e mantenha-as separadas das previsões.",
        "given title = \"Calibration\" define um texto fixo para a questão. Leia-o com mp.given[\"title\"]. Após as colunas, with (E=2, tag=\"A\") define condições de uma tabela. mp.meta[\"E\"] equivale a t.meta[\"E\"]. Use texto para distinguir casos e números nos cálculos.",
        "let v = 2*k muda com o candidato. Leia o valor com mp.derived[\"v\"]. mp.k e mp.names[\"k\"] dão acesso a k. mp.x lê a coluna de entrada x atual. Se o nome coincidir com um atributo do módulo, use o grupo específico, como mp.params[\"k\"]. As visualizações são somente para leitura.",
        "Omita align para um vetor na ordem das linhas. Use mp.curve(axis, disp=d, mises=s) para coordenadas estritamente crescentes. mp.grid(start, step, disp=d) coloca o ponto i em start + i*step desde i=0, com passo positivo. Confira nomes, comprimentos e cobertura das observações.",
        "Com k=0.5, v=1. Os valores finais são 2 e 3. A interpolação linear em time=0.5 fornece 1 e 1.5. As tabelas contribuem com 5 e 11.25, totalizando SSE=16.25. Com k=1 ambas coincidem. Duas chamadas de previsão formam uma avaliação conjunta.",
        "Escolha uma perda por questão. Por padrão loss sse soma os erros quadráticos ponderados. Para escalas diferentes, loss std_sse usa o desvio padrão observado por tabela e resposta. Outras opções são mse, rmse, mae, range_sse e rms_sse.",
        "Para loss python score defina def score(observed, predicted, weights): no nível superior do módulo de previsão. Os três vetores somente para leitura já estão alinhados e filtrados na ordem tabela, linha e resposta. Aplique os pesos na função e retorne um escalar finito não negativo a minimizar.",
        "score recebe todas as observações válidas em conjunto. Não há mp.current. Use os argumentos sem interpolar novamente nem preencher valores ausentes. Evite vetores de resíduos, booleanos, NaN e valores negativos. Salve os dois arquivos na mesma pasta e confira antes de autorizar.",
        "Com k=0.5, cada linha fornece disp e depois mises. As observações [1, 2, 2, 4], as previsões [0.5, 1, 1, 2] e os pesos [2, 1, 1, 1] dão uma soma ponderada dos erros absolutos de 1 + 1 + 1 + 2 = 5. Com loss sse o resultado é 6.5. Ambos valem 0 com k=1.",
        "Escreva os parâmetros, fit e table e escolha Modelo → Gerar código Python. Use os nomes gerados para substituir raise NotImplementedError pelo cálculo e por return. Se solicitou uma perda personalizada, implemente também score.",
        "Resolver → Depurar Python passo a passo executa um teste no ponto inicial. Entrar segue a chamada, Avançar executa a linha, Continuar retoma a execução e Parar encerra o teste. Confira tipos, formas e elementos na tabela de variáveis. F4 custa 0 FE. Confirme o resumo do código atual antes da execução.",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience é inteiro de 1–100000, padrão 100. Após 101 rodadas sem melhoria, a busca pode parar ou reiniciar. Com tune patience = 20 são 21 rodadas. Cada rodada usa várias FE e tune max_fe pode parar antes. tune patience = 100. tune min_delta = 0 Ganho absoluto desde o último reinício. Padrão 0. Apenas ganho estritamente maior reinicia patience. O melhor ponto é preservado.",
    ),
    "ko_KR": Guide(
        "import mp로 모델 읽기",
        "내장 모듈이나 외부 .py 파일에 import mp를 작성합니다. fit disp = creep() align time linear는 후보마다 피팅할 표별로 인수 없는 함수를 한 번씩 호출합니다. fit 왼쪽에는 응답 이름을 명시합니다. Python 지역 변수는 MP에 선언할 필요가 없습니다. Python에만 있는 k를 최적화하려면 real k로 선언하고 mp.k를 계산에 사용하세요. 상수는 given k = 2 또는 Python에서 지정하세요.",
        "호출마다 표와 매개변수가 달라질 수 있으므로 함수 안에서 mp.current와 mp.params[\"k\"]를 읽습니다. 전체 목록을 creep(table)에 넘기면 모든 표를 한 번에 처리하고 표 번호별로 결과를 반환합니다. 이때는 현재 표가 없습니다.",
        "t = mp.current로 두면 t.id, t.name, t.row_numbers에서 원래 표 번호, 이름, 행 번호를 확인할 수 있습니다. mp.table[1]과 mp.table[\"K01\"]은 1부터 시작하는 표 번호나 고유 이름으로 표를 선택합니다. t[\"time\"][:2]는 처음 두 입력값입니다. mp.obs[\"disp\"]는 확인용 관측값이므로 예측값과 구분하세요.",
        "given title = \"Calibration\"은 문제 전체에 고정된 문자열을 지정합니다. mp.given[\"title\"]로 읽습니다. 열 이름 뒤의 with (E=2, tag=\"A\")는 해당 표의 조건입니다. mp.meta[\"E\"]와 t.meta[\"E\"]는 같습니다. 문자열은 조건 분기에 사용하고 계산에는 숫자를 쓰세요.",
        "let v = 2*k는 후보에 따라 바뀌며 mp.derived[\"v\"]로 읽습니다. mp.k와 mp.names[\"k\"]로 k에 접근하고 mp.x로 현재 입력 열 x를 읽습니다. 모듈 속성과 이름이 겹치면 mp.params[\"k\"]처럼 분류별로 접근하세요. 모든 뷰는 읽기 전용입니다.",
        "행 순서대로 벡터를 반환하면 align을 생략합니다. 좌표가 엄격히 증가하면 mp.curve(axis, disp=d, mises=s)를 씁니다. mp.grid(start, step, disp=d)의 i번째 점은 start + i*step이고 i는 0부터 시작하며 step은 양수입니다. 응답 이름과 길이를 맞추고 모든 관측 좌표를 포함하세요.",
        "k=0.5에서 v=1입니다. 두 표의 끝값은 2와 3이며 time=0.5의 선형 보간값은 1과 1.5입니다. 두 표의 제곱 오차 합은 5와 11.25이므로 전체 SSE=16.25입니다. k=1이면 두 표 모두 일치합니다. 두 번의 예측 호출이 한 번의 공동 평가입니다.",
        "문제마다 손실 하나를 선택합니다. 기본 loss sse는 가중 제곱 오차를 합합니다. 응답 척도가 다르면 loss std_sse로 표와 응답별 관측 표준편차를 사용합니다. mse, rmse, mae, range_sse, rms_sse도 선택할 수 있습니다.",
        "loss python score를 쓰려면 예측 모듈 최상위에 def score(observed, predicted, weights):를 정의합니다. 읽기 전용 1차원 배열 세 개는 정렬과 결측 마스킹을 거쳐 표, 행, 응답 순서로 배치됩니다. 함수에서 가중치를 적용하고 최소화할 유한한 음이 아닌 스칼라를 반환합니다.",
        "score는 유효한 관측값 전체를 한꺼번에 받으므로 mp.current가 없습니다. 다시 보간하거나 결측값을 채우지 말고 세 인수를 그대로 쓰세요. 잔차 벡터, 불리언, NaN, 음수는 반환할 수 없습니다. 두 파일을 같은 폴더에 저장하고 검사한 뒤 실행을 승인하세요.",
        "k=0.5에서 각 행의 disp, mises 순으로 관측값은 [1, 2, 2, 4], 예측값은 [0.5, 1, 1, 2], 가중치는 [2, 1, 1, 1]입니다. 가중 절대 오차 합은 1 + 1 + 1 + 2 = 5입니다. loss sse로 바꾸면 6.5입니다. k=1이면 둘 다 0입니다.",
        "매개변수와 fit, table을 작성하고 모델 → Python 코드 생성을 선택합니다. 생성된 변수명에 맞춰 raise NotImplementedError를 계산과 return으로 바꿉니다. 사용자 지정 손실을 요청했다면 score도 구현합니다.",
        "풀이 → Python 단계별 디버깅으로 초기점에서 한 번 시험합니다. 한 단계씩 들어가기는 함수 내부로 이동하고 프로시저 단위 실행은 현재 줄을 실행합니다. 계속은 실행을 재개하고 중지는 시험을 끝냅니다. 변수 표에서 형식, 모양, 원소를 확인합니다. F4는 0 FE이며 실행 전에 현재 코드의 해시를 확인합니다.",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience는 1–100000 정수이고 기본값은 100입니다. 개선 없이 101회가 지나면 중지하거나 다시 시작합니다. tune patience = 20이면 21회입니다. 한 회에 여러 FE를 사용하며 tune max_fe로 먼저 종료할 수 있습니다. tune patience = 100. tune min_delta = 0 직전 초기화 후 절대 개선량이 기준을 초과할 때만 patience를 초기화합니다. 기본값은 0이며 최적점은 유지됩니다.",
    ),
    "ru_RU": Guide(
        "Чтение модели через import mp",
        "Добавьте import mp во встроенный модуль или внешний файл .py. Запись fit disp = creep() align time linear вызывает функцию без аргументов один раз для каждой подгоняемой таблицы на каждый набор параметров. Слева от fit укажите имя отклика. Локальные переменные Python не требуют объявления в MP. Для оптимизации k, встречающегося только в Python, объявите real k и используйте mp.k в расчёте. Константы задавайте через given k = 2 или в Python.",
        "Читайте mp.current и mp.params[\"k\"] внутри функции, поскольку они меняются между вызовами. При передаче всего каталога в creep(table) один вызов обрабатывает все таблицы. Верните результаты по номерам таблиц. Текущей таблицы в этом режиме нет.",
        "При t = mp.current поля t.id, t.name и t.row_numbers дают исходный номер таблицы, имя и номера строк. mp.table[1] и mp.table[\"K01\"] выбирают таблицу по номеру от 1 или уникальному имени. t[\"time\"][:2] даёт первые два входных значения. Используйте mp.obs[\"disp\"] для сверки наблюдений отдельно от прогнозов.",
        "given title = \"Calibration\" задаёт постоянную строку для всей задачи. Читайте её через mp.given[\"title\"]. После списка столбцов with (E=2, tag=\"A\") задаёт условия одной таблицы. mp.meta[\"E\"] равнозначно t.meta[\"E\"]. Для выбора ветви используйте текст, для вычислений нужны числа.",
        "Значение let v = 2*k зависит от кандидата и доступно через mp.derived[\"v\"]. mp.k и mp.names[\"k\"] дают доступ к k. mp.x читает текущий входной столбец x. При совпадении имени с атрибутом модуля укажите группу, например mp.params[\"k\"]. Представления доступны только для чтения.",
        "Опустите align для вектора в порядке строк. Для строго возрастающих координат используйте mp.curve(axis, disp=d, mises=s). В mp.grid(start, step, disp=d) точка i равна start + i*step, отсчёт с i=0, шаг положительный. Согласуйте имена и длины откликов и покройте все координаты наблюдений.",
        "При k=0.5 получаем v=1. Конечные значения равны 2 и 3. Линейная интерполяция при time=0.5 даёт 1 и 1.5. Вклады таблиц равны 5 и 11.25, всего SSE=16.25. При k=1 обе таблицы совпадают с прогнозом. Два вызова модели составляют одну совместную оценку.",
        "Для задачи выберите одну функцию потерь. По умолчанию loss sse суммирует взвешенные квадраты ошибок. Для разных масштабов loss std_sse использует стандартное отклонение наблюдений по таблице и отклику. Доступны также mse, rmse, mae, range_sse и rms_sse.",
        "Для loss python score определите def score(observed, predicted, weights): на верхнем уровне модуля прогноза. Три одномерных массива только для чтения уже выровнены и отфильтрованы в порядке таблица, строка, отклик. Примените веса внутри функции и верните конечный неотрицательный скаляр для минимизации.",
        "score получает все допустимые наблюдения вместе. Здесь нет mp.current. Используйте три аргумента без повторной интерполяции и заполнения пропусков. Не возвращайте вектор невязок, логическое значение, NaN или отрицательное число. Сохраните оба файла в одной папке и проверьте перед запуском.",
        "При k=0.5 в каждой строке сначала идёт disp, затем mises. Наблюдения [1, 2, 2, 4], прогнозы [0.5, 1, 1, 2] и веса [2, 1, 1, 1] дают взвешенную сумму абсолютных ошибок 1 + 1 + 1 + 2 = 5. С loss sse получается 6.5. При k=1 оба значения равны 0.",
        "Задайте параметры, fit и table и выберите «Модель → Создать код Python». Используйте созданные имена переменных и замените raise NotImplementedError вычислением и return. Для собственной функции потерь реализуйте также score.",
        "«Решение → Пошаговая отладка Python» выполняет одну пробу в начальной точке. Шаг с заходом открывает вызванную функцию, шаг с обходом выполняет строку, продолжение возобновляет выполнение, остановка завершает пробу. В таблице переменных проверьте типы, размеры и элементы. F4 расходует 0 FE. До запуска подтвердите текущий хеш кода.",
        "mpde · jso · lshade · shade · nl_shade_lbc · l_srtde · cma_es_ipop. patience — целое 1–100000, по умолчанию 100. После 101 раунда без улучшений возможна остановка или перезапуск. При tune patience = 20 это 21 раунд. Раунд расходует несколько FE, tune max_fe может остановить раньше. tune patience = 100. tune min_delta = 0 Абсолютный выигрыш с последнего сброса. По умолчанию 0. Только строго больший выигрыш сбрасывает patience. Лучшая точка сохраняется.",
    ),
}


_BREAKPOINT_HELP = {
    "zh_CN": "暂停时单击可执行行的行号，或点源码后按 F9，切换红点。F5 运行到下一次命中或试算结束，F10 执行当前行，F11 进入子函数。暂停发生在执行前。变量表会标亮等号左侧的名称，首次赋值前显示“待赋值”。",
    "zh_TW": "暫停時按一下可執行行的行號，或點選原始碼後按 F9，切換紅點。F5 執行到下次命中或試算結束，F10 執行目前行，F11 進入子函式。暫停發生在執行前。變數表會標示等號左側的名稱，首次賦值前標示尚未賦值。",
    "en_US": "While paused, click an executable line number or select the line and press F9 to toggle a red dot. F5 runs to the next hit or the end, F10 steps over and F11 steps into a call. The stop precedes execution. The variable grid highlights assignment targets and marks new names as unassigned.",
    "ja_JP": "一時停止中に実行可能な行番号をクリックするか、行を選んで F9 を押すと赤い印を切り替えます。F5 で次の停止位置または終了まで実行し、F10 で次の行へ、F11 で関数内へ進みます。実行前に停止し、変数表で左辺を強調します。初回は代入前と表示されます。",
    "es_ES": "En pausa, pulse un número de línea ejecutable o elija la línea y pulse F9 para alternar el punto rojo. F5 continúa hasta la próxima parada o el final, F10 avanza una línea y F11 entra en la función. La pausa precede a la ejecución. La tabla resalta las variables de la izquierda e indica si aún no tienen valor.",
    "de_DE": "In der Pause auf eine ausführbare Zeilennummer klicken oder die Zeile wählen und F9 drücken, um den roten Punkt umzuschalten. F5 läuft bis zum nächsten Halt oder Ende, F10 geht zur nächsten Zeile und F11 in die Funktion. Der Halt erfolgt vor der Ausführung. Die Tabelle hebt die Zuweisungsziele hervor und kennzeichnet neue Namen ohne Wert.",
    "fr_FR": "En pause, cliquez sur le numéro d’une ligne exécutable ou choisissez cette ligne puis appuyez sur F9 pour activer ou retirer le point rouge. F5 reprend jusqu’au prochain arrêt ou à la fin, F10 avance d’une ligne et F11 entre dans la fonction. L’arrêt précède l’exécution. Le tableau surligne les cibles et signale les variables sans valeur.",
    "pt_BR": "Em pausa, clique no número de uma linha executável ou selecione a linha e pressione F9 para alternar o ponto vermelho. F5 continua até a próxima parada ou o fim, F10 avança uma linha e F11 entra na função. A pausa ocorre antes da execução. A tabela destaca as variáveis à esquerda e indica as que ainda estão sem valor.",
    "ko_KR": "일시 정지 중 실행할 수 있는 줄 번호를 클릭하거나 줄을 선택하고 F9를 눌러 빨간 점을 켜거나 끕니다. F5는 다음 중단점 또는 끝까지 실행하고 F10은 한 줄을 실행하며 F11은 함수로 들어갑니다. 실행 전에 멈추며 변수 표에서 대입 대상을 강조하고 처음에는 할당 전으로 표시합니다.",
    "ru_RU": "Во время паузы нажмите на номер исполняемой строки или выберите строку и нажмите F9, чтобы поставить или снять красную точку. F5 продолжает до следующей остановки или конца, F10 выполняет строку, F11 входит в функцию. Остановка происходит перед выполнением. Таблица выделяет переменные слева и отмечает имена без значения.",
}


_CONDITIONAL_BREAKPOINT_HELP = {
    "zh_CN": "暂停时右键左侧可执行行的行号或红点，直接打开条件设置。保存后以菱形标记，留空保存恢复普通红点，左击或 F9 可删除。F5 跳过未满足的断点，F10 和 F11 仍单步。输入 500 等同 hit == 500。条件只在单步调试时求值，普通求解完全不跟踪。",
    "zh_TW": "暫停時在左側可執行行的行號或紅點上按右鍵，直接開啟條件設定。儲存後以菱形標記，留空儲存恢復一般紅點，左擊或按 F9 可刪除。F5 跳過未滿足的斷點，F10 和 F11 仍逐步執行。輸入 500 等同 hit == 500。條件只在逐步偵錯時求值，一般求解完全不追蹤。",
    "en_US": "While paused, right-click the number of an executable line or its red dot in the left gutter to open the condition settings directly. Saving a condition marks the breakpoint with a diamond. Saving an empty condition restores a normal red dot, and left-clicking or pressing F9 deletes it. F5 skips breakpoints whose conditions are false. F10 and F11 still step. Entering 500 is equivalent to hit == 500. Conditions are evaluated only while step-debugging, and ordinary solves perform no tracing.",
    "ja_JP": "一時停止中に、左側の実行可能な行番号または赤い点を右クリックすると、条件設定を直接開けます。保存するとひし形で表示され、空欄のまま保存すると通常の赤い点に戻ります。左クリックまたは F9 で削除できます。F5 は条件を満たさないブレークポイントを飛ばし、F10 と F11 は引き続きステップ実行します。500 と入力することは hit == 500 と同じです。条件はステップデバッグ中にのみ評価され、通常の求解ではまったく追跡しません。",
    "es_ES": "En pausa, haga clic derecho en el número de una línea ejecutable o en su punto rojo del margen izquierdo para abrir directamente la configuración de la condición. Al guardar una condición, el punto se marca con un rombo. Si guarda el campo vacío, vuelve al punto rojo normal, y al hacer clic izquierdo o pulsar F9 se elimina. F5 salta los puntos cuya condición no se cumple, mientras que F10 y F11 siguen avanzando un paso. Escribir 500 equivale a hit == 500. Las condiciones solo se evalúan al depurar paso a paso, y la resolución normal no realiza ningún seguimiento.",
    "de_DE": "Wählen Sie im angehaltenen Zustand per Rechtsklick die Nummer einer ausführbaren Zeile oder ihren roten Punkt am linken Rand, um die Bedingungseinstellungen direkt zu öffnen. Nach dem Speichern wird der Haltepunkt als Raute markiert. Ein leer gespeicherter Wert stellt den normalen roten Punkt wieder her, und per Linksklick oder F9 wird er entfernt. F5 überspringt Haltepunkte mit nicht erfüllter Bedingung, F10 und F11 führen weiterhin Einzelschritte aus. Die Eingabe 500 entspricht hit == 500. Bedingungen werden nur beim schrittweisen Debuggen ausgewertet, beim normalen Lösen findet keine Verfolgung statt.",
    "fr_FR": "En pause, faites un clic droit sur le numéro d’une ligne exécutable ou sur son point rouge dans la marge de gauche pour ouvrir directement le réglage de la condition. Après enregistrement, le point est marqué par un losange. Un enregistrement vide rétablit le point rouge ordinaire, et un clic gauche ou F9 le supprime. F5 ignore les points dont la condition n’est pas remplie, tandis que F10 et F11 continuent d’avancer pas à pas. Saisir 500 équivaut à hit == 500. Les conditions ne sont évaluées qu’en débogage pas à pas, et la résolution normale n’effectue aucune trace.",
    "pt_BR": "Em pausa, clique com o botão direito no número de uma linha executável ou no ponto vermelho na margem esquerda para abrir diretamente as configurações da condição. Ao salvar uma condição, o ponto passa a ser marcado por um losango. Salvar o campo vazio restaura o ponto vermelho comum, e clicar com o botão esquerdo ou pressionar F9 o remove. F5 ignora pontos cuja condição não foi atendida, enquanto F10 e F11 continuam avançando um passo. Digitar 500 equivale a hit == 500. As condições só são avaliadas na depuração passo a passo, e a resolução normal não faz rastreamento algum.",
    "ko_KR": "일시 정지 중 왼쪽 여백의 실행 가능한 줄 번호나 빨간 점을 마우스 오른쪽 버튼으로 클릭하면 조건 설정을 바로 열 수 있습니다. 조건을 저장하면 다이아몬드로 표시되고, 빈 값으로 저장하면 일반 빨간 점으로 돌아갑니다. 왼쪽 클릭이나 F9로 삭제합니다. F5는 조건을 만족하지 않는 중단점을 건너뛰고, F10과 F11은 계속 한 단계씩 실행합니다. 500을 입력하는 것은 hit == 500과 같습니다. 조건은 단계별 디버깅 중에만 계산되며 일반 풀이에서는 추적하지 않습니다.",
    "ru_RU": "Во время паузы щёлкните правой кнопкой мыши по номеру исполняемой строки или красной точке на левом поле, чтобы сразу открыть настройку условия. После сохранения условие отмечается ромбом. Если сохранить пустое поле, обычная красная точка восстановится, а левый щелчок или F9 удалит её. F5 пропускает точки останова с невыполненным условием, а F10 и F11 по-прежнему выполняют шаг. Ввод 500 равносилен hit == 500. Условия вычисляются только при пошаговой отладке, а обычное решение вообще не трассируется.",
}

_CONDITIONAL_BREAKPOINT_DETAIL = {
    "zh_CN": (
        "输入纯数字 500 等同于 hit == 500，表示该断点从设定后第 500 次执行到此处时暂停一次。hit 是调试专用名称，跨表累计。hit % 100 == 0 每 100 次周期暂停。更改条件、移除后重加或重新调试都会重新计数。table_id 也是调试专用名称，无当前表时为 None。i 是模型代码中的局部变量。i == 500 会在每张表中各暂停一次，i == 500 and table_id == 1 只在表号 1 暂停一次。",
        "条件可使用 Python 标量局部变量、全局变量、数字、布尔值 True/False、None、字符串、比较、and/or/not 以及 + - * / // %。不支持函数调用、属性访问、下标和赋值。条件求值出错时会暂停并提示错误，不会静默忽略。",
        "第 616 题实际为 1000 个点、999 步，i=1..999。推荐在 lateral += stress_rate * inc 处设断点。暂停发生在执行前，此时可查看 time、dt、inc 和更新前的 lateral。time、dt、inc、lateral 均为该模型中的变量名。",
    ),
    "zh_TW": (
        "輸入純數字 500 等同於 hit == 500，表示該斷點自設定後第 500 次執行到這裡時暫停一次。hit 是偵錯專用名稱，跨表累計。hit % 100 == 0 每 100 次週期暫停。變更條件、移除後重新加入或重新偵錯都會重新計數。table_id 也是偵錯專用名稱，沒有目前表格時為 None。i 是模型程式碼中的區域變數。i == 500 在每張表各暫停一次，i == 500 and table_id == 1 只在表號 1 暫停一次。",
        "條件可使用 Python 純量區域變數、全域變數、數字、布林值 True/False、None、字串、比較、and/or/not 以及 + - * / // %。不支援函式呼叫、屬性存取、下標和指派。條件求值發生錯誤時會暫停並提示錯誤，不會默默忽略。",
        "第 616 題實際為 1000 個點、999 步，i=1..999。建議在 lateral += stress_rate * inc 處設定斷點。暫停發生在執行前，此時可查看 time、dt、inc 和更新前的 lateral。time、dt、inc、lateral 都是該模型中的變數名稱。",
    ),
    "en_US": (
        "Entering the plain number 500 is the same as hit == 500, which pauses once when this breakpoint is reached for the 500th time after it was set. hit is a name provided only by the debugger and counts visits across tables. hit % 100 == 0 pauses periodically every 100 visits. Changing the condition, removing and re-adding the breakpoint, or starting a new debug session resets the count. table_id is also provided only by the debugger and is None when there is no current table. i is a local variable in the model code. i == 500 pauses once per table, while i == 500 and table_id == 1 pauses once only in table 1.",
        "Conditions may use Python scalar local and global variables, numbers, booleans True/False, None, strings, comparisons, and/or/not, and the operators + - * / // %. Function calls, attribute access, subscripts, and assignment are not supported. If evaluating a condition raises an error, debugging pauses with a message instead of silently ignoring the error.",
        "Question 616 has 1000 points and 999 steps, with i=1..999. The recommended location is lateral += stress_rate * inc. Pausing before that line executes lets you inspect time, dt, inc, and lateral before the update. time, dt, inc, and lateral are variable names from that model.",
    ),
    "ja_JP": (
        "数値だけの 500 は hit == 500 と同じで、設定後にこのブレークポイントへ到達した 500 回目に一度だけ一時停止します。hit はデバッガーが提供する専用の名前で、表をまたいで累計します。hit % 100 == 0 は 100 回ごとに周期的に一時停止します。条件の変更、削除してからの再設定、デバッグの再開始では件数が 0 に戻ります。table_id もデバッガー専用の名前で、現在の表がないときは None です。i はモデルコードの局所変数です。i == 500 は表ごとに一度ずつ停止し、i == 500 and table_id == 1 は表番号 1 だけで一度停止します。",
        "条件には Python のスカラー局所変数とグローバル変数、数値、真偽値 True/False、None、文字列、比較、and/or/not、+ - * / // % を使用できます。関数呼び出し、属性アクセス、添字参照、代入は使用できません。条件の評価でエラーが発生した場合は、黙って無視せず一時停止してエラーを表示します。",
        "第 616 問は実際に 1000 点、999 ステップで、i=1..999 です。lateral += stress_rate * inc の行にブレークポイントを設定することをお勧めします。一時停止はその行の実行前なので、time、dt、inc と更新前の lateral を確認できます。time、dt、inc、lateral はこのモデルの変数名です。",
    ),
    "es_ES": (
        "Escribir solo 500 equivale a hit == 500 y pausa una vez cuando este punto se alcanza en la visita 500 desde que se estableció. hit es un nombre proporcionado solo por el depurador y acumula las visitas entre tablas. hit % 100 == 0 pausa periódicamente cada 100 visitas. Cambiar la condición, quitar y volver a añadir el punto o iniciar otra sesión de depuración reinicia el recuento. table_id también lo proporciona solo el depurador y vale None si no hay tabla actual. i es una variable local del código del modelo. i == 500 pausa una vez en cada tabla, mientras que i == 500 and table_id == 1 pausa solo una vez en la tabla 1.",
        "Las condiciones admiten variables locales y globales escalares de Python, números, booleanos True/False, None, cadenas, comparaciones, and/or/not y + - * / // %. No se admiten llamadas a funciones, acceso a atributos, subíndices ni asignaciones. Si la evaluación de una condición produce un error, la depuración se detiene y muestra un aviso en lugar de ignorarlo.",
        "El problema 616 tiene realmente 1000 puntos y 999 pasos, con i=1..999. Se recomienda colocar el punto en lateral += stress_rate * inc. La pausa ocurre antes de ejecutar esa línea, por lo que se pueden ver time, dt, inc y lateral antes de la actualización. time, dt, inc y lateral son nombres de variables de ese modelo.",
    ),
    "de_DE": (
        "Die reine Eingabe 500 entspricht hit == 500 und hält einmal an, wenn dieser Haltepunkt nach dem Setzen zum 500. Mal erreicht wird. hit ist ein Name nur für den Debugger und zählt tabellenübergreifend. hit % 100 == 0 hält periodisch nach jeweils 100 Aufrufen an. Das Ändern der Bedingung, Entfernen und erneutes Hinzufügen oder ein neuer Debuglauf setzt den Zähler zurück. table_id ist ebenfalls nur im Debugger verfügbar und ist None, wenn keine aktuelle Tabelle vorhanden ist. i ist eine lokale Variable im Modellcode. i == 500 hält einmal pro Tabelle an, während i == 500 and table_id == 1 nur in Tabelle 1 einmal anhält.",
        "Bedingungen dürfen skalare lokale und globale Python-Variablen, Zahlen, Wahrheitswerte True/False, None, Zeichenketten, Vergleiche, and/or/not sowie + - * / // % verwenden. Funktionsaufrufe, Attributzugriffe, Indizierung und Zuweisungen werden nicht unterstützt. Tritt beim Auswerten einer Bedingung ein Fehler auf, wird angehalten und eine Meldung angezeigt, statt den Fehler still zu übergehen.",
        "Aufgabe 616 hat tatsächlich 1000 Punkte und 999 Schritte mit i=1..999. Empfohlen wird ein Haltepunkt bei lateral += stress_rate * inc. Da vor der Ausführung dieser Zeile angehalten wird, lassen sich time, dt, inc und lateral vor der Aktualisierung prüfen. time, dt, inc und lateral sind Variablennamen dieses Modells.",
    ),
    "fr_FR": (
        "Saisir uniquement 500 équivaut à hit == 500 et provoque une seule pause lorsque ce point est atteint pour la 500e fois après sa définition. hit est un nom fourni uniquement par le débogueur et compte les passages toutes tables confondues. hit % 100 == 0 met en pause périodiquement, toutes les 100 exécutions. Modifier la condition, retirer puis remettre le point ou relancer le débogage remet le compteur à zéro. table_id est aussi fourni uniquement par le débogueur et vaut None lorsqu’il n’y a pas de table courante. i est une variable locale du code du modèle. i == 500 s’arrête une fois par table, alors que i == 500 and table_id == 1 ne s’arrête qu’une fois dans la table 1.",
        "Une condition peut utiliser des variables locales et globales scalaires Python, des nombres, des booléens True/False, None, des chaînes, des comparaisons, and/or/not ainsi que + - * / // %. Les appels de fonction, l’accès aux attributs, l’indexation et l’affectation ne sont pas pris en charge. Si l’évaluation d’une condition échoue, le débogage s’arrête et affiche un message au lieu d’ignorer l’erreur.",
        "La question 616 comporte réellement 1000 points et 999 étapes, avec i=1..999. Il est recommandé de placer le point sur lateral += stress_rate * inc. La pause intervient avant l’exécution de cette ligne, ce qui permet de consulter time, dt, inc et lateral avant la mise à jour. time, dt, inc et lateral sont des noms de variables de ce modèle.",
    ),
    "pt_BR": (
        "Digitar apenas 500 equivale a hit == 500 e pausa uma vez quando este ponto é alcançado na visita 500 desde que foi definido. hit é um nome fornecido apenas pelo depurador e soma as visitas entre tabelas. hit % 100 == 0 pausa periodicamente a cada 100 visitas. Alterar a condição, remover e adicionar novamente ou reiniciar a depuração zera a contagem. table_id também é fornecido apenas pelo depurador e vale None quando não há tabela atual. i é uma variável local do código do modelo. i == 500 pausa uma vez em cada tabela, enquanto i == 500 and table_id == 1 pausa uma vez apenas na tabela 1.",
        "As condições aceitam variáveis locais e globais escalares do Python, números, booleanos True/False, None, strings, comparações, and/or/not e os operadores + - * / // %. As condições não permitem chamadas de função, acesso a atributos, índices nem atribuição. Se a avaliação de uma condição gerar erro, a depuração pausa e mostra uma mensagem em vez de ignorar o erro silenciosamente.",
        "A questão 616 tem na prática 1000 pontos e 999 passos, com i=1..999. Recomenda-se definir o ponto em lateral += stress_rate * inc. A pausa ocorre antes de executar essa linha, permitindo ver time, dt, inc e lateral antes da atualização. time, dt, inc e lateral são nomes de variáveis desse modelo.",
    ),
    "ko_KR": (
        "숫자 500만 입력하는 것은 hit == 500과 같으며, 이 중단점을 설정한 뒤 500번째 도달할 때 한 번 일시 정지합니다. hit는 디버거가 제공하는 전용 이름이며 표를 넘어 누적됩니다. hit % 100 == 0은 100회마다 주기적으로 일시 정지합니다. 조건을 바꾸거나 중단점을 지웠다 다시 추가하거나 디버깅을 새로 시작하면 횟수가 초기화됩니다. table_id도 디버거 전용 이름이며 현재 표가 없으면 None입니다. i는 모델 코드의 지역 변수입니다. i == 500은 각 표에서 한 번씩 멈추고, i == 500 and table_id == 1은 표 번호 1에서만 한 번 멈춥니다.",
        "조건에는 Python 스칼라 지역 변수와 전역 변수, 숫자, 불리언 True/False, None, 문자열, 비교, and/or/not, + - * / // %를 사용할 수 있습니다. 함수 호출, 속성 접근, 첨자 인덱싱, 대입은 지원하지 않습니다. 조건을 계산하다 오류가 발생하면 조용히 무시하지 않고 일시 정지하며 오류를 표시합니다.",
        "616번 문제는 실제로 1000개 점, 999단계이며 i=1..999입니다. lateral += stress_rate * inc 줄에 중단점을 두는 것을 권장합니다. 이 줄을 실행하기 전에 멈추므로 time, dt, inc와 갱신 전 lateral을 확인할 수 있습니다. time, dt, inc, lateral은 해당 모델의 변수 이름입니다.",
    ),
    "ru_RU": (
        "Ввод одного числа 500 равносилен hit == 500: отладка один раз остановится, когда после установки этой точки она будет достигнута в 500-й раз. hit является именем, которое предоставляет только отладчик, и счёт ведётся суммарно по всем таблицам. hit % 100 == 0 периодически останавливает отладку каждые 100 достижений. Изменение условия, удаление и повторное добавление точки или новый сеанс отладки сбрасывают счётчик. table_id также предоставляет только отладчик, и он равен None, когда текущей таблицы нет. i является локальной переменной кода модели. i == 500 останавливает один раз в каждой таблице, а i == 500 and table_id == 1 только один раз в таблице 1.",
        "В условиях можно использовать скалярные локальные и глобальные переменные Python, числа, логические значения True/False, None, строки, сравнения, and/or/not, а также + - * / // %. Вызовы функций, доступ к атрибутам, индексация и присваивание не поддерживаются. Если при вычислении условия возникает ошибка, отладка останавливается и показывает сообщение вместо того, чтобы молча её игнорировать.",
        "В задаче 616 фактически 1000 точек и 999 шагов, i=1..999. Рекомендуется поставить точку на строке lateral += stress_rate * inc. Остановка происходит до выполнения этой строки, поэтому можно проверить time, dt, inc и lateral до обновления. time, dt, inc и lateral являются именами переменных этой модели.",
    ),
}


_NUMERIC_HELP = {
    "zh_CN": ("拟合遇到数值溢出或非有限预测时，跳过这组参数并计 1 FE。若模型内迭代不收敛，可在预测函数中显式抛出 FloatingPointError。试算一次可查看错误位置。返回长度错误、漏写 return 或变量未定义仍会停止。",
              "主窗体选着优化算法运行无待调参数的 show 题时，E050 是提示。程序自动直接计算，保留下道题的算法选择。"),
    "zh_TW": ("擬合遇到數值溢位或非有限預測時會略過該組參數並計 1 FE。模型內迴圈未收斂可拋出 FloatingPointError。單次試算可定位錯誤。長度錯誤、缺少 return 或未定義變數仍會停止。",
              "主視窗已選最佳化方法時，無待估參數的 show 題會提示 E050 後直接計算，保留下題的方法選擇。"),
    "en_US": ("During fitting an overflow or nonfinite prediction rejects the candidate and costs 1 FE. Raise FloatingPointError if an inner iteration fails to converge. Run a single trial to locate it. Wrong lengths, missing returns and undefined names still stop the run.",
              "For a parameter-free show block the desktop displays E050 and computes directly. The selected optimizer stays available for the next block."),
    "ja_JP": ("推定中のオーバーフローや非有限の予測では候補を除外し、1 FE を数えます。内部反復が収束しないときは FloatingPointError を送出できます。単発の試行で位置を確認します。長さの誤り、return の欠落、未定義名では停止します。",
              "主画面で最適化手法を選んでいても、推定変数のない show は E050 を表示して直接計算します。次の問題の手法は維持されます。"),
    "es_ES": ("Un desbordamiento o una predicción no finita descarta el candidato y consume 1 FE. Si la iteración interna no converge, lance FloatingPointError. Una prueba individual indica la ubicación. Una longitud errónea, la falta de return o un nombre sin definir detienen el cálculo.",
              "Para show sin parámetros, la ventana principal muestra E050 y calcula directamente. El método elegido se conserva para el bloque siguiente."),
    "de_DE": ("Bei Überlauf oder nicht endlicher Vorhersage wird der Kandidat verworfen und 1 FE gezählt. Bei fehlender innerer Konvergenz FloatingPointError auslösen. Ein Einzeltest zeigt die Stelle. Falsche Längen, fehlendes return oder unbekannte Namen stoppen den Lauf.",
              "Für show ohne freie Parameter meldet das Hauptfenster E050 und berechnet direkt. Das gewählte Verfahren bleibt für den nächsten Block erhalten."),
    "fr_FR": ("Un dépassement numérique ou une prédiction non finie écarte le candidat et coûte 1 FE. Levez FloatingPointError si l’itération interne ne converge pas. Un essai unique localise l’erreur. Une longueur erronée, un return manquant ou un nom indéfini arrêtent le calcul.",
              "Pour show sans paramètre à ajuster, la fenêtre principale affiche E050 et calcule directement. La méthode choisie reste active pour le bloc suivant."),
    "pt_BR": ("Um estouro numérico ou uma previsão não finita descarta o candidato e consome 1 FE. Lance FloatingPointError quando a iteração interna não convergir. Um teste único indica o local. Tamanho incorreto, falta de return ou nome indefinido interrompem o cálculo.",
              "Para show sem parâmetros livres, a janela principal mostra E050 e calcula diretamente. O método escolhido fica ativo para o próximo bloco."),
    "ko_KR": ("피팅 중 오버플로나 유한하지 않은 예측이 발생하면 후보를 제외하고 1 FE로 계산합니다. 내부 반복이 수렴하지 않으면 FloatingPointError를 발생시키세요. 단일 시험으로 위치를 확인합니다. 길이 오류, return 누락, 정의되지 않은 이름은 실행을 중지합니다.",
              "추정할 매개변수가 없는 show 문제는 기본 창에서 E050을 알리고 직접 계산합니다. 다음 문제에도 선택한 방법을 유지합니다."),
    "ru_RU": ("При переполнении или неконечном прогнозе кандидат отклоняется и учитывается 1 FE. Если итерации не сходятся, вызовите FloatingPointError. Пробный расчёт покажет место ошибки. Неверная длина, отсутствие return и неизвестные имена прерывают расчёт.",
              "Для show без свободных параметров главное окно выводит E050 и выполняет прямой расчёт. Выбор метода сохраняется для следующей задачи."),
}


def guide(lang: str, detailed: bool) -> str:
    """Use the same examples in all locales so numeric checks remain reproducible."""
    item = GUIDES[lang]

    def bullets(*paragraphs):
        return "\n".join("• " + text for text in paragraphs)

    sections = [
        f"**{item.heading}**",
        bullets(item.entry),
        LINE,
    ]
    if detailed:
        sections.extend((
            "**mp.current · mp.table · mp.obs**",
            bullets(item.scope, item.columns, item.constants, item.names),
            "**mp_inline.mp · mp.grid**",
            INLINE,
            bullets(item.curve, item.result),
            "**loss sse · loss std_sse · loss python score**",
            bullets(item.builtin, item.custom, item.contract),
            "**mp_loss.mp**",
            EXTERNAL,
            "**mp_model.py**",
            MODULE,
            bullets(item.scores),
        ))
    else:
        sections.append(bullets(item.columns, item.constants, item.names, item.curve, item.custom))
    python_help = bullets(
        item.generate,
        item.debug,
        _BREAKPOINT_HELP[lang],
        _CONDITIONAL_BREAKPOINT_HELP[lang],
        *_NUMERIC_HELP[lang],
    )
    if detailed:
        python_help += "\n" + bullets(*_CONDITIONAL_BREAKPOINT_DETAIL[lang])
    sections.extend((
        "**Python · F4**",
        python_help,
        "**patience · min_delta · FE**",
        bullets(item.patience),
    ))
    if detailed:
        sections.append(PATIENCE)
    from .keyword_help_text import LANGUAGE_ORDER, DESCRIPTIONS
    sections.extend(("**rootof · fit**", bullets(dict(DESCRIPTIONS)["rootof"][LANGUAGE_ORDER.index(lang)]),
                     IMPLICIT if detailed else "fit y = rootof (u * (p1 + u + p2 * x ^ p3) - exp (p4 * x), u in 0..10)"))
    sections.extend(("**eq_atol · eq_rtol**", bullets(*(dict(DESCRIPTIONS)[key][LANGUAGE_ORDER.index(lang)]
                                                         for key in ("eq_atol", "eq_rtol")))))
    if detailed:
        if lang == "zh_CN":
            sections.insert(-1, bullets(
                "题目一。给定 7 组观测，假设 y = exp(p4*x)/(p1 + y + p2*x^p3)，求使响应残差平方和最小的四个参数。等式两边均含未知的预测 y。",
                "把待预测的 y 暂记作 u。移项后乘去分母，得到 u*(p1+u+p2*x^p3)-exp(p4*x)=0。每次试算固定参数与一行 x，在 0 到 10 之间找使左式为零的 u。观测 y 只在最终求误差时使用。",
                "例如 show rootof (u^2 - 4, u in 0..3) 得 2，区间换成 -3..0 得 -2。第一题第一行的拟合值约为 2.572252，减观测 2.525 得约 0.047252，七行 SSE 约为 0.117229483。",
            ))
            sections.append(bullets(
                "题目二。仍用这 7 行数据，满足 x = exp(c*x) + (p1*x+c)^p4 及 y = (c+x+(p4+y)^p5)/(p1+p2*x^p3)。每行有一个中间量 c，所有行共享五个待估参数。",
                "先用第一条方程求本行的 c，再用第二条方程求本行预测值，最后算七行的 SSE。下面的分支假设给出一组局部解，SSE 约为 0.001273605。",
            ))
        sections.extend(("**let · rootof · iflt**", DOUBLE_IMPLICIT))
        if lang == "zh_CN":
            sections.extend(("**如何选择根**", bullets(
                "上例先按行求 c，保持 x = exp(c*x) + (p1*x+c)^p4 的加号。下界 -p1*x 使非整数幂的底数非负。",
                "再对预测量 u 求根。peak 是残差函数关于 u 的极大值点。此例假定 x 为 1、2 时取较大根，其余行取较小根。2.5 只用于分支选择，实际应按物理规律或试验条件确定。",
                "用 F4 确认只有 p1 至 p5 参与优化。t、u 是局部未知数，c、den、peak 是逐行派生量。SSE 只累加预测与观测差的平方。",
                "无变号区间时请检查初值、定义域和分支。若切点仅接触零线，可先分段或用 Python 设计专门的求根过程。不要把区间跨过分母的零点。",
                'Python 示例中 tmp = mp.k * mp.current["time"] 的 tmp 是局部变量。若写成 tmp = 2 * mp.current["time"]，则无需 real k。仅声明 k 却从不使用，观测无法识别 k。'
            )))
    return "\n\n".join(sections)


IMPLICIT = """real p1 start -1.8
real p2 start 0.02
real p3 start 5
real p4 start 0.7
fit y = rootof (u * (p1 + u + p2 * x ^ p3) - exp (p4 * x), u in 0..10)
table (x, y) [
     1 2.525
     2 2.788
     3 1.276
     4 0.810
     6 0.450
     8 0.303
    10 0.225
]"""

DOUBLE_IMPLICIT = """real p1 start 3.57570757167255
real p2 start 0.0419137566000578
real p3 start 3.15145673658025
real p4 start 0.416817733279508
real p5 start 1.81360700678798
let c = rootof ( exp (t * x) + (p1 * x + t) ^ p4 - x, t in -p1 * x..2)
let den = p1 + p2 * x ^ p3
let peak = (den / p5) ^ (1 / (p5 - 1)) - p4
fit y = rootof (u * den - c - x - (p4 + u) ^ p5, u in iflt (x, 2.5, peak, 0).. iflt (x, 2.5, 10, peak))
table (x, y) [
     1 2.525
     2 2.788
     3 1.276
     4 0.810
     6 0.450
     8 0.303
    10 0.225
]"""
