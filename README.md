<!-- context-canvas:context-canvas -->
# Context Canvas for Codex

[繁體中文](README.md) · [English](README.en.md) · [互動示範](https://phenomenoner.github.io/context-canvas/#handoff) · [安裝](#安裝) · [版本說明](https://github.com/phenomenoner/context-canvas/releases/latest)

**換個對話，接著做。** Context Canvas 是 Codex 的本機任務外掛。用一句目標開始，記下進度、證據和下一步。下次回來，可以找回原來的任務，另開一條支線，或只把審閱過的內容交給別人。

[![一條紅線從完整工作紀錄連到一張交接卡](https://github.com/phenomenoner/context-canvas/releases/download/context-canvas-codex-v0.8.0/context-canvas-handoff.png)](https://phenomenoner.github.io/context-canvas/)

## 你可以這樣用

> 用 Context Canvas 記下這次月報的兩個目標。報告要完成，也要確認送達。現在只知道寄送服務在線，下一步先查這版報告的回執，結果不明時不要重送。

換個對話，再說「找出月報送達的任務，先告訴我上次確認到哪裡」。同一個專案可以有多個任務。代理應先核對目標、進度與證據，再決定怎麼接。

| 想做的事 | Codex 怎麼接 |
| --- | --- |
| 接著做原來的事 | 用 `canvas_focus` 指定任務 ID，或用目標中的文字查候選。寫入時會核對 `rev`。 |
| 同一個專案換題目 | 用 `canvas_open` 開另一項任務。原任務的停點保留。 |
| 分頭查證 | 子任務獨立記錄發現。用 `canvas_submit` 提案，由父任務用 `canvas_review` 逐項採用。 |
| 在不同環境交接 | 用 `canvas_handoff` 預覽。可採用、改寫或略過建議，只傳遞審閱過的 `packet`。接收端另建任務，匯入內容仍待查證。 |

0.11.0 會在交接預覽中提示可能漏掉的查證。例如服務在線，還不足以證明報告送達。這項建議留在本機，採用後才會透過你選擇的 `next_step` 進入交接包。[試試三種接法](https://phenomenoner.github.io/context-canvas/#handoff)

## 安裝

請使用支援外掛和 MCP 的 Codex CLI，以及含 `sqlite3` 的 Python 3.11 以上版本。第一次加入市集時，在終端機執行下列指令。

```powershell
codex plugin marketplace add phenomenoner/context-canvas --ref main
codex plugin add context-canvas-codex@codex-app-plus
codex plugin list
```

開啟新對話，確認代理可以使用 `canvas_open`。普通任務不需要啟用掛鉤，也不必先登錄專案。

**已經裝過嗎？** GitHub 倉庫改名後，市集仍叫 `codex-app-plus`，安裝識別碼維持 `context-canvas-codex@codex-app-plus`。先用 `codex plugin list` 檢查現有來源，避免重複註冊。使用本機 Git 工作目錄的人可以保留原來的資料夾，只更新該工作目錄的 Git 遠端連結。[更新與檢查方式](docs/architecture.md#existing-installations)

## 本機保存與分享

- 預設將任務保存在本機 SQLite。同一個本機空間的不同程序能讀取同一筆任務。`temporary=true` 的任務只活在目前的 MCP 程序。
- 搜尋依任務目標的連續文字比對。同一目錄或更新時間不足以決定要接哪一筆。若結果有歧義，請先選定任務。
- 關鍵進度可用 `watch` 和 `goal_check` 追蹤。查到的證據只適用於實際驗證的範圍。
- 分享前檢查目標、摘要、下一步及限制。輸入模型的文字可能交給你選用的模型服務。舊紀錄無法授權查閱原始證據或重新執行操作。
- 想在傳統地圖中自動預覽過去的工作，可另外[審閱掛鉤並登錄專案](plugins/context-canvas-codex/docs/AGENT_PROTOCOL.md#enable-a-project)。這是每個專案自行選用的設定。

## 延伸閱讀

[任務與協作](plugins/context-canvas-codex/docs/TASKS.md) · [外掛指南](plugins/context-canvas-codex/README.md) · [技術說明](docs/context-canvas-codex.md) · [量測方法與範圍](https://phenomenoner.github.io/context-canvas/#measure) · [隱私與安全](plugins/context-canvas-codex/SECURITY.md) · [參與開發](CONTRIBUTING.md)

獨立社群專案，由 [phenomenoner](https://github.com/phenomenoner) 維護。採 [MIT 授權](LICENSE)。[設計出處](NOTICE.md)
