/*
 * Spore Studio: several blocks selected at once.
 *
 * state.selectedId stays what it always was, the one main block, so everything that reads it
 * keeps working. state.multi = {main, ids} holds the whole selection, and only counts while its
 * ``main`` is still state.selectedId: code that picks another block by setting state.selectedId
 * is back to one block without knowing about this file.
 *
 * A selection never holds a block together with the container it sits in (the container already
 * brings it along). Every action on the selection is one undo step. Templates made outside
 * Spore Studio keep one block at a time.
 *
 * editor.js loads this first and lends it what it needs through bind().
 */
(function () {
    "use strict";

    var H = null;            /* what editor.js lends, see bindMultiSelect() there */
    var A = window.SporeArrange;
    var DRAG_PX = 5;
    var BOX_PX = 4;
    var anchorId = null;     /* where a Shift+click range in Layers starts */
    var saidCount = 0;

    function bind(host) { H = host; }

    /* ------------------------------------------------------------------ the selection */

    function ready() { return !!(H && H.state && H.state.model && !H.isLegacyModel()); }
    function elements() { return (H && H.state.model && H.state.model.elements) || []; }
    function byId(id) { return H.elementByIdFromModel(id); }

    /* In model order (back to front), without blocks whose container is in the list too. */
    function outermost(list) {
        var inside = {};
        list.forEach(function (id) { Object.assign(inside, H.collectSubtreeIds(id)); });
        return elements().map(function (e) { return e.id; }).filter(function (id) {
            return list.indexOf(id) >= 0 && !inside[id];
        });
    }

    /* Every selected block's id, back to front. [] with nothing selected. */
    function ids() {
        var s = H && H.state;
        if (!s || !s.model || !s.selectedId) { return []; }
        var m = s.multi;
        if (!m || m.main !== s.selectedId || H.isLegacyModel()) { return [s.selectedId]; }
        var out = outermost(m.ids);
        return out.indexOf(s.selectedId) < 0 ? [s.selectedId] : out;
    }

    function count() { return ids().length; }
    function several() { return count() > 1; }
    function has(id) { return !!id && ids().indexOf(id) >= 0; }
    /* True when ``id`` is one of several selected blocks: an action on it is for all of them. */
    function groupHas(id) { return several() && has(id); }
    function blocks() { return ids().map(byId).filter(Boolean); }

    /* The ids to keep with an undo step, or null for one block. */
    function forHistory() { return several() ? ids() : null; }

    /* Put a selection in place without drawing anything. main: the main block (else the last one). */
    function put(list, main) {
        var out = outermost((list || []).filter(function (id) { return !!byId(id); }));
        var s = H.state;
        s.selectedId = out.length ? (out.indexOf(main) >= 0 ? main : out[out.length - 1]) : null;
        s.multi = out.length > 1 && !H.isLegacyModel() ? { main: s.selectedId, ids: out } : null;
        return out;
    }

    function set(list, main) {
        put(list, main);
        H.selectionChanged();
        say();
        return ids();
    }

    /* Add a block to the selection, or take it out. Its container or what is in it makes room. */
    function toggle(id) {
        if (!ready() || !byId(id)) { return ids(); }
        var now = ids();
        anchorId = id;
        if (now.indexOf(id) >= 0) {
            var left = now.filter(function (x) { return x !== id; });
            return set(left, H.state.selectedId === id ? null : H.state.selectedId);
        }
        var inside = H.collectSubtreeIds(id);
        now = now.filter(function (x) { return !inside[x] && !H.collectSubtreeIds(x)[id]; });
        return set(now.concat([id]), id);
    }

    /* Shift+click in Layers: everything between the last picked row and this one. */
    function range(order, id) {
        if (!ready()) { return ids(); }
        var from = order.indexOf(has(anchorId) ? anchorId : H.state.selectedId);
        var to = order.indexOf(id);
        if (to < 0) { return ids(); }
        if (from < 0) { anchorId = id; return set([id], id); }
        anchorId = order[from];
        return set(order.slice(Math.min(from, to), Math.max(from, to) + 1), id);
    }

    function anchor(id) { anchorId = id; }

    /* Hidden in the editor or locked (its own mark or its container's): a click can't pick it. */
    function pickable(id) { return !H.layerFlagEffective("h", id) && !H.layerFlagEffective("l", id); }

    /* Ctrl/Cmd+A: every block on the canvas itself that a click could pick. */
    function selectAll() {
        if (!ready()) { return false; }
        var roots = H.layerTree().roots.filter(function (e) { return !H.isLegacyElement(e) && pickable(e.id); });
        if (!roots.length) { return false; }
        set(roots.map(function (e) { return e.id; }), H.state.selectedId);
        return true;
    }

    /* Screen readers hear how many blocks are selected. */
    function say() {
        var n = count();
        if (n === saidCount) { return; }
        saidCount = n;
        announce(n > 1 ? n + " blocks selected" : "");
    }

    /* Read out by screen readers. */
    function announce(text) {
        var box = document.getElementById("ss-selection-live");
        if (!box) {
            box = document.createElement("div");
            box.id = "ss-selection-live";
            box.className = "ss-sr-only";
            box.setAttribute("role", "status");
            document.body.appendChild(box);
        }
        box.textContent = text;
    }

    /* ------------------------------------------------------------------ boxes and moving */

    function sizeOf(el) { return { w: Number(el.size && el.size.w) || 0, h: Number(el.size && el.size.h) || 0 }; }

    /* A distance or point turned by deg around 0,0. */
    function spun(x, y, deg) {
        if (!deg) { return { x: x, y: y }; }
        var c = Math.cos(deg * Math.PI / 180), s = Math.sin(deg * Math.PI / 180);
        return { x: x * c - y * s, y: x * s + y * c };
    }

    /* A block's box in canvas pixels as if it were straight, and how far it is turned there: its
       own rotation and that of the containers it sits in. */
    function flatBox(el) {
        var s = sizeOf(el);
        var around = H.turnAround(el);
        var box = { id: el.id, w: s.w, h: s.h, turn: H.rotate.turnOf(el) + around };
        if (!around) { return Object.assign(box, H.layoutPointOnStage(el)); }
        // A turned container carries its blocks around its own middle.
        var at = el.position || {};
        var x = (Number(at.x) || 0) + s.w / 2, y = (Number(at.y) || 0) + s.h / 2;
        for (var up = parentOf(el), guard = 0; up && guard < 24; up = parentOf(up), guard++) {
            var size = sizeOf(up), inset = H.containerContentInset(up.id), from = up.position || {};
            var p = spun(x + inset.x - size.w / 2, y + inset.y - size.h / 2, H.rotate.turnOf(up));
            x = (Number(from.x) || 0) + size.w / 2 + p.x;
            y = (Number(from.y) || 0) + size.h / 2 + p.y;
        }
        return Object.assign(box, { x: x - s.w / 2, y: y - s.h / 2 });
    }

    /* The upright box a block takes up on the canvas, wherever it sits. */
    function stageBox(el) {
        var b = flatBox(el);
        return H.rotate.outerBox({ id: b.id, x: b.x, y: b.y, w: b.w, h: b.h }, b.turn);
    }

    /* The same inside its container (or on the canvas), with the block at ``at``. */
    function ownBox(el, at) {
        var p = at || el.position || {}, s = sizeOf(el);
        return H.rotate.outerBox({ id: el.id, x: Number(p.x) || 0, y: Number(p.y) || 0, w: s.w, h: s.h }, H.rotate.turnOf(el));
    }

    /* What keepInside() stops at 0 for a block on the canvas: how far it is from its smallest X and Y. */
    function edgeBox(el, at) {
        var p = at || el.position || {}, least = H.rotate.minPosition(el);
        return { x: (Number(p.x) || 0) - least.x, y: (Number(p.y) || 0) - least.y, w: 1, h: 1 };
    }

    function parentOf(el) { return byId(H.pidNorm(el.parent_id)) || null; }

    /* dx, dy: in canvas pixels. */
    function moveBy(el, dx, dy) {
        if (!dx && !dy) { return false; }
        var p = el.position || {};
        var was = { x: Number(p.x) || 0, y: Number(p.y) || 0 };
        var parent = parentOf(el);
        var around = H.turnAround(el);
        var by = spun(dx, dy, -around);
        var to = { x: was.x + by.x, y: was.y + by.y };
        // The box around a turned block has fractions; its X and Y stay whole.
        if (around || H.rotate.turnOf(el)) { to = { x: Math.round(to.x), y: Math.round(to.y) }; }
        if (!parent) {
            // On the canvas itself blocks stay inside the top and left edge, like a drag.
            var least = H.rotate.minPosition(el);
            to = { x: Math.max(least.x, to.x), y: Math.max(least.y, to.y) };
        }
        if (to.x === was.x && to.y === was.y) { return false; }
        el.position = to;
        if (parent) { H.syncPlacementFromPosition(el, parent); }
        return true;
    }

    function stays(el) { return H.layerFlagEffective("l", el.id) || H.isPlaced(el); }

    /* The selected blocks that may move: locked ones, and ones their container arranges, stay where they are. */
    function movers() {
        return blocks().filter(function (el) { return !stays(el) && !H.isLegacyElement(el); });
    }

    /* None of them can move: say why. */
    function tellNoneMoves() {
        if (!blocks().some(H.isPlaced)) { H.notifyLayerLocked(H.state.selectedId); return; }
        H.notify({
            type: "info", title: "These blocks can't be moved together",
            message: "Their container arranges them, so it decides where they are.",
            hint: "Move one at a time to change the order, or set the container's Arrange to Free.", dedupe: "multi_placed"
        });
    }

    function rootsOf(list) { return list.filter(function (el) { return !parentOf(el); }); }

    /* After the blocks changed: draw them and make it one undo step. */
    function done(later) {
        H.renderStage();
        H.renderInspector();
        if (later) { H.pushHistoryDebounced(); } else { H.pushHistory(); }
        H.modelTouch();
    }

    /* Arrow keys. True when it handled the key. */
    function nudge(dx, dy) {
        var list = movers();
        if (!list.length) { tellNoneMoves(); return true; }
        var d = A.keepInside(rootsOf(list).map(function (el) { return edgeBox(el); }), dx, dy);
        if (!d.dx && !d.dy) { return true; }
        list.forEach(function (el) { moveBy(el, d.dx, d.dy); });
        done(true);
        return true;
    }

    /* ------------------------------------------------------------------ align and distribute */

    /* One block: to the canvas, or to the container it sits in (its anchor follows). */
    function alignOne(el, how) {
        var parent = parentOf(el);
        var before = JSON.stringify([el.position, el.placement]);
        var sideways = how === "left" || how === "center" || how === "right";
        if (parent) {
            H.ensurePlacementDefaults(el);
            if (sideways) { el.placement.anchor_h = how; el.placement.offset_x = 0; }
            else { el.placement.anchor_v = how === "middle" ? "center" : how; el.placement.offset_y = 0; }
            H.applyPlacementToPosition(el, parent);
            if (H.rotate.turnOf(el)) {
                // The anchor is about the straight block: bring the edge you see to the container's.
                var s = sizeOf(el), out = ownBox(el), at = el.position;
                var x = how === "left" ? out.x - at.x : how === "right" ? out.x + out.w - at.x - s.w : 0;
                var y = how === "top" ? out.y - at.y : how === "bottom" ? out.y + out.h - at.y - s.h : 0;
                el.position = { x: Math.round(at.x - x), y: Math.round(at.y - y) };
                H.syncPlacementFromPosition(el, parent);
            }
        } else {
            var canvas = H.canvasDesignSize();
            var d = A.align([stageBox(el)], how, { x: 0, y: 0, w: canvas.w, h: canvas.h })[0];
            moveBy(el, d.dx, d.dy);
        }
        return JSON.stringify([el.position, el.placement]) !== before;
    }

    function canAlign() { return ready() && count() > 0 && movers().length > 0; }
    function canDistribute() { return ready() && count() > 2 && movers().length > 0; }

    function applyMoves(moves) {
        var changed = false;
        moves.forEach(function (m) {
            var el = byId(m.id);
            if (el && !stays(el) && moveBy(el, m.dx, m.dy)) { changed = true; }
        });
        return changed;
    }

    /* how: left, center, right, top, middle, bottom. Several blocks line up with each other. */
    function align(how) {
        if (!canAlign() || A.ALIGNS.indexOf(how) < 0) { return false; }
        H.flushHistory();
        var list = blocks();
        var changed = list.length === 1 ? alignOne(list[0], how) : applyMoves(A.align(list.map(stageBox), how));
        if (changed) { done(); }
        return changed;
    }

    /* The same space between the selected blocks, sideways ("x") or up and down ("y"). */
    function distribute(axis) {
        if (!canDistribute()) { return false; }
        H.flushHistory();
        var changed = applyMoves(A.distribute(blocks().map(stageBox), axis));
        if (changed) { done(); }
        return changed;
    }

    /* ------------------------------------------------------------------ order, hide, lock, delete */

    /* New order of the siblings for "forward" | "backward" | "front" | "back", or null (no change). */
    function reordered(tree, sibs, picked, how) {
        var out = sibs.slice();
        function isIn(el) { return picked.indexOf(el.id) >= 0; }
        if (how === "front" || how === "back") {
            var mine = sibs.filter(isIn);
            var rest = sibs.filter(function (e) { return !isIn(e); });
            out = how === "front" ? rest.concat(mine) : mine.concat(rest);
        } else {
            var dir = how === "forward" ? 1 : -1;
            // The one nearest to where they go moves first, so they keep their order.
            for (var i = dir > 0 ? out.length - 1 : 0; i >= 0 && i < out.length; i -= dir) {
                if (!isIn(out[i])) { continue; }
                var to = H.layerZStep(tree, out, i, dir);
                if (to === i || isIn(out[to])) { continue; }
                var el = out.splice(i, 1)[0];
                out.splice(to, 0, el);
            }
        }
        return out.some(function (e, i) { return e !== sibs[i]; }) ? out : null;
    }

    function orderPlan(how) {
        var tree = H.layerTree();
        var picked = ids();
        var seen = {};
        var changed = false;
        picked.forEach(function (id) {
            var pid = H.layerParentId(tree, tree.byId[id]) || "";
            if (seen[pid]) { return; }
            seen[pid] = true;
            var next = reordered(tree, pid ? tree.kids[pid] || [] : tree.roots, picked, how);
            if (!next) { return; }
            changed = true;
            if (pid) { tree.kids[pid] = next; } else { tree.roots = next; }
        });
        return changed ? tree : null;
    }

    function canOrder(how) { return ready() && !!orderPlan(how); }

    function order(how) {
        if (!ready()) { return false; }
        H.flushHistory();
        var tree = orderPlan(how);
        if (!tree) { return false; }
        H.state.model.elements = H.flattenLayerTree(tree);
        H.pushHistory();
        H.renderAll();
        H.modelTouch();
        return true;
    }

    function allMarked(kind) {
        return ids().every(function (id) { return kind === "h" ? H.isEditorHidden(id) : H.isLocked(id); });
    }

    /* kind "h" hides in the editor, "l" locks: all of them, or none when all were. */
    function toggleMark(kind) { return H.setLayerFlag(kind, ids(), !allMarked(kind)); }

    function remove() {
        if (!ready() || !count()) { return false; }
        H.flushHistory();
        var gone = ids();
        H.removeElementAndDescendants(gone);
        H.normalizeParentLinksAndReorderLive();
        put([], null);
        H.pushHistory(gone);
        H.renderAll();
        H.modelTouch();
        say();
        return true;
    }

    /* ------------------------------------------------------------------ put in a container */

    /* A new container around the selected blocks, in front where the front one of them was. */
    function wrap() {
        if (!ready() || !count()) { return null; }
        H.rememberSelection();
        var list = blocks().filter(function (el) { return !H.isLegacyElement(el) && el.size; });
        if (!list.length) { return null; }
        var tree = H.layerTree();
        var pid = H.layerParentId(tree, list[0]);
        if (list.some(function (el) { return H.layerParentId(tree, el) !== pid; })) { pid = null; }
        // All in one container: measured in there. Else on the canvas, where they also keep the turn
        // of a container they come out of.
        var flat = list.map(function (el) {
            return pid ? { x: Number(el.position.x) || 0, y: Number(el.position.y) || 0, turn: H.rotate.turnOf(el) } : flatBox(el);
        });
        var u = A.union(list.map(function (el) { return pid ? ownBox(el) : stageBox(el); }));
        var ux = Math.floor(u.x), uy = Math.floor(u.y);
        // The place in the stack: the front block's, or that of the outer container it sits in.
        var front = list[list.length - 1];
        while (H.layerParentId(tree, front) !== pid && H.layerParentId(tree, front)) { front = tree.byId[H.layerParentId(tree, front)]; }
        var parent = pid ? tree.byId[pid] : null;
        var box = H.newContainer({
            x: ux, y: uy, w: Math.max(1, Math.ceil(u.x + u.w - ux)), h: Math.max(1, Math.ceil(u.y + u.h - uy))
        }, parent, list);
        var all = elements();
        all.splice(all.indexOf(front) + 1, 0, box);
        list.forEach(function (el, i) {
            el.parent_id = box.id;
            el.position = { x: Math.round(flat[i].x - ux), y: Math.round(flat[i].y - uy) };
            if (flat[i].turn !== H.rotate.turnOf(el)) { H.rotate.set(el, flat[i].turn); }
            // A fresh anchor: the old one was about the container it came out of.
            delete el.placement;
            delete el.stack_free;
            H.ensurePlacementDefaults(el);
            H.syncPlacementFromPosition(el, box);
        });
        H.normalizeParentLinksAndReorderLive();
        put([box.id], box.id);
        H.pushHistory();
        H.renderAll();
        H.modelTouch();
        say();
        return box.id;
    }

    /* ------------------------------------------------------------------ dragging on the canvas */

    /*
     * A press on one of several selected blocks: dragging moves them all by the same distance.
     * onClick: let go without moving. They go into (or out of) a container together when they
     * sit side by side in one place; blocks from different containers each stay in their own.
     */
    function beginDrag(ev, node, el, onClick) {
        H.flushHistory();
        H.setPressed(true);
        var stage = document.getElementById("ss-stage");
        var list = movers();
        var mates = list.map(function (e) { return e.id; });
        // Blocks in another container that is turned go the same way on screen.
        var turns = list.map(function (e) { return H.turnAround(el) - H.turnAround(e); });
        var pid = H.pidNorm(el.parent_id) || null;
        var together = list.every(function (e) { return (H.pidNorm(e.parent_id) || null) === pid; });
        var d = {
            x: ev.clientX, y: ev.clientY, lastX: ev.clientX, lastY: ev.clientY,
            buttons: !!ev.buttons, moved: false,
            pick: together ? H.canvasDropPicker(stage, node, el, ev.clientX, ev.clientY, mates) : null,
            at: list.map(function (e) { return { x: Number(e.position.x) || 0, y: Number(e.position.y) || 0 }; }),
            scroll0: H.canvasScrollMark(),
            scroller: H.canvasEdgeScroller(function (last) { onMove(last); })
        };
        H.focusCanvas();
        listen(true);

        function listen(on) {
            var fn = on ? "addEventListener" : "removeEventListener";
            document[fn]("mousemove", onMove);
            document[fn]("mouseup", onUp);
            document[fn]("contextmenu", onUp);
            window[fn]("blur", onBlur);
        }
        function nodeOf(e) { return H.domNodeForCanvasElement(stage, e.id); }
        function raise(on) {
            list.forEach(function (e) {
                var n = nodeOf(e);
                while (n && n.classList && n.classList.contains("ss-element")) {
                    n.classList.toggle("ss-element--dragging", on);
                    n = n.parentNode;
                }
            });
        }
        function place(dx, dy) {
            list.forEach(function (e, i) {
                var by = spun(dx, dy, turns[i]);
                e.position = { x: d.at[i].x + (turns[i] ? Math.round(by.x) : dx), y: d.at[i].y + (turns[i] ? Math.round(by.y) : dy) };
                var n = nodeOf(e);
                if (n) {
                    n.style.left = e.position.x + "px";
                    n.style.top = e.position.y + "px";
                }
            });
        }
        function start() {
            d.moved = true;
            raise(true);
            // A block that is only turned has a known box; one with transform rules doesn't.
            var moved = list.some(function (e) { var n = nodeOf(e); return n && n.style.transform && !H.onlyTurned(e); });
            d.snap = together && !moved ? H.canvasSnapContext(el, node, mates) : null;
            d.union = A.union(list.map(function (e, i) { return ownBox(e, d.at[i]); }));
            d.roots = A.union(list.map(function (e, i) { return parentOf(e) ? null : edgeBox(e, d.at[i]); }).filter(Boolean));
            H.setCanvasGesture({ kind: "move", cancel: cancel });
        }
        function onMove(mv) {
            if (!d) { return; }
            if (d.buttons && typeof mv.buttons === "number" && !(mv.buttons & 1)) { onUp(mv); return; }
            d.lastX = mv.clientX;
            d.lastY = mv.clientY;
            if (!d.moved) {
                if (Math.abs(mv.clientX - d.x) < DRAG_PX && Math.abs(mv.clientY - d.y) < DRAG_PX) { return; }
                if (!list.length) {
                    listen(false);
                    H.setPressed(false);
                    d = null;
                    tellNoneMoves();
                    return;
                }
                start();
            }
            var host = node.isConnected && node.offsetParent ? node.offsetParent : stage;
            var press = H.scrolledPoint(d.x, d.y, d.scroll0);
            var from = H.clientPointInNode(host, press.x, press.y);
            var to = H.clientPointInNode(host, mv.clientX, mv.clientY);
            d.scroller.move(mv);
            var dx = to.x - from.x;
            var dy = to.y - from.y;
            // Shift keeps the drag straight, like with one block.
            var straight = !mv.shiftKey ? "" : (Math.abs(dx) >= Math.abs(dy) ? "x" : "y");
            if (straight === "x") { dy = 0; }
            if (straight === "y") { dx = 0; }
            var drop = d.pick ? d.pick(mv.clientX, mv.clientY) : null;
            var leaving = !!d.pick && !!pid && (drop || null) !== pid;
            var guides = null;
            if (!leaving && H.canvasSnapActive(mv, d.snap)) {
                var lines = d.snap.targets;
                var snapped = window.SporeCanvasTools.snapMove(
                    { x: d.union.x + dx, y: d.union.y + dy, w: d.union.w, h: d.union.h },
                    { x: straight === "y" ? [] : lines.x, y: straight === "x" ? [] : lines.y }, H.canvasSnapThreshold());
                dx = snapped.x - d.union.x;
                dy = snapped.y - d.union.y;
                guides = snapped.guides;
            }
            if (guides) { window.SporeCanvasTools.renderGuides(stage, guides, d.snap.origin); }
            else { H.clearCanvasGuides(); }
            var keep = d.roots ? A.keepInside([d.roots], Math.round(dx), Math.round(dy)) : { dx: Math.round(dx), dy: Math.round(dy) };
            place(keep.dx, keep.dy);
            if (d.pick) { H.paintCanvasDropHighlight(drop, !!pid && !drop); }
        }
        function onBlur() {
            if (d) { onUp({ clientX: d.lastX, clientY: d.lastY }); }
        }
        // Esc: they go back where they were.
        function cancel() {
            if (!d) { return; }
            d.cancelled = true;
            onUp({ clientX: d.x, clientY: d.y });
        }
        function onUp(up) {
            listen(false);
            H.setPressed(false);
            var was = d;
            d = null;
            if (!was) { return; }
            was.scroller.stop();
            raise(false);
            H.clearCanvasDropHighlight();
            H.clearCanvasGuides();
            H.setCanvasGesture(null);
            if (was.cancelled) {
                d = was;
                place(0, 0);
                d = null;
                return;
            }
            if (!was.moved) {
                if (onClick) { onClick(); }
                return;
            }
            var target = was.pick ? was.pick(up.clientX, up.clientY) || null : pid;
            if (was.pick && target !== pid) {
                list.forEach(function (e) {
                    var n = nodeOf(e);
                    if (n) { H.repositionModelElementForDropTarget(e, n, target); }
                });
                // In a container that lines its blocks up they stand together, in the order of Layers.
                list.slice().reverse().forEach(function (e) { H.insertAtPointer(e, up.clientX, up.clientY); });
                H.normalizeParentLinksAndReorderLive();
            } else {
                list.forEach(function (e) {
                    var parent = parentOf(e);
                    if (parent) { H.ensurePlacementDefaults(e); H.syncPlacementFromPosition(e, parent); }
                });
            }
            H.pushHistory();
            H.renderAll();
            H.modelTouch();
        }
    }

    /* ------------------------------------------------------------------ the selection box */

    /* Does this block fill the whole canvas (a background)? A Shift+drag on it draws a box. */
    function fillsCanvas(el) {
        var c = H.canvasDesignSize();
        return A.contains(stageBox(el), { x: 1, y: 1, w: Math.max(0, c.w - 2), h: Math.max(0, c.h - 2) });
    }

    function boxNodes() {
        var tree = H.layerTree();
        function nodesOf(list) {
            return list.filter(function (e) { return !H.isLegacyElement(e) && e.size && pickable(e.id); }).map(function (e) {
                return { id: e.id, box: stageBox(e), kids: nodesOf(tree.kids[e.id] || []) };
            });
        }
        return nodesOf(tree.roots);
    }

    /* Shift+drag on empty canvas: a box, and every block it touches joins the selection.
       onClick: let go without drawing one. */
    function beginBox(ev, onClick) {
        if (!ready() || ev.button) { return false; }
        ev.preventDefault();
        H.flushHistory();
        H.focusCanvas();
        H.setPressed(true);
        var scale = document.getElementById("ss-stage-scale");
        var start = H.clientToStageLocal(ev.clientX, ev.clientY);
        var nodes = boxNodes();
        var before = ids();
        var drawn = null;
        var hits = before;
        var last = { clientX: ev.clientX, clientY: ev.clientY };
        var hadButtons = !!ev.buttons;
        var scroller = H.canvasEdgeScroller(function (at) { onMove(at); });
        listen(true);
        return true;

        function listen(on) {
            var fn = on ? "addEventListener" : "removeEventListener";
            document[fn]("mousemove", onMove, true);
            document[fn]("mouseup", onUp, true);
            window[fn]("blur", onUp);
        }
        function onMove(mv) {
            if (hadButtons && typeof mv.buttons === "number" && !(mv.buttons & 1)) { onUp(); return; }
            last = mv;
            if (!drawn) {
                if (Math.abs(mv.clientX - ev.clientX) < BOX_PX && Math.abs(mv.clientY - ev.clientY) < BOX_PX) { return; }
                drawn = document.createElement("div");
                drawn.className = "ss-select-box";
                drawn.setAttribute("aria-hidden", "true");
                var stage = document.getElementById("ss-stage");
                // Its line stays one pixel wide on screen, whatever the zoom.
                drawn.style.setProperty("--ss-zoom", (stage && stage.style.getPropertyValue("--ss-zoom")) || "1");
                if (scale) { scale.appendChild(drawn); }
                H.setCanvasGesture({ kind: "select", cancel: cancel });
            }
            scroller.move(mv);
            var rect = A.boxBetween(start, H.clientToStageLocal(last.clientX, last.clientY));
            drawn.style.left = rect.x + "px";
            drawn.style.top = rect.y + "px";
            drawn.style.width = rect.w + "px";
            drawn.style.height = rect.h + "px";
            hits = outermost(before.concat(A.caught(rect, nodes)));
            H.paintSelection(hits);
        }
        function end() {
            listen(false);
            scroller.stop();
            H.setPressed(false);
            if (drawn) {
                if (drawn.parentNode) { drawn.parentNode.removeChild(drawn); }
                H.setCanvasGesture(null);
            }
        }
        function cancel() {
            end();
            H.paintSelection();
        }
        function onUp() {
            var boxed = !!drawn;
            end();
            if (boxed) { set(hits, H.state.selectedId); }
            else if (onClick) { onClick(); }
        }
    }

    /* ------------------------------------------------------------------ menu, inspector card */

    /* The block menu while several are selected. extra: the clipboard's items. */
    function menuItems(extra) {
        var hidden = allMarked("h");
        var locked = allMarked("l");
        function orderItem(label, icon, shortcut, how, why) {
            var ok = canOrder(how);
            return { label: label, icon: icon, shortcut: shortcut, disabled: !ok, title: ok ? "" : why, onSelect: function () { order(how); } };
        }
        var inFront = "Already in front of the blocks next to them";
        var behind = "Already behind the blocks next to them";
        return [
            { note: count() + " blocks selected" },
            { label: "Duplicate", icon: "copy", shortcut: "Ctrl+D", onSelect: function () { H.duplicateSelected(); } }
        ].concat(extra || [], [
            "-",
            { label: "Put in a container", icon: "box", title: "A new container around them: move, hide or animate them as one",
                onSelect: function () { wrap(); } },
            "-",
            orderItem("Bring forward", "layer_up", "Ctrl+]", "forward", inFront),
            orderItem("Send backward", "layer_down", "Ctrl+[", "backward", behind),
            orderItem("Bring to front", "layer_top", H.layerAltShortcut("]"), "front", inFront),
            orderItem("Send to back", "layer_bottom", H.layerAltShortcut("["), "back", behind),
            "-",
            { label: hidden ? "Show in editor" : "Hide in editor", icon: hidden ? "eye" : "eye_off",
                title: hidden ? "" : "Only hidden here while you edit. They still show in the overlay.",
                onSelect: function () { toggleMark("h"); } },
            { label: locked ? "Unlock" : "Lock", icon: locked ? "unlock" : "lock",
                title: locked ? "" : "They can't be clicked or dragged on the canvas. Layers and the inspector still change them.",
                onSelect: function () { toggleMark("l"); } },
            "-",
            { label: "Delete", icon: "trash", shortcut: H.isMac ? "⌫" : "Del", danger: true, onSelect: function () { remove(); } }
        ]);
    }

    var ALIGN_BUTTONS = [
        { how: "left", label: "Align left", svg: '<path d="M4 4v16"/><rect x="8" y="6" width="12" height="4" rx="1"/><rect x="8" y="14" width="7" height="4" rx="1"/>' },
        { how: "center", label: "Align center", svg: '<path d="M12 4v16"/><rect x="5" y="6" width="14" height="4" rx="1"/><rect x="8" y="14" width="8" height="4" rx="1"/>' },
        { how: "right", label: "Align right", svg: '<path d="M20 4v16"/><rect x="4" y="6" width="12" height="4" rx="1"/><rect x="9" y="14" width="7" height="4" rx="1"/>' },
        { how: "top", label: "Align top", svg: '<path d="M4 4h16"/><rect x="6" y="8" width="4" height="12" rx="1"/><rect x="14" y="8" width="4" height="7" rx="1"/>' },
        { how: "middle", label: "Align middle", svg: '<path d="M4 12h16"/><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="8" width="4" height="8" rx="1"/>' },
        { how: "bottom", label: "Align bottom", svg: '<path d="M4 20h16"/><rect x="6" y="4" width="4" height="12" rx="1"/><rect x="14" y="9" width="4" height="7" rx="1"/>' }
    ];
    var SPREAD_BUTTONS = [
        { axis: "x", label: "Distribute sideways", svg: '<path d="M4 4v16M20 4v16"/><rect x="9" y="7" width="6" height="10" rx="1"/>' },
        { axis: "y", label: "Distribute up and down", svg: '<path d="M4 4h16M4 20h16"/><rect x="7" y="9" width="10" height="6" rx="1"/>' }
    ];

    function iconButton(def, tip, onClick) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "ss-align__btn";
        b.setAttribute("aria-label", def.label);
        b.innerHTML = '<span class="ss-ic" aria-hidden="true"><svg viewBox="0 0 24 24">' + def.svg + "</svg></span>";
        H.bindTip(b, tip);
        b.addEventListener("click", function () {
            if (b.getAttribute("aria-disabled") === "true") { return; }
            onClick();
        });
        return b;
    }

    /* The row of Align buttons: for one block (el) or for all selected ones (no el). */
    function alignRow(el) {
        var parent = el ? parentOf(el) : null;
        var where = !el ? " with each other" : (parent ? " in “" + parent.id + "”" : " on the canvas");
        var row = document.createElement("div");
        row.className = "ss-align";
        row.setAttribute("role", "group");
        row.setAttribute("aria-label", "Align" + where);
        ALIGN_BUTTONS.forEach(function (def) {
            row.appendChild(iconButton(def, def.label + where, function () { align(def.how); }));
        });
        return row;
    }

    function distributeRow() {
        var row = document.createElement("div");
        row.className = "ss-align";
        row.setAttribute("role", "group");
        row.setAttribute("aria-label", "Distribute");
        var ok = canDistribute();
        SPREAD_BUTTONS.forEach(function (def) {
            var b = iconButton(def, ok ? def.label + ": the same space between all of them" : def.label + ": select three or more blocks",
                function () { distribute(def.axis); });
            if (!ok) { b.setAttribute("aria-disabled", "true"); }
            row.appendChild(b);
        });
        return row;
    }

    /* "2 Text, 1 Image" */
    function typesText() {
        var order0 = [];
        var n = {};
        blocks().forEach(function (el) {
            var label = H.BLOCK_LABELS[el.type] || el.type;
            if (!n[label]) { order0.push(label); n[label] = 0; }
            n[label] += 1;
        });
        return order0.map(function (label) { return n[label] + " " + label; }).join(", ");
    }

    /* One value for all of them, or undefined when they differ. */
    function shared(read) {
        var list = blocks().map(read);
        return list.every(function (v) { return v === list[0]; }) ? list[0] : undefined;
    }

    function opacityEntry() {
        var list = blocks();
        var found = null;
        var all = list.every(function (el) {
            var entry = H.propSchema(el.type).filter(function (e) { return e.key === "opacity"; })[0];
            found = found || entry;
            return !!entry;
        });
        return all ? found : null;
    }

    function opacityRow(entry) {
        var now = shared(function (el) { var v = el.props && el.props.opacity; return v == null || v === "" ? 1 : Number(v); });
        var input = document.createElement("input");
        input.type = "number";
        input.min = "0";
        input.max = "1";
        input.step = "0.05";
        input.value = now === undefined ? "" : String(now);
        if (now === undefined) { input.placeholder = "Mixed"; }
        input.addEventListener("change", function () {
            var v = input.value === "" ? NaN : Number(input.value);
            if (!isFinite(v)) { input.value = now === undefined ? "" : String(now); return; }
            v = Math.max(0, Math.min(1, v));
            blocks().forEach(function (el) { el.props = el.props || {}; el.props.opacity = v; });
            done();
        });
        return H.formRow(entry.label || "Opacity", input, "How solid the selected blocks are: 1 is solid, 0 is invisible");
    }

    function visibilityRow() {
        var now = shared(H.startHiddenMode);
        var sel = document.createElement("select");
        var opts = [["auto", "Auto: hidden until a Show rule runs"], ["hidden", "Start hidden until shown"], ["visible", "Start visible"]];
        if (now === undefined) { opts.unshift(["", "Mixed"]); }
        opts.forEach(function (o) {
            var op = document.createElement("option");
            op.value = o[0];
            op.textContent = o[1];
            sel.appendChild(op);
        });
        sel.value = now === undefined ? "" : now;
        sel.addEventListener("change", function () {
            if (!sel.value) { return; }
            blocks().forEach(function (el) {
                if (sel.value === "auto") { delete el.start_hidden; } else { el.start_hidden = sel.value === "hidden"; }
            });
            done();
        });
        return H.formRow("On overlay load", sel,
            "Auto hides a block while it has a Show rule (Behavior tab). Pick Start hidden or Start visible to choose yourself.");
    }

    function textButton(label, icon, tip, onClick, cls) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "ss-btn ss-btn--sm" + (cls ? " " + cls : "");
        b.innerHTML = H.UI.icon(icon) + "<span></span>";
        b.querySelector("span:last-child").textContent = label;
        H.bindTip(b, tip);
        b.addEventListener("click", onClick);
        return b;
    }

    function section(title) {
        var s = document.createElement("div");
        s.className = "ss-form-section";
        var t = document.createElement("div");
        t.className = "ss-form-section__title";
        t.textContent = title;
        s.appendChild(t);
        return s;
    }

    /* The Design tab while several blocks are selected: what works for all of them. */
    function renderCard(host) {
        var head = document.createElement("div");
        head.className = "ss-elhead";
        head.innerHTML = '<div class="ss-elhead__icon">' + H.UI.icon("layers") + '</div><div class="ss-elhead__text">' +
            '<div class="ss-elhead__id"></div><div class="ss-elhead__sub"></div></div>';
        head.querySelector(".ss-elhead__id").textContent = count() + " blocks selected";
        head.querySelector(".ss-elhead__sub").textContent = typesText();
        var more = document.createElement("button");
        more.type = "button";
        more.className = "ss-btn ss-btn--ghost ss-btn--icon ss-elhead__more";
        more.setAttribute("aria-label", "More actions for the selected blocks");
        more.setAttribute("aria-haspopup", "menu");
        more.setAttribute("aria-expanded", "false");
        more.innerHTML = H.UI.icon("dots");
        H.bindTip(more, "More actions: order, hide, lock and more");
        more.addEventListener("click", function () { H.openHeaderElementMenu(more, H.state.selectedId); });
        head.appendChild(more);
        host.appendChild(head);

        var place = section("Align and distribute");
        var rows = document.createElement("div");
        rows.className = "ss-align-rows";
        rows.appendChild(alignRow(null));
        rows.appendChild(distributeRow());
        place.appendChild(rows);
        var still = blocks().length - movers().length;
        if (still) {
            var note = document.createElement("p");
            note.className = "ss-form-row__note";
            var placed = blocks().filter(H.isPlaced).length;
            note.textContent = still === 1
                ? (placed ? "One of them is arranged by its container" : "One of them is locked") + ", so it stays where it is."
                : still + " of them are " + (!placed ? "locked" : (placed === still ? "arranged by their container" : "locked or arranged by their container")) +
                    ", so they stay where they are.";
            place.appendChild(note);
        }
        host.appendChild(place);

        var look = section("For all of them");
        var op = opacityEntry();
        if (op) { look.appendChild(opacityRow(op)); }
        look.appendChild(visibilityRow());
        host.appendChild(look);

        var acts = document.createElement("div");
        acts.className = "ss-multi-actions";
        acts.appendChild(textButton("Put in a container", "box", "A new container around them: move, hide or animate them as one", function () { wrap(); }));
        acts.appendChild(textButton("Duplicate", "copy", "Copy all of them (" + H.shortcut("Ctrl+D") + ")", function () { H.duplicateSelected(); }));
        acts.appendChild(textButton("Copy", "copy", "Copy all of them (" + H.shortcut("Ctrl+C") + "). You can paste them in another template too.", function () { window.SporeBlockClipboard.copy(); }));
        acts.appendChild(textButton("Delete", "trash", "Delete all of them (Delete)", function () { remove(); }, "ss-btn--danger"));
        host.appendChild(acts);

        var hint = document.createElement("p");
        hint.className = "ss-form-row__note";
        hint.textContent = "Select one block to change its text, colors or rules. Shift+click adds a block or takes one out, Esc selects nothing.";
        host.appendChild(hint);
    }

    window.SporeMultiSelect = {
        bind: bind,
        ids: ids,
        count: count,
        several: several,
        has: has,
        groupHas: groupHas,
        blocks: blocks,
        forHistory: forHistory,
        put: put,
        set: set,
        toggle: toggle,
        range: range,
        anchor: anchor,
        selectAll: selectAll,
        say: say,
        announce: announce,
        stageBox: stageBox,
        flatBox: flatBox,
        fillsCanvas: fillsCanvas,
        nudge: nudge,
        align: align,
        canAlign: canAlign,
        distribute: distribute,
        canDistribute: canDistribute,
        order: order,
        canOrder: canOrder,
        toggleMark: toggleMark,
        remove: remove,
        wrap: wrap,
        beginDrag: beginDrag,
        beginBox: beginBox,
        menuItems: menuItems,
        alignRow: alignRow,
        renderCard: renderCard
    };
})();
