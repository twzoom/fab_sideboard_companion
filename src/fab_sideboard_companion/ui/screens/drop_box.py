"""The Import Deck page's drop box: a small inline component (#126).

Streamlit's uploader takes files only, so the box has its own HTML and script:
drop, "Choose file" or Ctrl+V. It only reads what it is given and sends it as
plain data (``ui/import_box.received`` checks it); it never draws a file name or
a pasted line, and loads nothing from the network. AppTest can't drive it:
``mount`` and ``added`` are the test seams (or seed ``state.IMPORT_ITEMS``);
check a change of the script in a browser.
"""

from typing import TYPE_CHECKING

import streamlit as st
from streamlit.components import v2

from fab_sideboard_companion.ui import services

if TYPE_CHECKING:
    from collections.abc import Callable

KEY = "import_box"
"""The component's widget key (its element gets the class ``st-key-import_box``)."""

_HTML = """
<div class="drop-box">
  <div class="drop-title"></div>
  <button type="button">Choose file</button>
  <div class="drop-hint">Fabrary's "Copy card list" text and/or its decklist
  registration pdf ("Print registration sheet"). Up to one of each, 2 MB per file.</div>
  <input type="file" multiple accept=".pdf,.txt" hidden>
</div>
"""

_CSS = """
.drop-box {
  display: flex; flex-direction: column; align-items: center; gap: 0.75rem;
  padding: 2rem 1rem; text-align: center;
  border: 2px dashed var(--st-border-color, #b8bac2);
  border-radius: var(--st-base-radius, 0.5rem);
  background: var(--st-secondary-background-color);
  color: var(--st-text-color); font-family: var(--st-font);
}
.drop-box.filled { padding: 1rem; }
.drop-box.filled .drop-hint { display: none; }
.drop-box.over { border-color: var(--st-primary-color); }
.drop-title { font-weight: 600; }
.drop-hint { font-size: 0.875rem; opacity: 0.7; }
button {
  font: inherit; color: inherit; cursor: pointer;
  padding: 0.25rem 0.875rem; min-height: 2.5rem;
  border: 1px solid var(--st-border-color, #b8bac2);
  border-radius: var(--st-button-radius, 0.5rem);
  background: var(--st-background-color);
}
button:hover, button:focus-visible {
  border-color: var(--st-primary-color); color: var(--st-primary-color);
}
"""

_JS = r"""
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const zone = parentElement.querySelector(".drop-box");
  const input = parentElement.querySelector("input");
  parentElement.querySelector(".drop-title").textContent = data.filled
    ? "Drop or paste to add or replace"
    : "Drop a PDF or txt file here, or paste with Ctrl+V";
  zone.classList.toggle("filled", data.filled);

  const read = (file) => new Promise((resolve) => {
    const entry = { name: file.name, size: file.size, data: null };
    if (file.size > data.max) {
      resolve(entry);
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result);
      const comma = url.indexOf(",");
      resolve({ ...entry, data: comma < 0 ? "" : url.slice(comma + 1) });
    };
    reader.onerror = () => resolve(entry);
    reader.readAsDataURL(file);
  });
  const send = (entries) => {
    if (entries.length) setTriggerValue("added", entries);
  };
  const sendFiles = async (files) => send(await Promise.all(files.map(read)));

  parentElement.querySelector("button").onclick = () => input.click();
  input.onchange = () => {
    const files = [...input.files];
    input.value = "";
    sendFiles(files);
  };
  zone.ondragover = (event) => {
    event.preventDefault();
    zone.classList.add("over");
  };
  zone.ondragleave = (event) => {
    if (!zone.contains(event.relatedTarget)) zone.classList.remove("over");
  };
  zone.ondrop = (event) => {
    event.preventDefault();
    zone.classList.remove("over");
    sendFiles([...event.dataTransfer.files]);
  };

  // A file dropped beside the box must not make the browser leave the app.
  const guard = (event) => {
    if (event.dataTransfer?.types.includes("Files")) event.preventDefault();
  };
  const paste = (event) => {
    const target = event.composedPath()[0];
    // A focused switch, radio or checkbox takes no text: pasting still works.
    const typing = "textarea, [contenteditable]:not([contenteditable=false]), " +
      "input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=button])";
    if (target instanceof Element && target.closest(typing)) return;
    const clipboard = event.clipboardData;
    if (!clipboard) return;
    const files = [...clipboard.files];
    // Office programs put a picture beside copied text: only take usable files.
    if (files.some((file) => /\.(pdf|txt)$/i.test(file.name))) {
      event.preventDefault();
      sendFiles(files);
      return;
    }
    const text = clipboard.getData("text/plain");
    if (!text) return;
    event.preventDefault();
    const size = new TextEncoder().encode(text).length;
    send([{ text: size > data.max ? null : text, size }]);
  };

  parentElement.dropBoxOff?.();
  document.addEventListener("dragover", guard);
  document.addEventListener("drop", guard);
  document.addEventListener("paste", paste);
  const off = () => {
    document.removeEventListener("dragover", guard);
    document.removeEventListener("drop", guard);
    document.removeEventListener("paste", paste);
  };
  parentElement.dropBoxOff = off;
  return off;
}
"""

_BOX = v2.component("fab_import_box", html=_HTML, css=_CSS, js=_JS)


def mount(*, filled: bool, on_added: Callable[[], None]) -> None:
    """Draw the box; ``on_added`` runs after each drop, pick or paste.

    ``filled`` says the box already holds something (a smaller zone).
    """
    _BOX(
        key=KEY,
        data={"max": services.MAX_UPLOAD_BYTES, "filled": filled},
        on_added_change=on_added,
    )


def added() -> object:
    """Return what the last drop, pick or paste sent (only in ``on_added``)."""
    return getattr(st.session_state.get(KEY), "added", None)
