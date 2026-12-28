# mathParam

**数学建模、参数拟合与优化** · Mathematical modelling, parameter estimation and optimization

[简体中文](#zh-cn) · [English](#en) · [繁體中文](#zh-tw) · [日本語](#ja) · [한국어](#ko) · [Deutsch](#de) · [Français](#fr) · [Español](#es) · [Português (Brasil)](#pt-br) · [Русский](#ru)

**mathParam 1.11.0 · Windows x64**　[发布说明 · Release][release] · [五个示例 · Examples](#mp) · [SHA-256](#sha-256)

| 下载方式 · Windows x64 | 大小 | 怎么选 |
| --- | ---: | --- |
| [按需安装 · 主程序 EXE][setup] | 156.7 MiB | 下方五个示例只需主程序。向导按需下载所选组件，以后可重新运行同版 EXE 补装。 |
| [完整离线安装 · ZIP][zip] | 665.2 MiB | 一次下载主程序和四个组件。全部解压后运行 EXE，选“所有组件”。 |

**安装或升级只需选一种。** 请保存工作并退出旧版。离线安装请保留四个 `.7z` 的原名，和 EXE 放在同一目录，无需自行解压组件。若遇到缺包、意外联网或校验失败，请取消安装，检查目录、文件名与下方摘要，重新下载有问题的文件。

[On-demand setup · EXE][setup] downloads missing components you select. [Full offline ZIP][zip] includes all four. Extract the entire ZIP, leave the `.7z` files intact beside the EXE and select **All components**.

**单独下载组件 · Optional downloads**　[PySR 公式搜索](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/pysr-d2dec30e40611830674fe2e09c93b2e673049ad03b93143765737bfd279596de.7z) · [AI Feynman 公式搜索](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/aifeynman-1aeaf0a361b65b596c3d08802313abc88720b1916b2323d5f0b8e9ebe0b386e8.7z) · [MP 独立 Python 环境与工作区](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/python-8538ec11ac9dea24c96fc52360e08c6e67034818d82511afeada418a62ba910b.7z) · [mpExcel 加载项](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/mpexcel-b263e05504a93804d06045ad5d8ead613cdd264f5ccc8e0786c5877a652f7b05.7z)

按需安装也可提前下载所需的同版 `.7z`，保留原名、无需解压、与 EXE 放在同一目录。重新运行 EXE 并勾选所需组件即可补装。

**在 Excel 中使用 mpExcel**　安装前请保存工作并退出 Excel。安装器把 `mpExcel.xlam` 放在安装目录的 `resources\mpexcel` 下。请在 Windows 桌面版 Excel 中从原位置加载，按单位的宏安全策略操作。需要 VBA7 和有效的 mathParam VIP。选择“mpExcel → 新建示例 → 最小化”可在新工作簿中试算。升级或卸载前请先在 Excel 中取消勾选该加载项并退出 Excel。

For mpExcel, close Excel before installation or updates. Open `resources\mpexcel\mpExcel.xlam` from its original location under the installation folder. Optimization requires Windows desktop Excel with VBA7 and an active mathParam VIP licence.

**[免费下载 1.11.0 第三方对应源码 · Third-party sources][third-party]**　供查阅、修改或重建 Julia、Pillow 等依赖，日常安装无需下载。通过实体介质分发时请同时提供完整离线 ZIP 和对应源码 ZIP。

### 1.11.0 更新说明 · What’s new

- 启动画面简化为“参数标定”，同步更新英文及其他语言。
- 内置 Python 工作区新增 `mp.workflow`。多轮标定可共用求值额度、运行次数和时限，支持查看每轮进度和中途停止。
- MP 通过 `pythonCall` 与自定义 Python 函数双向传递数据。`print` 支持混合输出文字、数值、数组和单位，并可指定精度。
- 编写脚本时可按参数选择颜色、线型和本题变量，使用 Tab 逐项填写，右侧可查看示例。
- 新增三轴试验莫尔圆和强度包线示例，扩展绘图标注与十语详细手册。

本版沿用第三方许可，详见安装目录 `third-party/Terms.txt`。点击“下载并安装”即同意适用条款。日常安装无需下载源码。

<a name="mp"></a>

## 五个 MP 入门示例 · Five MP examples

只需安装主程序。每次复制一个代码块到空白脚本，按 **F4** 检查，再按 **F5** 求解。可以先对照结果，再修改一个数字，看看答案怎样变化。

The main application is enough. Paste one example at a time into a blank script. Press **F4** to check it and **F5** to solve it.

### 1. 从五笔车费推算单价 · Fit a fare model

每趟车收一笔固定费，再按公里计费。下表左列是里程，右列是车费。乘车 18 公里需要多少钱？

Estimate the fixed fee and the rate per kilometre, then predict the fare for an 18 km trip.

```text
question "Shuttle fare"
real fixed in [0, 300] start 10
real unit in [0, 100] start 5
fit fare = fixed + unit * distance
table (distance, fare) [
  2   138
  4   156
  7   183
  10  210
  12  228
]
error rmse
readout predicted = fixed + 18 * unit
```

| 固定费 · Fixed fee | 每公里单价 · Rate per km | 18 公里车费 · Fare for 18 km |
| ---: | ---: | ---: |
| 120 | 9 | **282** |

`fit` 用表中数据估计参数，`readout` 用拟合结果计算新车费。试着把最后一行的 `18` 改成 `25`，预测值会变成 **345**。

### 2. 已知面积求长宽 · Solve an equation

一块长方形地的面积为 48 平方米，长比宽多 2 米。用 `w` 表示宽，`solve` 求满足面积条件的解。

Find the dimensions of a 48 m² rectangle whose length exceeds its width by 2 m.

```text
real w in [0, 10]
solve w * (w + 2) = 48
readout length = w + 2
```

**结果 · Result**　宽 `w = 6` m，长 `length = 8` m。将两者相乘，正好得到 48 m²。

### 3. 安排两种产品的产量 · Maximize profit

每件产品 A 和 B 的利润分别为 3 元和 2 元。每件都需要 1 小时，分别消耗 2 份和 1 份材料。现有 8 小时和 12 份材料，怎样安排生产？

Choose whole quantities of A and B to maximize profit with 8 hours and 12 units of material.

```text
whole x, y in [0, 10]
maximize 3*x + 2*y
[time] x + y <= 8
[stock] 2*x + y <= 12
```

**结果 · Result**　A、B 各生产 **4 件**，最大利润为 **20 元**。`whole` 要求产量是整数，`[time]` 和 `[stock]` 分别标记工时和材料约束。

### 4. 用四次测温标定冷却模型 · Calibrate a cooling model

室温为 20 °C，一杯水从 80 °C 开始冷却。根据前 15 分钟的测量数据，估计冷却系数 `k`，预测第 20 分钟的水温。表中时间单位为分钟，温度单位为 °C。

Fit the cooling rate from four measurements and predict the water temperature after 20 minutes.

```text
real k in [0, 1] start 0.1
fit temp = 20 + 60 * exp(-k * t)
table (t, temp) [
  0   80
  5   50
  10  35
  15  27.5
]
error rmse
readout after20 = 20 + 60 * exp(-k * 20)
```

**结果 · Result**　`k ≈ 0.13863` min⁻¹，`after20 = 23.75` °C。用这组示例数据，每过 5 分钟，水温与室温之差就减半。

### 5. 一次求出三个正方形的边长 · Solve three equations at once

三个正方形的面积分别为 9、16 和 25 平方米。用 `for i in 1..3` 为每个面积生成一条方程。

Generate one equation per square to find all three side lengths from their areas.

```text
given area = [9, 16, 25]
real side[1..3] in [0, 10] start 1
solve side[i]^2 = area[i] for i in 1..3
```

**结果 · Result**　`side = [3, 4, 5]` m。把最后一个面积从 `25` 改为 `36`，第三个正方形的边长就变为 6 m。

[↑ mathParam](#mathparam)

---

<a name="zh-cn"></a>

## 简体中文

从五笔车费里，能不能推算出固定费和每公里单价？用 mathParam 写下计费公式和观测值，软件就能估计未知参数，再用拟合结果预测下一笔费用。你也可以用它处理实验数据、求解方程或制定有约束的调度方案。

### 主要功能

- **建模与求解**　用 `.mp` 脚本定义已知量、连续或整数变量、目标和约束。可求方程的根，也可在给定范围内寻找最优解。
- **参数拟合与验证**　粘贴带表头的数据或读取 Excel 命名区域。为各响应选择拟合行，留出其他观测做验证，逐行比较观测值、预测值和残差。
- **公式搜索与 Python**　没有现成公式时，用 PySR 或 AI Feynman 搜索候选表达式。已有 Python 模型时，可在独立工作区中调试并用于预测。
- **分析与导出**　查看拟合曲线，分析参数敏感性，比较算法结果，保存报告、数据表和图形。

### 安装与首次运行

**[按需安装 EXE][setup]** · **[下载完整离线包][zip]** · [SHA-256](#sha-256) · [Release][release]

双击 EXE，安装向导会列出四个可选组件，只下载勾选的缺失项。日后可再次运行同一个 EXE 补装。

**以下步骤适用于完整离线 ZIP。** 包内已有安装程序和四个可选组件。只有想查阅、修改或重建 Julia、Pillow 等依赖时，才需要单独下载[第三方源码包][third-party]。其中包括 PySR 使用的 Julia 及相关构建资料、Pillow 源码、uv 的部分源码和 SciPy 的许可声明。用实体介质分发时请同时提供两个 ZIP。

GitHub 自动生成的 `Source code` 对应 1.4.0 已公开的部分应用源码。安装程序未使用 Windows 发布者证书签名，运行前请核对摘要。

1. 保存工作并退出旧版，右键单击 ZIP，选择“全部解压”。保留四个 `.7z` 的原名，和 EXE 放在同一文件夹，不要手动解压它们。
2. 运行 `mathParam-1.11.0-Setup-x64.exe`，选“所有组件”，确认勾选 PySR 公式搜索、AI Feynman 公式搜索、mpExcel 加载项和 MP 独立 Python 环境与工作区。安装程序会自动校验并解压。日后可重新运行补装。
3. **[试算车费](#mp)** — 把示例粘贴到空白脚本，按 **F4** 检查，按 **F5** 求解。预计固定费约 120，每公里约 9，18 公里约 282。按 **F1** 查看光标处的帮助，**Ctrl+F1** 打开详细手册。

[↑ mathParam](#mathparam)

---

<a name="en"></a>

## English

What does a shuttle charge per kilometre, and how much is the fixed fee? Give mathParam five fares and a model. It estimates both rates and uses them to predict the fare for a new trip. The same workflow works for calibrating experiments and comparing designs.

### What you can do

- **Model and solve.** Write an `.mp` script with known values, continuous or integer variables, an objective and constraints. Find roots or optimize a design within bounds.
- **Fit and validate.** Paste a table with column headers or read named ranges from Excel. Select fitting rows for each response, hold out observations for validation and compare observations, predictions and residuals side by side.
- **Explore formulas and Python models.** Search for candidate expressions with PySR or AI Feynman, or debug your own prediction model in the separate Python workspace.
- **Evaluate and share results.** Plot fitted curves, investigate parameter sensitivity, compare algorithms and export reports, tables and figures.

### Installation and first run

**[On-demand EXE][setup]** · **[Download the offline installer][zip]** · [SHA-256](#sha-256) · [Release][release]

Run the EXE to see the four optional components. Setup downloads only missing components you select. Rerun it to add more later.

**The steps below cover the offline ZIP.** It includes the installer and all four optional components. The separate [third-party sources][third-party] provide source files and build materials for dependencies such as Julia and Pillow. Download them if you want to inspect, modify or rebuild those dependencies. Include both ZIPs when distributing on physical media.

GitHub’s `Source code` archives contain the application files made public for 1.4.0. The installer has no Windows publisher signature. Check the hash before running it.

1. Save your work, close mathParam and choose **Extract All** on the ZIP. Keep the four `.7z` files beside the EXE with their original names. Leave them compressed.
2. Run `mathParam-1.11.0-Setup-x64.exe` and select **All components** for PySR, AI Feynman, mpExcel and the MP Python runtime and workspace. Setup verifies and extracts them automatically. Run it again to add a missing component.
3. **[Try the fare example](#mp)** — Paste the example into a blank script. Press **F4** to check it and **F5** to solve. Expect a fixed fee near 120 and a rate near 9 per km, giving 282 for 18 km. **F1** opens contextual help. **Ctrl+F1** opens the full manual.

[↑ mathParam](#mathparam)

---

<a name="zh-tw"></a>

## 繁體中文

從五筆接駁車費，估算固定費與每公里單價，再預測下一趟的費用。mathParam 讓你用同一份腳本記錄模型、資料與計算步驟，也能用來校準實驗模型或規劃排程。

### 主要功能

- **建模與求解**　在 `.mp` 腳本中宣告已知量、連續或整數變數、目標與限制條件，求方程式的根或搜尋最佳解。
- **參數擬合與驗證**　貼上含欄名的表格或讀取 Excel 命名範圍。為每個反應變數選取擬合資料列，將其餘資料留作驗證，對照觀測值、預測值與殘差。
- **公式搜尋與 Python**　使用 PySR 或 AI Feynman 探索候選公式，或在獨立 Python 工作區偵錯自己的預測模型。
- **分析與匯出**　繪製擬合曲線、分析參數敏感度、比較演算法，匯出報告、表格與圖形。

### 安裝與首次執行

**[按需安裝 EXE][setup]** · **[下載完整離線安裝包][zip]** · [SHA-256](#sha-256) · [Release][release]

執行 EXE 即可選擇四個選用元件，安裝程式只下載勾選且缺少的元件。日後可再次執行以補裝。

**以下步驟適用於完整離線 ZIP。** 其中已包含安裝程式和四個選用元件。若要查閱、修改或重新建置 Julia、Pillow 等相依套件，可另行下載[第三方原始碼及建置資料][third-party]。使用實體媒體散佈時，請一併提供兩個 ZIP 檔。

GitHub 自動產生的 `Source code` 壓縮檔僅含 1.4.0 已公開的部分應用程式原始碼。安裝程式沒有 Windows 發行者簽章，執行前請核對雜湊值。

1. 儲存工作並關閉舊版，將 ZIP 全部解壓縮。四個 `.7z` 檔請保留原名，與 EXE 放在同一資料夾，不必另外解壓縮。
2. 執行 `mathParam-1.11.0-Setup-x64.exe`，選擇「全部元件」，安裝 PySR、AI Feynman、mpExcel 增益集和 MP 獨立 Python 環境與工作區。安裝程式會自動驗證及解壓縮，之後可重新執行以補裝。
3. **[試算車費](#mp)** — 將範例貼到空白腳本，按 **F4** 檢查、**F5** 求解。固定費約 120，每公里約 9，18 公里約 282。按 **F1** 查閱內容說明，**Ctrl+F1** 開啟詳細手冊。

[↑ mathParam](#mathparam)

---

<a name="ja"></a>

## 日本語

5 件の乗車記録から基本料金と 1 km あたりの料金を求め、別の距離の運賃を予測します。mathParam では同じ手順で実験モデルのパラメーター推定や設計条件の最適化もできます。

### 主な機能

- **モデリングと求解**　`.mp` スクリプトに既知の値、連続変数や整数変数、目的関数、制約を書き、方程式の解や最適解を探します。
- **当てはめと検証**　見出し付きの表を貼り付けるか、Excel の名前付き範囲を読み込みます。応答変数ごとに当てはめ用の行を選び、残りの行で観測値、予測値、残差を比較できます。
- **数式探索と Python**　PySR や AI Feynman で数式の候補を探したり、独立した Python 作業環境で予測モデルをデバッグしたりできます。
- **分析と出力**　近似曲線を描き、感度やアルゴリズムの違いを調べ、レポート、表、グラフを保存します。

### インストールと最初の計算

**[必要な分だけインストールする EXE][setup]** · **[オフライン版をダウンロード][zip]** · [SHA-256](#sha-256) · [Release][release]

EXE を実行すると 4 つのオプションが表示され、選択したもののうち不足分だけがダウンロードされます。後から再実行して追加できます。

**以下はオフライン版 ZIP の手順です。** インストーラーと 4 つのオプションが含まれています。Julia や Pillow などの依存ライブラリを調べたり、変更したり、再ビルドしたりする場合は、[サードパーティのソースとビルド資料][third-party]を別途ダウンロードしてください。物理メディアで配布する場合は両方の ZIP を収録してください。

GitHub の `Source code` には 1.4.0 で公開されたアプリのソースだけが含まれます。インストーラーには Windows の発行元署名がないため、実行前にハッシュを確認してください。

1. 作業を保存して旧版を終了し、ZIP を「すべて展開」します。4 個の `.7z` は名前を変えず、展開せずに EXE と同じフォルダーに置いてください。
2. `mathParam-1.11.0-Setup-x64.exe` を実行し「すべて」を選ぶと、PySR、AI Feynman、mpExcel、MP 専用の Python 実行環境とワークスペースを自動で検証・展開します。後から再実行して追加することもできます。
3. **[運賃計算の例](#mp)** — 空のスクリプトに例を貼り付け、**F4** で確認し、**F5** で計算します。基本料金は約 120、1 km あたり約 9、18 km で約 282 です。**F1** で項目別ヘルプ、**Ctrl+F1** で詳細マニュアルを開けます。

[↑ mathParam](#mathparam)

---

<a name="ko"></a>

## 한국어

운행 기록 다섯 건으로 기본요금과 km당 요금을 추정하고 다른 거리의 요금을 예측해 보세요. mathParam으로 실험 모델의 매개변수를 추정하거나 제약 조건에 맞는 설계안을 찾을 수도 있습니다.

### 주요 기능

- **모델링과 해 찾기**　`.mp` 스크립트에 알려진 값, 연속 변수와 정수 변수, 목적 함수와 제약 조건을 작성해 방정식의 해나 최적해를 찾습니다.
- **모델 적합과 검증**　열 이름이 있는 표를 붙여 넣거나 Excel의 이름 정의 범위를 읽습니다. 각 반응 변수에 맞게 적합에 쓸 행을 선택하고 나머지 행으로 검증하며 관측값, 예측값, 잔차를 비교합니다.
- **수식 탐색과 Python**　PySR 또는 AI Feynman으로 후보 수식을 찾거나 독립된 Python 작업 공간에서 예측 모델을 디버깅합니다.
- **분석 및 내보내기**　적합 곡선을 그리고 매개변수 민감도와 알고리즘별 결과를 비교한 뒤 보고서, 표, 그래프를 저장합니다.

### 설치 및 첫 실행

**[선택 설치 EXE][setup]** · **[오프라인 설치 파일 다운로드][zip]** · [SHA-256](#sha-256) · [Release][release]

EXE를 실행하면 선택 구성 요소 네 가지가 표시됩니다. 선택한 항목 중 없는 것만 다운로드합니다. 나중에 다시 실행해 추가할 수 있습니다.

**아래는 오프라인 ZIP 설치 방법입니다.** 설치 프로그램과 선택 구성 요소 네 가지가 모두 들어 있습니다. Julia, Pillow 등 의존성의 소스를 살펴보거나 수정하거나 다시 빌드하려면 [타사 소스 코드 및 빌드 자료][third-party]를 따로 받으세요. 물리적 매체로 배포할 때는 두 ZIP 파일을 모두 제공하세요.

GitHub의 `Source code`에는 1.4.0에서 공개한 일부 앱 소스만 들어 있습니다. 설치 프로그램에는 Windows 게시자 서명이 없으므로 실행 전에 해시를 확인하세요.

1. 작업을 저장하고 기존 프로그램을 종료한 뒤 ZIP의 압축을 모두 풉니다. `.7z` 파일 네 개는 이름을 바꾸거나 압축을 풀지 말고 EXE와 같은 폴더에 두세요.
2. `mathParam-1.11.0-Setup-x64.exe`를 실행하고 **모든 구성 요소**를 선택하세요. PySR, AI Feynman, mpExcel, MP 전용 Python 환경과 작업 공간이 자동으로 검증되고 설치됩니다. 나중에 다시 실행해 누락된 구성 요소를 추가할 수 있습니다.
3. **[요금 계산 예제](#mp)** — 빈 스크립트에 예제를 붙여 넣고 **F4**로 검사한 후 **F5**로 실행하세요. 기본요금은 약 120, km당 요금은 약 9, 18 km의 요금은 약 282입니다. **F1**은 상황별 도움말을, **Ctrl+F1**은 상세 설명서를 엽니다.

[↑ mathParam](#mathparam)

---

<a name="de"></a>

## Deutsch

Wie hoch sind Grundpreis und Kilometerpreis eines Fahrdienstes? Aus fünf Fahrten ermittelt mathParam beide Werte und berechnet den Preis für eine weitere Strecke. Ebenso können Sie Modelle an Messdaten anpassen und Entwürfe optimieren.

### Funktionen

- **Modelle lösen.** Geben Sie in einem `.mp`-Skript bekannte Größen, stetige oder ganzzahlige Variablen, Zielfunktion und Nebenbedingungen an. Bestimmen Sie Nullstellen oder suchen Sie ein Optimum.
- **Parameter schätzen.** Fügen Sie eine Tabelle mit Spaltennamen ein oder lesen Sie benannte Excel-Bereiche ein. Wählen Sie je Zielgröße die Zeilen für die Anpassung aus. Prüfen Sie das Modell an den übrigen Daten und vergleichen Sie Messwerte, Vorhersagen und Residuen.
- **Formeln und Python.** Suchen Sie mit PySR oder AI Feynman nach passenden Ausdrücken. Testen Sie eigene Vorhersagemodelle in der separaten Python-Umgebung.
- **Ergebnisse auswerten.** Zeichnen Sie Anpassungskurven, untersuchen Sie die Parametersensitivität, vergleichen Sie Algorithmen und exportieren Sie Berichte, Tabellen und Grafiken.

### Installation und erster Test

**[EXE für die Installation nach Bedarf][setup]** · **[Offlinepaket herunterladen][zip]** · [SHA-256](#sha-256) · [Release][release]

Beim Start der EXE stehen vier optionale Komponenten zur Auswahl. Das Setup lädt nur fehlende ausgewählte Komponenten herunter. Für weitere Komponenten starten Sie die EXE erneut.

**Die folgenden Schritte gelten für das Offline-ZIP.** Es enthält das Installationsprogramm und alle vier optionalen Komponenten. Die [Quelltexte und Build-Unterlagen von Drittanbietern][third-party] brauchen Sie nur, wenn Sie Abhängigkeiten wie Julia oder Pillow untersuchen, ändern oder neu kompilieren möchten. Geben Sie auf physischen Datenträgern beide ZIP-Dateien weiter.

Die GitHub-Archive `Source code` enthalten den für 1.4.0 veröffentlichten Teil des Anwendungscodes. Prüfen Sie vor dem Start den Hashwert, da das Installationsprogramm keine Windows-Herausgebersignatur hat.

1. Speichern Sie Ihre Arbeit, schließen Sie mathParam und entpacken Sie das ZIP vollständig. Lassen Sie die vier `.7z`-Dateien ungeöffnet und unter ihrem ursprünglichen Namen im Ordner der EXE.
2. Starten Sie `mathParam-1.11.0-Setup-x64.exe` und wählen Sie **Alle Komponenten**. Das Setup prüft und entpackt PySR, AI Feynman, mpExcel sowie die Python-Laufzeit und den Arbeitsbereich für MP. Sie können Komponenten später mit derselben EXE nachinstallieren.
3. **[Fahrpreis berechnen](#mp)** — Kopieren Sie das Beispiel in ein leeres Skript. Prüfen Sie es mit **F4** und starten Sie die Berechnung mit **F5**. Erwartet werden etwa 120 Grundpreis und 9 pro km, also 282 für 18 km. **F1** zeigt die Kontexthilfe, **Ctrl+F1** das Handbuch.

[↑ mathParam](#mathparam)

---

<a name="fr"></a>

## Français

Quel est le forfait de départ et combien coûte chaque kilomètre ? À partir de cinq trajets, mathParam estime ces deux tarifs et prédit le prix d’une autre course. La même démarche permet de calibrer un modèle expérimental ou d’optimiser une conception.

### Fonctions principales

- **Modélisation.** Décrivez les données connues, les variables continues ou entières, l’objectif et les contraintes dans un script `.mp`. Cherchez les racines d’une équation ou une solution optimale.
- **Ajustement et validation.** Collez un tableau avec en-têtes ou importez des plages nommées Excel. Pour chaque réponse, choisissez les lignes d’ajustement et réservez les autres à la validation. Comparez mesures, prédictions et résidus.
- **Formules et Python.** Explorez des formules avec PySR ou AI Feynman. Déboguez vos propres modèles de prédiction dans un espace Python distinct.
- **Analyse et export.** Tracez les courbes ajustées, étudiez la sensibilité aux paramètres, comparez les algorithmes et exportez rapports, tableaux et graphiques.

### Installation et premier essai

**[EXE à la carte][setup]** · **[Télécharger le ZIP hors ligne][zip]** · [SHA-256](#sha-256) · [Release][release]

Lancez l’EXE pour choisir parmi quatre composants facultatifs. Seuls les éléments sélectionnés et manquants sont téléchargés. Relancez l’EXE pour en ajouter plus tard.

**Les étapes suivantes concernent le ZIP hors ligne.** Il contient le programme d’installation et les quatre composants facultatifs. Les [sources et fichiers de compilation des bibliothèques tierces][third-party] servent à étudier, modifier ou recompiler des dépendances comme Julia et Pillow. Pour une distribution sur support physique, fournissez les deux ZIP.

Les archives `Source code` de GitHub contiennent la partie du code de l’application publiée pour la version 1.4.0. Le programme d’installation ne porte pas de signature d’éditeur Windows. Vérifiez l’empreinte du ZIP avant de lancer l’installation.

1. Enregistrez votre travail, fermez mathParam et extrayez tout le contenu du ZIP. Conservez les quatre fichiers `.7z` sous leur nom d’origine à côté de l’EXE, sans les décompresser.
2. Lancez `mathParam-1.11.0-Setup-x64.exe` et sélectionnez **Tous les composants**. Le programme vérifie et extrait PySR, AI Feynman, mpExcel ainsi que l’environnement Python et l’espace de travail MP. Relancez-le pour ajouter un composant manquant.
3. **[Calculer le prix de la course](#mp)** — Collez l’exemple dans un script vide. Vérifiez-le avec **F4**, puis lancez le calcul avec **F5**. Le forfait est d’environ 120 et le tarif de 9 par km, soit 282 pour 18 km. **F1** ouvre l’aide contextuelle et **Ctrl+F1** le manuel détaillé.

[↑ mathParam](#mathparam)

---

<a name="es"></a>

## Español

¿Cuánto se cobra de tarifa fija y cuánto por kilómetro? A partir de cinco viajes, mathParam estima ambos valores y predice el precio de otro trayecto. También permite calibrar modelos con datos experimentales y optimizar diseños.

### Funciones principales

- **Modelado.** Define los datos conocidos, las variables continuas o enteras, el objetivo y las restricciones en un script `.mp`. Busca raíces de ecuaciones o soluciones óptimas.
- **Ajuste y validación.** Pega una tabla con encabezados o importa rangos con nombre de Excel. Selecciona las filas de ajuste para cada respuesta y reserva las demás para validar. Compara observaciones, predicciones y residuos.
- **Fórmulas y Python.** Explora expresiones con PySR o AI Feynman, o depura tus modelos de predicción en un espacio de trabajo de Python independiente.
- **Análisis y exportación.** Traza curvas de ajuste, estudia la sensibilidad a los parámetros, compara algoritmos y exporta informes, tablas y gráficos.

### Instalación y primera prueba

**[EXE con descarga bajo demanda][setup]** · **[Descargar el instalador sin conexión][zip]** · [SHA-256](#sha-256) · [Release][release]

Ejecuta el EXE para elegir entre cuatro componentes opcionales. Solo se descargarán los seleccionados que falten. Puedes volver a ejecutarlo para añadir otros.

**Los pasos siguientes corresponden al ZIP sin conexión.** Incluye el instalador y los cuatro componentes opcionales. Descarga el [código fuente y los archivos de compilación de terceros][third-party] si quieres estudiar, modificar o recompilar dependencias como Julia y Pillow. Si distribuyes el programa en un soporte físico, incluye ambos ZIP.

Los archivos `Source code` de GitHub contienen la parte del código de la aplicación publicada para la versión 1.4.0. El instalador carece de firma de editor de Windows. Verifica el hash del ZIP antes de instalar.

1. Guarda tu trabajo, cierra mathParam y extrae todo el ZIP. Deja los cuatro archivos `.7z` junto al EXE sin cambiarles el nombre ni descomprimirlos.
2. Ejecuta `mathParam-1.11.0-Setup-x64.exe` y elige **Todos los componentes**. El instalador verifica y extrae PySR, AI Feynman, mpExcel y el entorno y espacio de trabajo de Python para MP. Vuelve a ejecutarlo para añadir componentes.
3. **[Calcular la tarifa](#mp)** — Pega el ejemplo en un script vacío. Usa **F4** para comprobarlo y **F5** para resolverlo. La tarifa fija será de unos 120 y la tarifa por km de 9, lo que da 282 para 18 km. **F1** abre la ayuda contextual y **Ctrl+F1** el manual detallado.

[↑ mathParam](#mathparam)

---

<a name="pt-br"></a>

## Português (Brasil)

Quanto se paga de tarifa fixa e quanto custa cada quilômetro? Com os dados de cinco viagens, o mathParam estima os dois valores e prevê o preço de outro trajeto. Você também pode calibrar modelos experimentais e otimizar projetos.

### Principais recursos

- **Modelagem.** Defina valores conhecidos, variáveis contínuas ou inteiras, objetivo e restrições em um script `.mp`. Encontre raízes de equações ou busque uma solução ótima.
- **Ajuste e validação.** Cole uma tabela com cabeçalhos ou importe intervalos nomeados do Excel. Selecione as linhas de ajuste para cada resposta e reserve as demais para validação. Compare observações, previsões e resíduos.
- **Fórmulas e Python.** Explore expressões com PySR ou AI Feynman ou depure modelos de previsão em um espaço de trabalho Python separado.
- **Análise e exportação.** Trace curvas de ajuste, estude a sensibilidade aos parâmetros, compare algoritmos e exporte relatórios, tabelas e gráficos.

### Instalação e primeiro teste

**[EXE sob demanda][setup]** · **[Baixar o instalador offline][zip]** · [SHA-256](#sha-256) · [Release][release]

Execute o EXE para escolher entre quatro componentes opcionais. Apenas os selecionados que faltam serão baixados. Execute o EXE novamente para adicionar outros.

**As etapas a seguir são para o ZIP offline.** Ele inclui o instalador e os quatro componentes opcionais. Baixe o [código-fonte e os arquivos de compilação de terceiros][third-party] se quiser examinar, modificar ou recompilar dependências como Julia e Pillow. Ao distribuir em mídia física, inclua os dois arquivos ZIP.

Os arquivos `Source code` do GitHub contêm a parte do código do aplicativo publicada para a versão 1.4.0. O instalador não tem assinatura de editor do Windows. Confira o hash do ZIP antes de instalar.

1. Salve o trabalho, feche o mathParam e extraia todo o ZIP. Mantenha os quatro arquivos `.7z` na pasta do EXE, com os nomes originais e sem descompactá-los.
2. Execute `mathParam-1.11.0-Setup-x64.exe` e escolha **Todos os componentes**. O instalador verifica e extrai o PySR, o AI Feynman, o mpExcel e o ambiente Python com a área de trabalho do MP. Execute-o novamente para adicionar componentes.
3. **[Calcular a tarifa](#mp)** — Cole o exemplo em um script vazio. Use **F4** para verificar e **F5** para calcular. A tarifa fixa fica em torno de 120 e o valor por km é 9, totalizando 282 para 18 km. **F1** abre a ajuda contextual e **Ctrl+F1** o manual detalhado.

[↑ mathParam](#mathparam)

---

<a name="ru"></a>

## Русский

Какова базовая плата за поездку и сколько стоит километр? По данным пяти поездок mathParam оценивает обе величины и рассчитывает стоимость нового маршрута. Таким же способом можно подобрать параметры экспериментальной модели или оптимизировать проект.

### Основные возможности

- **Моделирование.** Задайте в сценарии `.mp` известные величины, непрерывные или целочисленные переменные, целевую функцию и ограничения. Находите корни уравнений или оптимальное решение.
- **Подбор параметров и проверка.** Вставьте таблицу с заголовками или импортируйте именованные диапазоны Excel. Для каждого отклика выберите строки для подбора параметров, а остальные оставьте для проверки. Сравните наблюдения, прогнозы и остатки.
- **Поиск формул и Python.** Подбирайте выражения с помощью PySR или AI Feynman. Отлаживайте собственные модели в отдельной рабочей среде Python.
- **Анализ и экспорт.** Стройте графики, изучайте чувствительность к параметрам, сравнивайте алгоритмы и сохраняйте отчёты, таблицы и рисунки.

### Установка и первый расчёт

**[EXE для выборочной установки][setup]** · **[Скачать автономный установщик][zip]** · [SHA-256](#sha-256) · [Release][release]

Запустите EXE и выберите нужные компоненты из четырёх доступных. Загрузятся только недостающие из выбранных. Чтобы добавить другие компоненты, снова запустите EXE.

**Далее описана установка из автономного ZIP-архива.** В него входят установщик и четыре дополнительных компонента. [Исходники и материалы для сборки сторонних библиотек][third-party] понадобятся, если вы хотите изучить, изменить или пересобрать зависимости, например Julia и Pillow. При распространении на физическом носителе приложите оба ZIP-архива.

Архивы `Source code` на GitHub содержат часть кода приложения, опубликованную для версии 1.4.0. Установщик не имеет цифровой подписи издателя Windows. Перед установкой сверьте хеш ZIP.

1. Сохраните работу, закройте mathParam и полностью распакуйте ZIP. Оставьте четыре файла `.7z` рядом с EXE. Не переименовывайте и не распаковывайте их.
2. Запустите `mathParam-1.11.0-Setup-x64.exe` и выберите «Все компоненты». Установщик проверит и распакует PySR, AI Feynman, mpExcel, среду выполнения Python и рабочую область MP. Для добавления компонентов запустите EXE ещё раз.
3. **[Рассчитать стоимость поездки](#mp)** — Вставьте пример в пустой сценарий. Нажмите **F4** для проверки и **F5** для расчёта. Базовая плата составит примерно 120, тариф за км — 9, а поездка на 18 км обойдётся в 282. **F1** открывает контекстную справку, **Ctrl+F1** — подробное руководство.

[↑ mathParam](#mathparam)

## SHA-256

安装 EXE 未嵌入 Windows 发布者签名（Authenticode）。请在运行前核对文件。Use PowerShell to check the file you downloaded against the table below. Replace the file name to verify another download.

在下载目录打开 PowerShell，计算所下载文件的 SHA-256，逐项与下表对照。核对其他文件时，请替换命令中的文件名。摘要中字母的大小写不影响结果。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath '.\mathParam-1.11.0-Full-x64.zip' | Format-List Path,Hash
```

| 文件与下载 | 字节数 | SHA-256 |
| --- | ---: | --- |
| [mathParam-1.11.0-Full-x64.zip](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/mathParam-1.11.0-Full-x64.zip) | 697,470,881 | `68cd84b6dbeaab1250049607676cdcb9e47b23e9b7a054e3d1bbbb59216a70f5` |
| [mathParam-1.11.0-Setup-x64.exe](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/mathParam-1.11.0-Setup-x64.exe) | 164,261,888 | `3ad9e08ef0cdc957a5f254a428762b2f6bb002609c2280faf54a026fda7bc9b4` |
| [pysr-d2dec30e40611830674fe2e09c93b2e673049ad03b93143765737bfd279596de.7z](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/pysr-d2dec30e40611830674fe2e09c93b2e673049ad03b93143765737bfd279596de.7z) | 281,042,290 | `d2dec30e40611830674fe2e09c93b2e673049ad03b93143765737bfd279596de` |
| [aifeynman-1aeaf0a361b65b596c3d08802313abc88720b1916b2323d5f0b8e9ebe0b386e8.7z](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/aifeynman-1aeaf0a361b65b596c3d08802313abc88720b1916b2323d5f0b8e9ebe0b386e8.7z) | 205,547,863 | `1aeaf0a361b65b596c3d08802313abc88720b1916b2323d5f0b8e9ebe0b386e8` |
| [python-8538ec11ac9dea24c96fc52360e08c6e67034818d82511afeada418a62ba910b.7z](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/python-8538ec11ac9dea24c96fc52360e08c6e67034818d82511afeada418a62ba910b.7z) | 46,570,304 | `8538ec11ac9dea24c96fc52360e08c6e67034818d82511afeada418a62ba910b` |
| [mpexcel-b263e05504a93804d06045ad5d8ead613cdd264f5ccc8e0786c5877a652f7b05.7z](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/mpexcel-b263e05504a93804d06045ad5d8ead613cdd264f5ccc8e0786c5877a652f7b05.7z) | 42,331 | `b263e05504a93804d06045ad5d8ead613cdd264f5ccc8e0786c5877a652f7b05` |
| [mathParam-1.11.0-ThirdParty-Sources.zip](https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/mathParam-1.11.0-ThirdParty-Sources.zip) | 562,607,295 | `c6fd20dafe183ccb4540c01e7e40ff4df1f1109a086afb66b95987da78ca7758` |

[↑ mathParam](#mathparam)

[setup]: https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/mathParam-1.11.0-Setup-x64.exe
[zip]: https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/mathParam-1.11.0-Full-x64.zip
[third-party]: https://github.com/jinkuangh496/mathParam-public/releases/download/v1.11.0/mathParam-1.11.0-ThirdParty-Sources.zip
[release]: https://github.com/jinkuangh496/mathParam-public/releases/tag/v1.11.0
