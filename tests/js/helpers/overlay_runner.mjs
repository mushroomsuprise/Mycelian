// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Runs a compiled Spore Studio overlay (the whole page: its DOM, the boilerplate's main script
// with the data runtime and the generated rules) in a fake browser window with a fake socket
// and clock, plays a scenario and records what the page shows.
//
// Used by tests/test_spore_rules_parity.py (it compiles the overlays):
//   node tests/js/helpers/overlay_runner.mjs <job.json>
// job.json: {"pages": {"<name>": "<path to compiled html>"}, "scenario": [steps], "settings": {}}
// steps: ["recv", event, data] | ["tick", ms] | ["snap"] | ["eval", code]
//        | ["twitch_reply", data, "other"?] (answers the page's last twitch-api-request)
// Prints {"<name>": [snapshot, ...]} as JSON.

import fs from "node:fs";
import { pathToFileURL } from "node:url";
import { makeWindow, loadScript, makeIo, run } from "./env.mjs";

/* Jinja the compiled page uses: {{ Name }}, {{ Name | default(x) }}, ...|tojson, ...|safe, and the
   typed texts' ...|spore_text (printed as they are: no test here has tags in them). */
export function renderJinja(src, settings = {}) {
    return src.replace(/\{\{ (.*?)\|spore_text if "spore_text" is filter else \1\|safe \}\}/g, "{{ $1|safe }}")
        .replace(/\{\{\s*([\w.]+)\s*(?:\|\s*default\(\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[^)]*?)\s*\))?\s*(\|\s*tojson)?\s*(\|\s*safe)?\s*\}\}/g,
        (_m, name, literal, tojson) => {
            let fallback = "";
            if (literal !== undefined) {
                if (literal.startsWith('"')) { fallback = JSON.parse(literal); }
                else if (literal === "true" || literal === "false") { fallback = literal === "true"; }
                else if (literal !== "" && !isNaN(Number(literal))) { fallback = Number(literal); }
                else { fallback = literal.replace(/^'|'$/g, ""); }
            }
            const value = Object.prototype.hasOwnProperty.call(settings, name) ? settings[name] : fallback;
            return tojson ? JSON.stringify(value) : String(value);
        });
}

function splitPage(html) {
    const bodyStart = html.indexOf(">", html.search(/<body[\s>]/i)) + 1;
    const bodyEnd = html.lastIndexOf("</body>");
    const scripts = [];
    const re = /<script([^>]*)>([\s\S]*?)<\/script>/gi;
    let m;
    while ((m = re.exec(html))) {
        const src = /\bsrc\s*=\s*["']([^"']+)["']/i.exec(m[1]);
        scripts.push(src ? { src: src[1] } : { code: m[2] });
    }
    const body = html.slice(bodyStart, bodyEnd).replace(/<script[^>]*>[\s\S]*?<\/script>/gi, "");
    return { body, scripts };
}

/* A seeded Math.random, the same sequence on every page. */
const SEEDED_RANDOM = `(function () {
    var s = 123456789;
    Math.random = function () { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; };
})();`;

export function openPage(html, settings = {}) {
    const page = splitPage(renderJinja(html, settings));
    const win = makeWindow({ url: "http://127.0.0.1:5000/parity" });
    win.document.body.innerHTML = page.body;
    run(win, SEEDED_RANDOM);
    const socket = makeIo()("http://x");
    socket.connected = true;
    win.MycelianLog = { init() {}, log() {}, warn() {}, error() {} };
    win.sporeDbGet = (path, cb) => { win.__dbGets = (win.__dbGets || 0) + 1; cb(win.__dbStats || {}); };
    for (const s of page.scripts) {
        if (s.src) {
            if (s.src.endsWith("/chat_memory.js")) { loadScript(win, "assets/default_assets/chat_memory.js", { expose: false }); }
            if (s.src.endsWith("/alert_queue.js")) {
                loadScript(win, "assets/default_assets/alert_queue.js", { expose: false });
                win.MycelianOverlay.connect = () => socket;
            }
            continue;
        }
        if (/MycelianLog\.init/.test(s.code) && s.code.length < 200) { continue; }
        if (!win.MycelianOverlay) { win.MycelianOverlay = {}; }
        if (!win.MycelianOverlay.connect) { win.MycelianOverlay.connect = () => socket; }
        run(win, s.code);
    }
    return { win, socket, clock: win.__clock, doc: win.document };
}

function snapshot(p) {
    const out = { t: p.clock.now, elements: {}, counters: {}, emitted: [] };
    for (const el of p.doc.querySelectorAll(".spore-element")) {
        const img = el.tagName === "IMG" ? el : el.querySelector("img");
        const rows = el.querySelectorAll(".spore-list-row").filter((r) => !r.classList.contains("spore-list-leaving"));
        out.elements[el.id] = {
            hidden: el.getAttribute("data-spore-hidden") === "true",
            text: el.querySelectorAll(".spore-element").length ? null : el.textContent.replace(/\s+/g, " ").trim(),
            classes: String(el.className || "").split(/\s+/).filter(Boolean).sort().join(" "),
            left: el.style.left || "", top: el.style.top || "",
            /* As a browser keeps it: "10.0px" and "10px" are the same length. */
            transform: String(el.style.transform || "").replace(/(\d)\.0+(?=[^\d])/g, "$1"),
            img: img ? img.getAttribute("src") || "" : null,
            media: (() => {
                const v = el.tagName === "VIDEO" ? el : el.querySelector("video");
                if (!v) { return undefined; }
                const s = v.querySelector("source");
                return (s ? s.getAttribute("src") : v.getAttribute("src")) || "";
            })(),
            rows: rows.length ? rows.map((r) => r.textContent.trim()) : undefined,
            wheel: el.getAttribute("data-spore-wheel-rot") || undefined,
        };
    }
    const counters = p.win.__sporeCounters || {};
    for (const k of Object.keys(counters)) { out.counters[k] = counters[k]; }
    out.emitted = p.socket.emitted.map((e) => {
        const data = e[1] && typeof e[1] === "object" ? Object.assign({}, e[1]) : e[1];
        if (data && typeof data === "object") { delete data.requestId; }
        return [e[0], data];
    });
    out.dbGets = p.win.__dbGets || 0;
    return out;
}

export function play(html, scenario, settings) {
    const p = openPage(html, settings);
    const snaps = [];
    for (const step of scenario) {
        if (step[0] === "recv") { p.socket._recv(step[1], JSON.parse(JSON.stringify(step[2] || {}))); }
        else if (step[0] === "tick") { p.clock.tick(step[1]); }
        else if (step[0] === "snap") { snaps.push(snapshot(p)); }
        else if (step[0] === "eval") { run(p.win, step[1]); }
        else if (step[0] === "twitch_reply") {
            /* Answer the page's own Twitch API request (each page names its request its way). */
            const asked = p.socket.emitted.filter((e) => e[0] === "twitch-api-request").pop();
            const rid = asked && asked[1] ? asked[1].requestId : "none";
            p.socket._recv("twitch-api-response", Object.assign({ requestId: step[2] === "other" ? "someone_else" : rid }, step[1] || {}));
        }
    }
    return snaps;
}

if (import.meta.url === pathToFileURL(process.argv[1] || "").href) {
    const job = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
    const result = {};
    for (const [name, file] of Object.entries(job.pages)) {
        result[name] = play(fs.readFileSync(file, "utf8"), job.scenario, job.settings || {});
    }
    process.stdout.write(JSON.stringify(result));
}
