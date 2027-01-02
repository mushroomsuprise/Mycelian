/*
 * Spore Studio: copy, cut and paste.
 *
 * Three things can be copied, each in its own place so one doesn't push out the other: blocks
 * (with everything inside them), the style of a block, and a rule. They are kept in the browser's
 * storage and in memory, so they are still there after opening another template or a reload.
 *
 * In another template the pictures, sounds and fonts come along (modules/spore_studio/
 * paste_media.py copies the files). What belongs to the first template (its counters, Stream Deck
 * keys, settings and other blocks) can't, and the notice after pasting says what is missing.
 *
 * editor.js loads this first and lends it what it needs through bind().
 */
(function () {
    "use strict";

    var H = null;              /* what editor.js lends, see bindBlockClipboard() there */
    var A = window.SporeArrange;
    var M = window.SporeMultiSelect;
    var STORE = "mycelian-spore-clip-";
    var STEP = 16;             /* like Duplicate */
    var ID_RE = /^[A-Za-z_][\w-]{0,120}$/;
    var memory = {};           /* {blocks, style, rule}: JSON text */
    var lastPasted = [];       /* a second paste goes next to the first one, not into it */
    var waiting = null;        /* the paste that is still fetching its files */

    function bind(host) { H = host; }

    function clone(v) { return JSON.parse(JSON.stringify(v)); }
    function ready() { return !!(H && H.state && H.state.model && !H.isLegacyModel()); }
    function templateName() { return String((H.state.model && H.state.model.template_name) || ""); }
    function elements() { return (H.state.model && H.state.model.elements) || []; }
    function byId(id) { return H.elementByIdFromModel(id); }
    function pid(el) { return H.pidNorm(el.parent_id) || ""; }

    /* ------------------------------------------------------------------ what was copied */

    function put(slot, entry) {
        entry.template = entry.template || templateName();
        memory[slot] = JSON.stringify(entry);
        // Storage can be full or switched off: memory still holds it for this window.
        try { window.localStorage.setItem(STORE + slot, memory[slot]); }
        catch (err) { try { window.localStorage.removeItem(STORE + slot); } catch (err2) {} }
    }

    function usable(slot, entry) {
        if (!entry || typeof entry !== "object") { return false; }
        if (slot === "style") { return !!entry.props && typeof entry.props === "object" && typeof entry.type === "string"; }
        if (slot === "rule") { return !!entry.feed && typeof entry.feed === "object" && !Array.isArray(entry.feed) && Array.isArray(entry.feed.actions); }
        return Array.isArray(entry.elements) && entry.elements.length > 0 && Array.isArray(entry.ids) && !!entry.at &&
            entry.elements.every(function (el) { return el && typeof el === "object" && ID_RE.test(String(el.id || "")) && H.knownType(el.type); });
    }

    /* A fresh copy of what is in a slot, or null. Another window's copy counts too. */
    function get(slot) {
        var text = null;
        try { text = window.localStorage.getItem(STORE + slot); } catch (err) {}
        text = text || memory[slot];
        if (!text) { return null; }
        try {
            var entry = JSON.parse(text);
            return usable(slot, entry) ? entry : null;
        } catch (err) { return null; }
    }

    function has(slot) { return !!get(slot); }

    /* ------------------------------------------------------------------ what a copy points at */

    var BLOCK_REFS = { target_timer_id: 1, element_id: 1, target_element_id: 1 };

    /* Everything in ``node`` that names something of its template: use(kind, id). */
    function eachRef(node, use) {
        if (!node || typeof node !== "object") { return; }
        if (Array.isArray(node)) { node.forEach(function (n) { eachRef(n, use); }); return; }
        if (node.kind === "streamdeck" && typeof node.streamdeck_action === "string" && node.streamdeck_action) { use("key", node.streamdeck_action); }
        Object.keys(node).forEach(function (k) {
            var v = node[k];
            if (v && typeof v === "object") { eachRef(v, use); return; }
            if (typeof v !== "string" || !v) { return; }
            if (BLOCK_REFS[k]) { use("block", v); }
            else if (H.isCounterRef(node, k)) { use("counter", v); }
            else if (k === "source_id" && H.isSettingRef(node)) { use("setting", v); }
        });
    }

    function known(kind) {
        if (kind === "counter") { return H.counters(); }
        if (kind === "key") { return H.streamdeckKeys(); }
        if (kind === "setting") { return H.settings(); }
        return elements().map(function (e) { return { id: e.id, label: e.id }; });
    }

    /* The names of what the copied nodes point at, to show when it is missing elsewhere. */
    function namesFor(node) {
        var names = {};
        eachRef(node, function (kind, id) {
            var row = known(kind).filter(function (r) { return String(r.id) === id; })[0];
            if (row && row.label && row.label !== id) { names[kind + ":" + id] = String(row.label); }
        });
        return names;
    }

    /* What the pasted nodes need and this template doesn't have: [{kind, name}], each once. */
    function missingIn(node, names) {
        var have = {}, out = [], said = {};
        eachRef(node, function (kind, id) {
            if (!have[kind]) {
                have[kind] = {};
                known(kind).forEach(function (r) { have[kind][String(r.id)] = true; });
            }
            if (have[kind][id] || said[kind + ":" + id]) { return; }
            said[kind + ":" + id] = true;
            out.push({ kind: kind, name: (names && names[kind + ":" + id]) || id });
        });
        return out;
    }

    var KIND_WORDS = {
        counter: ["the counter", "the counters"], key: ["the Stream Deck key", "the Stream Deck keys"],
        setting: ["the setting", "the settings"], block: ["the block", "the blocks"]
    };

    function listText(parts) {
        return parts.length < 2 ? parts.join("") : parts.slice(0, -1).join(", ") + " and " + parts[parts.length - 1];
    }

    /* Say what didn't come along, in one notice. */
    function tellMissing(missing, files, from, filesFailed) {
        var parts = [];
        ["counter", "key", "setting", "block"].forEach(function (kind) {
            var names = missing.filter(function (m) { return m.kind === kind; }).map(function (m) { return "“" + m.name + "”"; });
            if (!names.length) { return; }
            var shown = names.length > 4 ? names.slice(0, 3).concat((names.length - 3) + " more") : names;
            parts.push(KIND_WORDS[kind][names.length > 1 ? 1 : 0] + " " + listText(shown));
        });
        var message = parts.length ? "This template doesn't have " + listText(parts) + "." : "";
        if (files.length) {
            message += (message ? " " : "") + (files.length === 1 ? "This file no longer exists: " : "These files no longer exist: ") +
                listText(files.length > 4 ? files.slice(0, 3).concat((files.length - 3) + " more") : files) + ".";
        }
        if (filesFailed) {
            message += (message ? " " : "") + "The pictures, sounds and fonts couldn't be copied, so they still come from “" + from + "”.";
        }
        if (!message) { return; }
        H.notify({
            type: "warning",
            title: "Pasted, but not everything came along",
            message: message,
            hint: parts.length ? "Open the block's rules and settings and pick what they should use here."
                : (filesFailed ? "Keep that template, or undo and paste again." : "Pick another file in the block's settings."),
            details: filesFailed || ""
        });
    }

    /*
     * Bring the files that ``nodes`` (an array of objects) use along, then go(nodes, missing files,
     * error text). Right away when there is nothing to bring. Nothing happens when another template
     * was opened in the meantime.
     */
    function withMedia(entry, nodes, go) {
        var model = H.state.model;
        function done(list, gone, failed) {
            if (H.state.model !== model || H.isLegacyModel()) { return false; }
            go(list, gone, failed);
            return true;
        }
        var bring = entry.template !== templateName() && JSON.stringify(nodes).indexOf("assets/") >= 0;
        if (!bring && !waiting) { return Promise.resolve(done(nodes, [], "")); }
        // One after the other, so pasting twice quickly keeps its order.
        var mine = (waiting || Promise.resolve()).then(function () {
            return bring ? H.bringMedia(templateName(), nodes) : { elements: nodes };
        }).then(function (res) {
            if (res.copied) { H.refreshAssets(); }
            return done(res.elements, res.missing || [], "");
        }, function (err) {
            return done(nodes, [], String((err && err.message) || err || "Unknown error"));
        });
        waiting = mine;
        function over() { if (waiting === mine) { waiting = null; } }
        mine.then(over, over);
        return mine;
    }

    /* ------------------------------------------------------------------ blocks */

    function copy(list) {
        if (!ready()) { return 0; }
        var ids = (list || M.ids()).filter(function (id) { return byId(id) && !H.isLegacyElement(byId(id)); });
        if (!ids.length) { return 0; }
        var entry = { ids: ids, elements: clone(H.blocksWithContents(ids)), at: {}, parents: {} };
        ids.forEach(function (id) {
            var el = byId(id);
            entry.at[id] = M.flatBox(el);
            if (pid(el)) { entry.parents[id] = pid(el); }
        });
        entry.names = namesFor(entry.elements);
        put("blocks", entry);
        lastPasted = [];
        M.announce(ids.length === 1 ? "Block copied" : ids.length + " blocks copied");
        return ids.length;
    }

    function cut(list) {
        if (list) { M.put(list, list[list.length - 1]); }
        if (!copy()) { return 0; }
        var entry = get("blocks");
        var n = entry.ids.length;
        entry.cut = true;
        put("blocks", entry);
        M.remove();
        M.announce(n === 1 ? "Block cut" : n + " blocks cut");
        return n;
    }

    /* The container a paste goes into: the one selected block, unless it was just copied or pasted. */
    function targetContainer(entry) {
        var ids = M.ids();
        var el = ids.length === 1 ? byId(ids[0]) : null;
        if (!el || el.type !== "container" || H.isLegacyElement(el) || H.isLocked(el.id)) { return null; }
        if (lastPasted.indexOf(el.id) >= 0) { return null; }
        return entry.template === templateName() && entry.ids.indexOf(el.id) >= 0 ? null : el;
    }

    /* How far to move the group so it lies inside ``room``; in the middle when ``center``. */
    function moveInto(boxes, room, center) {
        var u = A.union(boxes);
        if (!u) { return { x: 0, y: 0 }; }
        function along(at, size, all) {
            if (center) { return Math.max(0, Math.round((all - size) / 2)) - at; }
            return Math.max(0, Math.min(at, all - size)) - at;
        }
        return { x: along(u.x, u.w, room.w), y: along(u.y, u.h, room.h) };
    }

    function pasteNow(entry, nodes, gone, failed) {
        var same = entry.template === templateName();
        var into = targetContainer(entry);
        H.flushHistory();
        H.rememberSelection();
        // Parents first go off: a container here may have the name of one that was copied.
        nodes.forEach(function (el) { if (entry.ids.indexOf(el.id) >= 0) { delete el.parent_id; } });
        var homes = {};
        entry.ids.forEach(function (id) {
            var home = into || (same && entry.parents && entry.parents[id] ? byId(entry.parents[id]) : null);
            homes[id] = home && home.type === "container" ? home : null;
        });
        var made = H.addBlockCopies(nodes, { keepNames: true, keepCounts: !!entry.cut });
        var roots = entry.ids.filter(function (id) { return made.ids[id]; });
        var tops = roots.map(function (id) { return byId(made.ids[id]); });
        var boxes = roots.map(function (id) {
            var b = entry.at[id] || {};
            var home = homes[id];
            var o = home ? H.contentPoint(home) : { x: 0, y: 0 };
            return { x: Math.round((Number(b.x) || 0) - o.x), y: Math.round((Number(b.y) || 0) - o.y), w: Number(b.w) || 0, h: Number(b.h) || 0 };
        });
        // How far each is turned: in a container by its own rotation, on the canvas as it was on screen
        // (it may come out of a turned container).
        function turnIn(i) { return homes[roots[i]] ? H.rotate.turnOf(tops[i]) : Number((entry.at[roots[i]] || {}).turn) || 0; }
        // What has to fit: the upright boxes around them.
        var outer = boxes.map(function (b, i) { return H.rotate.outerBox(b, turnIn(i)); });
        var move = { x: 0, y: 0 };
        if (into) {
            var room = H.containerInnerSize(into);
            var u = A.union(outer);
            move = moveInto(outer, room, !A.overlap(u, { x: 0, y: 0, w: room.w, h: room.h }));
        } else if (!same) {
            move = moveInto(outer, H.canvasDesignSize(), false);
        }
        tops.forEach(function (el, i) {
            var home = homes[roots[i]];
            // Back in the container it came from it keeps its anchor.
            if (home && !into) {
                el.parent_id = home.id;
                return;
            }
            delete el.stack_free;
            delete el.placement;
            el.position = { x: Math.round(boxes[i].x + move.x), y: Math.round(boxes[i].y + move.y) };
            if (turnIn(i) !== H.rotate.turnOf(el)) { H.rotate.set(el, turnIn(i)); }
            if (!home) { return; }
            el.parent_id = home.id;
            H.ensurePlacementDefaults(el);
            H.syncPlacementFromPosition(el, home);
        });
        // Not exactly on top of a block that is already there (the original, or the last paste).
        function covered() {
            return tops.some(function (el) {
                return !H.isArranged(el) && elements().some(function (o) {
                    return tops.indexOf(o) < 0 && o.position && pid(o) === pid(el) &&
                        Math.round(o.position.x) === Math.round(el.position.x) && Math.round(o.position.y) === Math.round(el.position.y);
                });
            });
        }
        for (var n = 0; n < 60 && covered(); n++) { tops.forEach(function (el) { H.shiftBlock(el, STEP); }); }
        H.normalizeParentLinksAndReorderLive();
        // In a container that lines its blocks up: after the original, else where it was, else last.
        for (var t = tops.length - 1; t >= 0; t--) {
            if (!H.isArranged(tops[t])) { continue; }
            var from = !into && byId(roots[t]);
            if (from && from !== tops[t] && pid(from) === pid(tops[t])) { H.insertAfter(tops[t], from); }
            else if (into) { H.insertAt(tops[t], Infinity, Infinity); }
            else { H.insertAt(tops[t], boxes[t].x, boxes[t].y); }
        }
        if (!same) { H.migrateAlertRules(made.copies); }
        lastPasted = tops.map(function (el) { return el.id; });
        M.put(lastPasted, lastPasted[lastPasted.length - 1]);
        H.pushHistory();
        H.renderAll();
        H.modelTouch();
        if (entry.cut) {
            // Only the first paste is the block that was cut; the next ones are copies of it.
            var left = get("blocks");
            if (left && left.cut) {
                delete left.cut;
                put("blocks", left);
            }
        }
        M.announce(tops.length === 1 ? "Block pasted" : tops.length + " blocks pasted");
        if (!same) { tellMissing(missingIn(made.copies, entry.names), gone, entry.template, failed); }
    }

    /* Resolves true when the blocks are in the template. */
    function paste() {
        var entry = ready() ? get("blocks") : null;
        if (!entry) { return Promise.resolve(false); }
        return withMedia(entry, entry.elements, function (nodes, gone, failed) { pasteNow(entry, nodes, gone, failed); });
    }

    /* ------------------------------------------------------------------ style */

    /* Blocks of different kinds only share these; two of a kind share all their Style fields. */
    var SHARED_KINDS = { color: 1, number: 1, font: 1, bold: 1, italic: 1, checkbox: 1 };
    var SHARED_KEYS = {
        text_align: 1, vertical_align: 1, text_effect: 1, shadow: 1, object_fit: 1, object_position: 1, text_fit: 1, num_separator: 1
    };
    var OWN_KINDS = { color: 1, number: 1, font: 1, bold: 1, italic: 1, checkbox: 1, select: 1 };
    /* The look that isn't a plain Style field. */
    var EXTRA_LOOK = { gradient: ["color_stops"], confetti: ["colors"] };
    /* A divider's direction and a bar's shape belong to their size. */
    var NOT_LOOK = { divider: { orientation: 1 }, progress_bar: { bar_shape: 1 } };

    function styleFields(type) {
        var not = NOT_LOOK[type] || {};
        return H.styleEntries(type).filter(function (e) { return OWN_KINDS[e.type] && !not[e.key]; });
    }

    function copyStyle(id) {
        var el = ready() && byId(id || H.state.selectedId);
        if (!el || H.isLegacyElement(el)) { return false; }
        var fields = styleFields(el.type);
        if (!fields.length) { return false; }
        var props = {};
        fields.map(function (e) { return e.key; }).concat(EXTRA_LOOK[el.type] || []).forEach(function (k) {
            if (el.props && el.props[k] !== undefined) { props[k] = clone(el.props[k]); }
        });
        put("style", { type: el.type, props: props });
        M.announce("Style copied");
        return true;
    }

    /* A copied value as this field may hold it, or undefined. */
    function fits(field, value) {
        if (value === null || value === "") { return value; }
        if (field.type === "number") {
            var n = H.clampSchemaNumber(field, value);
            return n === null ? undefined : n;
        }
        if (field.type === "select") { return H.optionValues(field).indexOf(String(value)) >= 0 ? value : undefined; }
        if (field.type === "checkbox") { return !!value; }
        return typeof value === "string" || typeof value === "number" || typeof value === "boolean" ? value : undefined;
    }

    /* What pasting this style changes on a block: {key: value or undefined (back to its default)}. */
    function styleChanges(entry, el) {
        var own = entry.type === el.type;
        var theirs = own ? {} : H.defaults(entry.type);
        var source = {};
        styleFields(entry.type).forEach(function (e) { source[e.key] = e; });
        var out = {};
        styleFields(el.type).forEach(function (field) {
            var k = field.key;
            if (!source[k]) { return; }
            if (!own && (source[k].type !== field.type || !(SHARED_KINDS[field.type] || SHARED_KEYS[k]))) { return; }
            var v = entry.props[k] !== undefined ? entry.props[k] : theirs[k];
            if (v === undefined) {
                if (own) { out[k] = undefined; }
                return;
            }
            var ok = fits(field, v);
            if (ok !== undefined) { out[k] = ok; }
        });
        if (own) {
            (EXTRA_LOOK[el.type] || []).forEach(function (k) { if (entry.props[k] !== undefined) { out[k] = clone(entry.props[k]); } });
        }
        return out;
    }

    function canPasteStyle(list) {
        var entry = ready() ? get("style") : null;
        return !!entry && (list || M.ids()).some(function (id) {
            var el = byId(id);
            return !!el && !H.isLegacyElement(el) && Object.keys(styleChanges(entry, el)).length > 0;
        });
    }

    function pasteStyle(list) {
        var entry = ready() ? get("style") : null;
        if (!entry) { return Promise.resolve(false); }
        var ids = list || M.ids();
        return withMedia(entry, [{ props: entry.props }], function (nodes, gone, failed) {
            entry.props = nodes[0].props;
            H.flushHistory();
            var n = 0;
            ids.forEach(function (id) {
                var el = byId(id);
                if (!el || H.isLegacyElement(el)) { return; }
                var changes = styleChanges(entry, el);
                var keys = Object.keys(changes);
                if (!keys.length) { return; }
                el.props = el.props || {};
                keys.forEach(function (k) {
                    H.beforeStyle(el, k, changes[k]);
                    if (changes[k] === undefined) { delete el.props[k]; } else { el.props[k] = changes[k]; }
                });
                n += 1;
            });
            if (!n) {
                if (ids.length) {
                    H.notify({ type: "info", title: "This style doesn't fit here",
                        message: "The copied block and this one have no style settings in common.",
                        hint: "Copy the style of a block that looks more like it.", dedupe: "paste_style" });
                }
                return;
            }
            H.pushHistory();
            H.renderAll();
            H.modelTouch();
            M.announce(n === 1 ? "Style pasted" : "Style pasted on " + n + " blocks");
            tellMissing([], gone, entry.template, failed);
        });
    }

    /* ------------------------------------------------------------------ rules */

    function copyRule(el, feed) {
        if (!ready() || !el || !feed) { return false; }
        var one = clone(feed);
        put("rule", { type: el.type, feed: one, names: namesFor(one) });
        M.announce("Rule copied");
        return true;
    }

    function pasteRule(list) {
        var entry = ready() ? get("rule") : null;
        if (!entry) { return Promise.resolve(false); }
        var ids = list || M.ids();
        return withMedia(entry, [entry.feed], function (nodes, gone, failed) {
            var made = [], lost = {}, without = [];
            H.flushHistory();
            ids.forEach(function (id) {
                var el = byId(id);
                if (!el || H.isLegacyElement(el)) { return; }
                var feed = clone(nodes[0]);
                var had = feed.actions.length;
                feed.actions = feed.actions.filter(function (a) {
                    if (a && H.hasAction(el.type, a.target)) { return true; }
                    lost[H.actionLabel(entry.type, a && a.target)] = true;
                    return false;
                });
                if (had && !feed.actions.length) { without.push(el.id); return; }
                made.push({ el: el, feed: H.addFeed(el, feed) });
            });
            if (made.length) {
                if (entry.template !== templateName()) { H.migrateAlertRules(made.map(function (m) { return { data_feed: [m.feed] }; })); }
                H.feedsChanged(made.map(function (m) { return m.el; }));
                M.announce(made.length === 1 ? "Rule pasted" : "Rule pasted on " + made.length + " blocks");
                if (made.length === 1 && !M.several()) { H.focusFeedMenu(made[0].feed.id); }
            }
            var gaps = Object.keys(lost).map(function (l) { return "“" + l + "”"; });
            if (gaps.length) {
                H.notify({
                    type: "warning",
                    title: made.length ? "The rule was pasted without some actions" : "This rule doesn't fit here",
                    message: (without.length ? listText(without.map(function (l) { return "“" + l + "”"; })) : "This block") +
                        " can't do " + listText(gaps) + ".",
                    hint: made.length ? "Edit the rule to add what it should do instead." : "Paste it on a block of the same kind, or make a new rule.",
                    dedupe: "paste_rule:" + made.length + gaps.join()
                });
            }
            if (made.length && entry.template !== templateName()) {
                tellMissing(missingIn(made[0].feed, entry.names), gone, entry.template, failed);
            }
        });
    }

    /* ------------------------------------------------------------------ menus and keys */

    /* The clipboard's items in a block's menu; ids: the blocks it is about. */
    function menuItems(ids) {
        var items = [
            { label: "Copy", icon: "copy", shortcut: "Ctrl+C", title: "Copy it with everything inside. You can paste it in another template too.",
                onSelect: function () { copy(ids); } },
            { label: "Cut", icon: "output", shortcut: "Ctrl+X", onSelect: function () { cut(ids); } }
        ];
        if (ids.length > 1) { items[0].title = "Copy them with everything inside. You can paste them in another template too."; }
        if (has("blocks")) { items.push(pasteItem()); }
        if (ids.length === 1 && styleFields(byId(ids[0]).type).length) {
            items.push({ label: "Copy style", icon: "palette", shortcut: H.layerAltShortcut("C"), title: "Copy its colors, font and other looks",
                onSelect: function () { copyStyle(ids[0]); } });
        }
        if (canPasteStyle(ids)) {
            items.push({ label: "Paste style", icon: "palette", shortcut: H.layerAltShortcut("V"), title: "Give it the copied colors, font and other looks. Its text stays.",
                onSelect: function () { pasteStyle(ids); } });
        }
        return items;
    }

    function pasteItem() {
        return { label: "Paste", icon: "plus", shortcut: "Ctrl+V", title: "Paste the copied blocks. With a container selected they go into it.",
            onSelect: function () { paste(); } };
    }

    function selectedText() {
        var sel = window.getSelection ? window.getSelection() : null;
        return !!(sel && !sel.isCollapsed && String(sel).trim());
    }

    /*
     * Ctrl/Cmd+C, X, V and with Alt the style. editor.js calls this only while the keyboard is on
     * the canvas or in Layers, never in a field. ids: the blocks it is about. True when it was ours.
     */
    function handleKey(ev, ids) {
        var k = H.shortcutKey(ev);
        if (ev.altKey) { k = { KeyC: "c", KeyV: "v" }[ev.code] || ""; }
        if (ev.shiftKey || (k !== "c" && k !== "x" && k !== "v") || !ready()) { return false; }
        // Selected text on the page: the browser copies that.
        if (k !== "v" && selectedText()) { return false; }
        if (k === "v" ? !has(ev.altKey ? "style" : "blocks") : !ids.length) { return false; }
        if (ev.altKey && !ids.length) { return false; }
        if (!ev.repeat) {
            if (ev.altKey) { if (k === "c") { copyStyle(ids[ids.length - 1]); } else { pasteStyle(ids); } }
            else if (k === "c") { copy(ids); }
            else if (k === "x") { cut(ids); }
            else { paste(); }
        }
        return true;
    }

    /* A "Paste rule" button for these blocks, or null when no rule was copied. */
    function ruleButton(ids) {
        var entry = ready() ? get("rule") : null;
        if (!entry) { return null; }
        var b = document.createElement("button");
        b.type = "button";
        b.className = "ss-btn ss-paste-rule";
        b.innerHTML = H.UI.icon("plus") + "<span></span>";
        b.lastChild.textContent = ids.length > 1 ? "Paste rule on all " + ids.length : "Paste rule";
        b.title = "Add the copied rule" + (entry.feed.label ? " “" + entry.feed.label + "”" : "") + (ids.length > 1 ? " to each of these blocks" : " to this block");
        b.addEventListener("click", function () { pasteRule(ids); });
        return b;
    }

    window.SporeBlockClipboard = {
        bind: bind,
        has: has,
        copy: copy,
        cut: cut,
        paste: paste,
        copyStyle: copyStyle,
        pasteStyle: pasteStyle,
        canPasteStyle: canPasteStyle,
        copyRule: copyRule,
        pasteRule: pasteRule,
        menuItems: menuItems,
        pasteItem: pasteItem,
        ruleButton: ruleButton,
        handleKey: handleKey
    };
})();
