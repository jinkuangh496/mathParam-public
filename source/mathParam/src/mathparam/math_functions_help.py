"""Shared localized modeling function help. All examples are inert model text."""

from typing import NamedTuple


ARRAY = "given A = [-2,0,2,4]"
ROW_CAP = '''question "At most one per row"
given k = 1
given f = [[4,5,6,7,4],[2,4,6,8,6],[6,6,6,1,3],[5,3,4,7,5],[8,2,6,3,4]]
binary p[1..5,1..5]
minimize sumproduct(f,p)
require sum(p[i,1:5]) <= k for i in 1..5
using milp'''
ROW_EXACT = ROW_CAP.replace("At most one", "Exactly one").replace(" <= k", " = k")
ASSIGNMENT = (ROW_EXACT.replace("per row", "per row and column")
              .replace("using milp", "require sum(p[1:5,j]) = k for j in 1..5\nusing milp"))
TRIALS = {
    "total": "sum(A)", "mean": "average(A)", "count": "count(A)",
    "min": "min(A)", "max": "max(A)", "countif": "countif(A>0)",
    "sumif": "sumif(A>0,A)", "averageif": "averageif(A>0,A)",
    "and": "and(A>=0,A<4)", "or": "or(A<0,A=4)", "not": "not(A>0)",
    "all": "all(A>0)",
}
LAZY = "given x = -2\nshow if(x>0,log(x),0)"
LOOP = "given p = [0,0,0,2,0]\nshow any(p[i]>0 for i in 1..5)"


class Guide(NamedTuple):
    heading: str
    totals: str
    index: str
    extrema: str
    counts: str
    comparisons: str
    filters: str
    branch: str
    logic: str
    tests: str
    cost: str
    setup: str
    cap: str
    rows: str
    assignment: str
    limits: str
    numeric: str


