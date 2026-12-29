<!-- context-canvas:context-canvas -->
# ChatGPT Codex App Plus

[繁體中文](README.md) · [English](README.en.md) · [專案介紹](ABOUT.md) · [安全界線](SECURITY.md) · [MIT](LICENSE)

**工作做到一半，隨時能開一張任務圖。** Context Canvas 0.11 讓 Codex 代理用一句目標開始，在同一個對話切換多個子任務，也能把一份摘要交給下個對話，或讓多位代理分頭查證、交回結果。開新任務不需要 Hook、專案設定或現成識別碼。

[![一疊深藍資料頁，紅線連到一張留下下一步的卡片](https://github.com/phenomenoner/Chatgpt-Codex-App-Plus/releases/download/context-canvas-codex-v0.8.0/context-canvas-handoff.png)](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/)

[安裝 Context Canvas](#安裝-context-canvas) · [看交接範例](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/) · [代理協定](plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md) · [開圖與協作](plugins/context-canvas-codex/docs/TASKS.md)

## 工作做到一半，被另一件事打斷怎麼辦？

**不必特別點名外掛。** 每個新任務都由代理判斷。多步驟工作、相依關係與驗證結果值得保留時，代理可主動建圖。簡單問答通常直接完成。這項判斷與跨對話讀取歷史分開。

假設原本在查畫面延遲，途中發現輸入失效，得先處理。代理可以把「哪一組數據可比較、下一個檢查是什麼」留在原圖，另開子題。回來時讀取原圖的停點，兩邊的測試紀錄仍各自獨立。

| 當下需要 | Context Canvas 0.11 怎麼做 |
|---|---|
| 途中開新工作 | `canvas_open` 只需要目標。`canvas_record` 記下決定、阻礙與下一步。`canvas_focus` 回到指定工作。 |
| 核對原本答應的事 | 用 `watch` 列出要驗收的目標。每次記錄進度時，`goal_check` 會指出還缺哪一項證據。另開支線不會改寫目標。 |
| 跨對話接手 | 同一空間用任務 ID 接續。跨環境先用 `canvas_handoff` 預覽。若只確認服務在線，還沒核對送達回執，可採用、改寫或略過本機建議。只有選定的文字會進入交接包。[看範例](plugins/context-canvas-codex/docs/TASKS.md#portable-handoffs) |
| 多位代理一起查 | 每位代理處理各自的子題。`canvas_submit` 分項提交，主圖用 `canvas_review` 採用、退回、婉拒或撤回。 |
| 選用舊版專案預覽 | 專案只有一個可接續的登錄時，`SessionStart` 預覽最多 1,024 個 UTF-8 位元組的摘要。第一次成功編輯節點，才建立後繼地圖。 |
| 找出變更 | `canvas_brief` 以緊湊的 JSON 列出未完成的前置項目。傳入 `since` 比較版本，`canvas_read(node=n)` 只展開一筆。 |
| 避免反覆試錯 | `canvas_reflect` 依據具體觀察建議繼續、調查或交給負責人。明確要求保存的問題可以跨對話辨認，換對話不會重置已記錄的次數。 |

在 0.8.0 的傳統地圖 **128 節點合成案例**裡，完整讀取 19,732 個 token，優先摘要為 **433 個 token**。摘要只帶 12 筆，其餘可按需取回。這是同一份任務地圖的兩種讀法，實際對話用量還會受模型、工具與後續讀取影響。[量測方法與原始數字](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/#measure)

## 安裝 Context Canvas

請準備支援外掛和 MCP 的 Codex CLI，以及含 `sqlite3` 的 Python 3.11 以上版本。以下指令從主分支新增市集。若已有同名市集，先核對來源與版本。

```powershell
codex plugin marketplace add phenomenoner/Chatgpt-Codex-App-Plus --ref main
codex plugin add context-canvas-codex@codex-app-plus
codex plugin list
```

開啟新對話，確認 `canvas_open` 可用。代理現在可以自行記下有價值的工作。若只想暫存在同一個 MCP 程序，開圖時可指定 `temporary=true`。程序結束後無法找回暫存內容。

### 選用傳統地圖的自動預覽

**跨對話自動讀取歷史預設關閉。** 需要這項功能時才用 `/hooks` 審閱掛鉤，取得目前對話的綁定，並為專案個別啟用。同名專案、複製的 README、子目錄或多筆候選都不會自動選圖。

在已有地圖的對話中，讓代理執行這項操作即可。請把 `queue` 換成團隊看得懂的任務名稱。

> 為目前專案啟用 Context Canvas。使用目前掛鉤提供的識別碼，將這份任務地圖登錄為 `queue`，只接續未完成的工作與必要相依項目。列出接續狀態。

技術細節請看[啟用、暫停與解除](plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md#enable-a-project)和[外掛指南](plugins/context-canvas-codex/README.md)。專案檔案只需一個名稱。地圖與本機登錄留在個人資料區。存檔只能提供線索，執行前仍要核對現況和授權。

## 這個工具箱還有什麼？

這是社群維護的獨立專案。除了 Context Canvas，也提供選配的工程技能、設定範例與協作工具，可依工作需要個別安裝。

| Component | 解決什麼問題 | 發佈方式 |
|---|---|---|
| `context-canvas-codex` | 中途開圖、子任務切換、跨對話交接與多代理分工 | 內含外掛、選配 |
| `smart-agentic-engineering-toolkit` | 工程 skills，涵蓋規格、實作、審查與驗收；區分模擬、真實事件回放及真實派工證據 | [canonical repo，版本鎖定 pointer](https://github.com/phenomenoner/smart-agentic-engineering-toolkit) |
| `operate-a2a-superhub` | A2A Superhub 的操作範圍與診斷流程 | 內含、選配 |
| `baton-fanout-skill` | 評估是否需要分工、選擇適合的代理並劃分檔案修改範圍 | [canonical repo](https://github.com/phenomenoner/baton-fanout-skill) |
| Understand Anything | 程式碼知識圖譜與導覽工具 | [上游 pointer](https://github.com/Egonex-AI/Understand-Anything) |
| OpenAI skills | 官方與 curated skills | [上游 pointer](https://github.com/openai/skills) |

完整需求、成熟度與來源請看[元件目錄](catalog/components.json)。已有獨立儲存庫的工具以連結提供，方便查驗版本與授權。

Context Canvas 的 Hermes 對照、Codex 適配、安全邊界與可重跑效能量測整理在 [技術說明](docs/context-canvas-codex.md)。

## 先在本機重現量測

從這個儲存庫的根目錄執行。第一個指令驗證公開套件，第二個指令在隔離的暫存目錄建立合成任務並回報 UTF-8 位元組數。想自行計算 token，可將 `bytes` 改為 `samples` 匯出相同測資的文字。

```powershell
python scripts/public_sync.py validate
python -B -I plugins/context-canvas-codex/scripts/benchmark_context_canvas.py --agent bytes
```

### 選用傳統地圖的掛鉤與舊版相容性

先確認新對話真的收到了 `SessionStart` 的識別碼。若 `/hooks` 已顯示可執行的外掛掛鉤，請只保留一組。只有主機無法使用外掛內建掛鉤時，才從儲存庫根目錄使用相容安裝器。

```powershell
python -I plugins/context-canvas-codex/scripts/install_context_canvas_hook.py install
python -I plugins/context-canvas-codex/scripts/install_context_canvas_hook.py check
```

使用 `/hooks` 檢查三項定義與信任狀態。`UserPromptSubmit` 只更新對話識別碼與可用狀態。若要在同一回合收到[進度提醒](plugins/context-canvas-codex/docs/TASKS.md#optional-in-turn-reminder)，請審閱外掛的 `PostToolUse`。提醒只保留有限的活動資訊。工具內容須另行指定工具並預約一次擷取，才會保存。沒有掛鉤識別碼時，仍可用 `canvas_open` 開獨立任務。[啟用驗證與移除方式](docs/context-canvas-codex.md#install-and-prove-only-the-surface-you-use)

### 選配工程技能

若需要規格、實作與審查工具，可另行安裝 Smart Agentic Engineering Toolkit。這裡固定使用目錄中列出的版本。

```powershell
codex plugin marketplace add phenomenoner/smart-agentic-engineering-toolkit --ref e64c60f946fb42289ffaabecd59660a4940c0826
codex plugin add smart-agentic-engineering-toolkit@smart-agentic-engineering-toolkit
```

安裝 `operate-a2a-superhub` 前，可先用 `-WhatIf` 預覽。確認後再執行第二行。

```powershell
pwsh -File scripts/install.ps1 -Skill operate-a2a-superhub -WhatIf
pwsh -File scripts/install.ps1 -Skill operate-a2a-superhub
```

## 設定與公開同步

[設定範例](config/config.example.toml)採用 `workspace-write` 與 `on-request`。可選用 [AGENTS.md 範例](config/AGENTS.example.md)，再依照專案調整。官方文件說明 [Codex 設定](https://developers.openai.com/codex/config-reference/)和[掛鉤事件](https://developers.openai.com/codex/hooks/)。

範例保留了 Codex 原生子代理的兩個設定欄位。`default_subagent_model` 控制預設模型，`default_subagent_reasoning_effort` 控制預設推理強度。兩者預設都註解掉，讓專案依工作性質選擇。詳見 [Subagents](https://developers.openai.com/codex/subagents/)。

`scripts/public_sync.py` 只接受[清單核准的來源](manifest/public-sources.json)，會檢查路徑、符號連結、二進位檔、個人資料和憑證，並用 SHA-256 鎖定正規化後的公開文字。新增來源或擴大範圍需要人工審查。[架構與威脅模型](docs/architecture.md) · [每週同步規則](docs/weekly-sync.md)

## 代理如何查回原始內容？

- `reference_put` 主動保存經遮蔽的文字。`reference_search` 提供來源摘要與 UTF-8 位元組範圍。`reference_preview` 能按需擷取日誌或搜尋結果的原文片段。
- `snapshot_capture_next` 只擷取下一次符合指定名稱的工具回呼。快照與參考資料的本文都不會自動放入新對話。實際保存範圍與限制請見[安全說明](plugins/context-canvas-codex/SECURITY.md)。
- 需要核准的 MCP 呼叫若無法取得核准，工具可能未執行。要驗證一次寫入，請同時確認工具已完成並讀回實際狀態。[技術說明](docs/context-canvas-codex.md)

## License

本專案自有內容採 [MIT License](LICENSE)。第三方工具沿用各自的授權。詳見 [NOTICE.md](NOTICE.md)。
