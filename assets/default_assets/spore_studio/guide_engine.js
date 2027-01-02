/*
 * Spore Studio "How do I…?" guides, played in the real editor (window.SporeGuideRunner).
 *
 * guides.js says what to build; this file rings the control to use, says what to do, waits
 * until the template really has it, and can do each step itself. Progress is read from the
 * template and the page a few times a second, so a step done another way counts, an undone
 * step comes back, and a guide can go on after a restart. Only answers that leave no trace
 * (a test that reacted, "looks good", added to OBS) are remembered.
 *
 * A step's aim() returns { ring, say, fix, act }: ring is the node to ring, fix is true when
 * the text corrects something, act { label, run } is an extra button that gets back on track.
 */
(function () {
    "use strict";

    var PREF = "mycelian-spore-guide";
    var DONE_PREF = "mycelian-spore-guides-done";
    var OBS_URL = "/api/spore-studio/obs-link";
    var TICK_MS = 250;
    var REACT_MS = 7000;

    var run = null;       /* the guide on screen */
    var ask = null;       /* the "How do I…?" window */
    var card = null;
    var ring = null;
    var pill = null;
    var timer = null;

    /* ------------------------------------------------------------ small helpers */

    function $(sel, root) { try { return (root || document).querySelector(sel); } catch (err) { return null; } }
    function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
    function G() { return window.SporeGuides; }
    function ed() { return window.SporeStudioEditor || null; }
    function shell() { return window.SporeStudioShell || null; }
    function scenes() { return window.MycelianContainerEditor || null; }
    function ui() { return window.SporeUI || null; }
    function icon(name) { var U = ui(); return U && U.icon ? U.icon(name) : ""; }
    function model() { var E = ed(); return E ? E.model() : null; }
    function prefs() { return window.SporeUiPrefs || { get: function () { return null; }, set: function () {} }; }
    function inScenes() { var r = document.getElementById("ss-root"); return !!(r && r.classList.contains("ss-root--containers")); }
    function homeVisible() { var S = shell(); return !!(S && S.homeVisible && S.homeVisible()); }
    function quote(name) { return "“" + name + "”"; }
    function esc(value) { return String(value).replace(/["\\]/g, "\\$&"); }
    function clone(v) { return JSON.parse(JSON.stringify(v)); }

    function node(tag, cls, text) {
        var n = document.createElement(tag);
        if (cls) { n.className = cls; }
        if (text != null) { n.textContent = text; }
        return n;
    }

    function button(cls, label, iconName, onClick) {
        var b = node("button", "ss-btn" + (cls ? " " + cls : ""));
        b.type = "button";
        b.innerHTML = (iconName ? icon(iconName) : "") + "<span></span>";
        b.lastChild.textContent = label;
        if (onClick) { b.addEventListener("click", onClick); }
        return b;
    }

    function shown(n) {
        if (!n || (n.closest && n.closest("[hidden]"))) { return false; }
        var r = n.getBoundingClientRect ? n.getBoundingClientRect() : null;
        return !r || r.width > 0 || r.height > 0;
    }

    function byText(rootSel, sel, text) {
        return $$(rootSel + " " + sel).filter(function (n) {
            return n.textContent.replace(/\s+/g, " ").trim().indexOf(text) === 0;
        })[0] || null;
    }

    function lists() {
        var E = ed();
        return E && E.templates ? E.templates() : { spore: [], legacy: [] };
    }

    function hasTemplate(name) {
        var l = lists();
        return l.spore.concat(l.legacy).some(function (n) { return String(n).toLowerCase() === String(name).toLowerCase(); });
    }

    function freeName(base) {
        if (!hasTemplate(base)) { return base; }
        for (var i = 2; i < 1000; i++) { if (!hasTemplate(base + i)) { return base + i; } }
        return base + Date.now();
    }

    function blockName(type) { var E = ed(); return E && E.blockLabel ? E.blockLabel(type) : type; }

    /* ------------------------------------------------------------ the running guide's facts */

    function elementsOf() { var m = model(); return (m && m.elements) || []; }
    function byId(id) { return elementsOf().filter(function (e) { return e.id === id; })[0] || null; }
    function roleEl(role) { return run && run.roles[role] ? byId(run.roles[role]) : null; }

    function onOwnTemplate() {
        var m = model();
        return !!(run && run.template && m && m.template_name === run.template);
    }

    /* Which block plays which part: the first new one of its type, in the order the guide adds them. */
    function claimRoles() {
        var types = run.guide.roles || {};
        var used = {};
        Object.keys(types).forEach(function (role) {
            if (run.roles[role] && byId(run.roles[role])) { used[run.roles[role]] = true; } else { delete run.roles[role]; }
        });
        Object.keys(types).forEach(function (role) {
            if (run.roles[role]) { return; }
            var el = elementsOf().filter(function (e) {
                return e.type === types[role] && !used[e.id] && run.before.indexOf(e.id) < 0;
            })[0];
            if (el) { run.roles[role] = el.id; used[el.id] = true; }
        });
    }

    function boxOf(el) {
        var p = (el && el.position) || {};
        var s = (el && el.size) || {};
        return { x: Number(p.x) || 0, y: Number(p.y) || 0, w: Number(s.w) || 0, h: Number(s.h) || 0 };
    }

    var ctx = {
        model: model,
        el: roleEl,
        /* A counter's name as the lists in the editor show it. */
        counterName: function (el) { return quote(ed().counterLabel(el.counter.counter_id) || el.id); },
        overlap: function (a, b) {
            var one = roleEl(a), two = roleEl(b);
            if (!one || !two) { return false; }
            var p = boxOf(one), q = boxOf(two);
            return p.x < q.x + q.w && q.x < p.x + p.w && p.y < q.y + q.h && q.y < p.y + p.h;
        },
        /* Boxes in the guides are drawn on the guide's own canvas size: fit them to this one. */
        place: function (role, x, y, w, h) {
            var el = roleEl(role);
            if (!el) { return; }
            var b = fitBox([x, y, w, h], true);
            el.position = { x: b[0], y: b[1] };
            el.size = { w: b[2], h: b[3] };
        }
    };

    function fitBox(box, always) {
        var d = (model() || {}).design || {};
        var size = run.guide.size || {};
        var w = Number(d.width) || size.w, h = Number(d.height) || size.h;
        if (w === size.w && h === size.h) { return box; }
        if (always && box[0] === 0 && box[1] === 0 && box[2] === w && box[3] === h) { return box; }
        var k = Math.min(w / size.w, h / size.h, 1);
        return box.map(function (v) { return Math.round(v * k); });
    }

    function feedsOf(el) { return el && Array.isArray(el.data_feed) ? el.data_feed : []; }
    function allFeeds() {
        var out = [];
        elementsOf().forEach(function (el) { feedsOf(el).forEach(function (f) { out.push({ el: el, feed: f }); }); });
        return out;
    }
    function keysOf() { var m = model(); return ((m && m.streamdeck_options) || {}).actions || {}; }

    /* The Stream Deck key this guide is about: the one its rule starts on, or else one added since
       the guide began. Keys the overlay had before do something else. */
    function guideKey() {
        var keys = keysOf();
        var used = "";
        run.steps.forEach(function (s) {
            if (s.kind !== "rule" || s.source !== "streamdeck") { return; }
            feedsOf(roleEl(s.role)).forEach(function (f) { if (!used && s.test(f) && keys[f.source.streamdeck_action]) { used = f.source.streamdeck_action; } });
        });
        return used || Object.keys(keys).filter(function (id) { return run.keysBefore.indexOf(id) < 0; }).sort()[0] || "";
    }

    function saved() {
        var E = ed();
        return !!(E && model() && !E.dirty());
    }

    /* ------------------------------------------------------------ getting to a control */

    function select(el) { var E = ed(); return !!(E && E.selectElement(el.id)); }

    function settingsSheet() { var S = shell(); return !!(S && S.settingsOpen && S.settingsOpen()); }

    /* Ring what leads to one of a block's inspector tabs; null once that tab shows. */
    function toTab(el, tab, tabName) {
        var E = ed(), S = shell();
        var name = blockName(el.type);
        var picked = E.selectedElement();
        if (!picked || picked.id !== el.id) {
            return { ring: $('#ss-stage .ss-element[data-spore-id="' + esc(el.id) + '"]') || $("#ss-stage"),
                say: picked ? "That's a different block. Click your " + name + " on the canvas." : "Click your " + name + " on the canvas.",
                fix: !!picked, act: { label: "Select it", run: function () { select(el); } } };
        }
        var want = { design: "properties", behavior: "bindings", motion: "motion" }[tab];
        if (S && S.activeInspectorTab && S.activeInspectorTab() !== tab) {
            return { ring: $('.ss-tab[data-tab="' + want + '"]'), say: "Open the " + tabName + " tab." };
        }
        return null;
    }

    function fieldRow(field) {
        if (field.prop) { return $('#ss-properties-host [data-prop="' + esc(field.prop) + '"]'); }
        return $$("#ss-properties-host .ss-form-row").filter(function (r) {
            return r.textContent.replace(/\s+/g, " ").trim().indexOf(field.label) === 0;
        })[0] || byText("#ss-properties-host", "label", field.label);
    }

    /* ------------------------------------------------------------ step kinds */

    var KINDS = {
        create: {
            title: function () { return "Start a new overlay"; },
            done: function () { return !!run.template && hasTemplate(run.template); },
            aim: function () {
                var go = $('.ss-create-overlay [data-create-action="create"]');
                if (go) { return { ring: go, say: "The size and settings are filled in for you. Press Create template." }; }
                if (run.asking && ui().modalOpen()) { return { say: "Your open overlay has unsaved changes. Say what to do with them first." }; }
                return { say: "This makes a separate overlay, so nothing you already have changes.",
                    act: { label: "Open the form", run: openCreate } };
            },
            auto: function () {
                if (!$('.ss-create-overlay [data-create-action="create"]')) { openCreate(); }
                setTimeout(function () {
                    var go = $('.ss-create-overlay [data-create-action="create"]');
                    if (go) { go.click(); }
                }, 60);
            }
        },

        add: {
            title: function (s) { return "Add a " + blockName(s.type) + " block"; },
            done: function (s) { return !!roleEl(s.role); },
            aim: function (s) {
                var S = shell();
                if (S && S.activePanel && S.activePanel() !== "add") {
                    return { ring: $("#ss-rail-add"), say: "Open Add in the bar on the left." };
                }
                var name = blockName(s.type);
                var item = $('#ss-blocks-list .ss-block[data-block-type="' + s.type + '"]');
                var group = item && item.closest ? item.closest(".ss-block-group") : null;
                if (group && group.classList.contains("is-collapsed")) {
                    return { ring: group.querySelector(".ss-block-group__title"), say: "Open this group. " + name + " is inside." };
                }
                if (!item || !shown(item)) {
                    return { ring: $("#ss-block-search"), say: "Type " + quote(name) + " in the search box." };
                }
                return { ring: item, say: "Click " + name + ", or drag it onto the canvas." };
            },
            auto: function (s) {
                var E = ed();
                var spec = { type: s.type };
                if (!s.box) { E.addBlock(s.type, {}); return; }
                var b = fitBox(s.box);
                spec.x = b[0]; spec.y = b[1]; spec.w = b[2]; spec.h = b[3];
                return E.addBlocks([spec]).then(function (made) { if (made && made[0]) { select(made[0]); } });
            }
        },

        set: {
            title: function (s) { return s.title; },
            done: function (s) { var el = roleEl(s.role); return !!(el && s.test(el, ctx)); },
            aim: function (s) {
                var el = roleEl(s.role);
                var way = toTab(el, "design", "Design");
                if (way) { return way; }
                var row = fieldRow(s.field);
                var closed = row && row.closest ? row.closest("details:not([open])") : null;
                if (closed) { return { ring: closed.querySelector("summary"), say: "Open " + s.section + "." }; }
                return { ring: row || $("#ss-properties-host"), say: typeof s.say === "function" ? s.say(ctx) : s.say };
            },
            auto: function (s) {
                if (!s.put) { return false; }
                ed().editElement(run.roles[s.role], function (el) { s.put(el, ctx); });
            }
        },

        rule: {
            title: function (s) { return s.title; },
            done: function (s) {
                return feedsOf(roleEl(s.role)).some(function (f) { return f.enabled !== false && s.test(f); });
            },
            ruleWindow: true,
            aim: function (s) {
                var el = roleEl(s.role);
                var win = ed().ruleWindow();
                if (win) { return aimInRuleWindow(s, el, win); }
                if (settingsSheet()) { return closeSettingsAim(); }
                var way = toTab(el, "behavior", "Behavior");
                var feeds = feedsOf(el);
                var off = feeds.filter(function (f) { return f.enabled === false && s.test(f); })[0];
                var wrong = s.wrong ? feeds.filter(function (f) { return f.enabled !== false && s.wrong(f); })[0] : null;
                if (way) { return way; }
                if (off) { return { ring: feedButton(off, "switch"), say: "This rule is switched off. Turn it on.", fix: true }; }
                if (wrong) { return { ring: feedButton(wrong, "edit"), say: s.wrong(wrong), fix: true }; }
                if (s.source === "streamdeck") {
                    return { ring: $(".ss-rules__add .ss-btn--primary"), say: "Press New rule." };
                }
                var name = quote(s.recipeName);
                var chip = $('#ss-bindings-host .ss-rule-preset[data-recipe="' + s.recipe + '"]');
                if (chip) { return { ring: chip, say: "Pick the recipe " + name + ". It fills in the whole rule for you." }; }
                var item = byText(".ss-menu", ".ss-menu__item", s.recipeName);
                if (item) { return { ring: item, say: "Pick " + name + "." }; }
                return { ring: $(".ss-rules__presets-btn") || $("#ss-bindings-host"),
                    say: "Press “Start from a recipe…”, then pick " + name + "." };
            },
            auto: function (s) {
                var el = roleEl(s.role);
                var off = feedsOf(el).filter(function (f) { return f.enabled === false && s.test(f); })[0];
                if (off) { ed().editElement(el.id, function () { off.enabled = true; }); return; }
                /* The rule that does it wrong is put right, not joined by a second one. */
                var wrong = s.wrong && s.adjust ? feedsOf(el).filter(function (f) { return f.enabled !== false && s.wrong(f); })[0] : null;
                if (wrong) { ed().editElement(el.id, function () { s.adjust(wrong); }); return; }
                if (s.source === "streamdeck") {
                    ed().addRule(el.id, "", function (f) {
                        f.source.kind = "streamdeck";
                        f.source.streamdeck_action = guideKey();
                    });
                } else {
                    ed().addRule(el.id, s.recipe, s.adjust);
                }
                showTab("behavior");
            }
        },

        look: {
            title: function (s) { return s.title; },
            done: function (s) {
                if (!s.test) { return false; }
                var el = roleEl(s.role);
                return !!(el && s.test(el, ctx));
            },
            aim: function (s) {
                var el = s.role ? roleEl(s.role) : null;
                return { ring: s.scene ? $("#mc-canvas") : el ? $('#ss-stage .ss-element[data-spore-id="' + esc(el.id) + '"]') : $("#ss-stage"), say: s.say };
            },
            auto: function (s) {
                if (!s.put) { return false; }
                ed().editElement(run.roles[s.role], function (el) { s.put(el, ctx); });
            },
            go: function (s) { return s.button || (s.test ? "It's fine like this" : "Looks good"); }
        },

        key: {
            title: function () { return "Add a Stream Deck key"; },
            done: function () { return !!guideKey(); },
            sheet: "streamdeck",
            aim: function (s) {
                return sheetAim("streamdeck", "Stream Deck", $("#ss-streamdeck-host [data-ss-fkey='sd-add']"),
                    "Press Add Stream Deck key. Its name is up to you, like " + quote(s.name) + ". You can change it here at any time.");
            },
            auto: function (s) {
                var n = 1;
                while (ed().streamdeckKeyTaken("action_" + n)) { n += 1; }
                ed().editModel(function (m) {
                    m.streamdeck_options.actions["action_" + n] = { name: s.name, description: "",
                        event: ed().streamdeckEventFor("action_" + n), default_data: {} };
                });
            },
            why: "The key tells this overlay that you pressed it."
        },

        control: {
            title: function () { return "Add a button you can press"; },
            done: function (s) {
                var el = roleEl(s.role);
                var id = el && el.counter ? el.counter.counter_id : "";
                return !!id && controls().some(function (c) { return c.type === "counter_control" && c.target_counter_id === id; });
            },
            sheet: "sourcecontrols",
            aim: function () {
                var other = controls().filter(function (c) { return c.type === "counter_control"; })[0];
                return sheetAim("sourcecontrols", "Source Controls", $("#ss-sourcecontrols-host [data-ss-fkey='sc-add']"),
                    other ? "This control changes a different counter. Pick your new one in its Counter list, or add another control."
                        : "Press Add control. It is set up for your counter already.", !!other);
            },
            auto: function (s) {
                var el = roleEl(s.role);
                ed().editModel(function (m) {
                    var list = m.dynamic_controls.elements;
                    var n = list.length + 1;
                    while (list.some(function (c) { return c.id === "control_" + n; })) { n += 1; }
                    list.push({ type: "counter_control", id: "control_" + n, label: s.label, action: "counter_adjust",
                        target_counter_id: el.counter.counter_id, step: 1 });
                });
            },
            why: "It puts + and − buttons in Mycelian's Source Controls tab, so you never have to open the editor mid-stream."
        },

        "try": {
            title: function (s) { return s.confirm || (!s.event && !s.alert && !s.key && !s.any) ? "See how it looks" : "Test it"; },
            done: function () { return false; },
            aim: aimTry,
            auto: autoTry,
            manual: function (s) {
                if (!ed().previewOpen()) { return null; }
                if (run.test && run.test.state === "unsure") { return "Yes, it worked"; }
                if (s.any && !$("#ss-preview-mocks [data-mock-event]")) { return "Looks good"; }
                return s.confirm || (!s.event && !s.alert && !s.key && !s.any) ? "Looks good" : null;
            }
        },

        save: {
            title: function () { return "Save it"; },
            late: true,
            done: function () { return saved(); },
            aim: function (s) { return { ring: $("#ss-btn-save"), say: again(s) ? "You changed something. Press Save again." : "Press Save.", fix: again(s) }; },
            auto: function () { return ed().saveNow(); },
            why: "Overlays in OBS show what was saved last."
        },

        obs: {
            title: function () { return "Put it on stream"; },
            done: function () { return false; },
            aim: function () { return { say: "" }; },
            panel: buildObsPanel
        },

        scene_open: {
            title: function () { return "Open Scenes"; },
            done: function () { return inScenes(); },
            aim: function () { return { ring: $("#ss-rail-scenes"), say: "Click Scenes in the bar on the left." }; },
            auto: function () { return scenes().setMode("containers"); },
            why: "A scene is one page that shows several overlays at once."
        },

        scene_new: {
            title: function () { return "Make a new scene"; },
            done: function () { return !!run.scene && scenes().routes().indexOf(run.scene) >= 0; },
            aim: function (s) {
                var go = $(".ss-create-overlay .ss-modal__foot .ss-btn--primary");
                if (go) {
                    var name = $(".ss-create-overlay input");
                    return name && !name.value.trim() ? { ring: name, say: "Type a name, like " + quote(s.name) + "." }
                        : { ring: go, say: "Press Create." };
                }
                var item = byText(".ss-menu", ".ss-menu__item", "New scene");
                if (item) { return { ring: item, say: "Pick New scene." }; }
                var open = scenes().currentRoute();
                return { ring: $("#ss-btn-more"), say: "Open the ⋯ menu and pick New scene.",
                    act: open ? { label: "Use the open scene", run: function () { run.scene = open; } } : null };
            },
            auto: function (s) {
                if (!$(".ss-create-overlay")) { $("#mc-btn-create").click(); }
                var name = $(".ss-create-overlay input");
                if (!name) { return; }
                if (!name.value.trim()) {
                    name.value = s.name;
                    name.dispatchEvent(new Event("input", { bubbles: true }));
                }
                $(".ss-create-overlay .ss-modal__foot .ss-btn--primary").click();
            }
        },

        scene_add: {
            title: function (s) { return "Add your " + s.what; },
            done: function (s) {
                return (scenes().boxes() || []).some(function (b) { return String(b.name).toLowerCase() === s.template; });
            },
            aim: function (s) {
                var item = $$("#mc-template-list .mc-template").filter(function (n) {
                    return String(n.getAttribute("data-name") || "").toLowerCase() === s.template;
                })[0];
                if (!item || !shown(item)) {
                    return { ring: $("#mc-library") || $("#mc-template-list"), say: "Find " + quote(s.template) + " in the list on the left. Clear its search box if you typed something there." };
                }
                return { ring: item, say: "Click " + quote(s.template) + " in the list." };
            },
            auto: function (s) { scenes().addTemplate(s.template); }
        },

        scene_save: {
            title: function () { return "Save the scene"; },
            late: true,
            done: function () { return !scenes().isDirty(); },
            aim: function () { return { ring: $("#mc-btn-save"), say: "Press Save." }; },
            auto: function () { return scenes().save(); },
            why: "OBS shows what was saved last."
        },

        check: {
            title: function (s) { return CHECKS[s.check].title; },
            done: function (s) { return CHECKS[s.check].done(); },
            aim: function (s) { return CHECKS[s.check].aim(); },
            auto: function (s) { return CHECKS[s.check].auto ? CHECKS[s.check].auto() : false; },
            go: function (s) { return CHECKS[s.check].go || null; }
        }
    };

    /* What "my overlay doesn't react" looks at. Each one that is fine ticks itself. */
    var CHECKS = {
        open: {
            title: "Open the overlay",
            done: function () { return onOwnTemplate(); },
            aim: function () { return { say: "Open " + quote(run.template) + " to look at it.", act: { label: "Open it", run: openOwn } }; },
            auto: function () { return openOwn(); }
        },
        has_rule: {
            title: "Something tells it to change",
            done: function () {
                var quiet = ["text", "counter", "data_display", "image", "video", "audio", "container", "progress_bar", "shape", "divider",
                    "gradient", "marquee", "list", "stat_card", "confetti", "wheel", "live_chart", "cam_frame"];
                /* Rules, custom code, a live value, or a block that listens by itself (polls, timers…). */
                return allFeeds().length > 0 || !!String((model() || {}).advanced_js || "").trim() || !!(model() || {}).legacy ||
                    elementsOf().some(function (e) { return quiet.indexOf(e.type) < 0 || e.type === "data_display"; });
            },
            aim: function () {
                var first = elementsOf()[0];
                if (!first) { return { ring: $("#ss-rail-add"), say: "This overlay is empty. Add a block first.", fix: true }; }
                return toTab(first, "behavior", "Behavior") || { ring: $("#ss-bindings-host"), fix: true,
                    say: "Found it: no block has a rule, so nothing tells this overlay to change. Pick a recipe here to say what it reacts to." };
            },
            go: "It shouldn't have any"
        },
        rules_on: {
            title: "Its rules are switched on",
            done: function () { return !offRules().length; },
            aim: function () {
                var off = offRules();
                var row = off[0];
                return toTab(row.el, "behavior", "Behavior") || { ring: feedButton(row.feed, "switch"), fix: true,
                    say: (off.length === 1 ? "One rule is" : off.length + " rules are") + " switched off, so " + (off.length === 1 ? "it does" : "they do") +
                        " nothing. Turn this on, unless you switched it off on purpose." };
            },
            auto: function () {
                offRules().forEach(function (r) { ed().editElement(r.el.id, function () { r.feed.enabled = true; }); });
            },
            go: "Leave it off"
        },
        right_alert: {
            title: "It listens to the right alerts",
            done: function () { return !ed().rulesMissingAlerts().length; },
            aim: function () {
                var row = ed().rulesMissingAlerts()[0];
                var el = byId(row.elId);
                return toTab(el, "behavior", "Behavior") || { ring: feedButton(row, "edit"), fix: true,
                    say: "Found it: this rule waits for a kind of alert this overlay never gets, because of its “When an alert is already playing” setting. " +
                        "Edit the rule and pick the alert again, or let me fix it." };
            },
            auto: function () { ed().editModel(function () { ed().moveRulesToThisAlert(); }); }
        }
    };

    function offRules() { return allFeeds().filter(function (r) { return r.feed.enabled === false; }); }
    function controls() { var m = model(); return ((m && m.dynamic_controls) || {}).elements || []; }

    function feedButton(feed, which) {
        return $('.ss-feed[data-feed-id="' + esc(feed.id) + '"] [data-feed-btn="' + which + '"]') || $("#ss-bindings-host");
    }

    function showTab(tab) { var S = shell(); if (S && S.showInspectorTab) { S.showInspectorTab(tab); } }

    function closeSettingsAim() {
        return { ring: $("#ss-settings [data-modal-close]") || $("#ss-settings .ss-modal__x"), say: "Close Template settings.",
            act: { label: "Close it", run: function () { shell().closeSettings(); } } };
    }

    /* A button in one section of Template settings. */
    function sheetAim(section, name, target, say, fix) {
        var S = shell();
        if (!settingsSheet()) { return { ring: $("#ss-rail-settings"), say: "Open Settings in the bar on the left, then " + name + "." }; }
        if (S.settingsSection() !== section) { return { ring: $("#ss-settings-nav-" + section), say: "Pick " + name + "." }; }
        return { ring: target, say: say, fix: !!fix };
    }

    function aimInRuleWindow(s, el, win) {
        var foot = function (what) { return $('.ss-fd [data-fd="' + what + '"]') || $('[data-fd="' + what + '"]'); };
        if (win.elId !== el.id) {
            return { ring: foot("cancel"), say: "This rule belongs to another block. Press Cancel, then click your " + blockName(el.type) + ".", fix: true };
        }
        var feed = win.feed;
        var rail = function (step) { return $('.ss-fd [data-step="' + step + '"]') || $('[data-step="' + step + '"]'); };
        if (s.source === "streamdeck") {
            if (feed.source.kind !== "streamdeck") {
                if (win.step !== "source") { return { ring: rail("source"), say: "Go back to Source." }; }
                return { ring: $('.ss-fd__tab[data-tab="streamdeck"]'), say: "Pick Stream Deck key. That is what starts this rule." };
            }
            if (!feed.source.streamdeck_action || !keysOf()[feed.source.streamdeck_action]) {
                if (win.step !== "source") { return { ring: rail("source"), say: "Go back to Source and pick your key." }; }
                return { ring: $(".ss-fd__card[data-sdkey]") || $('[data-fd="sd-add"]'), say: "Pick your key." };
            }
            if (!s.test(feed)) {
                if (win.step !== "action") { return { ring: rail("action"), say: "Open Action." }; }
                var add = $('.ss-fd__targets [data-target="counter_increment"]');
                return add ? { ring: add, say: "Choose “Add to this counter”." }
                    : { ring: $('[data-fd="add-action"]'), say: "Press Add an action." };
            }
            return { ring: foot("save"), say: "The rule adds 1 each time you press the key. Press Save rule." };
        }
        var hint = s.inside ? s.inside(feed) : null;
        if (hint && hint.step) {
            if (win.step !== hint.step) { return { ring: rail(hint.step), say: hint.say }; }
            return { ring: $('.ss-fd__card[data-kind="' + hint.kind + '"]') || rail(hint.step), say: hint.say };
        }
        if (s.test(feed)) { return { ring: foot("save"), say: hint ? hint.say : "Everything is filled in. Press Save rule." }; }
        return { ring: foot("cancel"), fix: true,
            say: "This rule does something else. Press Cancel, then pick the recipe " + quote(s.recipeName) + "." };
    }

    /* ------------------------------------------------------------ testing in the preview */

    function mockEvent(s) {
        if (s.key) { var key = keysOf()[guideKey()]; return key ? { event: key.event, data: key.default_data || {} } : null; }
        if (s.alert) { return { event: ed().alertEvent(), alert_type: s.alert }; }
        return s.event ? { event: s.event } : null;
    }

    function mockButton(s) {
        var act = mockEvent(s);
        if (!act) { return null; }
        return $$('#ss-preview-mocks [data-mock-event="' + esc(act.event) + '"]').filter(function (b) {
            return !act.alert_type || b.getAttribute("data-mock-alert") === act.alert_type;
        })[0] || null;
    }

    function previewDoc() {
        var f = $("#ss-preview-iframe");
        try { return f && f.contentDocument && f.contentDocument.body ? f.contentDocument : null; } catch (err) { return null; }
    }

    function watchedNodes(s) {
        var doc = previewDoc();
        if (!doc) { return []; }
        if (s.page) { return [doc.body]; }
        /* "Did anything react": every block but the ones that move by themselves. */
        var ids = s.watch === "any"
            ? elementsOf().filter(function (e) { return ["clock", "timer", "marquee"].indexOf(e.type) < 0; }).map(function (e) { return e.id; })
            : (s.watch || []).map(function (role) { return run.roles[role]; });
        return ids.map(function (id) {
            var n = id ? doc.getElementById(id) : null;
            /* A subathon clock ticks by itself; only its "+1:00" says that it reacted. */
            return (n && n.querySelector && n.querySelector(".spore-subathon-added")) || n;
        }).filter(Boolean);
    }

    /* Drawings (confetti, wheels) change pixels, not the page. */
    function pixels(nodes) {
        return nodes.map(function (n) {
            return $$("canvas", n).map(function (c) { try { return c.toDataURL().slice(-400); } catch (err) { return ""; } }).join("|");
        }).join("|");
    }

    function stopTest() {
        if (!run || !run.test) { return; }
        if (run.test.observer) { run.test.observer.disconnect(); }
        clearTimeout(run.test.timer);
        run.test = null;
    }

    /* Watch the preview from now on: { state: "watching" | "unsure", hit }. */
    function startTest(s) {
        stopTest();
        var nodes = watchedNodes(s);
        var test = { state: "watching", nodes: nodes, pixels: pixels(nodes), hit: false };
        run.test = test;
        if (window.MutationObserver && nodes.length) {
            test.observer = new MutationObserver(function () { test.hit = true; });
            nodes.forEach(function (n) {
                test.observer.observe(n, { subtree: true, childList: true, characterData: true, attributes: true });
            });
        }
        test.timer = setTimeout(function () {
            if (run && run.test === test) { test.state = "unsure"; tick(); }
        }, REACT_MS);
    }

    function testReacted() {
        var t = run && run.test;
        return !!(t && t.state === "watching" && (t.hit || (t.nodes.length && t.pixels !== pixels(t.nodes))));
    }

    function onTestSending() {
        var s = run && run.steps[run.at];
        if (s && s.kind === "try") { startTest(s); tick(); }
    }

    /* The event never reached the preview (the editor said so): nothing to watch for. */
    function onTestFailed() {
        if (run && run.test) { stopTest(); tick(); }
    }

    function aimTry(s) {
        if (run.loading) { return { ring: $("#ss-preview-iframe"), say: "Loading the preview…" }; }
        if (!ed().previewOpen()) { return { ring: $("#ss-btn-preview"), say: "Press Preview to open a test window." }; }
        if (run.test && run.test.state === "unsure") {
            return { ring: mockButton(s), say: "I couldn't see a change. Did it react? " + s.expect, fix: true,
                act: { label: "No, nothing happened", run: diagnose } };
        }
        if (run.test && run.test.state === "stuck") {
            return { ring: $("#ss-preview-mocks"), fix: true,
                say: "This overlay has rules, and they are on. Open the block's Behavior tab and press ▶ on the rule: it plays the event that rule waits for. " +
                    "Still nothing? Check the rule's filters, and that the block isn't hidden or empty.",
                act: { label: "Go on anyway", run: function () { stopTest(); run.sticky.unproven = 1; run.sticky[keyOf(s)] = 1; } } };
        }
        if (run.test) { return { ring: $("#ss-preview-iframe"), say: "Watch the preview. " + s.expect }; }
        if (s.any && !$("#ss-preview-mocks [data-mock-event]")) {
            return { ring: $("#ss-preview-mocks"), say: "This overlay has no test buttons, so there is nothing to press here. Check that it looks right in the preview." };
        }
        if (s.any) {
            return { ring: $("#ss-preview-mocks"), say: "Press one of these test buttons, one your overlay should react to." };
        }
        if (!mockEvent(s)) { return { ring: $("#ss-preview-iframe"), say: [s.expect, s.confirm].filter(Boolean).join(" ") }; }
        // The name on the button itself: the user may have called a key something else.
        var press = mockButton(s);
        return { ring: press || $("#ss-preview-mocks"), say: "Press the " + quote((press && press.textContent.trim()) || s.button) + " test button. " + s.expect };
    }

    function autoTry(s) {
        var E = ed();
        var mine = run;
        stopTest();
        run.loading = true;
        var ready = E.readyPreview();
        tick();
        return ready.then(function (ok) {
            mine.loading = false;
            if (run !== mine || run.steps[run.at] !== s || !E.previewOpen()) { return false; }
            var act = mockEvent(s);
            /* The test buttons are made from the overlay's own rules: the first one is as good as any. */
            var first = s.any ? $("#ss-preview-mocks [data-mock-event]") : null;
            if (first) { act = { event: first.getAttribute("data-mock-event"), alert_type: first.getAttribute("data-mock-alert") || undefined }; }
            if (!act) { return true; }
            if (!ok) {
                E.notify({ type: "warning", title: "The preview didn't finish loading", message: "Wait a moment, then try again.", hint: "Reload in the preview window can help." });
                return false;
            }
            return E.sendTest(act);
        });
    }

    /* The test did nothing: look for the reason, then come back here. */
    function diagnose() {
        /* This is that check already: going into it again would never end. */
        if (run.guide.where === "check") { run.test.state = "stuck"; return; }
        var back = snapshot();
        var name = run.template;
        stopTest();
        play({ id: "not_reacting", answers: { template: name }, template: name, back: back });
    }

    /* ------------------------------------------------------------ OBS */

    function obsName() { return run.guide.where === "scene" ? run.scene : run.template; }

    function obsAsk(method, body) {
        var url = OBS_URL;
        var init = { method: method };
        if (method === "GET") {
            url += "?" + Object.keys(body).map(function (k) { return k + "=" + encodeURIComponent(body[k]); }).join("&");
        } else {
            init.headers = { "Content-Type": "application/json" };
            init.body = JSON.stringify(body);
        }
        return fetch(url, init).then(function (r) {
            return r.json().then(function (data) { return r.ok ? data : { error: data.error || "OBS didn't answer." }; });
        }).catch(function () { return { error: "Mycelian didn't answer. Is it still running?" }; });
    }

    function pollObs(full) {
        var o = run.obs = run.obs || { state: null, asked: 0, busy: false, note: "", scene: "" };
        if (o.busy || (!full && Date.now() - o.asked < 3000)) { return; }
        var mine = run;
        o.busy = true;
        o.asked = Date.now();
        var scan = full || !o.state || !o.state.connected;
        obsAsk("GET", { name: obsName(), scan: scan ? "1" : "0" }).then(function (state) {
            o.busy = false;
            if (run !== mine) { return; }
            if (o.state && !scan && !state.error) { state.in_scenes = o.state.in_scenes; }
            var before = JSON.stringify(o.state);
            o.state = state;
            if (state.open || (state.in_scenes || []).length) { stick("obs"); }
            if (JSON.stringify(state) !== before) { run.painted = ""; }
            tick();
        });
    }

    /* The card's body on the OBS step; built again only when OBS's answer changes. */
    function buildObsPanel(host) {
        var o = run.obs || {};
        var st = o.state;
        if (!st) { host.appendChild(node("p", "ss-guide__why", "Checking OBS…")); return; }
        if (st.error) {
            host.appendChild(node("p", "ss-guide__note", st.error));
            host.appendChild(button("ss-btn--sm", "Try again", "refresh", function () { pollObs(true); }));
            return;
        }
        if (st.connected && st.scenes.length) {
            host.appendChild(node("p", "ss-guide__say", "OBS is connected. Pick the OBS scene it belongs in."));
            var pick = node("div", "ss-field ss-guide__field");
            var label = node("label", "", "OBS scene");
            label.htmlFor = "ss-guide-scene";
            var sel = node("select");
            sel.id = "ss-guide-scene";
            st.scenes.forEach(function (name) { var op = node("option", "", name); op.value = name; sel.appendChild(op); });
            sel.value = o.scene || st.current || st.scenes[0];
            sel.addEventListener("change", function () { o.scene = sel.value; });
            pick.appendChild(label);
            pick.appendChild(sel);
            host.appendChild(pick);
            var add = button("ss-btn--primary ss-btn--block", "Add it to OBS", "plus", function () {
                add.disabled = true;
                obsAsk("POST", { name: obsName(), scene: sel.value }).then(function (res) {
                    if (!run) { return; }
                    if (res.ok) { stick("obs"); } else { o.note = res.error || res.message; run.painted = ""; }
                    tick();
                });
            });
            add.setAttribute("data-guide", "obs-add");
            host.appendChild(add);
            if (o.note) { host.appendChild(node("p", "ss-guide__note", o.note)); }
            return;
        }
        host.appendChild(node("p", "ss-guide__say", st.connected ? "OBS has no scenes yet. Make one in OBS, then add this page to it."
            : "Mycelian isn't connected to OBS, so add it by hand:"));
        var ol = node("ol", "ss-guide__list");
        ["In OBS, press + under Sources and pick Browser.", "Paste this address into URL.",
            "Set Width to " + st.width + " and Height to " + st.height + ", then press OK."].forEach(function (t) { ol.appendChild(node("li", "", t)); });
        host.appendChild(ol);
        var row = node("div", "ss-guide__copy");
        var url = node("input");
        url.type = "text";
        url.readOnly = true;
        url.value = st.url;
        url.setAttribute("aria-label", "Overlay address for OBS");
        url.addEventListener("focus", function () { url.select(); });
        row.appendChild(url);
        row.appendChild(button("ss-btn--sm", "Copy", "copy", function (ev) {
            var text = ev.currentTarget.querySelector("span:not(.ss-ic)");
            var ok = function () { text.textContent = "Copied"; };
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(st.url).then(ok, function () { url.focus(); url.select(); });
            } else {
                url.focus();
                url.select();
                try { if (document.execCommand("copy")) { ok(); } } catch (err) { /* selected, ready to copy by hand */ }
            }
        }));
        host.appendChild(row);
        host.appendChild(node("p", "ss-guide__why", "This step finishes by itself when OBS shows the overlay." +
            (st.enabled ? "" : " Tip: connect OBS under Settings → OBS in Mycelian, and next time one click does all this.")));
        host.appendChild(button("ss-btn--sm", "I've added it", "check", function () { stick("obs"); tick(); }));
    }

    /* ------------------------------------------------------------ steps, in order */

    function keyOf(s) { return s.kind + ":" + (s.id || s.role || ""); }
    function kindOf(s) { return KINDS[s.kind]; }

    function stick(kind) {
        run.steps.forEach(function (s) { if (s.kind === kind) { run.sticky[keyOf(s)] = 1; } });
    }

    /* It was done before and isn't any more. */
    function again(s) { return !!run.was[keyOf(s)]; }

    function stepDone(s) {
        if (run.sticky[keyOf(s)]) { return true; }
        try { return !!kindOf(s).done(s); } catch (err) { console.warn("Guide step check failed", keyOf(s), err); return false; }
    }

    /* The first step that isn't done. Saving only counts once everything before it is. */
    function currentIndex() {
        for (var i = 0; i < run.steps.length; i++) { if (!stepDone(run.steps[i])) { return i; } }
        return run.steps.length;
    }

    /* Something outside the step is in the way; null when the step can go on. */
    function guard(s) {
        if (s.kind === "create" || (s.kind === "check" && s.check === "open")) { return null; }
        if (homeVisible()) {
            return { say: "Your overlay is waiting in the editor.", act: { label: "Back to it", run: function () { shell().hideHome(); } } };
        }
        if (run.guide.where === "scene") {
            if (s.kind === "scene_open") { return null; }
            if (!inScenes()) {
                return { ring: $("#ss-rail-scenes"), say: "This guide goes on in Scenes.", fix: true,
                    act: { label: "Back to Scenes", run: function () { scenes().setMode("containers"); } } };
            }
            if (run.scene && scenes().currentRoute() !== run.scene) {
                if (scenes().routes().indexOf(run.scene) < 0) { return goneAim("scene"); }
                return { ring: $("#mc-container-select"), say: "A different scene is open.", fix: true,
                    act: { label: "Open yours", run: function () { scenes().openScene(run.scene); } } };
            }
            return null;
        }
        if (inScenes()) {
            return { ring: $("#ss-mode-templates"), say: "This guide goes on in your overlay, not in Scenes.", fix: true,
                act: { label: "Back to it", run: function () { scenes().setMode("templates"); } } };
        }
        if (!onOwnTemplate()) {
            if (!hasTemplate(run.template)) { return goneAim("overlay"); }
            return { ring: $("#ss-template-select"), say: "A different overlay is open. This guide is about " + quote(run.template) + ".", fix: true,
                act: { label: "Open it", run: openOwn } };
        }
        /* The try step sits beside the preview, and a rule window or settings may be part of a step. */
        var kind = kindOf(s);
        if (ed().ruleWindow() && !kind.ruleWindow) {
            return { ring: $('[data-fd="save"]'), say: "Save this rule or cancel it first." };
        }
        if (settingsSheet() && !kind.sheet && !kind.ruleWindow) { return closeSettingsAim(); }
        return null;
    }

    function goneAim(what) {
        return { say: "The " + what + " this guide was building is gone. Start again to make a new one.", fix: true,
            act: { label: "Start again", run: function () { play({ id: run.guide.id, answers: run.answers }); } } };
    }

    function openOwn() {
        var S = shell();
        return Promise.resolve(inScenes() ? scenes().setMode("templates") : true).then(function (ok) {
            return ok === false ? false : ed().openTemplate(run.template);
        }).then(function (ok) {
            if (ok && S && S.hideHome && homeVisible()) { S.hideHome(); }
            return ok;
        });
    }

    function openCreate() {
        var mine = run;
        var g = run.guide;
        if (run.asking) { return; }
        run.asking = true;
        var name = g.templateName ? g.templateName(run.answers) : g.name;
        Promise.resolve(inScenes() ? scenes().setMode("templates") : true).then(function (ok) {
            return ok === false ? false : ed().confirmLeave();
        }).then(function (ok) {
            mine.asking = false;
            if (!ok || run !== mine || $(".ss-create-overlay")) { return; }
            ed().openCreateDialog({ width: g.size.w, height: g.size.h, alertSystem: g.size.alert, name: freeName(name), title: g.title,
                starter: true, starterEmpty: true,
                onCreated: function (made) {
                    if (run !== mine) { return; }
                    run.template = String(made || (model() || {}).template_name || "");
                    if (shell() && homeVisible()) { shell().hideHome(); }
                    tick();
                } });
        });
    }

    /* ------------------------------------------------------------ the loop */

    function tick() {
        if (!run || !card) { return; }
        if (document.body.classList.contains("ss-tour-running")) { card.hidden = true; hideRing(); return; }
        card.hidden = false;
        if (run.finished) { return; }
        if (onOwnTemplate()) { claimRoles(); }
        var s = run.steps[run.at];
        if (s && s.kind === "scene_new" && !run.scene && run.scenesBefore) {
            var route = scenes().currentRoute();
            if (route && run.scenesBefore.indexOf(route) < 0) { run.scene = route; }
        }
        if (s && s.kind === "try" && testReacted()) { stopTest(); run.sticky[keyOf(s)] = 1; }
        /* Another overlay (or home) is open: nothing can be read from it, so the guide holds its place. */
        var held = s ? guard(s) : null;
        var at = held && run.shown >= 0 ? run.at : currentIndex();
        if (at !== run.at) {
            for (var i = 0; i < at; i++) { run.was[keyOf(run.steps[i])] = 1; }
            if (run.at < at) { stopTest(); }
            run.at = at;
            held = run.steps[at] ? guard(run.steps[at]) : null;
        }
        remember();
        if (at >= run.steps.length) { finish(); return; }
        s = run.steps[at];
        if (s.kind === "obs" && !held) { pollObs(false); }
        var aim = null;
        try { aim = held || kindOf(s).aim(s) || {}; } catch (err) { console.warn("Guide step failed", keyOf(s), err); aim = { say: s.say || "" }; }
        paint(s, aim, !!held);
        moveRing(aim.ring || null);
    }

    function wake() {
        clearInterval(timer);
        timer = run && !run.finished ? setInterval(tick, TICK_MS) : null;
    }

    /* ------------------------------------------------------------ the card */

    function ensureCard() {
        if (card) { return; }
        card = node("section", "ss-guide");
        card.setAttribute("role", "region");
        card.setAttribute("aria-label", "Guide");
        document.body.appendChild(card);
        ring = node("div", "ss-guide-ring");
        ring.setAttribute("aria-hidden", "true");
        ring.style.display = "none";
        document.body.appendChild(ring);
        card.addEventListener("pointerdown", startDrag);
    }

    function dropCard() {
        if (card) { card.remove(); }
        if (ring) { ring.remove(); }
        card = ring = null;
    }

    function head(sub) {
        var h = node("div", "ss-guide__head");
        var ic = node("span", "ss-guide__icon");
        ic.innerHTML = icon(run.guide.icon);
        h.appendChild(ic);
        var t = node("div", "ss-guide__titles");
        t.appendChild(node("b", "", run.guide.title));
        t.appendChild(node("small", "", sub));
        h.appendChild(t);
        var x = node("button", "ss-icon-btn ss-guide__x");
        x.type = "button";
        x.innerHTML = icon("x");
        x.title = run.finished ? "Close" : "Leave this guide. You can go on later.";
        x.setAttribute("aria-label", run.finished ? "Close guide" : "Leave guide, continue later");
        x.addEventListener("click", function () { if (run.finished) { stop(!!run.back); } else { pause(); } });
        h.appendChild(x);
        return h;
    }

    function bar(done, all) {
        var b = node("div", "ss-guide__bar");
        b.setAttribute("role", "progressbar");
        b.setAttribute("aria-valuemin", "0");
        b.setAttribute("aria-valuemax", String(all));
        b.setAttribute("aria-valuenow", String(done));
        b.setAttribute("aria-label", "Guide progress");
        var fill = node("span");
        fill.style.width = Math.round(done / all * 100) + "%";
        b.appendChild(fill);
        return b;
    }

    function paint(s, aim, held) {
        var kind = kindOf(s);
        var manual = held ? null : kind.manual ? kind.manual(s) : kind.go ? kind.go(s) : null;
        var redo = !held && again(s) && s.kind !== "save";
        var sig = [run.at, aim.say, !!aim.fix, aim.act && aim.act.label, manual, held, redo, run.listOpen, run.busy].join("|");
        if (sig === run.painted) { return; }
        var newStep = run.shown !== run.at;
        var focused = card.contains(document.activeElement) ? document.activeElement.getAttribute("data-guide") : null;
        run.painted = sig;
        run.shown = run.at;
        card.textContent = "";
        card.appendChild(head("Step " + (run.at + 1) + " of " + run.steps.length));
        card.appendChild(bar(run.at, run.steps.length));

        var body = node("div", "ss-guide__body" + (newStep ? " is-new" : ""));
        var live = node("div");
        live.setAttribute("aria-live", "polite");
        var title = node("h2", "ss-guide__title", kind.title(s));
        live.appendChild(title);
        if (redo) { live.appendChild(node("p", "ss-guide__note", "This step was done, but it got undone. Do it once more.")); }
        if (aim.say) { live.appendChild(node("p", aim.fix ? "ss-guide__note" : "ss-guide__say", aim.say)); }
        body.appendChild(live);
        var why = s.why || kind.why;
        if (why && !held && !aim.fix) { body.appendChild(node("p", "ss-guide__why", why)); }
        if (kind.panel && !held) { kind.panel(body, s); }
        card.appendChild(body);

        var foot = node("div", "ss-guide__foot");
        var tag = function (b, name) { b.setAttribute("data-guide", name); foot.appendChild(b); return b; };
        if (aim.act) { tag(button(held ? "ss-btn--primary ss-btn--sm" : "ss-btn--sm", aim.act.label, "", function () { act(aim.act.run); }), "act"); }
        if (manual) {
            tag(button("ss-btn--primary ss-btn--sm", manual, "check", function () { stopTest(); run.sticky[keyOf(s)] = 1; tick(); }), "go");
        }
        if (!held && kind.auto && canAuto(s)) {
            tag(button("ss-btn--sm", "Do this step for me", "sparkles", function () { doStep(); }), "auto").disabled = !!run.busy;
        }
        if (aim.ring && !held) { tag(button("ss-btn--ghost ss-btn--sm", "Show me", "eye", showMe), "show"); }
        if (s.skip && !held) { tag(button("ss-btn--ghost ss-btn--sm", "Skip", "", function () { run.sticky[keyOf(s)] = 1; tick(); }), "skip"); }
        if (foot.childNodes.length) { card.appendChild(foot); }
        card.appendChild(stepList());
        if (focused) { var f = $('[data-guide="' + focused + '"]', card) || $(".ss-guide__foot button", card); if (f) { f.focus(); } }
        place();
    }

    /* Steps only the user can do (picking a sound file) have no "Do this step for me". */
    function canAuto(s) {
        if ((s.kind === "set" || s.kind === "look") && !s.put) { return false; }
        if (s.kind === "try") {
            if (ed().previewOpen() && !s.any && !mockEvent(s)) { return false; }
            return !(run.test && run.test.state === "watching");
        }
        return s.kind !== "check" || !!CHECKS[s.check].auto;
    }

    function stepList() {
        var box = node("div", "ss-guide__steps");
        var t = node("button", "ss-guide__toggle", run.listOpen ? "Hide steps" : "All steps");
        t.type = "button";
        t.setAttribute("data-guide", "list");
        t.setAttribute("aria-expanded", run.listOpen ? "true" : "false");
        t.addEventListener("click", function () { run.listOpen = !run.listOpen; tick(); });
        box.appendChild(t);
        if (!run.listOpen) { return box; }
        var ol = node("ol");
        run.steps.forEach(function (s, i) {
            var done = i < run.at || (i > run.at && !kindOf(s).late && onOwnTemplate() && stepDone(s));
            var li = node("li", done ? "is-done" : i === run.at ? "is-now" : "");
            li.innerHTML = '<span class="ss-guide__tick">' + (done ? icon("check") : "") + "</span>";
            li.appendChild(node("span", "", kindOf(s).title(s)));
            if (i === run.at) { li.setAttribute("aria-current", "step"); }
            if (done) { li.appendChild(node("span", "ss-guide__sr", " (done)")); }
            ol.appendChild(li);
        });
        box.appendChild(ol);
        return box;
    }

    function act(fn) {
        Promise.resolve(fn()).then(tick, function (err) { console.warn("Guide action failed", err); tick(); });
        tick();
    }

    /* "Do this step for me". Resolves once the step's own work is over. */
    function doStep() {
        if (!run || run.finished || run.busy) { return Promise.resolve(false); }
        var s = run.steps[run.at];
        var held = guard(s);
        var mine = run;
        run.busy = true;
        var work;
        try { work = held && held.act ? held.act.run() : kindOf(s).auto ? kindOf(s).auto(s) : false; } catch (err) { work = Promise.reject(err); }
        return Promise.resolve(work).catch(function (err) {
            console.warn("Guide step failed", keyOf(s), err);
            var E = ed();
            if (E && E.notify) { E.notify({ type: "warning", title: "That step needs you", message: "Spore Studio couldn't do it by itself. Follow the text on the card." }); }
            return false;
        }).then(function (r) {
            mine.busy = false;
            tick();
            return r !== false;
        });
    }

    /* ------------------------------------------------------------ ring and place */

    function hideRing() { if (ring) { ring.style.display = "none"; } }

    function moveRing(target) {
        var changed = run.target !== target;
        run.target = target;
        if (!ring) { return; }
        if (!target || !shown(target)) { hideRing(); if (changed) { place(); } return; }
        if (changed && target.scrollIntoView && !target.closest("#ss-stage, #mc-canvas")) {
            try { target.scrollIntoView({ block: "nearest" }); } catch (err) { /* older engines */ }
        }
        var r = target.getBoundingClientRect();
        var pad = 5;
        ring.style.display = "";
        ring.style.left = Math.round(r.left - pad) + "px";
        ring.style.top = Math.round(r.top - pad) + "px";
        ring.style.width = Math.round(r.width + pad * 2) + "px";
        ring.style.height = Math.round(r.height + pad * 2) + "px";
        if (changed) { place(); }
    }

    function hits(a, b) { return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom; }

    /* Beside the ring, on the side with room; else the corner that covers the least. Dragged: stays put. */
    function place() {
        if (!card) { return; }
        var vw = window.innerWidth, vh = window.innerHeight, gap = 16;
        var c = card.getBoundingClientRect();
        var spots = [];
        if (run && run.pos) { spots.push([run.pos.x, run.pos.y]); }
        var t = run && run.target && shown(run.target) ? run.target.getBoundingClientRect() : null;
        if (t && !(run && run.pos)) {
            var top = Math.min(Math.max(gap, t.top), vh - c.height - gap);
            var left = Math.min(Math.max(gap, t.left), vw - c.width - gap);
            spots.push([t.right + gap, top], [t.left - c.width - gap, top], [left, t.bottom + gap], [left, t.top - c.height - gap]);
        }
        /* Dialogs sit in the middle: the bottom corners stay clear of them longest. */
        spots.push([gap + 64, vh - c.height - gap], [vw - c.width - gap, vh - c.height - gap], [vw - c.width - gap, 72], [gap + 64, 72]);
        var modal = $$(".ss-create-overlay > .ss-modal, .ss-fd").filter(shown)[0];
        var over = modal && modal.getBoundingClientRect();
        /* What the card shouldn't lie on: the controls of the dialog, or of the page. */
        var busy = $$("button, input, select, textarea", modal || $("#ss-root")).filter(function (n) { return !card.contains(n); })
            .map(function (n) { return n.getBoundingClientRect(); }).filter(function (r) { return r.width > 0 && r.top < vh && r.bottom > 0; });
        var best = null, least = Infinity;
        spots.forEach(function (p, i) {
            if (run && run.pos && i > 0) { return; }
            var box = { left: p[0], top: p[1], right: p[0] + c.width, bottom: p[1] + c.height };
            var out = box.left < 0 || box.top < 0 || box.right > vw || box.bottom > vh;
            var cost = (out ? 100 : 0) + (t && hits(box, t) ? 50 : 0) + (over && hits(box, over) ? 1 : 0) +
                busy.filter(function (r) { return hits(box, r); }).length + i * 0.01;
            if (cost < least) { least = cost; best = p; }
        });
        card.style.left = Math.round(Math.max(4, Math.min(best[0], vw - c.width - 4))) + "px";
        card.style.top = Math.round(Math.max(4, Math.min(best[1], vh - c.height - 4))) + "px";
    }

    function startDrag(ev) {
        if (ev.button || !ev.target.closest || !ev.target.closest(".ss-guide__head") || ev.target.closest("button")) { return; }
        var c = card.getBoundingClientRect();
        var dx = ev.clientX - c.left, dy = ev.clientY - c.top;
        ev.preventDefault();
        function move(e) { run.pos = { x: e.clientX - dx, y: e.clientY - dy }; place(); }
        function up() {
            document.removeEventListener("pointermove", move);
            document.removeEventListener("pointerup", up);
            document.removeEventListener("pointercancel", up);
        }
        document.addEventListener("pointermove", move);
        document.addEventListener("pointerup", up);
        document.addEventListener("pointercancel", up);
    }

    /* Bring the ringed control into view, flash it, and put the keyboard on it. */
    function showMe() {
        var t = run && run.target;
        if (!t) { return; }
        try { t.scrollIntoView({ block: "center" }); } catch (err) { /* older engines */ }
        moveRing(t);
        ring.classList.remove("is-flash");
        void ring.offsetWidth;
        ring.classList.add("is-flash");
        var f = t.matches("button, input, select, textarea, summary, [tabindex]") ? t : t.querySelector("input, select, textarea, button");
        if (f) { try { f.focus({ preventScroll: true }); } catch (err2) { f.focus(); } }
    }

    /* ------------------------------------------------------------ start, leave, finish */

    /*
     * start: { id, answers, template, scene, useOpen, sticky, roles, before, back }. template: build
     * on that one (useOpen) or go on with it (a guide left earlier).
     */
    function play(start) {
        var g = G().byId(start.id);
        if (!g) { return false; }
        closeAsk();
        stop(true);
        var answers = G().defaults(g, start.answers || {});
        var template = start.template || (g.where === "check" ? answers.template : "") || "";
        run = { guide: g, answers: answers, steps: g.steps(answers), template: template, scene: start.scene || "",
            sticky: start.sticky || {}, roles: start.roles || {}, before: start.before || [], was: {},
            scenesBefore: start.scenesBefore || null, keysBefore: start.keysBefore || [],
            back: start.back || null, at: 0, shown: -1, painted: "", target: null, listOpen: false };
        if (start.useOpen) {
            var types = Object.keys(g.roles || {}).map(function (k) { return g.roles[k]; });
            run.before = elementsOf().filter(function (e) { return types.indexOf(e.type) >= 0; }).map(function (e) { return e.id; });
            run.keysBefore = Object.keys(keysOf());
        }
        if (homeVisible() && (g.where === "scene" || start.useOpen)) { shell().hideHome(); }
        dropTourOffer();
        if (g.where === "scene" && !run.scenesBefore) { listScenes(run); }
        ensureCard();
        if (pill) { pill.hidden = true; }
        tick();
        wake();
        if (!run || run.finished) { return true; }
        if (run.steps[run.at].kind === "create" && !start.resumed) { openCreate(); }
        if (card.scrollIntoView && !$(".ss-create-overlay")) {
            var first = $(".ss-guide__foot button", card);
            if (first) { try { first.focus({ preventScroll: true }); } catch (err) { /* not focusable */ } }
        }
        return true;
    }

    /* The scenes there were before this guide, so an old one isn't taken for the new one. */
    function listScenes(mine) {
        fetch("/api/spore-studio/containers").then(function (r) { return r.ok ? r.json() : {}; }).catch(function () { return {}; }).then(function (data) {
            mine.scenesBefore = (data.containers || []).map(function (c) { return String(c.route); });
            if (run === mine) { tick(); }
        });
    }

    function snapshot() {
        return { v: 1, id: run.guide.id, answers: run.answers, template: run.template, scene: run.scene, sticky: run.sticky, roles: run.roles,
            before: run.before, scenesBefore: run.scenesBefore || undefined, keysBefore: run.keysBefore.length ? run.keysBefore : undefined, at: run.at, of: run.steps.length,
            back: run.back || undefined };
    }

    function remember() {
        var text = JSON.stringify(snapshot());
        if (text !== run.stored) { run.stored = text; prefs().set(PREF, text); }
    }

    function left() {
        var raw = prefs().get(PREF);
        if (!raw) { return null; }
        try {
            var data = JSON.parse(raw);
            return data && data.v === 1 && G().byId(data.id) ? data : null;
        } catch (err) { return null; }
    }

    /* The guide's scene got another web address: it is still the same scene. */
    function sceneRenamed(from, to) {
        if (run) {
            for (var r = run; r; r = r.back) { if (r.scene === from) { r.scene = to; } }
            tick();
            return;
        }
        var data = left();
        if (data && data.scene === from) { data.scene = to; prefs().set(PREF, JSON.stringify(data)); }
    }

    /* Leave the guide where it is; the pill and the home screen offer to go on. */
    function pause() {
        remember();
        stop(true);
        refreshOffers();
        var E = ed();
        if (E && E.notify) { E.notify({ type: "info", title: "Guide paused", message: "Go on any time from “Continue” or All templates." }); }
    }

    /* keep: leave the saved progress alone. */
    function stop(keep) {
        stopTest();
        clearInterval(timer);
        timer = null;
        run = null;
        dropCard();
        if (!keep) { prefs().set(PREF, null); }
        refreshOffers();
    }

    function forget() { prefs().set(PREF, null); refreshOffers(); }

    /* Pick a left guide up again: its overlay is opened first. */
    function resume() {
        var data = left();
        if (!data) { return Promise.resolve(false); }
        closeAsk();
        var S = shell(), E = ed();
        var ready = Promise.resolve(true);
        if (data.scene && scenes()) {
            ready = Promise.resolve(scenes().setMode("containers", data.scene)).then(function (ok) {
                return ok && scenes().routes().indexOf(data.scene) >= 0 && scenes().currentRoute() !== data.scene ? scenes().openScene(data.scene) : ok;
            });
        } else if (data.template && hasTemplate(data.template)) {
            ready = Promise.resolve(inScenes() ? scenes().setMode("templates") : true).then(function (ok) {
                return ok === false ? false : E.openTemplate(data.template);
            });
        }
        return ready.then(function (ok) {
            if (ok === false) { return false; }
            if (S && homeVisible() && (data.template || data.scene)) { S.hideHome(); }
            data.resumed = true;
            return play(data);
        });
    }

    function doneList() {
        try { return JSON.parse(prefs().get(DONE_PREF) || "[]") || []; } catch (err) { return []; }
    }

    function finish() {
        var g = run.guide;
        var list = doneList();
        if (list.indexOf(g.id) < 0) { prefs().set(DONE_PREF, JSON.stringify(list.concat(g.id))); }
        run.finished = true;
        clearInterval(timer);
        timer = null;
        hideRing();
        run.target = null;
        prefs().set(PREF, run.back ? JSON.stringify(run.back) : null);
        card.textContent = "";
        card.appendChild(head("Done"));
        card.appendChild(bar(1, 1));
        var body = node("div", "ss-guide__body is-new");
        var unproven = !!run.sticky.unproven;
        var live = node("div");
        live.setAttribute("aria-live", "polite");
        live.appendChild(node("h2", "ss-guide__title", unproven ? "One thing is left" : g.where === "check" ? "Every check passed" : "It's ready for your stream"));
        live.appendChild(node("p", "ss-guide__say", unproven ? quote(run.template) + " has rules and is in OBS, but no test changed it yet. Look at the rule and its block again."
            : g.where === "check" ? quote(run.template) + " has working rules, reacts to tests, and is in OBS."
            : quote(run.scene || run.template) + " is saved and in OBS."));
        body.appendChild(live);
        var tips = (g.tips ? g.tips(run.answers) : []);
        if (tips.length) {
            var ul = node("ul", "ss-guide__list");
            tips.forEach(function (t) { ul.appendChild(node("li", "", t)); });
            body.appendChild(ul);
        }
        var back = run.back;
        if (!back && (g.next || []).length) {
            body.appendChild(node("h3", "ss-guide__h3", "What next?"));
            var more = node("div", "ss-guide__next");
            g.next.map(G().byId).filter(Boolean).forEach(function (n) {
                var b = button("ss-btn--sm", n.title, n.icon, function () { openAsk({ id: n.id }); });
                b.setAttribute("data-next", n.id);
                more.appendChild(b);
            });
            body.appendChild(more);
        }
        card.appendChild(body);
        var foot = node("div", "ss-guide__foot");
        if (back) {
            foot.appendChild(button("ss-btn--primary ss-btn--sm", "Back to " + quote(G().byId(back.id).title), "chevron_left", function () { stop(true); resume(); }));
        } else {
            foot.appendChild(button("ss-btn--primary ss-btn--sm", "Done", "check", function () { stop(); }));
        }
        foot.firstChild.setAttribute("data-guide", "finish");
        card.appendChild(foot);
        place();
        try { foot.firstChild.focus({ preventScroll: true }); } catch (err) { /* not focusable */ }
        refreshOffers();
    }

    /* ------------------------------------------------------------ the "How do I…?" window */

    function closeAsk() {
        if (!ask) { return; }
        var a = ask;
        ask = null;
        a.release();
        a.frame.overlay.remove();
    }

    /* "New here? Take the tour" has its answer. */
    function dropTourOffer() {
        var later = $("#ss-tour-prompt [data-act=later]");
        if (later) { later.click(); }
    }

    /* opts: { query } to search, or { id, answers } to go straight to a guide's questions. */
    function openAsk(opts) {
        opts = opts || {};
        var U = ui();
        if (!U || !U.modalFrame) { return; }
        closeAsk();
        var S = shell();
        if (S && S.closeMenu) { S.closeMenu(); }
        dropTourOffer();
        var frame = U.modalFrame({ icon: "compass", title: "How do I…?",
            sub: "Say what you want on stream. Spore Studio builds it with you, step by step." });
        frame.card.classList.add("ss-ask");
        document.body.appendChild(frame.overlay);
        ask = { frame: frame, query: opts.query || "", release: U.wireModal(frame.overlay, closeAsk) };
        frame.overlay.addEventListener("keydown", function (ev) {
            if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); closeAsk(); }
        });
        if (opts.id && G().byId(opts.id)) { showSetup(G().byId(opts.id), opts.answers || {}); } else { showSearch(); }
    }

    function setHead(title, sub, iconName) {
        var c = ask.frame.card;
        $(".ss-modal__title", c).textContent = title;
        $(".ss-modal__sub", c).textContent = sub;
        $(".ss-modal__icon", c).innerHTML = icon(iconName);
    }

    /* A list row for a guide (the window and the home screen use the same one). */
    function guideRow(g, onPick) {
        var b = node("button", "ss-ask__row");
        b.type = "button";
        b.setAttribute("data-guide-id", g.id);
        var ic = node("span", "ss-ask__icon");
        ic.innerHTML = icon(g.icon);
        b.appendChild(ic);
        var t = node("span", "ss-ask__text");
        t.appendChild(node("b", "", g.title));
        t.appendChild(node("small", "", g.about));
        b.appendChild(t);
        if (doneList().indexOf(g.id) >= 0) { b.appendChild(node("span", "ss-ask__done", "Done")); }
        b.addEventListener("click", onPick);
        return b;
    }

    function showSearch() {
        var f = ask.frame;
        setHead("How do I…?", "Say what you want on stream. Spore Studio builds it with you, step by step.", "compass");
        f.body.textContent = "";
        f.foot.textContent = "";
        f.foot.hidden = true;
        var data = !run && left();
        if (data) {
            var more = node("div", "ss-ask__continue");
            more.appendChild(node("span", "", "Not finished: " + G().byId(data.id).title));
            more.appendChild(button("ss-btn--primary ss-btn--sm", "Continue", "play", function () { resume(); }));
            f.body.appendChild(more);
        }
        var input = node("input", "ss-ask__input");
        input.type = "search";
        input.placeholder = "How can I make a sub goal?";
        input.setAttribute("aria-label", "What do you want to make?");
        input.autocomplete = "off";
        input.value = ask.query;
        var wrap = node("div", "ss-field");
        wrap.appendChild(input);
        f.body.appendChild(wrap);
        var note = node("p", "ss-ask__note");
        note.setAttribute("aria-live", "polite");
        f.body.appendChild(note);
        var list = node("div", "ss-ask__list");
        f.body.appendChild(list);
        var found;
        function paintResults() {
            ask.query = input.value;
            found = G().match(input.value);
            note.textContent = found.empty ? "Pick a goal, or type your question."
                : found.sure ? (found.results.length > 1 ? "Best match first." : "This one fits.") : "There is no guide for exactly that. These come closest:";
            list.textContent = "";
            found.results.forEach(function (r) {
                list.appendChild(guideRow(r.guide, function () { showSetup(r.guide, r.answers); }));
            });
        }
        input.addEventListener("input", paintResults);
        input.addEventListener("keydown", function (ev) {
            if (ev.key === "Enter" && !found.empty && found.sure) {
                ev.preventDefault();
                ev.stopPropagation(); // or the questions that open now take it as their own Enter
                showSetup(found.results[0].guide, found.results[0].answers);
            } else if (ev.key === "ArrowDown") {
                var first = $(".ss-ask__row", list);
                if (first) { ev.preventDefault(); first.focus(); }
            }
        });
        list.addEventListener("keydown", function (ev) {
            var step = { ArrowDown: 1, ArrowUp: -1 }[ev.key];
            if (!step) { return; }
            var rows = $$(".ss-ask__row", list);
            var to = rows[rows.indexOf(document.activeElement) + step];
            ev.preventDefault();
            (to || input).focus();
        });
        paintResults();
        setTimeout(function () { if (ask && document.contains(input)) { input.focus(); } }, 40);
    }

    /* The open template can take this guide's blocks. */
    function openFits(g) {
        var E = ed();
        return !!(!g.where && model() && !E.isLegacy());
    }

    function showSetup(g, given) {
        var f = ask.frame;
        var values = G().defaults(g, given);
        setHead(g.title, g.about, g.icon);
        f.body.textContent = "";
        f.foot.textContent = "";
        f.foot.hidden = false;
        var where = "new";
        var fields = node("div");
        var error = node("div", "ss-form-error");
        error.setAttribute("role", "alert");
        error.hidden = true;

        function cards(label, options, current, onPick) {
            var wrap = node("div", "ss-field");
            var cap = node("label", "", label);
            cap.id = "ss-ask-l" + Math.random().toString(36).slice(2, 8);
            wrap.appendChild(cap);
            var group = node("div", "ss-radio-cards ss-ask__cards");
            group.setAttribute("role", "radiogroup");
            group.setAttribute("aria-labelledby", cap.id);
            options.forEach(function (o, i) {
                var on = o.value === current;
                var b = node("button", "ss-radio-card" + (on ? " is-on" : ""));
                b.type = "button";
                b.setAttribute("role", "radio");
                b.setAttribute("aria-checked", on ? "true" : "false");
                b.setAttribute("data-value", o.value);
                b.tabIndex = on ? 0 : -1;
                b.appendChild(node("b", "", o.label));
                if (o.sub) { b.appendChild(node("small", "", o.sub)); }
                b.addEventListener("click", function () { onPick(o.value); });
                b.addEventListener("keydown", function (ev) {
                    var step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
                    if (!step) { return; }
                    ev.preventDefault();
                    onPick(options[(i + step + options.length) % options.length].value);
                });
                group.appendChild(b);
            });
            wrap.appendChild(group);
            return wrap;
        }

        function paintFields(focusKey) {
            fields.textContent = "";
            (g.ask || []).forEach(function (q) {
                if (q.when && !q.when(values)) { return; }
                var wrap;
                if (q.type === "choice") {
                    wrap = cards(q.label, q.options, values[q.key], function (v) { values[q.key] = v; paintFields(q.key); });
                } else {
                    wrap = node("div", "ss-field");
                    var id = "ss-ask-" + q.key;
                    var cap = node("label", "", q.label);
                    cap.htmlFor = id;
                    wrap.appendChild(cap);
                    var input;
                    if (q.type === "template") {
                        input = node("select");
                        lists().spore.forEach(function (n) { var op = node("option", "", n); op.value = n; input.appendChild(op); });
                        var m = model();
                        values[q.key] = values[q.key] || (m && !m.legacy ? m.template_name : "") || lists().spore[0] || "";
                    } else {
                        input = node("input");
                        input.type = q.type;
                        if (q.type === "number") { input.min = q.min; input.max = q.max; input.step = q.part ? "any" : "1"; }
                    }
                    input.id = id;
                    input.value = values[q.key] == null ? "" : String(values[q.key]);
                    input.addEventListener(q.type === "template" ? "change" : "input", function () { values[q.key] = input.value; });
                    wrap.appendChild(input);
                }
                wrap.setAttribute("data-ask", q.key);
                fields.appendChild(wrap);
            });
            if (openFits(g)) {
                var m2 = model();
                var w = cards("Where should it go?", [
                    { value: "new", label: "A new overlay", sub: "Recommended. Nothing you have changes." },
                    { value: "open", label: "Add it to " + quote(m2.template_name), sub: "Its blocks go beside the ones already there." }
                ], where, function (v) { where = v; paintFields("where"); });
                w.setAttribute("data-ask", "where");
                fields.appendChild(w);
            }
            if (focusKey) {
                var on = $('[data-ask="' + focusKey + '"] [aria-checked="true"]', fields);
                if (on) { on.focus(); }
            }
        }

        function problem() {
            var bad = null;
            (g.ask || []).some(function (q) {
                if (q.when && !q.when(values)) { return false; }
                var v = String(values[q.key] == null ? "" : values[q.key]).trim();
                if (q.type === "number") {
                    var n = Number(v);
                    if (!v || !isFinite(n) || (!q.part && Math.round(n) !== n) || n < q.min || n > q.max) {
                        bad = [q, (q.part ? "Type a number from " : "Type a whole number from ") + q.min + " to " + q.max + "."];
                    } else { values[q.key] = n; }
                } else if (q.type === "template" && !v) {
                    bad = [q, "You have no Spore Studio templates yet."];
                } else if (!v && !q.optional && q.type === "text") {
                    bad = [q, "This one can't be empty."];
                }
                return !!bad;
            });
            return bad;
        }

        function begin() {
            var bad = problem();
            $$("[aria-invalid]", fields).forEach(function (n) { n.removeAttribute("aria-invalid"); });
            error.hidden = !bad;
            if (bad) {
                error.textContent = bad[1];
                var input = document.getElementById("ss-ask-" + bad[0].key);
                if (input) { input.setAttribute("aria-invalid", "true"); input.focus(); }
                return;
            }
            var open = where === "open" && openFits(g);
            play({ id: g.id, answers: values, useOpen: open, template: open ? model().template_name : "" });
        }

        paintFields();
        f.body.appendChild(fields);
        f.body.appendChild(error);
        f.body.onkeydown = function (ev) {
            if (ev.key === "Enter" && ev.target.tagName === "INPUT") { ev.preventDefault(); begin(); }
        };
        var back = button("", "All guides", "chevron_left", showSearch);
        back.setAttribute("data-ask-do", "back");
        f.foot.appendChild(back);
        var go = button("ss-btn--primary", g.where === "check" ? "Start checking" : "Start building", "play", begin);
        go.setAttribute("data-ask-do", "start");
        f.foot.appendChild(go);
        setTimeout(function () {
            if (!ask || !document.contains(go)) { return; }
            ($("input, select, [aria-checked='true']", fields) || go).focus();
        }, 40);
    }

    /* ------------------------------------------------------------ offers to go on */

    /* What the home screen shows on top: the ask box, a few goals and an unfinished guide. */
    function renderHome(host) {
        host.textContent = "";
        var data = !run && left();
        if (data) {
            var row = node("div", "ss-ask__continue");
            row.appendChild(node("span", "", "Not finished: " + G().byId(data.id).title + " (step " + (Math.min(data.at || 0, (data.of || 1) - 1) + 1) + " of " + (data.of || "?") + ")"));
            var no = button("ss-btn--ghost ss-btn--sm", "Dismiss", "", function () {
                forget();
                var box = $("input", host);
                if (box) { box.focus(); }
            });
            var yes = button("ss-btn--primary ss-btn--sm", "Continue", "play", function () { resume(); });
            yes.setAttribute("data-guide", "resume");
            row.appendChild(no);
            row.appendChild(yes);
            host.appendChild(row);
        }
        var form = node("form", "ss-hm-ask__form");
        var box = node("label", "ss-hm-ask__box");
        box.innerHTML = icon("compass");
        var input = node("input");
        input.type = "search";
        input.placeholder = "How can I make a sub goal?";
        input.setAttribute("aria-label", "How do I…? Say what you want to make");
        input.autocomplete = "off";
        box.appendChild(input);
        form.appendChild(box);
        var go = button("ss-btn--primary", "Show me how", "");
        go.type = "submit";
        form.appendChild(go);
        form.addEventListener("submit", function (ev) { ev.preventDefault(); openAsk({ query: input.value }); });
        host.appendChild(form);
        var chips = node("div", "ss-hm-ask__chips");
        ["follow_alert", "sub_goal", "starting_soon", "not_reacting"].map(G().byId).forEach(function (g) {
            chips.appendChild(button("ss-btn--ghost ss-btn--sm", g.title, g.icon, function () { openAsk({ id: g.id }); }));
        });
        chips.appendChild(button("ss-btn--ghost ss-btn--sm", "All guides", "", function () { openAsk(); }));
        host.appendChild(chips);
    }

    function refreshOffers() {
        var data = !run && left();
        if (!pill) {
            pill = node("div", "ss-guide-pill");
            pill.hidden = true;
            document.body.appendChild(pill);
        }
        pill.textContent = "";
        pill.hidden = !data || homeVisible();
        if (data) {
            var go = button("ss-btn--sm", "Continue: " + G().byId(data.id).title, "compass", function () { resume(); });
            go.setAttribute("data-guide", "resume");
            pill.appendChild(go);
            var x = node("button", "ss-icon-btn");
            x.type = "button";
            x.title = "Forget this guide";
            x.setAttribute("aria-label", "Forget this guide");
            x.innerHTML = icon("x");
            x.addEventListener("click", forget);
            pill.appendChild(x);
        }
        var host = $("#ss-home .ss-hm-ask");
        var on = document.activeElement;
        /* Not while a question is being typed there. */
        if (host && !(on && on.tagName === "INPUT" && host.contains(on))) { renderHome(host); }
    }

    /* ------------------------------------------------------------ wiring */

    function askFromApp(id) { if (G().byId(id)) { openAsk({ id: id }); } }

    function init() {
        document.addEventListener("spore-studio:test-sending", onTestSending);
        document.addEventListener("spore-studio:test-failed", onTestFailed);
        document.addEventListener("spore-studio:scene-renamed", function (ev) { sceneRenamed(ev.detail.from, ev.detail.to); });
        document.addEventListener("spore-studio:home", function () { if (run) { tick(); } else { refreshOffers(); } });
        window.addEventListener("resize", function () { if (run) { tick(); place(); } });
        window.addEventListener("message", function (ev) {
            var data = ev.data || {};
            if (data.source === "mycelian-host" && data.type === "spore-guide" && window.parent !== window && ev.source === window.parent) { askFromApp(data.guide); }
        });
        if (prefs().on) { prefs().on(PREF, function () { if (!run) { refreshOffers(); } }); }
        refreshOffers();
        /* Opened for a guide (?guide=…): once the editor has its templates. */
        var wanted = "";
        try { wanted = new URLSearchParams(window.location.search).get("guide") || ""; } catch (err) { /* no address */ }
        if (!wanted || !G().byId(wanted)) { return; }
        var tries = 40;
        (function wait() {
            tries -= 1;
            if (model() || homeVisible() || tries <= 0) { askFromApp(wanted); return; }
            setTimeout(wait, 250);
        })();
    }

    window.SporeGuideRunner = {
        ask: openAsk,
        start: function (id, answers, opts) { return play(Object.assign({ id: id, answers: answers || {} }, opts || {})); },
        resume: resume,
        renderHome: renderHome,
        running: function () { return !!run; },
        doStep: doStep,
        _state: function () { return run; },
        _internals: { KINDS: KINDS, tick: tick, openCreate: openCreate, stop: stop, pause: pause, left: left, clone: clone }
    };

    if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", init); } else { init(); }
})();