GUIDES = {
    "zh_CN": Guide(
        "求和、条件选择与逐行约束",
        "total(A) 就是 sum(A)，把向量或矩阵的全部元素相加。mean(A) 与 average(A) 都取算术平均。A=[-2,0,2,4] 时总和为 4，平均值为 1。分行试算时保留 given，每次只写一条 show。",
        "for 与 each 同义。sum(i^2 for i in 1..4) 和 total(i^2 each i in 1..4) 都得到 30。范围含两端。函数内的索引生成要合并的项，require 末尾的 for 则按索引逐条生成约束。索引只在本次展开中有效。范围端点须为检查时可确定的整数。给出 given n=5 后，sum(i for i in 1..n) 得 15。",
        "min(A) 和 max(A) 各把整组数变成一个值，本例为 −2 和 4。双参形式逐元素比较。min(A,2) 得 [-2,0,2,2]，max(A,0) 得 [0,0,2,4]。",
        "count(A) 数全部数值元素，零和负数也算，本例为 4。countif(A>0) 只数条件成立的位置，本例为 2。count(A>0) 会把比较结果里的 0 和 1 都计入。",
        "在函数或括号内用 =、<、<=、>、>= 写条件，真为 1，假为 0。A>0 生成 [0,0,1,1]。筛选时直接写数值条件。带引号的 Excel 条件字符串和工作表脚本不能直接执行。",
        "sumif(mask,values) 和 averageif(mask,values) 先写条件，再写同形的数值数组。sumif(A>0,A) 得 6，averageif(A>0,A) 得 3。求平均时只除以选中的元素个数。",
        "if(condition,yes,no) 只计算选中的分支。x=−2 时 if(x>0,log(x),0) 返回 0，避免对负数取对数。原有 iflt(a,b,yes,no) 仍可比较 a<b。",
        "and、or、not 按位置输出 0 或 1。and(A>=0,A<4) 要求两项都成立，得到 [0,1,1,0]。or(A<0,A=4) 任一项成立即为真，得到 [1,0,0,1]。not(A>0) 逐项取反得 [1,1,0,0]。and 和 or 至少接收两个条件，not 只接收一个。",
        "any(mask) 只要有一项为真就返回 1，all(mask) 要求每项都为真。any(A>0) 为 1，all(A>0) 为 0。require any(p>0) 要求至少一个正值，require all(p>=0) 要求所有值非负。可用 any(p[i]>0 for i in 1..5) 检查指定范围。",
        "sumproduct(A,B) 将同形数值向量或矩阵的对应项相乘再求和。sumproduct([1,2],[3,4]) 得 11。矩阵也只返回一个总数。@ 才表示矩阵乘法。",
        "f 是固定成本矩阵，binary p[1..5,1..5] 声明 25 个选择开关。p[i,j]=1 表示第 i 行选第 j 列。minimize sumproduct(f,p) 最小化选中项的总成本。f 固定、p 为变量时目标是线性的，可用 using milp。",
        "k=1 时，require sum(p[i,1:5]) <= k for i in 1..5 生成 5 条逐行约束，每行至多选一项。成本全为正，允许每行都不选，所以最小成本是 0。",
        "把 <= k 换成 = k，每行必须选一项，列可以重复。各行最小成本相加为 4+2+1+3+2=12。第一行可选第 1 或第 5 列。",
        "再加 require sum(p[1:5,j]) = k for j in 1..5，每列也恰好选一项。依次为五行选择列 5、1、4、3、2，总成本为 4+2+1+4+2=13。三种模型见 rows.mp。",
        "表格列在 fit 的每个观测点是一个标量，不能直接用 sum(x) 汇总整列。若两个乘数都依赖决策变量，或用条件在变量之间切换，需重新检查是否仍是线性模型。",
        "数值条件中 0 为假，有限非零实数为真。没有选中项时 countif 与 sumif 得 0，averageif 没有可用分母，求值时会报错。",
    ),
    "en_US": Guide(
        "Sums, conditions and one constraint per row",
        "total(A) and sum(A) add every entry of a vector or matrix. mean(A) and average(A) give the arithmetic mean. For A=[-2,0,2,4] the sum is 4 and the mean is 1. Keep given and try one show line at a time.",
        "for and each are aliases. sum(i^2 for i in 1..4) and total(i^2 each i in 1..4) both give 30. Both endpoints count. Inside a function the index generates terms to combine. At the end of require it generates one constraint per index. The index is local to that expansion. Bounds must be integers known at check time. With given n=5, sum(i for i in 1..n) gives 15.",
        "min(A) and max(A) reduce the whole array to one value each, here −2 and 4. With two arguments they compare element by element. min(A,2) gives [-2,0,2,2] and max(A,0) gives [0,0,2,4].",
        "count(A) includes every numeric entry, including zeros and negatives, here 4. countif(A>0) counts only matches, here 2. count(A>0) counts both the zeros and the ones in the comparison result.",
        "Use =, <, <=, > or >= in functions or parentheses. True is 1 and false is 0. A>0 gives [0,0,1,1]. Enter a numeric condition directly. Quoted Excel criteria and spreadsheet scripts are unsupported.",
        "sumif(mask,values) and averageif(mask,values) take a condition first and a numeric array of the same shape second. sumif(A>0,A) gives 6 and averageif(A>0,A) gives 3. Only selected entries count in the denominator.",
        "if(condition,yes,no) evaluates only the selected branch. At x=−2, if(x>0,log(x),0) returns 0 without taking a logarithm of a negative value. The original iflt(a,b,yes,no) still tests a<b.",
        "Logical functions return 0 or 1 at each position. and(A>=0,A<4) requires both tests and gives [0,1,1,0]. or(A<0,A=4) accepts either test and gives [1,0,0,1]. not(A>0) reverses each result to give [1,1,0,0]. Both and(c1,c2,...) and or(c1,c2,...) take at least two conditions. not(c) takes one.",
        "any(mask) returns 1 if at least one entry is true. all(mask) requires every entry to be true. any(A>0) is 1 and all(A>0) is 0. require any(p>0) requires a positive entry. require all(p>=0) requires all entries to be nonnegative. Use any(p[i]>0 for i in 1..5) to test a range.",
        "sumproduct(A,B) multiplies matching entries of numeric vectors or matrices of identical shape and adds the products. sumproduct([1,2],[3,4]) gives 11. Matrices also give a single total. Use @ for matrix multiplication.",
        "f is a fixed cost matrix. binary p[1..5,1..5] declares 25 switches. p[i,j]=1 selects column j in row i. minimize sumproduct(f,p) minimizes the selected cost. With fixed f and variable p the objective is linear and supports using milp.",
        "For k=1, require sum(p[i,1:5]) <= k for i in 1..5 creates five constraints allowing at most one choice per row. All costs are positive and picking nothing is feasible, so the minimum is 0.",
        "Replace <= k with = k to require one choice per row. Columns may repeat. The row minima add to 4+2+1+3+2=12. Row one may use column 1 or 5.",
        "Add require sum(p[1:5,j]) = k for j in 1..5 for exactly one choice per column as well. Choosing columns 5, 1, 4, 3, 2 in row order costs 4+2+1+4+2=13. See rows.mp for all three models.",
        "In fit each table column is a scalar at the current observation. sum(x) cannot aggregate its rows. When both factors depend on decisions or a condition switches between variables, check linearity before using milp.",
        "In numeric conditions zero is false and any finite nonzero real is true. With no matches countif and sumif give 0. averageif has no denominator and raises an evaluation error.",
    ),
    "zh_TW": Guide(
        "加總、條件選擇與逐列限制式",
        "total(A) 就是 sum(A)，將向量或矩陣的全部元素相加。mean(A) 與 average(A) 都取算術平均。A=[-2,0,2,4] 時總和為 4，平均值為 1。試算時保留 given，每次只寫一行 show。",
        "for 與 each 同義。sum(i^2 for i in 1..4) 和 total(i^2 each i in 1..4) 都得到 30。範圍含兩端。函式內的索引產生待彙總的項目，require 末尾的 for 則依索引逐條產生限制式。索引只在此次展開中有效。範圍端點須為檢查時可確定的整數。宣告 given n=5 後，sum(i for i in 1..n) 得 15。",
        "min(A) 和 max(A) 各將整個陣列化為一個值，本例為 −2 和 4。雙引數形式逐元素比較。min(A,2) 得 [-2,0,2,2]，max(A,0) 得 [0,0,2,4]。",
        "count(A) 計算全部數值元素的個數，零和負數也算，本例為 4。countif(A>0) 只計符合條件的位置，本例為 2。count(A>0) 會把比較結果中的 0 和 1 都算進去。",
        "在函式或括號內用 =、<、<=、>、>= 寫條件，真為 1，假為 0。A>0 得 [0,0,1,1]。請直接寫數值條件。加引號的 Excel 條件字串和試算表指令碼無法直接執行。",
        "sumif(mask,values) 和 averageif(mask,values) 先寫條件，再寫同形的數值陣列。sumif(A>0,A) 得 6，averageif(A>0,A) 得 3。平均值的分母只計入選取的元素。",
        "if(condition,yes,no) 只計算選取的分支。x=−2 時 if(x>0,log(x),0) 回傳 0，避免對負數取對數。原有的 iflt(a,b,yes,no) 仍可比較 a<b。",
        "and、or、not 逐項回傳 0 或 1。and(A>=0,A<4) 要求兩項均成立，得 [0,1,1,0]。or(A<0,A=4) 任一項成立即為真，得 [1,0,0,1]。not(A>0) 逐項反轉得 [1,1,0,0]。and 和 or 至少接收兩個條件，not 只接收一個。",
        "any(mask) 只要有一項為真就回傳 1，all(mask) 要求每項均為真。any(A>0) 為 1，all(A>0) 為 0。require any(p>0) 要求至少一項為正，require all(p>=0) 要求全部非負。可用 any(p[i]>0 for i in 1..5) 檢查指定範圍。",
        "sumproduct(A,B) 將同形數值向量或矩陣的對應項相乘後加總。sumproduct([1,2],[3,4]) 得 11。矩陣也只回傳一個總數。矩陣乘法請用 @。",
        "f 是固定成本矩陣。binary p[1..5,1..5] 宣告 25 個開關。p[i,j]=1 表示第 i 列選第 j 欄。minimize sumproduct(f,p) 最小化選取項目的總成本。f 固定而 p 為變數時，目標為線性，可使用 using milp。",
        "k=1 時，require sum(p[i,1:5]) <= k for i in 1..5 產生五條限制式，每列至多選一項。成本全為正，允許每列都不選，因此最低成本為 0。",
        "把 <= k 改成 = k，每列必須選一項，欄可重複。各列最低成本相加為 4+2+1+3+2=12。第一列可選第 1 或第 5 欄。",
        "再加 require sum(p[1:5,j]) = k for j in 1..5，每欄也恰好選一項。五列依序選第 5、1、4、3、2 欄，總成本為 4+2+1+4+2=13。三種模型見 rows.mp。",
        "表格欄位在 fit 的每個觀測點都是純量，不能直接用 sum(x) 彙總整欄。若兩個乘數都依賴決策變數，或用條件切換變數，使用 milp 前請重新確認線性。",
        "數值條件中 0 為假，有限非零實數為真。無符合項目時 countif 與 sumif 得 0，averageif 無有效分母，求值時會報錯。",
    ),
    "ja_JP": Guide(
        "合計、条件選択、行ごとの制約",
        "total(A) と sum(A) はベクトルや行列の全要素を合計します。mean(A) と average(A) は算術平均です。A=[-2,0,2,4] では合計 4、平均 1 です。given を残して show を 1 行ずつ試します。",
        "for と each は同義です。sum(i^2 for i in 1..4) と total(i^2 each i in 1..4) は両端を含み、どちらも 30 です。関数内では集計する項を生成し、require の末尾では添字ごとに制約を生成します。添字はその展開の中でのみ有効です。両端には検査時に確定する整数を使います。given n=5 なら sum(i for i in 1..n) は 15 です。",
        "min(A) と max(A) は配列全体から 1 値を返し、この例では −2 と 4 です。引数が 2 つなら要素ごとに比較します。min(A,2) は [-2,0,2,2]、max(A,0) は [0,0,2,4] です。",
        "count(A) はゼロや負数を含む全数値を数えて 4 です。countif(A>0) は条件を満たす 2 個だけを数えます。count(A>0) は結果の 0 と 1 の両方を数えます。",
        "関数または括弧内で =、<、<=、>、>= を使います。真は 1、偽は 0 です。A>0 は [0,0,1,1] です。数値条件を直接書きます。引用符で囲んだ Excel の条件文字列や表計算スクリプトは使えません。",
        "sumif(mask,values) と averageif(mask,values) には条件を先に、同形の数値配列を次に渡します。sumif(A>0,A) は 6、averageif(A>0,A) は 3 です。平均の分母は選択された個数です。",
        "if(condition,yes,no) は選択した分岐だけを計算します。x=−2 のとき if(x>0,log(x),0) は負数の対数を計算せず 0 を返します。従来の iflt(a,b,yes,no) でも a<b を比較できます。",
        "and、or、not は位置ごとに 0 または 1 を返します。両方を要求する and(A>=0,A<4) は [0,1,1,0]、どちらかを要求する or(A<0,A=4) は [1,0,0,1]、反転する not(A>0) は [1,1,0,0] です。and と or は 2 条件以上、not は 1 条件を取ります。",
        "any(mask) は一つでも真なら 1、all(mask) はすべて真なら 1 です。any(A>0) は 1、all(A>0) は 0 です。require any(p>0) は少なくとも一つが正、require all(p>=0) は全要素が非負という制約です。範囲の検査には any(p[i]>0 for i in 1..5) を使えます。",
        "sumproduct(A,B) は同形の数値ベクトルや行列の対応要素を掛けて合計します。sumproduct([1,2],[3,4]) は 11 です。行列でも結果は 1 値です。行列積には @ を使います。",
        "f は固定費用行列です。binary p[1..5,1..5] で 25 個のスイッチを宣言し、p[i,j]=1 は行 i で列 j を選ぶことを表します。minimize sumproduct(f,p) で総費用を最小化します。f が固定で p が変数なら線形なので using milp が使えます。",
        "k=1 のとき require sum(p[i,1:5]) <= k for i in 1..5 は各行で最大 1 個を選ぶ 5 本の制約です。費用はすべて正で一つも選ばなくてよいため、最小値は 0 です。",
        "<= k を = k に変えると各行で必ず 1 個選びます。列の重複は可能で、行ごとの最小費用の和は 4+2+1+3+2=12 です。第 1 行では列 1 または 5 を選べます。",
        "require sum(p[1:5,j]) = k for j in 1..5 を加えると各列でもちょうど 1 個選びます。行順に列 5、1、4、3、2 を選ぶと費用は 4+2+1+4+2=13 です。3 例は rows.mp にあります。",
        "fit 内の表の列は観測ごとのスカラーで、sum(x) で全行を合計できません。両因子が決定変数に依存する場合や条件で変数を切り替える場合は、milp の前に線形性を確認してください。",
        "数値条件では 0 は偽で、有限の非ゼロ実数は真です。該当項目がなければ countif と sumif は 0 です。averageif は分母が 0 となり評価エラーになります。",
    ),
    "es_ES": Guide(
        "Sumas, condiciones y restricciones por fila",
        "total(A) y sum(A) suman todos los elementos de un vector o una matriz. mean(A) y average(A) dan la media aritmética. Con A=[-2,0,2,4] la suma es 4 y la media 1. Conserve given y pruebe una línea show cada vez.",
        "for y each son equivalentes. sum(i^2 for i in 1..4) y total(i^2 each i in 1..4) incluyen ambos extremos y dan 30. Dentro de una función el índice genera términos y al final de require genera una restricción por índice. El índice solo existe en esa expansión. Los extremos deben ser enteros conocidos al comprobar el modelo. Con given n=5, sum(i for i in 1..n) da 15.",
        "min(A) y max(A) reducen todo el arreglo a un valor, aquí −2 y 4. Con dos argumentos comparan elemento por elemento. min(A,2) da [-2,0,2,2] y max(A,0) da [0,0,2,4].",
        "count(A) incluye todos los números, también ceros y negativos, aquí 4. countif(A>0) cuenta solo las coincidencias, aquí 2. count(A>0) cuenta tanto los ceros como los unos.",
        "Use =, <, <=, > o >= dentro de funciones o paréntesis. Verdadero vale 1 y falso 0. A>0 produce [0,0,1,1]. Escriba la condición numérica directamente. No se admiten criterios de Excel entre comillas ni programas de hoja de cálculo.",
        "sumif(mask,values) y averageif(mask,values) reciben primero la condición y luego un arreglo numérico de la misma forma. sumif(A>0,A) da 6 y averageif(A>0,A) da 3. Solo las entradas elegidas cuentan en el denominador.",
        "if(condition,yes,no) evalúa solo la rama elegida. Con x=−2, if(x>0,log(x),0) da 0 sin calcular el logaritmo negativo. iflt(a,b,yes,no) sigue comprobando a<b.",
        "and, or y not dan 0 o 1 en cada posición. and(A>=0,A<4) exige ambas condiciones y da [0,1,1,0]. or(A<0,A=4) acepta cualquiera y da [1,0,0,1]. not(A>0) invierte cada resultado y da [1,1,0,0]. and y or toman al menos dos condiciones cada una y not una sola.",
        "any(mask) da 1 si alguna entrada es verdadera y all(mask) exige todas. any(A>0) da 1 y all(A>0) da 0. require any(p>0) exige un positivo y require all(p>=0) exige que ninguno sea negativo. Compruebe un intervalo con any(p[i]>0 for i in 1..5).",
        "sumproduct(A,B) multiplica elementos correspondientes de vectores o matrices numéricos de igual forma y suma los productos. sumproduct([1,2],[3,4]) da 11. Incluso con matrices devuelve un solo total. Para multiplicación matricial use @.",
        "f es una matriz de costes fijos. binary p[1..5,1..5] declara 25 interruptores. p[i,j]=1 elige la columna j de la fila i. minimize sumproduct(f,p) minimiza el coste total. Con f fija y p variable el objetivo es lineal y admite using milp.",
        "Con k=1, require sum(p[i,1:5]) <= k for i in 1..5 crea cinco restricciones que permiten a lo sumo una elección por fila. Todos los costes son positivos y no elegir nada es válido, así que el mínimo es 0.",
        "Cambie <= k por = k para elegir una opción por fila. Las columnas pueden repetirse. Los mínimos suman 4+2+1+3+2=12. La primera fila admite la columna 1 o 5.",
        "Añada require sum(p[1:5,j]) = k for j in 1..5 para elegir también una vez por columna. Elegir las columnas 5, 1, 4, 3, 2 en orden de fila cuesta 4+2+1+4+2=13. Los tres modelos están en rows.mp.",
        "En fit cada columna es un escalar por observación. sum(x) no suma las filas de la tabla. Si ambos factores dependen de decisiones o una condición elige entre variables, revise la linealidad antes de usar milp.",
        "En una condición numérica, cero es falso y todo real finito distinto de cero es verdadero. Sin coincidencias countif y sumif dan 0. averageif no tiene divisor válido y falla al evaluar.",
    ),
    "de_DE": Guide(
        "Summen, Bedingungen und zeilenweise Nebenbedingungen",
        "total(A) und sum(A) addieren alle Einträge eines Vektors oder einer Matrix. mean(A) und average(A) liefern das arithmetische Mittel. Bei A=[-2,0,2,4] ist die Summe 4 und das Mittel 1. Behalten Sie given und testen Sie jeweils eine show-Zeile.",
        "for und each sind gleichbedeutend. sum(i^2 for i in 1..4) und total(i^2 each i in 1..4) schließen beide Endpunkte ein und ergeben 30. In einer Funktion erzeugt der Index Terme, am Ende von require je eine Nebenbedingung. Er gilt nur in dieser Entwicklung. Die Grenzen müssen bei der Prüfung als ganze Zahlen feststehen. Mit given n=5 ergibt sum(i for i in 1..n) den Wert 15.",
        "min(A) und max(A) liefern je einen Wert für das gesamte Array, hier −2 und 4. Mit zwei Argumenten vergleichen sie elementweise. min(A,2) ergibt [-2,0,2,2] und max(A,0) ergibt [0,0,2,4].",
        "count(A) zählt alle Zahlen einschließlich Nullen und negativer Werte, hier 4. countif(A>0) zählt nur Treffer, hier 2. count(A>0) zählt Nullen und Einsen gleichermaßen.",
        "Schreiben Sie =, <, <=, > oder >= in Funktionen oder Klammern. Wahr ergibt 1, falsch 0. A>0 liefert [0,0,1,1]. Geben Sie die numerische Bedingung direkt ein. Excel-Kriterien in Anführungszeichen und Tabellenskripte werden nicht unterstützt.",
        "sumif(mask,values) und averageif(mask,values) erwarten zuerst die Bedingung und dann ein gleich geformtes Zahlenarray. sumif(A>0,A) ergibt 6, averageif(A>0,A) ergibt 3. Im Nenner zählen nur ausgewählte Elemente.",
        "if(condition,yes,no) wertet nur den gewählten Zweig aus. Bei x=−2 liefert if(x>0,log(x),0) den Wert 0 ohne Logarithmus einer negativen Zahl. iflt(a,b,yes,no) prüft weiterhin a<b.",
        "and, or und not liefern je Position 0 oder 1. and(A>=0,A<4) verlangt beide Bedingungen und ergibt [0,1,1,0]. or(A<0,A=4) akzeptiert eine der beiden und ergibt [1,0,0,1]. not(A>0) kehrt die Ergebnisse zu [1,1,0,0] um. and und or benötigen mindestens zwei Bedingungen, not genau eine.",
        "any(mask) liefert 1 bei mindestens einem wahren Eintrag. all(mask) verlangt alle. any(A>0) ist 1, all(A>0) ist 0. require any(p>0) verlangt einen positiven Eintrag, require all(p>=0) nur nichtnegative Werte. Prüfen Sie einen Bereich mit any(p[i]>0 for i in 1..5).",
        "sumproduct(A,B) multipliziert entsprechende Elemente gleich geformter numerischer Vektoren oder Matrizen und summiert die Produkte. sumproduct([1,2],[3,4]) ergibt 11. Auch Matrizen liefern eine einzige Summe. Für Matrixmultiplikation verwenden Sie @.",
        "f ist eine feste Kostenmatrix. binary p[1..5,1..5] deklariert 25 Schalter. p[i,j]=1 wählt in Zeile i die Spalte j. minimize sumproduct(f,p) minimiert die Gesamtkosten. Mit festem f und variablem p ist das Ziel linear und erlaubt using milp.",
        "Bei k=1 erzeugt require sum(p[i,1:5]) <= k for i in 1..5 fünf Nebenbedingungen für höchstens eine Wahl je Zeile. Alle Kosten sind positiv und eine leere Auswahl ist zulässig. Das Minimum ist 0.",
        "Ersetzen Sie <= k durch = k für genau eine Wahl pro Zeile. Spalten dürfen mehrfach vorkommen. Die Zeilenminima ergeben 4+2+1+3+2=12. Zeile 1 erlaubt Spalte 1 oder 5.",
        "Mit require sum(p[1:5,j]) = k for j in 1..5 muss auch jede Spalte genau einmal vorkommen. Die Spalten 5, 1, 4, 3, 2 in Zeilenfolge kosten 4+2+1+4+2=13. Alle drei Modelle stehen in rows.mp.",
        "In fit ist jede Tabellenspalte je Beobachtung ein Skalar. sum(x) summiert keine Tabellenzeilen. Wenn beide Faktoren von Entscheidungen abhängen oder Bedingungen Variablen auswählen, prüfen Sie vor milp die Linearität.",
        "Bei numerischen Bedingungen ist 0 falsch und jede endliche reelle Zahl ungleich 0 wahr. Ohne Treffer ergeben countif und sumif 0. Bei averageif ist der Nenner null und die Auswertung schlägt fehl.",
    ),
    "fr_FR": Guide(
        "Sommes, conditions et contraintes par ligne",
        "total(A) et sum(A) additionnent tous les éléments d’un vecteur ou d’une matrice. mean(A) et average(A) donnent la moyenne arithmétique. Avec A=[-2,0,2,4], la somme vaut 4 et la moyenne 1. Conservez given et essayez une ligne show à la fois.",
        "for et each sont équivalents. sum(i^2 for i in 1..4) et total(i^2 each i in 1..4) incluent les deux bornes et donnent 30. Dans une fonction, l’indice produit les termes à regrouper. À la fin de require, il produit une contrainte par indice. Sa portée se limite à cette expansion. Les bornes doivent être des entiers connus à la vérification. Avec given n=5, sum(i for i in 1..n) donne 15.",
        "min(A) et max(A) réduisent le tableau entier à une valeur chacun, ici −2 et 4. Avec deux arguments, la comparaison se fait terme à terme. min(A,2) donne [-2,0,2,2] et max(A,0) donne [0,0,2,4].",
        "count(A) compte tous les nombres, y compris zéros et négatifs, ici 4. countif(A>0) compte seulement les correspondances, ici 2. count(A>0) compte les zéros et les uns.",
        "Écrivez =, <, <=, > ou >= dans une fonction ou entre parenthèses. Vrai vaut 1 et faux 0. A>0 donne [0,0,1,1]. Entrez la condition numérique directement. Les critères Excel entre guillemets et les scripts de feuille de calcul ne sont pas pris en charge.",
        "sumif(mask,values) et averageif(mask,values) prennent d’abord la condition puis un tableau numérique de même forme. sumif(A>0,A) donne 6 et averageif(A>0,A) donne 3. Le dénominateur compte uniquement les éléments retenus.",
        "if(condition,yes,no) évalue seulement la branche choisie. Avec x=−2, if(x>0,log(x),0) renvoie 0 sans calculer le logarithme d’un nombre négatif. iflt(a,b,yes,no) teste toujours a<b.",
        "and, or et not donnent 0 ou 1 à chaque position. and(A>=0,A<4) exige les deux conditions et donne [0,1,1,0]. or(A<0,A=4) accepte l’une ou l’autre et donne [1,0,0,1]. not(A>0) inverse les résultats et donne [1,1,0,0]. and et or prennent au moins deux conditions, not une seule.",
        "any(mask) vaut 1 si au moins un élément est vrai. all(mask) exige que tous soient vrais. any(A>0) vaut 1 et all(A>0) vaut 0. require any(p>0) exige une valeur positive, require all(p>=0) des valeurs positives ou nulles. Testez une plage avec any(p[i]>0 for i in 1..5).",
        "sumproduct(A,B) multiplie terme à terme deux vecteurs ou matrices numériques de même forme et additionne les produits. sumproduct([1,2],[3,4]) donne 11. Même avec des matrices, le résultat est un seul total. Utilisez @ pour le produit matriciel.",
        "f est une matrice de coûts fixes. binary p[1..5,1..5] déclare 25 décisions binaires. p[i,j]=1 choisit la colonne j de la ligne i. minimize sumproduct(f,p) minimise le coût total. Avec f fixe et p variable, l’objectif linéaire permet using milp.",
        "Pour k=1, require sum(p[i,1:5]) <= k for i in 1..5 crée cinq contraintes autorisant au plus un choix par ligne. Tous les coûts sont positifs et on peut ne rien choisir. Le minimum vaut 0.",
        "Remplacez <= k par = k pour imposer un choix par ligne. Les colonnes peuvent se répéter. La somme des minima est 4+2+1+3+2=12. La première ligne permet la colonne 1 ou 5.",
        "Ajoutez require sum(p[1:5,j]) = k for j in 1..5 pour imposer aussi un choix par colonne. Les colonnes 5, 1, 4, 3, 2 par ordre de ligne coûtent 4+2+1+4+2=13. Les trois modèles figurent dans rows.mp.",
        "Dans fit une colonne est un scalaire par observation. sum(x) ne cumule pas les lignes de la table. Si les deux facteurs dépendent de décisions ou si une condition choisit entre variables, vérifiez la linéarité avant milp.",
        "Dans un test numérique, zéro est faux et tout réel fini non nul est vrai. Sans résultat countif et sumif valent 0. Avec averageif le dénominateur est nul et le calcul échoue.",
    ),
    "pt_BR": Guide(
        "Somas, condições e restrições por linha",
        "total(A) e sum(A) somam todos os elementos de um vetor ou matriz. mean(A) e average(A) dão a média aritmética. Com A=[-2,0,2,4] a soma é 4 e a média 1. Mantenha given e teste uma linha show por vez.",
        "for e each são equivalentes. sum(i^2 for i in 1..4) e total(i^2 each i in 1..4) incluem os dois extremos e dão 30. Na função, o índice gera termos a agregar. No fim de require, gera uma restrição por índice. Ele vale somente nessa expansão. Os extremos devem ser inteiros conhecidos na verificação. Com given n=5, sum(i for i in 1..n) dá 15.",
        "min(A) e max(A) reduzem todo o conjunto a um valor cada, aqui −2 e 4. Com dois argumentos comparam elemento a elemento. min(A,2) dá [-2,0,2,2] e max(A,0) dá [0,0,2,4].",
        "count(A) conta todos os números, inclusive zeros e negativos, aqui 4. countif(A>0) conta só as correspondências, aqui 2. count(A>0) conta tanto os zeros quanto os uns.",
        "Escreva =, <, <=, > ou >= em funções ou entre parênteses. Verdadeiro vale 1 e falso 0. A>0 gera [0,0,1,1]. Escreva a condição numérica diretamente. Critérios do Excel entre aspas e scripts de planilha não são aceitos.",
        "sumif(mask,values) e averageif(mask,values) recebem primeiro a condição e depois um conjunto numérico de mesma forma. sumif(A>0,A) dá 6 e averageif(A>0,A) dá 3. O denominador conta apenas os elementos selecionados.",
        "if(condition,yes,no) calcula só o ramo escolhido. Com x=−2, if(x>0,log(x),0) retorna 0 sem calcular o logaritmo de um número negativo. iflt(a,b,yes,no) ainda testa a<b.",
        "and, or e not dão 0 ou 1 por posição. and(A>=0,A<4) exige as duas condições e dá [0,1,1,0]. or(A<0,A=4) aceita qualquer uma e dá [1,0,0,1]. not(A>0) inverte os resultados e dá [1,1,0,0]. and e or recebem pelo menos duas condições e not apenas uma.",
        "any(mask) retorna 1 se algum elemento for verdadeiro. all(mask) exige todos verdadeiros. any(A>0) vale 1 e all(A>0) vale 0. require any(p>0) exige algum valor positivo e require all(p>=0) exige todos não negativos. Teste um intervalo com any(p[i]>0 for i in 1..5).",
        "sumproduct(A,B) multiplica entradas correspondentes de vetores ou matrizes numéricos de mesma forma e soma os produtos. sumproduct([1,2],[3,4]) dá 11. Mesmo com matrizes o resultado é um único total. Use @ para o produto matricial.",
        "f é uma matriz fixa de custos. binary p[1..5,1..5] declara 25 decisões binárias. p[i,j]=1 escolhe a coluna j da linha i. minimize sumproduct(f,p) minimiza o custo total. Com f fixa e p variável o objetivo é linear e permite using milp.",
        "Com k=1, require sum(p[i,1:5]) <= k for i in 1..5 cria cinco restrições para no máximo uma escolha por linha. Todos os custos são positivos e é permitido não escolher nada. O mínimo é 0.",
        "Troque <= k por = k para exigir uma escolha por linha. Colunas podem se repetir. A soma dos mínimos é 4+2+1+3+2=12. Na primeira linha é possível escolher a coluna 1 ou 5.",
        "Adicione require sum(p[1:5,j]) = k for j in 1..5 para exigir uma escolha também por coluna. As colunas 5, 1, 4, 3, 2 em ordem de linha custam 4+2+1+4+2=13. Veja os três modelos em rows.mp.",
        "Em fit cada coluna é um escalar por observação. sum(x) não soma as linhas da tabela. Se os dois fatores dependerem de decisões ou uma condição alternar entre variáveis, confira a linearidade antes de usar milp.",
        "Em condições numéricas, zero é falso e todo real finito diferente de zero é verdadeiro. Sem correspondências countif e sumif dão 0. O denominador de averageif é zero e a avaliação falha.",
    ),
    "ko_KR": Guide(
        "합계, 조건 선택과 행별 제약",
        "total(A)와 sum(A)는 벡터나 행렬의 모든 원소를 더합니다. mean(A)와 average(A)는 산술평균입니다. A=[-2,0,2,4]의 합계는 4이고 평균은 1입니다. given은 유지하고 show를 한 줄씩 시험하세요.",
        "for와 each는 같습니다. sum(i^2 for i in 1..4)와 total(i^2 each i in 1..4)는 양 끝을 포함하여 모두 30입니다. 함수 안에서는 합칠 항을 만들고 require 끝에서는 인덱스별로 제약 하나를 만듭니다. 인덱스는 해당 전개 안에서만 유효합니다. 범위 양 끝은 검사할 때 결정할 수 있는 정수여야 합니다. given n=5이면 sum(i for i in 1..n)은 15입니다.",
        "min(A)와 max(A)는 배열 전체에서 각각 값 하나를 반환하며 여기서는 −2와 4입니다. 인수가 두 개면 원소별로 비교합니다. min(A,2)는 [-2,0,2,2], max(A,0)는 [0,0,2,4]입니다.",
        "count(A)는 0과 음수를 포함한 모든 숫자를 세므로 4입니다. countif(A>0)는 조건에 맞는 위치만 세므로 2입니다. count(A>0)는 0과 1을 모두 셉니다.",
        "함수나 괄호 안에 =, <, <=, >, >=로 조건을 씁니다. 참은 1, 거짓은 0이며 A>0은 [0,0,1,1]입니다. 숫자 조건을 직접 작성합니다. 따옴표로 감싼 Excel 조건 문자열과 스프레드시트 스크립트는 지원하지 않습니다.",
        "sumif(mask,values)와 averageif(mask,values)는 조건을 먼저 쓰고 모양이 같은 숫자 배열을 뒤에 씁니다. sumif(A>0,A)는 6이고 averageif(A>0,A)는 3입니다. 평균의 분모에는 선택된 원소만 셉니다.",
        "if(condition,yes,no)는 선택한 분기만 계산합니다. x=−2일 때 if(x>0,log(x),0)는 음수의 로그를 계산하지 않고 0을 반환합니다. 기존 iflt(a,b,yes,no)도 a<b를 검사합니다.",
        "and, or, not은 위치마다 0 또는 1을 반환합니다. 두 조건을 모두 요구하는 and(A>=0,A<4)는 [0,1,1,0], 하나라도 맞으면 되는 or(A<0,A=4)는 [1,0,0,1]입니다. not(A>0)는 결과를 뒤집어 [1,1,0,0]을 얻습니다. and와 or는 조건이 두 개 이상, not은 한 개입니다.",
        "any(mask)는 하나라도 참이면 1이고 all(mask)는 모두 참이어야 1입니다. any(A>0)는 1, all(A>0)는 0입니다. require any(p>0)는 양수가 하나 이상, require all(p>=0)는 모든 값이 0 이상이어야 합니다. any(p[i]>0 for i in 1..5)로 범위를 검사합니다.",
        "sumproduct(A,B)는 모양이 같은 숫자 벡터나 행렬에서 대응하는 원소를 곱한 뒤 합산합니다. sumproduct([1,2],[3,4])는 11입니다. 행렬에서도 합계 하나만 반환합니다. 행렬곱에는 @를 씁니다.",
        "f는 고정 비용 행렬입니다. binary p[1..5,1..5]는 스위치 25개를 선언합니다. p[i,j]=1은 i행에서 j열을 선택합니다. minimize sumproduct(f,p)는 총비용을 최소화합니다. f가 고정이고 p가 변수이면 선형 목적이므로 using milp를 쓸 수 있습니다.",
        "k=1일 때 require sum(p[i,1:5]) <= k for i in 1..5는 행마다 최대 하나만 허용하는 제약 5개를 만듭니다. 비용이 모두 양수이고 아무것도 선택하지 않아도 되므로 최솟값은 0입니다.",
        "<= k를 = k로 바꾸면 행마다 하나씩 반드시 선택합니다. 열 중복은 허용됩니다. 행 최솟값의 합은 4+2+1+3+2=12입니다. 첫 행에서 1열 또는 5열을 선택할 수 있습니다.",
        "require sum(p[1:5,j]) = k for j in 1..5를 추가하면 열마다 정확히 하나씩 선택합니다. 행 순서대로 5, 1, 4, 3, 2열을 선택하면 비용은 4+2+1+4+2=13입니다. 세 모델은 rows.mp에 있습니다.",
        "fit에서 표 열은 관측점마다 스칼라입니다. sum(x)로 표 전체 행을 합할 수 없습니다. 두 인수가 모두 결정변수에 의존하거나 조건으로 변수를 선택하면 milp 사용 전에 선형성을 확인하세요.",
        "숫자 조건에서 0은 거짓이고 0이 아닌 유한 실수는 참입니다. 선택한 항이 없으면 countif와 sumif는 0입니다. averageif는 분모가 0이므로 평가 오류가 발생합니다.",
    ),
    "ru_RU": Guide(
        "Суммы, условия и ограничения по строкам",
        "total(A) и sum(A) складывают все элементы вектора или матрицы. mean(A) и average(A) дают среднее арифметическое. Для A=[-2,0,2,4] сумма равна 4, среднее равно 1. Оставьте given и проверяйте по одной строке show.",
        "for и each равнозначны. sum(i^2 for i in 1..4) и total(i^2 each i in 1..4) включают обе границы и дают 30. В функции индекс порождает слагаемые, в конце require по одному ограничению на индекс. Индекс действует только в своём выражении. Границы должны быть целыми числами, известными при проверке. При given n=5 выражение sum(i for i in 1..n) даёт 15.",
        "min(A) и max(A) возвращают по одному значению для всего массива, здесь −2 и 4. С двумя аргументами сравнение поэлементное. min(A,2) даёт [-2,0,2,2], max(A,0) даёт [0,0,2,4].",
        "count(A) считает все числа, включая нули и отрицательные значения, здесь 4. countif(A>0) считает только совпадения, здесь 2. count(A>0) считает и нули, и единицы.",
        "Внутри функции или скобок используйте =, <, <=, >, >=. Истина равна 1, ложь 0. A>0 даёт [0,0,1,1]. Задайте числовое условие напрямую. Критерии Excel в кавычках и сценарии электронных таблиц не поддерживаются.",
        "sumif(mask,values) и averageif(mask,values) принимают сначала условие, затем числовой массив той же формы. sumif(A>0,A) даёт 6, averageif(A>0,A) даёт 3. Знаменатель среднего равен числу отобранных элементов.",
        "if(condition,yes,no) вычисляет только выбранную ветвь. При x=−2 выражение if(x>0,log(x),0) даёт 0 без вычисления логарифма отрицательного числа. iflt(a,b,yes,no) по-прежнему проверяет a<b.",
        "and, or и not возвращают 0 или 1 в каждой позиции. and(A>=0,A<4) требует оба условия и даёт [0,1,1,0]. or(A<0,A=4) принимает любое из них и даёт [1,0,0,1]. not(A>0) инвертирует результаты и даёт [1,1,0,0]. Для and и or нужно хотя бы два условия, для not одно.",
        "any(mask) даёт 1 при наличии хотя бы одного истинного элемента. all(mask) требует истинности всех. any(A>0) равно 1, all(A>0) равно 0. require any(p>0) требует положительного элемента, require all(p>=0) не допускает отрицательных. Для диапазона используйте any(p[i]>0 for i in 1..5).",
        "sumproduct(A,B) перемножает соответствующие элементы числовых векторов или матриц одной формы и суммирует произведения. sumproduct([1,2],[3,4]) даёт 11. Даже для матриц результат один. Для матричного умножения используйте @.",
        "f задаёт фиксированные затраты. binary p[1..5,1..5] объявляет 25 переключателей. p[i,j]=1 выбирает столбец j в строке i. minimize sumproduct(f,p) минимизирует общие затраты. При постоянной f и переменной p цель линейна и допускает using milp.",
        "При k=1 запись require sum(p[i,1:5]) <= k for i in 1..5 создаёт пять ограничений, не более одного выбора на строку. Все затраты положительны и можно ничего не выбирать, поэтому минимум равен 0.",
        "Замените <= k на = k для одного обязательного выбора в строке. Столбцы могут повторяться. Сумма минимумов строк равна 4+2+1+3+2=12. В первой строке можно выбрать столбец 1 или 5.",
        "Добавьте require sum(p[1:5,j]) = k for j in 1..5 для одного выбора также в каждом столбце. По строкам выберите столбцы 5, 1, 4, 3, 2. Затраты равны 4+2+1+4+2=13. Все три модели приведены в rows.mp.",
        "В fit столбец таблицы даёт скаляр для каждого наблюдения. sum(x) не суммирует строки таблицы. Если оба множителя зависят от переменных решения или условие выбирает между переменными, проверьте линейность перед milp.",
        "В числовом условии 0 означает ложь, а конечное ненулевое вещественное число означает истину. Без совпадений countif и sumif дают 0. У averageif знаменатель равен нулю, поэтому вычисление завершается ошибкой.",
    ),
}


