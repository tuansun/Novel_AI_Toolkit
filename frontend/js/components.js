// Reusable UI helpers: toast notifications, native dialog fallbacks, download helper.

export function showToast(message, kind = "info") {
  const host = document.getElementById("toast-container");
  if (!host) return;
  const el = document.createElement("div");
  el.className = `toast ${kind === "error" ? "is-error" : kind === "ok" ? "is-ok" : ""}`;
  el.textContent = message;
  host.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, kind === "error" ? 4800 : 3000);
}

export function openDialog(id) {
  const dlg = document.getElementById(id);
  if (dlg && typeof dlg.showModal === "function" && !dlg.open) {
    dlg.showModal();
  }
}

export function closeDialog(id) {
  const dlg = document.getElementById(id);
  if (dlg && dlg.open) {
    dlg.close();
  }
}

export function setupDialogs() {
  for (const dlg of document.querySelectorAll("dialog")) {
    // Reset returnValue on close so stale button values never leak across Esc dismissals
    dlg.addEventListener("close", () => {
      dlg.returnValue = "";
    });
  }

  for (const btn of document.querySelectorAll("[data-close-dialog]")) {
    btn.addEventListener("click", () => closeDialog(btn.dataset.closeDialog));
  }

  // Light-dismiss fallback for browsers without native dialog closedby (e.g. Safari)
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e, dialog) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => {
        pressedOutside = outside(e, dialog);
      });
      dialog.addEventListener("pointerup", (e) => {
        if (pressedOutside && outside(e, dialog)) dialog.close();
      });
    }
  }
}

export function downloadTextFile(filename, content) {
  const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function countWords(text) {
  const clean = (text || "").trim();
  if (!clean) return 0;
  return clean.split(/\s+/).length;
}

export function makeEl(tag, className = "", text = "") {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== "") el.textContent = text;
  return el;
}
