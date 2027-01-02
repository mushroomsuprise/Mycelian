// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// Boots the editor with the guides, a backend that can create templates and scenes, and a stand-in OBS.

import assert from "node:assert/strict";
import { bootEditor, blankModel } from "./editor_env.mjs";
import { settle, plain } from "./env.mjs";

const SCRIPTS = ["guides.js", "guide_engine.js", "container_tools.js", "container_editor.js"];
const BUILTIN = ["alerts", "chat"];

// A backend that can create templates and scenes, and an OBS that answers like the test says.
export async function boot(opts = {}) {
    const models = Object.assign({}, opts.models || {});
    const containers = opts.containers || {};
    const obs = Object.assign({ connected: true, enabled: true, scenes: ["Live", "Break"], current: "Live", in_scenes: [], open: false,
        url: "http://127.0.0.1:5000/x", width: 800, height: 200, added: [] }, opts.obs || {});
    const sent = [];
    const json = (init) => JSON.parse(init.body);
    const list = () => ({ spore_templates: Object.keys(models), legacy_templates: [] });
    const s = await bootEditor(Object.assign({
        template: Object.keys(models)[0] || "", scripts: SCRIPTS, models,
        templates: undefined,
        routes: [
            ["/api/spore-studio/templates", list],
            [/\/api\/spore-studio\/model\//, (u) => {
                const m = models[decodeURIComponent(u.split("/model/")[1].split("?")[0])];
                return m ? plain(m) : { status: 404, body: { error: "gone" } };
            }],
            ["/api/spore-studio/save", (u, init) => { const m = json(init).model; models[m.template_name] = plain(m); return { ok: true, template_name: m.template_name }; }],
            ["/api/spore-studio/create", (u, init) => {
                const b = json(init);
                const name = b.name || b.template_name;
                models[name] = blankModel(name, { alert_system: b.alert_system, design: { width: b.design_width || b.width, height: b.design_height || b.height } });
                return { ok: true, template_name: name, model: plain(models[name]) };
            }],
            ["/api/spore-studio/preview/emit", (u, init) => { sent.push(json(init)); return { ok: true }; }],
            ["/api/spore-studio/obs-link", (u, init) => {
                if (init && init.method === "POST") {
                    obs.added.push(json(init));
                    return opts.obsAdd || { ok: true, message: "Added" };
                }
                return opts.obsStatus ? opts.obsStatus() : plain(obs);
            }],
            ["/api/spore-studio/container-templates", () => ({ spore: Object.keys(models), builtin: BUILTIN, legacy: [] })],
            ["/api/spore-studio/containers/save", (u, init) => { const c = json(init).container; containers[c.route] = c; return { container: plain(c) }; }],
            ["/api/spore-studio/containers/create", (u, init) => {
                const b = json(init);
                containers[b.route] = { name: b.name, route: b.route, width: b.width, height: b.height, background: "transparent", spacing: 0, snap: 10, enabled: true, slots: [] };
                return { container: plain(containers[b.route]) };
            }],
            [/\/api\/spore-studio\/containers\/[^/]+$/, (u) => plain(containers[decodeURIComponent(u.split("/").pop())]) || { status: 404, body: { error: "gone" } }],
            ["/api/spore-studio/containers", () => ({ containers: Object.values(containers).map((c) => ({ name: c.name, route: c.route, enabled: true, width: c.width, height: c.height, template_count: c.slots.length, templates: c.slots.map((x) => x.template) })) })],
        ],
    }, opts.boot || {}));
    const R = s.win.SporeGuideRunner;
    // The preview page: there once the editor gave the frame its address, unless the test says it isn't.
    const page = { up: opts.previewUp !== false };
    const frame = s.$("#ss-preview-iframe");
    Object.defineProperty(frame, "contentWindow", { configurable: true, get: () => page.up && /_cb=/.test(frame.src || "")
        ? { document: { readyState: "complete" }, location: { search: "?" + frame.src.split("?")[1] }, socket: { connected: true } } : null });
    return Object.assign(s, {
        R, models, containers, obs, sent, page, G: s.win.SporeGuides,
        run: () => R._state(),
        step: () => { const r = R._state(); return r && r.steps[r.at]; },
        card: () => s.doc.querySelector(".ss-guide"),
        text: () => { const c = s.doc.querySelector(".ss-guide"); return c ? c.textContent : ""; },
        tick: async () => { R._internals.tick(); await settle(6); },
        async press(what) {
            const b = s.doc.querySelector('.ss-guide [data-guide="' + what + '"]');
            assert.ok(b, "no " + what + " button on: " + s.doc.querySelector(".ss-guide").textContent);
            b.click();
            await settle(12);
            s.clock.tick(100);
            await settle(12);
            // "Do this step for me" on a test waits for the preview page.
            for (let i = 0; i < 10 && s.page.up && R._state() && R._state().busy; i++) { s.clock.tick(200); await settle(8); }
        },
    });
}

export const keyOf = (st) => st.kind + ":" + (st.id || st.role || "");

// Every combination of a guide's choices (numbers and texts keep their defaults).
export function combos(guide) {
    return (guide.ask || []).filter((q) => q.type === "choice").reduce((rows, q) =>
        rows.flatMap((row) => q.options.map((o) => Object.assign({}, row, { [q.key]: o.value }))), [{}]);
}

// Press "Do this step for me" until the guide is done; returns the steps it went through.
export async function playThrough(s) {
    const seen = [];
    for (let i = 0; i < 60; i++) {
        await s.tick();
        const r = s.run();
        if (!r || r.finished) { return seen; }
        const st = s.step();
        const key = keyOf(st);
        seen.push(key);
        assert.ok(seen.filter((k) => k === key).length < 6, "stuck on " + key + ": " + s.text());
        if (st.kind === "obs") { await s.tick(); await s.press("obs-add"); continue; }
        if (st.kind === "try") {
            if (!s.win.SporeStudioEditor.previewOpen()) { s.win.SporeStudioEditor.openPreview(); await settle(6); await s.tick(); }
            if (s.doc.querySelector('.ss-guide [data-guide="go"]')) { await s.press("go"); continue; }
            await s.press("auto");
            if (s.run() && s.run().test) { s.run().test.hit = true; }
            continue;
        }
        if (s.doc.querySelector('.ss-guide [data-guide="auto"]')) { await s.press("auto"); } else { await s.press(st.skip ? "skip" : "go"); }
    }
    throw new Error("guide never ended: " + seen.join(" "));
}