# Each group uses the same verified inputs for its F1 explanation and the handbook.
TOPICS = {
    "total": ("totals", "index", "limits"),
    "mean": ("totals", "filters", "numeric"),
    "each": ("index", "setup", "cap", "rows", "assignment"),
    "min": ("extrema", "totals"),
    "max": ("extrema", "totals"),
    "count": ("counts", "comparisons", "numeric"),
    "sumproduct": ("cost", "setup", "cap", "rows", "assignment", "limits"),
    "sumif": ("filters", "comparisons", "numeric"),
    "countif": ("counts", "comparisons", "numeric"),
    "averageif": ("filters", "counts", "numeric"),
    "if": ("branch", "comparisons", "numeric"),
    "and": ("logic", "comparisons", "tests"),
    "or": ("logic", "comparisons", "tests"),
    "not": ("logic", "comparisons", "tests"),
    "any": ("tests", "logic", "index"),
    "all": ("tests", "logic", "index"),
}


_QUICK = {
    "zh_CN": (
        "用 sum(A) 或 total(A) 求全部元素之和，用 average(A) 或 mean(A) 求平均。min(A)、max(A)、count(A) 返回最小值、最大值和元素个数。for 与 each 同义。",
        "数值条件以 1 表示真、0 表示假。and、or、not 逐项判断，any 和 all 把整组结果合成一个判断。if 只计算选中分支。countif、sumif、averageif 先写条件。不能直接使用 Excel 的条件字符串或工作表脚本。",
        "rows.mp 用 sumproduct(f,p) 计算总成本。k=1 时，行和 <= 1 允许全零，最小成本 0。每行恰选一项得 12，每行每列各选一项得 13。",
    ),
    "en_US": (
        "Use sum(A) or total(A) for the sum and average(A) or mean(A) for the mean. min(A), max(A) and count(A) return the minimum, maximum and number of entries. for and each are aliases.",
        "Numeric tests return 1 for true and 0 for false. and, or and not act elementwise. any and all give one decision for the group. if evaluates only the selected branch. Put the condition first in countif, sumif and averageif. Excel criteria strings and worksheet scripts are unsupported.",
        "In rows.mp sumproduct(f,p) gives the cost. With k=1 a row sum <= 1 permits all zeros at cost 0. One choice per row costs 12. One per row and column costs 13.",
    ),
    "zh_TW": (
        "用 sum(A) 或 total(A) 加總，用 average(A) 或 mean(A) 求平均。min(A)、max(A)、count(A) 回傳最小值、最大值和元素個數。for 與 each 同義。",
        "數值條件以 1 表示真、0 表示假。and、or、not 逐項判斷，any 和 all 將整組結果合為一個判斷。if 只計算選取分支。countif、sumif、averageif 先寫條件。無法直接使用 Excel 條件字串或試算表指令碼。",
        "rows.mp 用 sumproduct(f,p) 計算總成本。k=1 時，每列總和 <= 1 允許全零，最小成本 0。每列恰選一項得 12，每列每欄各選一項得 13。",
    ),
    "ja_JP": (
        "合計は sum(A) または total(A)、平均は average(A) または mean(A) です。min(A)、max(A)、count(A) は最小値、最大値、要素数を返します。for と each は同義です。",
        "真は 1、偽は 0 です。and、or、not は要素ごと、any と all は全体で判定します。if は選択した分岐だけを計算します。countif、sumif、averageif は条件を先に書きます。Excel の条件文字列や表計算スクリプトは使えません。",
        "rows.mp は sumproduct(f,p) で費用を計算します。k=1 で行の合計 <= 1 なら全て 0 で費用 0 です。各行 1 個なら 12、各行各列 1 個なら 13 です。",
    ),
    "es_ES": (
        "Use sum(A) o total(A) para la suma y average(A) o mean(A) para la media. min(A), max(A) y count(A) dan el mínimo, máximo y número de entradas. for y each son equivalentes.",
        "Las condiciones dan 1 o 0. and, or y not actúan por posición, any y all sobre el conjunto. if solo evalúa la rama elegida. En countif, sumif y averageif va primero la condición. No se admiten criterios de Excel entre comillas ni programas de hoja de cálculo.",
        "En rows.mp el coste es sumproduct(f,p). Con k=1 la suma por fila <= 1 permite todo a cero con coste 0. Una elección por fila cuesta 12 y una por fila y columna cuesta 13.",
    ),
    "de_DE": (
        "sum(A) oder total(A) liefert die Summe, average(A) oder mean(A) den Mittelwert. min(A), max(A) und count(A) liefern Minimum, Maximum und Anzahl. for und each sind gleichbedeutend.",
        "Bedingungen ergeben 1 oder 0. and, or und not wirken elementweise, any und all über die gesamte Gruppe. if berechnet nur den gewählten Zweig. Bei countif, sumif und averageif steht die Bedingung zuerst. Excel-Kriterien in Anführungszeichen und Tabellenskripte sind nicht zulässig.",
        "In rows.mp liefert sumproduct(f,p) die Kosten. Bei k=1 erlaubt die Zeilensumme <= 1 eine leere Auswahl mit Kosten 0. Eine Wahl je Zeile kostet 12 und eine je Zeile und Spalte 13.",
    ),
    "fr_FR": (
        "sum(A) et total(A) donnent la somme, average(A) et mean(A) la moyenne. min(A), max(A) et count(A) donnent le minimum, le maximum et le nombre d’éléments. for et each sont équivalents.",
        "Les conditions valent 1 ou 0. and, or et not agissent par position, any et all sur l’ensemble. if évalue seulement la branche choisie. Placez la condition en premier dans countif, sumif et averageif. Les critères Excel entre guillemets et les scripts de feuille ne sont pas admis.",
        "Dans rows.mp le coût est sumproduct(f,p). Pour k=1 une somme par ligne <= 1 permet de ne rien choisir pour un coût de 0. Un choix par ligne coûte 12 et un par ligne et par colonne coûte 13.",
    ),
    "pt_BR": (
        "Use sum(A) ou total(A) para a soma e average(A) ou mean(A) para a média. min(A), max(A) e count(A) dão o mínimo, o máximo e a quantidade. for e each são equivalentes.",
        "As condições valem 1 ou 0. and, or e not atuam por posição, any e all no conjunto. if avalia só o ramo escolhido. Em countif, sumif e averageif a condição vem primeiro. Critérios do Excel entre aspas e scripts de planilha não são aceitos.",
        "Em rows.mp o custo é sumproduct(f,p). Com k=1 a soma por linha <= 1 permite todos os valores zero e custo 0. Uma escolha por linha custa 12 e uma por linha e coluna custa 13.",
    ),
    "ko_KR": (
        "sum(A)와 total(A)는 합계, average(A)와 mean(A)는 평균을 구합니다. min(A), max(A), count(A)는 최솟값, 최댓값, 원소 수를 반환합니다. for와 each는 같습니다.",
        "조건은 1 또는 0입니다. and, or, not은 원소별로 판단하고 any와 all은 전체를 판단합니다. if는 선택한 분기만 계산합니다. countif, sumif, averageif는 조건을 먼저 씁니다. Excel 조건 문자열과 스프레드시트 스크립트는 지원하지 않습니다.",
        "rows.mp에서 비용은 sumproduct(f,p)입니다. k=1일 때 행 합계 <= 1이면 모두 0으로 비용 0이 가능합니다. 행마다 하나면 12, 각 행과 열에 하나면 13입니다.",
    ),
    "ru_RU": (
        "sum(A) и total(A) дают сумму, average(A) и mean(A) среднее. min(A), max(A) и count(A) дают минимум, максимум и число элементов. for и each равнозначны.",
        "Условия дают 1 или 0. and, or и not работают поэлементно, any и all для всей группы. if вычисляет только выбранную ветвь. В countif, sumif и averageif условие идёт первым. Критерии Excel в кавычках и сценарии таблиц не поддерживаются.",
        "В rows.mp стоимость задаёт sumproduct(f,p). При k=1 сумма по строке <= 1 допускает нулевое решение стоимостью 0. Один выбор в строке стоит 12, а один в каждой строке и каждом столбце 13.",
    ),
}


def guide(lang: str, detailed: bool) -> str:
    """Explain the difference between array arithmetic and a row of constraints."""
    info = GUIDES[lang]
    title = f"**{info.heading}**"
    if not detailed:
        totals, conditions, selection = _QUICK[lang]
        return "\n".join((title, "• " + totals, "show sum(i^2 for i in 1..4)",
                          "• " + conditions, "• " + selection))
    return "\n".join((
        title, "• " + info.totals, "• " + info.index,
        "", ARRAY + "\nshow sum(A)", "• " + info.extrema, "• " + info.counts,
        "", "**countif · sumif · averageif**",
        "• " + info.comparisons, "• " + info.filters, "• " + info.numeric,
        "", "**if · and · or · not · any · all**",
        "• " + info.branch, LAZY, "• " + info.logic, "• " + info.tests, LOOP,
        "", "**sumproduct · require · milp**", "• " + info.cost, "• " + info.setup,
        "", ROW_CAP, "• " + info.cap, "• " + info.rows, "• " + info.assignment,
        "", ASSIGNMENT, "• " + info.limits,
    ))
