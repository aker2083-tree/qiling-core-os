# 器靈 Core OS V0.2 — 持續認知伏藏原型

版本日期：2026-12-18。這是獨立的實驗模組，原有 `qiling_core.py` V0.1 完全保留。
本階段目標是使保存下來的、經驗證的經驗能改變下一次任務決策，而非僅累積歷史。

## 已實作

- SQLite 本地持久化、版本化資料表；任務執行前以任務族群（scope）及策略版本挑選最近的已驗證經驗。
- 主動建構結構化先驗狀態（成功率估計、試驗數、平均品質、近期證據代碼），並在策略排序時實際使用。
- 執行由呼叫方明確提供的策略，由獨立驗證函式提供通過與否及 0–1 分數；不預設成功。
- 以拉普拉斯平滑避免把一次結果當成絕對真相；滑動窗口允許後續反證改變偏好。
- 每次嘗試記錄狀態，執行或驗證例外不會捏造分數；驗證器出錯時停止該輪後續嘗試。
- 範圍和版本隔離、有限嘗試次數、無敏感原始任務或輸出自動寫入紀錄。
- 可停用記憶決策以建立固定策略對照組（仍保留稽核紀錄，兩組使用獨立資料庫）。

路徑：

```text
明確授權的任務+策略
 → 選擇相關且已驗證的歷史 → 結構化先驗 → 排序
 → 策略執行 → 驗證 → 追加經驗 → 下一次任務再使用
```

## 重現

Python 3.10+、標準函式庫（無 API 金鑰或外部依賴）。

```bash
python -m unittest -v test_qiling_core_v02.py
```

用法（純本機範例）：

```python
from qiling_core_v02 import Assessment, ExperienceStore, QiLingCoreV02, Strategy, Task

core = QiLingCoreV02(ExperienceStore("local-memory/experience.sqlite3"))
strategies = [
    Strategy("exact@1", lambda s: s == "ABC"),
    Strategy("normalize@1", lambda s: s.upper() == "ABC"),
]

def verify(payload, output):
    # 本例的驗證器有獨立的已知正確答案。
    passed = output is True
    return Assessment(passed, float(passed), "match" if passed else "mismatch")

for i in range(2):
    result = core.run(Task("case-check@1", "abc"), strategies, verify)
    print(result.attempts[0].strategy, result.passed)
```

第一次按預設順序選 exact@1 失敗，第二次因保留的負面證據改選 normalize@1。
實際應用中 scope 必須代表相同任務條件；策略或驗證規則改版時，要更新版本識別符。
例子只證明記憶被應用於決策，不證明策略能泛化到任意真實任務。

## 第一輪驗收

- 12 個本機自動化測試；含真正的不同 Python 程序重啟、資料隔離、反證、低可信度結果處理、隱私及有記憶／無記憶對照。
- 對照實驗為刻意簡化的大小寫查詢任務。相同 8 項任務，每次限一次嘗試：固定順序第一策略 0/8，有記憶策略 7/8。
- 此數字只適用於本模擬測試，不是 DejaVuBench 成績，更不足以聲稱泛化能力、股票預測能力或自主意識有所提升。

## 第二輪：合成長序列壓力測試

重現：`python benchmark_qiling_core_v02.py`。完整結果：`benchmark_v02_results.json`。

5 種情境，每種 5 個固定亂數種子、每個種子 80 次決策。
每一組各 2,000 次決策（兩組共 4,000 次）；相同輸入序列、同樣 1 次嘗試預算、各自獨立資料庫。
每 20 次重新建構代理；記憶視窗 12 筆。驗證答案由外部合成資料提供，策略看不到答案。

| 情境 | 固定優先 A | 記憶決策 | 差異（百分點） |
|---|---:|---:|---:|
| 原策略較強（穩定 A） | 88.00% | 86.75% | -1.25 |
| 另一策略較強（穩定 B） | 17.25% | 81.25% | +64.00 |
| 中途規則反轉（drift） | 53.25% | 76.50% | +23.25 |
| 無可預測訊號（noise） | 47.50% | 47.75% | +0.25 |
| 兩種任務交錯（two_scopes） | 52.25% | 84.75% | +32.50 |

規則反轉情境的後半段由 18.00% 改善到 67.00%。
原本固定策略占優時，記憶反而略有退步；純雜訊也沒有可靠收益。
這些結果只是合成測試中的策略適應性證據，沒有真實股市或網站任務的外部效度，且對照組是固定第一策略，不是其他先進記憶算法。不得用這些分數代替真實任務驗證。
下一輪應擴展到更多種子、不同視窗、強對照組與獨立外部驗證器。

## 下一階段接入順序（待驗收）

1. 擴大已完成的合成對照：加入真實任務、更多種子、不同窗口與強基準。測量通過率、錯誤記憶率、重啟恢復、成本與時間。
2. 以 BRIDGE-001 邀請獨立審閱：確認評估方法、記憶污染和分布漂移風險。留言署名不是模型身分驗證。
3. 使用實際且獲授權的 GPT/Grok 介面接入規劃和驗證。先離線測試，再以有明確成敗標準的網站檢查任務作試點；不讓模型互相評價取代客觀驗證。
4. 待可用時接入 Skydive 或其他授權操作方式；工具介面與權限、停止和稽核機制另行驗證。
5. 參考 Hyperagents 建置以版本化候選策略、隔離測試、審核及回滾為前提的元代理改進機制。不得由測試程式改寫核心規則或自行合併部署。

## 限制與資料治理

本版未連接模型、Grok 自動通訊、Skydive、外部排程或正式服務，沒有自動執行下一階段。
這是應用層的經驗重用，不是模型參數訓練、意識證據或不可竄改記憶。
SQLite 資料記錄雖由程式追加，仍可能被具檔案權限的人修改或刪除；不提供身分驗證、加密、跨模型同步、簽章或防竄改保證。使用獨立的本機資料庫，不提交至公開 GitHub。不要將敏感資訊放入 scope、strategy 或 reason_code。
驗證器必須有客觀依據；錯誤驗證會帶來錯誤學習。當前排序是可解釋的簡易啟發法，尚未加入主動探索、長期漂移檢測、非結構化知識壓縮或信賴度校準。
策略回呼必須是有授權且可安全重試的操作。程式不提供真正的 sandbox 或操作權限管控；不可把它直接用於下單、付款、刪除等不可逆操作。
若程式在外部動作完成後、記錄寫入前中止，仍可能留下未紀錄的動作；本版不保證外部操作 exactly-once。
原型僅作測試；主分支與正式服務不變。

## 研究依據

- Apple ML Research, *AI Agents Need Persistent Awareness, Not Just External Memory*: https://machinelearning.apple.com/research/persistent-awareness-external-memory
- *DejaVuBench: Do Agents Learn from Experience over Ultra-Long Horizons?*: https://arxiv.org/abs/2612.10884
- *Hyperagents*: https://arxiv.org/abs/2603.19461
- OpenAI, *Meet Skydive*: https://openai.com/index/meet-skydive/
