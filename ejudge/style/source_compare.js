/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

function compareSourceLines(left, right)
{
  var maximum = Math.min(left.length + right.length, 512);
  if (left.length + right.length > 20000) return null;
  var offset = maximum + 1;
  var frontier = new Int32Array(2 * maximum + 3);
  frontier.fill(-1);
  frontier[offset + 1] = 0;
  var trace = [];
  var steps = 0;
  for (var distance = 0; distance <= maximum; ++distance) {
    trace.push(frontier.slice());
    for (var diagonal = -distance; diagonal <= distance; diagonal += 2) {
      if (++steps > 2000000) return null;
      var x;
      if (diagonal == -distance || (diagonal != distance && frontier[offset + diagonal - 1] < frontier[offset + diagonal + 1])) {
        x = frontier[offset + diagonal + 1];
      } else {
        x = frontier[offset + diagonal - 1] + 1;
      }
      var y = x - diagonal;
      while (x < left.length && y < right.length && left[x] === right[y]) {
        ++x;
        ++y;
        if (++steps > 2000000) return null;
      }
      frontier[offset + diagonal] = x;
      if (x != left.length || y != right.length) continue;
      var result = [];
      for (var depth = distance; depth >= 0; --depth) {
        var previous = trace[depth];
        var k = x - y;
        var previousK = k == -depth || (k != depth && previous[offset + k - 1] < previous[offset + k + 1]) ? k + 1 : k - 1;
        var previousX = previous[offset + previousK];
        var previousY = previousX - previousK;
        while (x > previousX && y > previousY) {
          result.push({ type: "equal", left: --x, right: --y });
        }
        if (!depth) break;
        if (x == previousX) result.push({ type: "added", right: --y });
        else result.push({ type: "deleted", left: --x });
      }
      return result.reverse();
    }
  }
  return null;
}

function compareHighlightLines(text, language)
{
  var lines = [document.createDocumentFragment()];
  var grammar = window.Prism && Prism.languages[language];
  var tokens = grammar ? Prism.tokenize(text, grammar) : [text];
  function append(token, classes)
  {
    if (typeof token == "string") {
      token.split("\n").forEach(function(part, index) {
        if (index) lines.push(document.createDocumentFragment());
        var span = document.createElement("span");
        span.className = classes.join(" ");
        span.textContent = part;
        lines[lines.length - 1].appendChild(span);
      });
    } else if (Array.isArray(token)) {
      token.forEach(function(child) { append(child, classes); });
    } else {
      append(token.content, classes.concat(["token", token.type]).concat(token.alias || []));
    }
  }
  append(tokens, []);
  return lines;
}

