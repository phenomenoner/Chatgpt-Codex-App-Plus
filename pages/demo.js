"use strict";

const example = document.getElementById("example");
const choices = document.querySelector(".steps");
const buttons = choices.querySelectorAll("button[data-scene]");
const fields = ["mode", "outcome", "detail", "known", "next", "head"];
const scenes = {
  resume: Object.fromEntries(fields.map(id => [id, document.getElementById(id).textContent])),
  branch: {
    mode: "canvas_open",
    outcome: "查寄送紀錄，另外開一項工作。",
    detail: "把查詢紀錄交給子任務。子任務可以記下自己的發現，完成後再把結果交回原任務審閱。",
    known: "寄送服務在線，仍需核對收件狀態。",
    next: "比對月報版本、寄送時間與收件回執。",
    head: "保留原來的判斷，審閱後再決定是否採用。"
  },
  transfer: {
    mode: "canvas_handoff",
    outcome: "交接前，先選好要查的事。",
    detail: "在本機預覽交接內容。可以採用、改寫或略過建議，只分享你檢查過的交接包。",
    known: "接手端在另一個空間建立獨立任務。",
    next: "請先確認本版月報有沒有送達。結果不明，請勿重送。",
    head: "保留原紀錄。新任務中的交接內容仍待查證。"
  }
};

for (const button of buttons) {
  button.addEventListener("click", () => {
    const scene = scenes[button.dataset.scene];
    for (const item of buttons) item.setAttribute("aria-pressed", String(item === button));
    for (const id of fields) document.getElementById(id).textContent = scene[id];
    if (matchMedia("(prefers-reduced-motion: no-preference)").matches && example.animate) {
      example.animate(
        [{ backgroundColor: "#efe0c7" }, { backgroundColor: "#fffcf6" }],
        { duration: 400, easing: "ease-out" }
      );
    }
  });
}
choices.hidden = false;

const copy = document.getElementById("copy");
const state = document.getElementById("copy-state");
const block = document.getElementById("command");
copy.hidden = false;
copy.addEventListener("click", async () => {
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
