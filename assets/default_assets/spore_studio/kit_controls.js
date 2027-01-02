/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Controls in the editor for settings of kit blocks that a plain box can't do well: the
 * Slideshow's list of slides. editor.js uses them for a schema entry with that `control`.
 *
 * A control gets (entry, current, onChange, deps) and returns an element.
 * deps: {imagePicker(value, onChange), redraw()}; redraw draws the canvas again.
 */
(function (root) {
    if (!root || root.SporeKitControls) { return; }

    function node(tag, cls, text) {
        var n = document.createElement(tag);
        if (cls) { n.className = cls; }
        if (text != null) { n.textContent = text; }
        return n;
    }

    function cell(label, control, cls) {
        var box = node("label", "ss-hc-table__cell" + (cls ? " ss-hc-table__cell--" + cls : ""));
        box.appendChild(node("span", "", label));
        box.appendChild(control);
        return box;
    }

    /* ----- Slides: one card per slide ----- */

    function slides(entry, current, onChange, deps) {
        var S = root.SporeKit.slides, wrap = node("div", "ss-hc-table ss-slides");
        var list = S.parse(current == null ? entry.default : current);
        wrap.setAttribute("role", "group");
        wrap.setAttribute("aria-label", entry.label);

        /* The canvas shows the slide that is being worked on. */
        function look(i, draw) {
            var value = S.stringify(list);
            if (draw && S.focus && S.focus.index === i && S.focus.value === value) { return; }
            S.focus = { value: value, index: i };
            if (draw && deps.redraw) { deps.redraw(); }
        }
        function save(i) { look(i); onChange(S.stringify(list)); }

        /* After a button: the cards again, with the keyboard where it was. */
        function change(i, button) {
            save(i);
            draw();
            var card = wrap.querySelectorAll(".ss-slides__card")[i], to = card && card.querySelector('[data-do="' + button + '"]');
            if (to && to.disabled) { to = card.querySelector("button:not([disabled])"); }
            if (!to) { to = card ? card.querySelector("textarea") : wrap.querySelector(".ss-slides__add"); }
            if (to) { to.focus(); }
        }

        function draw() {
            wrap.textContent = "";
            if (!list.length) { wrap.appendChild(node("p", "ss-hc-note", "No slides yet. The block stays hidden until you add one.")); }
            list.forEach(function (slide, i) {
                var card = node("div", "ss-hc-mod ss-slides__card"), head = node("div", "ss-hc-mod__head"), name = "slide " + (i + 1);
                card.setAttribute("role", "group");
                card.setAttribute("aria-label", "Slide " + (i + 1));
                head.appendChild(node("span", "ss-hc-mod__name", "Slide " + (i + 1)));
                function button(what, text, label, run, off) {
                    var b = node("button", "ss-btn ss-btn--ghost ss-hc-mod__btn", text);
                    b.type = "button";
                    b.title = label;
                    b.setAttribute("aria-label", label + ": " + name);
                    b.setAttribute("data-do", what);
                    b.disabled = !!off;
                    b.addEventListener("click", run);
                    head.appendChild(b);
                }
                button("up", "↑", "Move up", function () { list.splice(i - 1, 0, list.splice(i, 1)[0]); change(i - 1, "up"); }, i === 0);
                button("down", "↓", "Move down", function () { list.splice(i + 1, 0, list.splice(i, 1)[0]); change(i + 1, "down"); }, i === list.length - 1);
                button("copy", "⧉", "Duplicate", function () { list.splice(i + 1, 0, Object.assign({}, slide)); change(i + 1, "copy"); }, list.length >= S.MAX);
                button("remove", "✕", "Remove", function () { list.splice(i, 1); change(Math.min(i, list.length - 1), "remove"); });
                card.appendChild(head);

                var text = node("textarea");
                text.rows = 2;
                text.value = slide.text;
                text.placeholder = "Text, or leave it empty for only a picture";
                text.addEventListener("change", function () { slide.text = text.value; save(i); });
                card.appendChild(cell("Text", text));
                var picture = deps.imagePicker(slide.picture, function (v) { slide.picture = v || ""; save(i); });
                picture.querySelectorAll("select, input").forEach(function (c) { c.setAttribute("aria-label", "Picture of " + name + (c.tagName === "INPUT" ? ", web address" : "")); });
                picture.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-label", b.getAttribute("aria-label") + ": " + name); });
                var pic = node("div", "ss-hc-table__cell");     /* two fields in one: not a label */
                pic.appendChild(node("span", "", "Picture"));
                pic.appendChild(picture);
                card.appendChild(pic);
                var secs = node("input");
                secs.type = "number";
                secs.min = 1;
                secs.max = 3600;
                secs.placeholder = "Same as the others";
                secs.value = slide.seconds;
                secs.addEventListener("change", function () {
                    var n = Number(secs.value);
                    slide.seconds = secs.value === "" || !(n > 0) ? "" : String(Math.min(3600, Math.max(1, n)));
                    secs.value = slide.seconds;
                    save(i);
                });
                card.appendChild(cell("Seconds", secs));
                card.addEventListener("focusin", function () { look(i, true); });
                wrap.appendChild(card);
            });
            if (list.length < S.MAX) {
                var add = node("button", "ss-btn ss-btn--ghost ss-slides__add", "+ Add a slide");
                add.type = "button";
                /* An empty slide shows nothing; it is kept so the card stays. */
                add.addEventListener("click", function () { list.push({ seconds: "", picture: "", text: "" }); change(list.length - 1, "none"); });
                wrap.appendChild(add);
            }
        }
        draw();
        return wrap;
    }

    root.SporeKitControls = { CONTROLS: { slides: slides } };
})(typeof window !== "undefined" ? window : null);