function initSourceComparison()
{
  var form = document.getElementById("ej-source-compare");
  if (!form) return;
  var button = form.querySelector("button");
  var message = document.getElementById("ej-compare-message");
  var result = document.getElementById("ej-compare-result");
  var dialog = document.getElementById("ej-compare-dialog");
  var labels = document.getElementById("ej-compare-status-labels");
  var abort = null;
  button.disabled = false;
  dialog.querySelector("form").addEventListener("submit", function(event) {
    event.preventDefault();
    if (typeof dialog.close == "function") dialog.close();
    else dialog.removeAttribute("open");
  });
  if (!document.querySelector('meta[name="viewport"]')) {
    var viewport = document.createElement("meta");
    viewport.name = "viewport";
    viewport.content = "width=device-width, initial-scale=1";
    document.head.appendChild(viewport);
  }

  async function loadSource(run, signal)
  {
    var sourceUrl = new URL(form.dataset.sourceUrl, location.href);
    sourceUrl.searchParams.set("run_id", run);
    var response = await fetch(sourceUrl, { credentials: "same-origin", cache: "no-store", redirect: "error", signal: signal });
    if (!response.ok) throw new Error("Source unavailable");
    var reader = response.body.getReader();
    var chunks = [];
    var total = 0;
    while (true) {
      var chunk = await reader.read();
      if (chunk.done) break;
      total += chunk.value.length;
      if (total > 2097152) {
        await reader.cancel();
        throw new RangeError("Source page too large");
      }
      chunks.push(chunk.value);
    }
    var bytes = new Uint8Array(total);
    var position = 0;
    chunks.forEach(function(chunk) { bytes.set(chunk, position); position += chunk.length; });
    var charset = (response.headers.get("Content-Type") || "").match(/charset\s*=\s*["']?([a-z0-9_-]+)/i);
    var page = new DOMParser().parseFromString(new TextDecoder(charset ? charset[1] : "utf-8").decode(bytes), "text/html");
    var source = page.getElementById("ej-run-source");
    if (!source || source.dataset.runId !== run || source.dataset.vcs !== "0"
        || source.dataset.userId !== form.dataset.userId
        || source.dataset.contestId !== form.dataset.contestId) throw new Error("Source unavailable");
    var text = source.querySelector("code").textContent.replace(/\r\n?/g, "\n");
    if (text.length > 200000) throw new RangeError("Source too large");
    var language = source.className.match(/\blanguage-([a-z0-9-]+)\b/);
    var statusUrl = new URL(form.dataset.statusUrl, location.href);
    statusUrl.searchParams.set("run_id", run);
    var statusResponse = await fetch(statusUrl, { credentials: "same-origin", cache: "no-store", redirect: "error", signal: signal });
    if (!statusResponse.ok) throw new Error("Run status unavailable");
    var status = await statusResponse.json();
    if (!status.ok || !status.result || !status.result.run || status.result.run.run_id !== Number(run)) throw new Error("Run status unavailable");
    var label = labels.querySelector('option[value="' + status.result.run.status + '"]');
    return { run: run, text: text, lines: text.split("\n"), language: language ? language[1] : "unknown", status: label ? label.textContent : "?" };
  }

  function render(left, right, edits)
  {
    var table = document.createElement("table");
    table.className = "ej-compare-table";
    var header = table.createTHead().insertRow();
    [left, right].forEach(function(source) {
      var cell = document.createElement("th");
      var link = document.createElement("a");
      var url = new URL(form.dataset.sourceUrl, location.href);
      url.searchParams.set("run_id", source.run);
      link.href = url.href;
      link.textContent = "#" + source.run + " — " + source.status;
      cell.appendChild(link);
      header.appendChild(cell);
    });
    var body = table.createTBody();
    var highlighted = [compareHighlightLines(left.text, left.language), compareHighlightLines(right.text, right.language)];
    function row(first, second, kind)
    {
      var element = body.insertRow();
      element.className = "ej-compare-" + kind;
      [first, second].forEach(function(index, side) {
        var cell = element.insertCell();
        if (index == null) return;
        var number = document.createElement("span");
        number.className = "ej-compare-number";
        number.textContent = index + 1;
        cell.appendChild(number);
        var code = document.createElement("code");
        code.className = "language-" + (side ? right : left).language;
        code.appendChild(highlighted[side][index]);
        cell.appendChild(code);
      });
    }
    for (var i = 0; i < edits.length;) {
      if (edits[i].type == "equal") {
        row(edits[i].left, edits[i].right, "equal");
        ++i;
      } else {
        var deleted = [], added = [];
        while (i < edits.length && edits[i].type != "equal") {
          if (edits[i].type == "deleted") deleted.push(edits[i].left);
          else added.push(edits[i].right);
          ++i;
        }
        for (var j = 0; j < Math.max(deleted.length, added.length); ++j)
          row(deleted[j], added[j], j < deleted.length && j < added.length ? "changed" : (j < deleted.length ? "deleted" : "added"));
      }
    }
    result.appendChild(table);
  }

  form.addEventListener("submit", async function(event) {
    event.preventDefault();
    if (abort) abort.abort();
    abort = new AbortController();
    var controller = abort;
    var timeout = window.setTimeout(function() { controller.abort(); }, 30000);
    result.replaceChildren();
    message.textContent = form.dataset.loading;
    button.disabled = true;
    try {
      var ids = [form.elements.first_run.value, form.elements.second_run.value];
      if (ids.some(function(id) { return !/^(0|[1-9][0-9]*)$/.test(id) || !Number.isSafeInteger(Number(id)); })) throw new Error("Invalid run ID");
      var sources = await Promise.all(ids.map(function(id) { return loadSource(id, controller.signal); }));
      if (controller.signal.aborted) throw new Error("Aborted");
      var edits = compareSourceLines(sources[0].lines, sources[1].lines);
      if (!edits) throw new RangeError("Alignment limit exceeded");
      render(sources[0], sources[1], edits);
      if (typeof dialog.showModal == "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      message.textContent = "";
    } catch (error) {
      if (abort === controller) message.textContent = error instanceof RangeError ? form.dataset.limit : form.dataset.error;
    } finally {
      window.clearTimeout(timeout);
      if (abort === controller) button.disabled = false;
    }
  });
  window.addEventListener("pagehide", function() { if (abort) abort.abort(); });
}

initSourceComparison();
