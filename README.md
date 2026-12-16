<!-- context-canvas:context-canvas -->
# ChatGPT Codex App Plus

[繁體中文](README.md) · [English](README.en.md) · [專案介紹](ABOUT.md) · [安全界線](SECURITY.md) · [MIT](LICENSE)

**讓下一個 Codex 對話知道工作停在哪裡。** Context Canvas 是給 AI 代理用的本機記憶外掛。專案啟用後，新對話會讀到一份精簡的任務摘要。代理看到目標、卡住的原因和下一步，需要證據時再展開單筆紀錄。

[![一疊深藍資料頁，紅線連到一張留下下一步的卡片](https://github.com/phenomenoner/Chatgpt-Codex-App-Plus/releases/download/context-canvas-codex-v0.8.0/context-canvas-handoff.png)](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/)

[安裝 Context Canvas](#安裝-context-canvas) · [看交接範例](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/) · [代理協定](plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md) · [下載 0.8.0](https://github.com/phenomenoner/Chatgpt-Codex-App-Plus/releases/tag/context-canvas-codex-v0.8.0)

## 新對話會拿到什麼？

**不必特別點名外掛。** 每個新任務都由代理判斷。多步驟工作、相依關係與驗證結果值得保留時，代理可主動建圖。簡單問答通常直接完成。這項判斷與跨對話讀取歷史分開。

假設上一個對話正在修訂單回報順序。測試已通過，但真實回報仍可能晚到。下一個代理需要先知道「哪個假設還沒被驗證」，才知道該從哪裡接手。

| 當下需要 | Context Canvas 0.8 怎麼做 |
|---|---|
| 開啟新對話 | 專案只有一個可接續的登錄時，`SessionStart` 預覽最多 1,024 個 UTF-8 位元組的摘要。第一次成功編輯節點，才建立後繼地圖。 |
| 找出變更 | `canvas_brief` 以緊湊的 JSON 列出未完成的前置項目。傳入 `since` 比較版本，`canvas_read(node=n)` 只展開一筆。 |
| 避免反覆試錯 | `canvas_reflect` 依據具體觀察建議繼續、調查或交給負責人。明確要求保存的問題可以跨對話辨認，換對話不會重置已記錄的次數。 |

在附帶的 **128 節點合成案例**裡，完整讀取19,732 個 token，優先摘要為 **433 個 token**。摘要只帶 12 筆，其餘可按需取回。這是同一份任務地圖的兩種讀法，實際對話用量還會受模型、工具與後續讀取影響。[量測方法與原始數字](https://phenomenoner.github.io/Chatgpt-Codex-App-Plus/context-canvas/#measure)

## 安裝 Context Canvas

請準備 Codex CLI 和 Python 3.11 以上版本。從新的市集安裝可固定使用這個版本。

```powershell
codex plugin marketplace add phenomenoner/Chatgpt-Codex-App-Plus --ref context-canvas-codex-v0.8.0
codex plugin add context-canvas-codex@codex-app-plus
codex plugin list
```

開啟新對話，用 `/hooks` 檢查外掛。看到可信任的 Canvas 識別碼後，就能先在單一任務使用。**跨對話自動接續預設關閉**，需要逐一啟用專案。同名專案、複製的 README、子目錄和多筆候選都不會自動讀取歷史。

在已有地圖的對話中，讓代理執行這項操作即可。請把 `queue` 換成團隊看得懂的任務名稱。

> 為目前專案啟用 Context Canvas。使用目前掛鉤提供的識別碼，將這份任務地圖登錄為 `queue`，只接續未完成的工作與必要相依項目。列出接續狀態。

技術細節請看[啟用、暫停與解除](plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md#enable-a-project)和[外掛指南](plugins/context-canvas-codex/README.md)。專案檔案只需一個名稱。地圖與本機登錄留在個人資料區。存檔只能提供線索，執行前仍要核對現況和授權。

## 這個工具箱還有什麼？

這是社群維護的獨立專案。除了 Context Canvas，也提供選配的工程技能、設定範例與協作工具，可依工作需要個別安裝。

| Component | 解決什麼問題 | 發佈方式 |
|---|---|---|
| `context-canvas-codex` | 跨對話接續、按需展開、版本差異與反思紀錄 | 內含外掛、選配 |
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

### 掛鉤與舊版相容性

先確認新對話真的收到了 `SessionStart` 的識別碼。若 `/hooks` 已顯示可執行的外掛掛鉤，請只保留一組。只有主機無法使用外掛內建掛鉤時，才從儲存庫根目錄使用相容安裝器。

```powershell
python -I plugins/context-canvas-codex/scripts/install_context_canvas_hook.py install
python -I plugins/context-canvas-codex/scripts/install_context_canvas_hook.py check
```

使用 `/hooks` 檢查三項定義與信任狀態。`UserPromptSubmit` 只更新對話識別碼與可用狀態。`PostToolUse` 只有在明確指定工具並預約一次擷取後才會保存內容。沒有識別碼時，原本的工作仍可繼續。[啟用驗證與移除方式](docs/context-canvas-codex.md#install-and-prove-only-the-surface-you-use)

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
