// Safe offline DOM-based Markdown renderer (zero unsafe innerHTML) and line diff viewer.

function appendInlineFormatted(parent, text) {
  const pattern = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g;
  let lastIndex = 0;
  let match;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parent.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      const el = document.createElement("strong");
      el.textContent = token.slice(2, -2);
      parent.appendChild(el);
    } else if (token.startsWith("*") && token.endsWith("*")) {
      const el = document.createElement("em");
      el.textContent = token.slice(1, -1);
      parent.appendChild(el);
    } else if (token.startsWith("`") && token.endsWith("`")) {
      const el = document.createElement("code");
      el.textContent = token.slice(1, -1);
      parent.appendChild(el);
    }
    lastIndex = pattern.lastIndex;
  }
  if (lastIndex < text.length) {
    parent.appendChild(document.createTextNode(text.slice(lastIndex)));
  }
}

export function renderMarkdownSafe(container, rawText) {
  const frag = document.createDocumentFragment();
  const text = (rawText || "").replace(/\r\n/g, "\n").trim();

  if (!text) {
    const empty = document.createElement("p");
    empty.className = "meta-text";
    empty.textContent = "Chương này chưa có nội dung. Hãy chuyển sang 'Chỉnh sửa' hoặc 'Viết theo cảnh'.";
    frag.appendChild(empty);
    container.replaceChildren(frag);
    return;
  }

  const lines = text.split("\n");
  let listEl = null;

  const flushList = () => {
    if (listEl) {
      frag.appendChild(listEl);
      listEl = null;
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      flushList();
      continue;
    }

    if (/^---+$|^\*\*\*+$/.test(line)) {
      flushList();
      frag.appendChild(document.createElement("hr"));
      continue;
    }

    const headingMatch = line.match(/^(#{1,3})\s+(.*)$/);
    if (headingMatch) {
      flushList();
      const level = headingMatch[1].length;
      const h = document.createElement(`h${level}`);
      appendInlineFormatted(h, headingMatch[2]);
      frag.appendChild(h);
      continue;
    }

    if (line.startsWith("> ")) {
      flushList();
      const bq = document.createElement("blockquote");
      appendInlineFormatted(bq, line.slice(2));
      frag.appendChild(bq);
      continue;
    }

    if (/^[-*]\s+/.test(line)) {
      if (!listEl) {
        listEl = document.createElement("ul");
      }
      const li = document.createElement("li");
      appendInlineFormatted(li, line.slice(2));
      listEl.appendChild(li);
      continue;
    }

    flushList();
    const p = document.createElement("p");
    appendInlineFormatted(p, line);
    frag.appendChild(p);
  }
  flushList();
  container.replaceChildren(frag);
}

export function renderLineDiff(container, oldText, newText) {
  const oldLines = (oldText || "").replace(/\r\n/g, "\n").split("\n");
  const newLines = (newText || "").replace(/\r\n/g, "\n").split("\n");
  const maxLen = Math.max(oldLines.length, newLines.length);
  const frag = document.createDocumentFragment();

  for (let i = 0; i < maxLen; i++) {
    const a = oldLines[i];
    const b = newLines[i];
    if (a === b) {
      if (a !== undefined) {
        const div = document.createElement("div");
        div.className = "diff-line";
        div.textContent = `  ${a}`;
        frag.appendChild(div);
      }
    } else {
      if (a !== undefined) {
        const del = document.createElement("div");
        del.className = "diff-line diff-del";
        del.textContent = `- ${a}`;
        frag.appendChild(del);
      }
      if (b !== undefined) {
        const add = document.createElement("div");
        add.className = "diff-line diff-add";
        add.textContent = `+ ${b}`;
        frag.appendChild(add);
      }
    }
  }
  container.replaceChildren(frag);
}
