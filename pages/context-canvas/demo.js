"use strict";

const scenes = {
  preview: {
    mode: "mode = preview",
    outcome: "讀到上一份地圖，還沒建立新地圖。",
    detail: "這個專案已啟用，只有一份符合的任務。代理先知道缺少舊版測試檔，可以從這一點繼續查。",
    blocker: "還缺少舊版的多語系輸入檔",
    next: "先驗證中斷後的游標位置",
    head: "對話 A 的原始地圖"
  },
  edit: {
    mode: "canvas_set_status",
    outcome: "補齊測試檔，第一次更新進度。",
    detail: "代理核對檔案來源並附上證據，將阻礙標為已解決。原始地圖通過版本核對後，更新寫進新地圖 B。原始地圖 A 保留。",
    blocker: "已解決，測試檔有來源與雜湊可查",
    next: "比較新舊版本匯入後的筆數",
    head: "對話 B 的後繼地圖"
  },
  reopen: {
    mode: "mode = preview",
    outcome: "下個對話從 B 開始。",
    detail: "代理一進來就知道測試檔已備妥，可以直接檢查兩版的匯入結果。只要還沒編輯，就不會多出一份新地圖。",
    blocker: "已解決，不必再找測試檔",
    next: "比較新舊版本匯入後的筆數",
    head: "仍然是對話 B 的地圖"
  }
};

const steps = document.querySelectorAll("[data-scene]");
for (const step of steps) {
  step.addEventListener("click", () => {
    for (const item of steps) item.setAttribute("aria-pressed", String(item === step));
    for (const [id, value] of Object.entries(scenes[step.dataset.scene])) {
      document.getElementById(id).textContent = value;
    }
  });
}

const copy = document.getElementById("copy");
const state = document.getElementById("copy-state");
if (navigator.clipboard && window.isSecureContext) {
  copy.hidden = false;
  copy.addEventListener("click", async () => {
    const block = document.getElementById("command");
    try {
      await navigator.clipboard.writeText(block.textContent);
      state.textContent = "已複製三行安裝指令";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(block);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      state.textContent = "已選取指令，請手動複製";
    }
  });
}
