/* Copyright (C) 2026 Ejudge fork contributors. */
/* Modified by Artem Mirijanyan. */
/* Distributed under the GNU GPL, version 2 or any later version. */

"use strict";

(function () {
    var script = document.currentScript;
    var stylesheet = new URL("statement.css", script.src).href;
    var labels = script.dataset;

    function polygon_cases(text)
    {
        var lines = text.split("\n");
        if (lines[0] !== "\\multitest") return null;
        var parts = [{ id: null, text: "" }], current = parts[0], count = 0;
        for (var i = 1; i < lines.length; ++i) {
            var line = lines[i];
            if (line === "\\testcase") {
                if (current.id !== null && !current.text.trim()) return null;
                current = { id: String(++count), text: "" };
                parts.push(current);
            } else {
                if (/^\s*\\(multitest|testcase)\s*$/i.test(line)) return null;
                current.text += line + (i + 1 < lines.length ? "\n" : "");
            }
        }
        if (!count || !current.text.trim()) return null;
        return { parts: parts, count: count };
    }

    function copy_text(text, doc)
    {
        if (doc.defaultView.navigator.clipboard && doc.defaultView.isSecureContext) {
            return doc.defaultView.navigator.clipboard.writeText(text);
        }
        var field = doc.createElement("textarea");
        field.value = text;
        field.style.position = "fixed";
        field.style.left = "-10000px";
        doc.body.appendChild(field);
        field.select();
        var copied = doc.execCommand("copy");
        field.remove();
        return copied ? Promise.resolve() : Promise.reject(new Error("copy"));
    }

    function enhance(root)
    {
        if (root.dataset.ejStatementReady) return;
        root.dataset.ejStatementReady = "1";
        var doc = root.ownerDocument;
        doc.addEventListener("copy", function (event) {
            if (event.target.closest && event.target.closest("input, textarea, [contenteditable=true]")) return;
            var selection = doc.getSelection();
            if (!selection || !selection.rangeCount || !selection.getRangeAt(0).intersectsNode(root)) return;
            var allowed = Array.from(root.querySelectorAll(".ej-sample-data")).some(function (sample) {
                return selection && sample.contains(selection.anchorNode) && sample.contains(selection.focusNode);
            });
            if (!allowed) event.preventDefault();
        });

        var pairs = [];
        root.querySelectorAll(".ej-sample-pair").forEach(function (pair) {
            pairs.push(Array.from(pair.querySelectorAll("pre.ej-sample-data")));
        });
        root.querySelectorAll(".sample-test").forEach(function (examples) {
            var inputs = examples.querySelectorAll(".input pre");
            var outputs = examples.querySelectorAll(".output pre");
            inputs.forEach(function (input, index) {
                pairs.push(outputs[index] ? [input, outputs[index]] : [input]);
            });
        });
        pairs.forEach(function (pair) {
            var cases = new Map();
            var texts = pair.map(function (pre) {
                return pre.querySelector("br, div") ? pre.innerText : pre.textContent;
            });
            var parsed = texts.map(polygon_cases);
            if (parsed.length === 2 && parsed[0] && parsed[1] && parsed[0].count !== parsed[1].count) parsed = [null, null];
            pair.forEach(function (pre, index) {
                if (pre.dataset.ejSampleReady) return;
                pre.dataset.ejSampleReady = "1";
                pre.classList.add("ej-sample-data");
                var text = texts[index];
                if (parsed[index]) {
                    pre.textContent = "";
                    text = "";
                    parsed[index].parts.forEach(function (part) {
                        text += part.text;
                        if (part.id === null) pre.appendChild(doc.createTextNode(part.text));
                        else {
                            var span = doc.createElement("span");
                            span.dataset.ejCase = part.id;
                            span.textContent = part.text;
                            pre.appendChild(span);
                        }
                    });
                }
                var tools = doc.createElement("div");
                tools.className = "ej-sample-tools";
                var button = doc.createElement("button");
                button.type = "button";
                button.textContent = labels.copy;
                button.addEventListener("click", function () {
                    copy_text(text, doc).then(function () {
                        button.textContent = labels.copied;
                    }, function () {
                        button.textContent = labels.failed;
                    });
                });
                tools.appendChild(button);
                pre.before(tools);
                var nodes = pre.querySelectorAll("[data-ej-case]");
                if (nodes.length) {
                    nodes.forEach(function (node) {
                        var key = node.dataset.ejCase;
                        if (!key || key.length > 64) return;
                        if (!cases.has(key)) cases.set(key, []);
                        cases.get(key).push(node);
                    });
                } else {
                    var index = -1, previous = null;
                    pre.querySelectorAll(".test-example-line").forEach(function (node) {
                        var parity = node.classList.contains("test-example-line-even") ? "even" :
                            node.classList.contains("test-example-line-odd") ? "odd" : null;
                        if (!parity) return;
                        if (parity !== previous) ++index;
                        previous = parity;
                        var key = String(index);
                        if (!cases.has(key)) cases.set(key, []);
                        cases.get(key).push(node);
                    });
                }
            });
            var case_index = 0;
            cases.forEach(function (nodes) {
                var alternate = case_index++ % 2;
                nodes.forEach(function (node) {
                    node.classList.add("ej-sample-case");
                    node.classList.toggle("ej-sample-case-alternate", !!alternate);
                    node.tabIndex = 0;
                    function activate(value) {
                        nodes.forEach(function (other) { other.classList.toggle("ej-sample-case-active", value); });
                    }
                    node.addEventListener("mouseenter", function () { activate(true); });
                    node.addEventListener("mouseleave", function () { activate(false); });
                    node.addEventListener("focus", function () { activate(true); });
                    node.addEventListener("blur", function () { activate(false); });
                });
            });
        });
    }

    function statement_typography(frame, doc)
    {
        var probe = document.createElement("div");
        probe.className = "ej-problem-statement";
        probe.style.cssText = "position:absolute;left:-10000px;visibility:hidden;pointer-events:none";
        frame.parentElement.appendChild(probe);
        var properties = ["font-family", "font-size", "font-weight", "font-style", "line-height",
            "letter-spacing", "word-spacing", "text-align", "text-indent", "text-transform", "color",
            "margin-top", "margin-right", "margin-bottom", "margin-left",
            "padding-top", "padding-right", "padding-bottom", "padding-left"];
        var rules = "";
        Array.from(document.styleSheets).forEach(function (sheet) {
            var entries;
            try { entries = sheet.cssRules; } catch (error) { return; }
            Array.from(entries).forEach(function (rule) {
                if (rule.type !== CSSRule.FONT_FACE_RULE) return;
                rules += rule.cssText.replace(/url\(\s*(['"]?)([^'"\)]*?)\1\s*\)/g, function (match, quote, url) {
                    return "url(" + JSON.stringify(new URL(url, sheet.href || document.baseURI).href) + ")";
                }) + "\n";
            });
        });
        function reference(tag, selector) {
            var element = document.createElement(tag);
            if (tag === "pre") element.className = "ej-sample-data";
            element.textContent = "Aa";
            probe.appendChild(element);
            var computed = getComputedStyle(element);
            var declarations = properties.map(function (property) {
                return property + ":" + computed.getPropertyValue(property) + " !important";
            });
            if (tag === "pre") {
                ["border-top", "border-right", "border-bottom", "border-left", "border-radius", "white-space"].forEach(function (property) {
                    declarations.push(property + ":" + computed.getPropertyValue(property) + " !important");
                });
            }
            rules += selector + "{" + declarations.join(";") + "}\n";
            element.remove();
        }
        reference("div", "body.ej-problem-statement");
        ["p", "ul", "ol", "li", "h1", "h2", "h3", "h4", "pre", "code", "tt", "blockquote"].forEach(function (tag) {
            reference(tag, "body.ej-problem-statement " + tag);
        });
        reference("h3", "body.ej-problem-statement .section-title,body.ej-problem-statement .header .title,body.ej-problem-statement .problem-statement>h2:first-child");
        reference("h4", "body.ej-problem-statement .sample-test .input>.title,body.ej-problem-statement .sample-test .output>.title");
        rules += "body.ej-problem-statement{margin:0!important;padding:0!important;background:transparent!important}";
        rules += "body.ej-problem-statement .problem-statement,body.ej-problem-statement .sample-test,body.ej-problem-statement .sample-test>.input,body.ej-problem-statement .sample-test>.output,body.ej-problem-statement .header,body.ej-problem-statement .section{font:inherit!important;margin:0!important;padding:0!important;border:0!important;width:auto!important;max-width:100%!important;text-align:inherit!important}";
        probe.remove();
        var styles = doc.createElement("style");
        styles.textContent = rules;
        doc.head.appendChild(styles);
    }

    function fit_frame(frame)
    {
        var doc;
        try { doc = frame.contentDocument; } catch (error) { return; }
        if (!doc || !doc.body) return;
        if (frame.ejStatementCleanup) frame.ejStatementCleanup();
        var link = doc.createElement("link");
        link.rel = "stylesheet";
        link.href = stylesheet;
        doc.head.appendChild(link);
        doc.body.classList.add("ej-problem-statement");
        doc.body.style.margin = "0";
        doc.body.style.height = "auto";
        doc.body.style.minHeight = "0";
        doc.body.style.backgroundColor = "transparent";
        statement_typography(frame, doc);
        frame.style.width = "100%";
        frame.setAttribute("scrolling", "no");
        enhance(doc.body);
        var scheduled = false;
        function resize() {
            if (scheduled) return;
            scheduled = true;
            requestAnimationFrame(function () {
                scheduled = false;
                var height = Math.ceil(Math.max(doc.body.scrollHeight, doc.body.getBoundingClientRect().height)) + 2;
                if (height > 0) frame.style.height = height + "px";
            });
        }
        var observer = new ResizeObserver(resize);
        observer.observe(doc.body);
        doc.addEventListener("load", resize, true);
        link.addEventListener("load", resize);
        if (doc.fonts) doc.fonts.ready.then(resize);
        frame.ejStatementCleanup = function () {
            observer.disconnect();
            doc.removeEventListener("load", resize, true);
        };
        resize();
    }

    document.querySelectorAll(".ej-problem-statement").forEach(function (root) {
        enhance(root);
        root.querySelectorAll("#polygon_iframe iframe").forEach(function (frame) {
            frame.addEventListener("load", function () { fit_frame(frame); });
            if (frame.contentDocument && frame.contentDocument.readyState === "complete") fit_frame(frame);
        });
    });
})();
