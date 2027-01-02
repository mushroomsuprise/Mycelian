/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Turning a block on the canvas: the round handle next to the selected block, and the geometry of a
 * turned block for dragging, snapping and resizing.
 *
 * A block's own rotation is el.rotation (degrees, clockwise, around its middle). Its X, Y, W and H
 * stay those of the block before it is turned. editor.js calls init() with what the handle needs;
 * studio_floatbar.js calls place() whenever the selection, the zoom or the view may have changed.
 */
(function () {
    "use strict";

    var STEP = 15;            /* degrees per step with Shift */
    var PULL = 3;             /* this close to straight (or 45) it clicks in place */
    var OUT_PX = 20;          /* from the block's edge to the middle of the handle */
    var HALF_PX = 11;         /* half the size of the handle */
    var EDGE_PX = 14;         /* the handle stays this far inside the visible canvas */

    var H = null;
    var handle = null;
    var turn = null;          /* the turn in progress */
    var side = 1;             /* 1: at the block's bottom edge, -1: at its top edge */

    function style() { return window.SporeBlockStyle; }
    function turnOf(el) { return style().rotationOf(el); }
    function rad(deg) { return deg * Math.PI / 180; }

    /* ------------------------------------------------------------ geometry */

    /* The upright box around a box turned by deg. */
    function outerBox(box, deg) {
        if (!deg) { return box; }
        var c = Math.abs(Math.cos(rad(deg))), s = Math.abs(Math.sin(rad(deg)));
        var w = box.w * c + box.h * s, h = box.w * s + box.h * c;
        function tidy(n) { return Math.round(n * 1000) / 1000; }
        return Object.assign({}, box, { x: tidy(box.x + (box.w - w) / 2), y: tidy(box.y + (box.h - h) / 2), w: tidy(w), h: tidy(h) });
    }

    /* The smallest X and Y a block on the canvas may have. Below 0 for a turned block whose corner
       is further in than its X and Y say, so it can still be put against the edge. */
    function minPosition(el) {
        var deg = turnOf(el), size = (el && el.size) || {};
        if (!deg) { return { x: 0, y: 0 }; }
        var out = outerBox({ x: 0, y: 0, w: Number(size.w) || 0, h: Number(size.h) || 0 }, deg);
        return { x: Math.min(0, -Math.floor(out.x)) , y: Math.min(0, -Math.floor(out.y)) };
    }

    /* Where a turned block goes when it is resized from orig to box (both as if it were straight), so
       the opposite edge stays where it is on screen. m: how the block is drawn ({a, b, c, d}). */
    function resizedPosition(orig, box, m) {
        var dx = box.x + box.w / 2 - orig.x - orig.w / 2, dy = box.y + box.h / 2 - orig.y - orig.h / 2;
        return {
            x: Math.round(orig.x + orig.w / 2 + m.a * dx + m.c * dy - box.w / 2),
            y: Math.round(orig.y + orig.h / 2 + m.b * dx + m.d * dy - box.h / 2)
        };
    }

    /* A free angle as the block takes it: whole degrees, steps of 15 with Shift, or pulled straight. */
    function settle(deg, step, pull) {
        var n = step ? Math.round(deg / STEP) * STEP : Math.round(deg);
        var near = Math.round(deg / 45) * 45;
        if (!step && pull && Math.abs(deg - near) <= PULL) { n = near; }
        return turnOf({ rotation: n });
    }

    /* ------------------------------------------------------------ the model and the block's look */

    /* Sets the rotation; 0 takes it out, so the block is saved as one that was never turned. */
    function set(el, deg) {
        var n = turnOf({ rotation: deg });
        if (n) { el.rotation = n; } else { delete el.rotation; }
        return n;
    }

    /* Draws the rotation on top of the transforms the node already has. */
    function paint(node, el) {
        var deg = turnOf(el);
        if (!deg) { node.removeAttribute("data-spore-rotate"); return; }
        node.setAttribute("data-spore-rotate", String(deg));
        node.style.transform = style().withRotation(node, node.style.transform, node.style.transformOrigin);
    }

    /* ------------------------------------------------------------ the handle */

    function middle(node) {
        var r = node.getBoundingClientRect();
        return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    }

    /* How the block is turned on screen: its own rotation and that of the containers it is in. */
    function screenTurn(el) {
        var deg = 0;
        for (var up = el, guard = 0; up && guard < 24; up = H.parentOf(up), guard++) { deg += turnOf(up); }
        return deg;
    }

    function ensureHandle() {
        if (handle && handle.isConnected) { return handle; }
        var host = document.querySelector(".ss-panel-canvas");
        if (!host || !H) { return null; }
        handle = document.createElement("div");
        handle.id = "ss-turn-handle";
        handle.className = "ss-turn-handle";
        handle.hidden = true;
        handle.tabIndex = 0;
        handle.setAttribute("role", "slider");
        handle.setAttribute("aria-label", "Rotation");
        handle.setAttribute("aria-valuemin", "-180");
        handle.setAttribute("aria-valuemax", "180");
        handle.innerHTML = (window.SporeUI && window.SporeUI.icon ? window.SporeUI.icon("rotate") : "") +
            '<span class="ss-turn-handle__deg" aria-hidden="true"></span>';
        var words = "Drag to turn the block. Shift: steps of 15°. Double-click: straight again.";
        if (window.SporeStudioTips && window.SporeStudioTips.bind) { window.SporeStudioTips.bind(handle, words); }
        else { handle.title = words; }
        var bar = document.getElementById("ss-floatbar"), wrap = document.getElementById("ss-canvas-wrap");
        host.insertBefore(handle, bar && bar.parentNode === host ? bar.nextSibling : (wrap && wrap.parentNode === host ? wrap.nextSibling : null));
        handle.addEventListener("mousedown", begin);
        handle.addEventListener("dblclick", function () { var el = H.selected(); if (el) { apply(el, 0); } });
        handle.addEventListener("keydown", onKey);
        return handle;
    }

    function say(deg) {
        handle.setAttribute("aria-valuenow", String(deg));
        handle.setAttribute("aria-valuetext", deg + " degrees");
        handle.querySelector(".ss-turn-handle__deg").textContent = deg + "°";
    }

    /* One finished change from a key or a double click. */
    function apply(el, deg) {
        if (turnOf(el) === turnOf({ rotation: deg })) { return; }
        H.flushHistory();
        say(set(el, deg));
        H.changed(el);
    }

    function onKey(ev) {
        var way = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[ev.key];
        var el = H.selected();
        if (ev.key === "Escape" && !turn) { ev.preventDefault(); ev.stopPropagation(); H.focusCanvas(); return; }
        if (!el || ev.ctrlKey || ev.metaKey || ev.altKey || !(way || ev.key === "Home")) { return; }
        ev.preventDefault();
        ev.stopPropagation();
        var now = turnOf(el);
        var next = !way ? 0 : ev.shiftKey ? (way > 0 ? Math.floor(now / STEP) + 1 : Math.ceil(now / STEP) - 1) * STEP : now + way;
        if (turnOf({ rotation: next }) === now) { return; }
        set(el, next);
        say(turnOf(el));
        H.changing(el);
    }

    /* Puts the handle next to the selected block, or hides it. el: the one selected block, or null.
       area: the visible part of the canvas. Returns the handle's box on screen, or null. */
    function place(el, area) {
        var b = ensureHandle();
        if (!b || turn) { return null; }
        // One block at a time: several selected ones have no common middle to turn around.
        var E = window.SporeStudioEditor;
        if (E && E.selectedIds && E.selectedIds().length > 1) { el = null; }
        var node = el && area && H.canTurn(el) ? H.nodeOf(el) : null;
        var at = node ? spot(el, node, area) : null;
        if (!at) {
            if (b === document.activeElement) { H.focusCanvas(); }
            b.hidden = true;
            return null;
        }
        b.hidden = false;
        say(turnOf(el));
        move(at);
        return { left: at.x - HALF_PX, top: at.y - HALF_PX, right: at.x + HALF_PX, bottom: at.y + HALF_PX };
    }

    function move(at) {
        var hr = handle.parentNode.getBoundingClientRect();
        handle.style.left = Math.round(at.x - hr.left) + "px";
        handle.style.top = Math.round(at.y - hr.top) + "px";
    }

    /* The middle of the block's bottom edge, a little outside it; its top edge when it stands on its
       head or there is no room, and inside the block when there is none there either. */
    function spot(el, node, area) {
        var deg = screenTurn(el);
        if (!turn) { side = Math.abs(turnOf({ rotation: deg })) > 135 ? -1 : 1; }
        var c = middle(node), half = (Number(el.size && el.size.h) || 0) / 2 * H.zoom();
        function at(way, out) {
            var r = Math.max(0, half + out) * way;
            return { x: c.x - Math.sin(rad(deg)) * r, y: c.y + Math.cos(rad(deg)) * r };
        }
        function seen(p) {
            return p.x >= area.left + EDGE_PX && p.x <= area.right - EDGE_PX && p.y >= area.top + EDGE_PX && p.y <= area.bottom - EDGE_PX;
        }
        if (turn) { return at(side, OUT_PX); }
        var spots = [at(side, OUT_PX), at(-side, OUT_PX), at(side, -OUT_PX), at(-side, -OUT_PX)];
        var found = spots.filter(seen)[0] || null;
        if (found === spots[1]) { side = -side; }
        return found;
    }

    /* ------------------------------------------------------------ dragging the handle */

    function listen(on) {
        var fn = on ? "addEventListener" : "removeEventListener";
        document[fn]("mousemove", onMove);
        document[fn]("mouseup", end);
        document[fn]("contextmenu", end);
        window[fn]("blur", end);
    }

    function angleTo(x, y) {
        var host = turn.node.offsetParent || H.stage();
        var p = H.pointIn(host, x, y), c = H.pointIn(host, turn.center.x, turn.center.y);
        return Math.atan2(p.y - c.y, p.x - c.x) * 180 / Math.PI;
    }

    function begin(ev) {
        var el = H.selected(), node = el && H.nodeOf(el);
        if (ev.button || !node) { return; }
        ev.preventDefault();
        ev.stopPropagation();
        H.flushHistory();
        turn = { el: el, node: node, from: turnOf(el), had: el.rotation, center: middle(node), buttons: !!ev.buttons, turned: 0 };
        turn.last = angleTo(ev.clientX, ev.clientY);
        listen(true);
        H.gesture({ kind: "turn", cancel: cancel });
        if (window.SporeStudioTips && window.SporeStudioTips.hide) { window.SporeStudioTips.hide(); }
        H.look();
    }

    function onMove(ev) {
        if (!turn) { return; }
        if (turn.buttons && typeof ev.buttons === "number" && !(ev.buttons & 1)) { end(); return; }
        // The canvas may have been redrawn meanwhile (a picture that finished loading).
        if (!turn.node.isConnected) { turn.node = H.nodeOf(turn.el) || turn.node; }
        var now = angleTo(ev.clientX, ev.clientY), step = now - turn.last;
        turn.last = now;
        // From here on it lets the pointer through, so its tooltip stays away. (Not sooner: a double
        // click has to land on it.)
        handle.classList.add("is-turning");
        // Across the left side the angle jumps from 180 to -180.
        turn.turned += step > 180 ? step - 360 : step < -180 ? step + 360 : step;
        say(set(turn.el, settle(turn.from + turn.turned, ev.shiftKey, H.snaps(ev))));
        H.repaint(turn.el, turn.node);
        move(spot(turn.el, turn.node, null));
    }

    function end() {
        if (!turn) { return; }
        var done = turn;
        listen(false);
        turn = null;
        handle.classList.remove("is-turning");
        H.gesture(null);
        if (turnOf(done.el) !== done.from) { H.changed(done.el); }
        H.look();
    }

    // Esc: the block goes back to how it was.
    function cancel() {
        if (!turn) { return; }
        if (turn.had === undefined) { delete turn.el.rotation; } else { turn.el.rotation = turn.had; }
        say(turn.from);
        H.repaint(turn.el, turn.node);
        end();
    }

    window.SporeRotateTool = {
        init: function (host) { H = host; },
        place: place,
        turning: function () { return !!turn; },
        turnOf: turnOf, set: set, paint: paint,
        outerBox: outerBox, minPosition: minPosition, resizedPosition: resizedPosition, settle: settle
    };
})();
