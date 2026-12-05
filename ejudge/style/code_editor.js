/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

function codeEditorLanguage(name)
{
  name = name.toLowerCase().split(" - ")[0];
  if (/g\+\+|clang\+\+|c\+\+|cpp/.test(name)) return "cpp";
  if (/c#|csharp|mcs|mono|dotnet/.test(name)) return "csharp";
  if (/python|pypy|^py[0-9]/.test(name)) return "python";
  if (/javascript|node|^js$/.test(name)) return "javascript";
  if (/java/.test(name)) return "java";
  if (/pascal|fpc|delphi/.test(name)) return "pascal";
  if (/^go(?:lang|[0-9]|$)/.test(name)) return "go";
  if (/gcc|clang|^c(?:[0-9]|$)/.test(name)) return "c";
  if (/perl/.test(name)) return "perl";
  if (/php/.test(name)) return "php";
  if (/scheme/.test(name)) return "scheme";
  if (/basic/.test(name)) return "basic";
  if (/prolog/.test(name)) return "prolog";
  return "";
}

function initCodeEditors()
{
  document.querySelectorAll("textarea[data-ejudge-draft]").forEach(function(textarea) {
    if (textarea.name != "text_form" && textarea.name != "text_form_input") return;
    if (textarea.getAttribute("data-ejudge-editor")) return;
    textarea.setAttribute("data-ejudge-editor", "1");
    var source = textarea.name == "text_form";
    var language = textarea.form.elements.lang_id;
    var wrapper = document.createElement("div");
    wrapper.className = "ej-code-editor";
    textarea.parentNode.insertBefore(wrapper, textarea);
    var preview = document.createElement("pre");
    preview.setAttribute("aria-hidden", "true");
    var code = document.createElement("code");
    preview.appendChild(code);
    wrapper.appendChild(preview);
    wrapper.appendChild(textarea);
    textarea.spellcheck = false;
    textarea.setAttribute("autocapitalize", "off");
    textarea.setAttribute("autocomplete", "off");
    textarea.setAttribute("autocorrect", "off");
    textarea.wrap = "off";
    textarea.title = typeof codeEditorKeysMessage == "string" ? codeEditorKeysMessage : "Tab: indent; Shift+Tab: unindent; Escape, Tab: leave editor";
    var tabSize = 4, escapeTab = false, composing = false, timer = null;

    function syntax() {
      if (!source || !language) return "";
      var name = textarea.getAttribute("data-ejudge-language") || "";
      if (language.options && language.selectedIndex >= 0) name = language.options[language.selectedIndex].text;
      return codeEditorLanguage(name);
    }

    function syncScroll() {
      preview.scrollTop = textarea.scrollTop;
      preview.scrollLeft = textarea.scrollLeft;
    }

    function render() {
      var name = syntax();
      var grammar = typeof Prism == "object" && Prism.languages[name];
      // Very large pasted files remain editable without synchronous tokenizing.
      var highlight = grammar && textarea.value.length <= 100000;
      wrapper.classList.toggle("ej-code-highlight", !!highlight);
      if (highlight) {
        try {
          code.innerHTML = Prism.highlight(textarea.value + "\n", grammar, name);
        } catch (error) {
          wrapper.classList.remove("ej-code-highlight");
          code.textContent = "";
        }
      } else {
        code.textContent = "";
      }
      syncScroll();
    }

    function insert(text, start, end, selectionStart, selectionEnd) {
      textarea.setSelectionRange(start, end);
      // Native insertion keeps browser undo when supported. The textarea stays
      // the form value and the sole source of truth for drafts and submissions.
      var inserted = false;
      try { inserted = document.execCommand("insertText", false, text); } catch (error) {}
      if (!inserted) textarea.setRangeText(text, start, end, "end");
      if (selectionStart != null) textarea.setSelectionRange(selectionStart, selectionEnd);
      textarea.dispatchEvent(new Event("input", { bubbles: true }));
      render();
    }

    textarea.addEventListener("compositionstart", function() { composing = true; });
    textarea.addEventListener("compositionend", function() { composing = false; render(); });
    textarea.addEventListener("scroll", syncScroll);
    textarea.addEventListener("input", function() {
      clearTimeout(timer);
      timer = setTimeout(render, 40);
    });
    if (language) {
      language.addEventListener("input", function() { setTimeout(render, 0); });
      language.addEventListener("change", function() { setTimeout(render, 0); });
    }
    textarea.addEventListener("focus", render);
    window.addEventListener("pageshow", render);
    textarea.addEventListener("blur", function() { escapeTab = false; });
    textarea.addEventListener("keydown", function(event) {
      if (composing || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key == "Escape") { escapeTab = true; return; }
      if (event.key == "Tab" && escapeTab) { escapeTab = false; return; }
      escapeTab = false;
      var value = textarea.value, start = textarea.selectionStart, end = textarea.selectionEnd;
      var lineStart = start > 0 ? value.lastIndexOf("\n", start - 1) + 1 : 0;
      var indent = " ".repeat(tabSize);
      if (event.key == "Tab") {
        event.preventDefault();
        if (start == end && !event.shiftKey) {
          var column = value.slice(lineStart, start).replace(/\t/g, indent).length;
          insert(" ".repeat(tabSize - column % tabSize), start, end);
          return;
        }
        if (start == end) {
          var removed = (value.slice(lineStart).match(/^(?:\t| {1,4})/) || [""])[0].length;
          if (removed) insert("", lineStart, lineStart + removed,
                              Math.max(lineStart, start - removed), Math.max(lineStart, end - removed));
          return;
        }
        // A selection ending at the next line's start does not indent that line.
        var last = end > start && value[end - 1] == "\n" ? end - 1 : end;
        var lineEnd = value.indexOf("\n", last);
        if (lineEnd < 0) lineEnd = value.length;
        var lines = value.slice(lineStart, lineEnd).split("\n");
        var firstDelta = 0, totalDelta = 0;
        lines = lines.map(function(line, index) {
          var remove = event.shiftKey ? (line.match(/^(?:\t| {1,4})/) || [""])[0].length : 0;
          var delta = event.shiftKey ? -remove : tabSize;
          if (!index) firstDelta = delta;
          totalDelta += delta;
          return event.shiftKey ? line.slice(remove) : indent + line;
        });
        insert(lines.join("\n"), lineStart, lineEnd,
               Math.max(lineStart, start + firstDelta), Math.max(lineStart, end + totalDelta));
      } else if (event.key == "Enter" && !event.shiftKey) {
        var before = value.slice(lineStart, start);
        var spaces = (before.match(/^[ \t]*/) || [""])[0];
        var name = syntax();
        var opens = source && (/[{[(]\s*$/.test(before) || (name == "python" && /:\s*$/.test(before)));
        if (opens) spaces += indent;
        event.preventDefault();
        var text = "\n" + spaces;
        if (opens && /^[ \t]*[}\])]/.test(value.slice(end))) {
          var outer = (before.match(/^[ \t]*/) || [""])[0];
          insert(text + "\n" + outer, start, end, start + text.length, start + text.length);
        } else {
          insert(text, start, end);
        }
      }
    });
    render();
  });
}
