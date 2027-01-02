/*
 * Spore Studio: containers that arrange their blocks, in the editor.
 *
 * The browser lays such a container out on the canvas with the CSS the overlay gets
 * (stack_layout.js). What comes out is measured and written back into the model as every block's
 * usual x/y/w/h, so the selection frame, snapping, "outside the canvas" and the rest keep working.
 * Also here: the Arrange settings, changing the order by dragging or with the arrow keys, and going
 * back to Free, where every block returns to where it was (``stack_free``).
 *
 * editor.js makes one with SporeStackEditor.create({...its functions...}) and calls it in a few places.
 */
(function () {
    "use strict";

    var Layout = window.SporeStackLayout;
    function create(ed) {
        var drag = null;
        var sizes = null;
        var zoomReading = null;

        function parentOf(el) { return el && ed.pid(el.parent_id) ? ed.byId(el.parent_id) || null : null; }
        function flows(el) { return Layout.isArranged(el, parentOf(el)); }
        function childrenOf(cid) { return ed.elements().filter(function (e) { return e.parent_id === cid; }); }

        /* The blocks a container arranges, first one first (Layers lists them like this too). */
        function arranged(cid) {
            var box = ed.byId(cid);
            return childrenOf(cid).filter(function (e) { return Layout.isArranged(e, box); }).reverse();
        }

        /* Without the ones hidden in the editor: they have no place on the canvas now. */
        function visible(cid) { return arranged(cid).filter(function (e) { return !ed.hidden(e.id); }); }

        function ids(list) { return list.map(function (e) { return e.id; }); }

        /* order: ids, first one first. Blocks that aren't in it keep their own places. */
        function setOrder(cid, order) {
            var all = ed.elements();
            var els = order.slice().reverse().map(ed.byId);
            var at = 0;
            all.forEach(function (e, i) {
                if (order.indexOf(e.id) >= 0) { all[i] = els[at]; at += 1; }
            });
            ed.normalize();
        }

        /* ------------------------------------------------------------ canvas */

        /* Every block with a part in it: {el, parent, node, slot}, containers before what is in them. */
        function parts() {
            var out = [];
            var slots = {};
            ed.elements().forEach(function (el) {
                if (!Layout.direction(el)) { return; }
                var kids = childrenOf(el.id);
                Layout.childSlots(el, kids).forEach(function (slot, i) { slots[kids[i].id] = slot; });
            });
            ed.elements().forEach(function (el) {
                var parent = parentOf(el);
                if (!Layout.direction(el) && !Layout.direction(parent)) { return; }
                var node = ed.node(el.id);
                if (node) { out.push({ el: el, parent: parent, node: node, slot: slots[el.id] }); }
            });
            return out;
        }

        function dress(part) {
            var el = part.el;
            var node = part.node;
            var style = node.style;
            (node.__ssStackKeys || []).forEach(function (key) { style.removeProperty(key); });
            style.left = ((el.position && el.position.x) || 0) + "px";
            style.top = ((el.position && el.position.y) || 0) + "px";
            style.width = ((el.size && el.size.w) || 0) + "px";
            style.height = ((el.size && el.size.h) || 0) + "px";
            var css = Layout.css(el, part.parent, part.slot);
            css.forEach(function (d) { style.setProperty(d[0], d[1]); });
            node.__ssStackKeys = css.map(function (d) { return d[0]; });
            node.toggleAttribute("data-spore-stack-fit", false);
            if (Layout.boxFits(el)) { node.setAttribute("data-spore-stack-fit", "true"); }
            // Hidden in the editor to see what is left: then the rest closes up, like in the overlay.
            // A text with nothing in it takes no room there either (STACK_CSS).
            var silent = Layout.textFits(el, part.parent) && Array.prototype.every.call(node.childNodes, function (n) {
                return n.nodeType === 1 && n.classList.contains("ss-element__handle");
            });
            node.classList.toggle("ss-stack-gone", flows(el) && (silent || ed.hidden(el.id)));
        }

        /* Browsers don't agree on offsetLeft and offsetWidth of a zoomed block: find out once. */
        function zoomReadings() {
            if (zoomReading) { return zoomReading; }
            var box = document.createElement("div");
            box.style.cssText = "position:absolute;visibility:hidden;left:0;top:0;width:300px;height:50px;padding-left:100px";
            var kid = document.createElement("div");
            kid.style.cssText = "width:80px;height:20px;zoom:0.5";
            box.appendChild(kid);
            document.body.appendChild(box);
            var left = kid.offsetLeft;
            var width = kid.offsetWidth;
            box.remove();
            zoomReading = { place: left > 150 ? "own" : "box", size: width > 60 ? "own" : "box" };
            return zoomReading;
        }

        function zoomOf(el) {
            var node = flows(el) ? ed.node(el.parent_id) : null;
            return (node && Layout.shrinks(parentOf(el)) && node.__sporeStackZoom) || 1;
        }

        /* Where an arranged block is drawn, in its container's pixels, and its own size. */
        function drawnBox(el, node) {
            var k = zoomOf(el);
            var out = { x: node.offsetLeft, y: node.offsetTop, w: node.offsetWidth, h: node.offsetHeight };
            if (k !== 1) {
                var how = zoomReadings();
                if (how.place === "own") { out.x *= k; out.y *= k; }
                if (how.size === "box") { out.w /= k; out.h /= k; }
            }
            return out;
        }

        /* W and H as the model means them: without a border that is drawn around them. */
        function ownSize(el, box) {
            var border = el.type === "container" ? Layout.outsideBorder(el) : 0;
            return { w: Math.round(box.w - border), h: Math.round(box.h - border) };
        }

        /* Write what the browser made of it into the model. Returns the ids that changed. */
        function measure(list) {
            var changed = [];
            (list || parts()).forEach(function (p) {
                var el = p.el;
                if (drag && drag.id === el.id) { return; }
                var inRow = flows(el);
                if (inRow && !p.node.offsetWidth && !p.node.offsetHeight) { return; }
                var before = JSON.stringify([el.position, el.size]);
                var box = drawnBox(el, p.node);
                if (Layout.boxFits(el) && (box.w || box.h)) {
                    var old = el.size || {};
                    var size = ownSize(el, box);
                    if (!inRow && !(p.parent && el.placement)) {
                        // On the canvas: the side it grows from stays where it was.
                        var at = el.position || { x: 0, y: 0 };
                        var fx = Layout.anchorFactor(el.props.stack_anchor_h);
                        var fy = Layout.anchorFactor(el.props.stack_anchor_v);
                        el.position = {
                            x: (Number(at.x) || 0) + ((Number(old.w) || 0) - size.w) * fx,
                            y: (Number(at.y) || 0) + ((Number(old.h) || 0) - size.h) * fy
                        };
                    }
                    el.size = size;
                } else if (Layout.textFits(el, p.parent)) {
                    el.size = ownSize(el, box);
                }
                if (Layout.fillsBox(el, p.parent)) {
                    el.size = { w: Math.round(box.w), h: Math.round(box.h) };
                    el.position = { x: 0, y: 0 };
                    ed.anchorFromPlace(el, p.parent);
                } else if (inRow) {
                    el.position = { x: Math.round(box.x), y: Math.round(box.y) };
                    ed.anchorFromPlace(el, p.parent);
                } else if (p.parent) {
                    ed.placeFromAnchor(el, p.parent);
                }
                if (JSON.stringify([el.position, el.size]) !== before) { changed.push(el.id); }
            });
            return changed;
        }

        function shrinkAll(list) {
            list.slice().reverse().forEach(function (p) {
                if (Layout.direction(p.el)) {
                    var some = visible(p.el.id).some(function (e) { return !(drag && drag.lifted && drag.id === e.id); });
                    p.node.classList.toggle("ss-stack-empty", !some && Layout.boxFits(p.el));
                }
                if (Layout.shrinks(p.el)) { Layout.shrink(p.node); }
            });
        }

        /* After the canvas is drawn (or a size changed while dragging a handle). Returns the ids whose place or size changed. */
        function layout() {
            if (sizes) { sizes.disconnect(); }
            if (!ed.ready()) { return []; }
            var list = parts();
            if (!list.length) { return []; }
            list.forEach(dress);
            shrinkAll(list);
            var changed = measure(list);
            list.forEach(function (p) { ed.markHandles(p.node); });
            if (typeof ResizeObserver !== "function") { return changed; }
            // A font or picture that finished loading, a clock that got wider...
            sizes = sizes || new ResizeObserver(again);
            list.forEach(function (p) { sizes.observe(p.node); });
            return changed;
        }

        function again() {
            if (!ed.ready()) { return; }
            var list = parts().filter(function (p) { return p.node.__ssStackKeys; });
            shrinkAll(list);
            var changed = measure(list);
            if (changed.length && !drag) { ed.measured(changed); }
        }

        /* ------------------------------------------------------------ order */

        function rectsOf(list) {
            return list.map(function (e) {
                var k = zoomOf(e);
                return { x: e.position.x, y: e.position.y, w: e.size.w * k, h: e.size.h * k };
            });
        }

        /* Before which block (0 = the first) something dropped at this point goes. */
        function indexAt(rects, row, x, y) {
            var lines = row && rects.some(function (r) { return r.y >= rects[0].y + rects[0].h; });
            for (var i = 0; i < rects.length; i++) {
                var r = rects[i];
                if (!row) {
                    if (y < r.y + r.h / 2) { return i; }
                } else if (lines && y < r.y) {
                    return i;
                } else if (!(lines && y > r.y + r.h) && x < r.x + r.w / 2) {
                    return i;
                }
            }
            return rects.length;
        }

        /* A block that just came into its container takes the place at (x, y), in the container's pixels. */
        function insertAt(el, x, y) {
            delete el.stack_free;
            if (!flows(el)) { return; }
            var others = visible(el.parent_id).filter(function (e) { return e !== el; });
            var order = ids(others);
            order.splice(indexAt(rectsOf(others), Layout.direction(parentOf(el)) === "row", x, y), 0, el.id);
            setOrder(el.parent_id, order);
        }

        function insertAtPointer(el, clientX, clientY) {
            var node = flows(el) ? ed.node(el.parent_id) : null;
            if (!node) { delete el.stack_free; return; }
            var at = ed.pointIn(node, clientX, clientY);
            insertAt(el, at.x, at.y);
        }

        /* A copy comes right after its original. */
        function insertAfter(copy, original) {
            if (copy.stack_free) { copy.stack_free.x += 16; copy.stack_free.y += 16; }
            if (!flows(copy)) { return; }
            var order = ids(arranged(copy.parent_id)).filter(function (id) { return id !== copy.id; });
            order.splice(order.indexOf(original.id) + 1, 0, copy.id);
            setOrder(copy.parent_id, order);
        }

        /* One place earlier (-1) or later (1). False at the end of the row. */
        function move(el, by) {
            if (!flows(el)) { return false; }
            var order = ids(arranged(el.parent_id));
            var at = order.indexOf(el.id);
            if (at + by < 0 || at + by >= order.length) { return false; }
            order.splice(at, 1);
            order.splice(at + by, 0, el.id);
            setOrder(el.parent_id, order);
            return true;
        }

        /* The arrow keys along the row change the order. True when the block isn't free to move. */
        function nudge(el, dx, dy) {
            if (!flows(el)) { return false; }
            var by = Layout.direction(parentOf(el)) === "row" ? dx : dy;
            if (by && move(el, by < 0 ? -1 : 1)) { ed.changed({ order: true, burst: true }); }
            return true;
        }

        /* ------------------------------------------------------------ the line that shows where a drop goes */

        function clearInsert() {
            ed.all(".ss-stack-insert").forEach(function (n) { n.remove(); });
        }

        function showInsert(cid, clientX, clientY, type) {
            clearInsert();
            var box = cid ? ed.byId(cid) : null;
            var node = box && Layout.direction(box) ? ed.node(cid) : null;
            if (!node || (type && !Layout.canBeArranged({ type: type }))) { return; }
            var rects = rectsOf(visible(cid));
            if (!rects.length) { return; }
            var row = Layout.direction(box) === "row";
            var at = ed.pointIn(node, clientX, clientY);
            var i = indexAt(rects, row, at.x, at.y);
            var r = rects[Math.min(i, rects.length - 1)];
            var gap = Number(box.props.stack_gap == null ? Layout.DEFAULT_GAP : box.props.stack_gap) || 0;
            var line = document.createElement("div");
            line.className = "ss-stack-insert ss-stack-insert--" + (row ? "row" : "column");
            line.style.left = (row ? (i < rects.length ? r.x - gap / 2 : r.x + r.w + gap / 2) : r.x) + "px";
            line.style.top = (row ? r.y : (i < rects.length ? r.y - gap / 2 : r.y + r.h + gap / 2)) + "px";
            line.style[row ? "height" : "width"] = (row ? r.h : r.w) + "px";
            node.appendChild(line);
        }

        /* ------------------------------------------------------------ dragging a block in the row */

        /* Null for a block that isn't in one: then the usual drag goes on. */
        function dragStart(el, node, clientX, clientY) {
            var boxNode = flows(el) ? ed.node(el.parent_id) : null;
            if (!boxNode) { return null; }
            var at = ed.pointIn(boxNode, clientX, clientY);
            drag = {
                id: el.id, el: el, node: node, cid: el.parent_id, boxNode: boxNode, lifted: false, zoom: zoomOf(el),
                grabX: at.x - el.position.x, grabY: at.y - el.position.y,
                was: ids(visible(el.parent_id)), order: ids(visible(el.parent_id))
            };
            return drag;
        }

        function showOrder() {
            drag.order.forEach(function (id, i) {
                var n = ed.node(id);
                if (n) { n.style.order = String(i); }
            });
        }

        function wanted(ev) {
            var at = ed.pointIn(drag.boxNode, ev.clientX, ev.clientY);
            return { x: at.x - drag.grabX, y: at.y - drag.grabY, pointerX: at.x, pointerY: at.y };
        }

        /* The other blocks make room while it is dragged through them. */
        function reorder(want) {
            var row = Layout.direction(ed.byId(drag.cid)) === "row";
            var start = row ? "x" : "y";
            var side = row ? "w" : "h";
            for (var turn = 0; turn < drag.order.length; turn++) {
                var i = drag.order.indexOf(drag.id);
                var boxes = drag.order.map(function (id) {
                    var b = drawnBox(ed.byId(id), ed.node(id));
                    b.w *= drag.zoom;
                    b.h *= drag.zoom;
                    return b;
                });
                var others = boxes.filter(function (b, n) { return n !== i; });
                var to = i;
                var lines = row && others.some(function (b) { return b.y >= others[0].y + others[0].h; });
                if (lines) {
                    // More than one line: the pointer decides, and only after it moved on.
                    var far = !drag.swapped || Math.abs(want.pointerX - drag.swapped.x) + Math.abs(want.pointerY - drag.swapped.y) > 12;
                    to = far ? indexAt(others, true, want.pointerX, want.pointerY) : i;
                } else {
                    // Past the middle of a neighbour with its front edge: they can't swap back and forth.
                    var next = boxes[i + 1];
                    var prev = boxes[i - 1];
                    if (next && want[start] + boxes[i][side] > next[start] + next[side] / 2) { to = i + 1; }
                    else if (prev && want[start] < prev[start] + prev[side] / 2) { to = i - 1; }
                }
                if (to === i) { return; }
                drag.order.splice(i, 1);
                drag.order.splice(to, 0, drag.id);
                drag.swapped = { x: want.pointerX, y: want.pointerY };
                showOrder();
                if (lines) { return; }
            }
        }

        function dragMove(ev, pid) {
            var style = drag.node.style;
            var want = wanted(ev);
            if (pid !== drag.cid) {
                if (!drag.lifted) {
                    // Out of the row: the others close up, and a box that fits its content gets smaller.
                    drag.lifted = true;
                    style.position = "absolute";
                    style.maxWidth = "none";
                    again();
                    want = wanted(ev);
                }
                style.left = want.x / drag.zoom + "px";
                style.top = want.y / drag.zoom + "px";
            } else {
                style.left = "0px";
                style.top = "0px";
                if (drag.lifted) {
                    drag.lifted = false;
                    style.position = "relative";
                    style.maxWidth = "100%";
                    again();
                    want = wanted(ev);
                }
                reorder(want);
                var slot = drawnBox(drag.el, drag.node);
                style.left = (want.x - slot.x) / drag.zoom + "px";
                style.top = (want.y - slot.y) / drag.zoom + "px";
            }
            style.zIndex = "100000";
            drag.el.position = { x: Math.round(want.x), y: Math.round(want.y) };
        }

        /* The drag is over. keep: write the new order into the model. True when it changed. */
        function dragEnd(keep) {
            var d = drag;
            drag = null;
            clearInsert();
            if (!d || !keep || d.order.join("\n") === d.was.join("\n")) { return false; }
            setOrder(d.cid, d.order);
            return true;
        }

        /* ------------------------------------------------------------ sizes set by hand */

        function flagsOf(el) {
            var p = el.props || {};
            return { stack_fit: p.stack_fit, stack_text_fit: p.stack_text_fit, stack_place: p.stack_place };
        }

        function restoreFlags(el, flags) {
            Object.keys(flags).forEach(function (key) {
                if (flags[key] === undefined) { delete el.props[key]; } else { el.props[key] = flags[key]; }
            });
        }

        /* Someone typed or dragged a size: from now on that counts, not the content. */
        function sized(el) {
            if (Layout.boxFits(el)) { el.props.stack_fit = false; }
            if (Layout.textFits(el, parentOf(el))) { el.props.stack_text_fit = false; }
            if (Layout.fillsBox(el, parentOf(el))) { el.props.stack_place = "own"; }
        }

        /* The block that moves when this one is dragged or nudged: a background takes its container along. */
        function carrier(el) {
            for (var i = 0; i < 24 && el && Layout.fillsBox(el, parentOf(el)); i++) { el = parentOf(el); }
            return el;
        }

        /* The block to move when this one has to go somewhere else: its row goes along. */
        function mover(el) {
            for (var i = 0; i < 24 && flows(el); i++) { el = parentOf(el); }
            return el;
        }

        /* ------------------------------------------------------------ Free and back */

        function copyOf(o) { return o ? JSON.parse(JSON.stringify(o)) : undefined; }

        function remember(box) {
            box.stack_free = { w: box.size.w, h: box.size.h };
            var kids = childrenOf(box.id);
            kids.forEach(function (ch, i) {
                ch.stack_free = {
                    x: ch.position.x, y: ch.position.y, w: ch.size.w, h: ch.size.h, z: i, placement: copyOf(ch.placement)
                };
                var covers = ch.size.w >= box.size.w * 0.9 && ch.size.h >= box.size.h * 0.9;
                // A background behind the others stays one.
                if (Layout.canFill(ch) && covers && kids.length > 1 && ch.props && ch.props.stack_place == null) {
                    ch.props.stack_place = "fill";
                    ch.stack_free.own = true;
                }
            });
        }

        /* The blocks line up in the order they lay in. */
        function orderByPlace(box) {
            var along = Layout.direction(box) === "row" ? ["x", "w", "y"] : ["y", "h", "x"];
            function middle(e) { return e.position[along[0]] + e.size[along[1]] / 2; }
            var list = arranged(box.id).sort(function (a, b) {
                return middle(a) - middle(b) || a.position[along[2]] - b.position[along[2]];
            });
            setOrder(box.id, ids(list));
        }

        function backToFree(box) {
            var fitted = Layout.boxFits(box);
            delete box.props.stack;
            var was = box.stack_free;
            delete box.stack_free;
            if (was) {
                if (fitted && !parentOf(box)) {
                    box.position = {
                        x: Math.round(box.position.x + (box.size.w - was.w) * Layout.anchorFactor(box.props.stack_anchor_h)),
                        y: Math.round(box.position.y + (box.size.h - was.h) * Layout.anchorFactor(box.props.stack_anchor_v))
                    };
                }
                box.size = { w: Math.round(was.w), h: Math.round(was.h) };
            }
            var kids = childrenOf(box.id);
            kids.forEach(function (ch) {
                var free = ch.stack_free;
                delete ch.stack_free;
                if (!free) { ed.anchorFromPlace(ch, box); return; }
                ch.__z = free.z;
                var auto = (Layout.canFitText(ch) && ch.props.stack_text_fit !== false) || ch.props.stack_place === "fill";
                if (free.own) { delete ch.props.stack_place; }
                if (auto) { ch.size = { w: Math.round(free.w), h: Math.round(free.h) }; }
                ch.position = { x: Math.round(free.x), y: Math.round(free.y) };
                if (free.placement) { ch.placement = free.placement; } else { ed.anchorFromPlace(ch, box); }
            });
            // The old front and back again; blocks that came later stay in front.
            var all = ed.elements();
            var sorted = kids.slice().sort(function (a, b) {
                return (a.__z == null ? 1e9 : a.__z) - (b.__z == null ? 1e9 : b.__z);
            });
            var at = 0;
            all.forEach(function (e, i) { if (kids.indexOf(e) >= 0) { all[i] = sorted[at]; at += 1; } });
            kids.forEach(function (ch) { delete ch.__z; });
            ed.normalize();
        }

        function setArrange(box, mode) {
            var was = Layout.direction(box);
            box.props = box.props || {};
            if (mode === was) { return; }
            if (!mode) { backToFree(box); return; }
            if (!was) { remember(box); }
            box.props.stack = mode;
            var panel = box.props.background_color || Number(box.props.border_width) > 0;
            var defaults = {
                stack_gap: Layout.DEFAULT_GAP, stack_padding: panel ? 12 : 0, stack_align: "center", stack_justify: "start",
                stack_fit: false, stack_max_width: 0, stack_overflow: "wrap"
            };
            Object.keys(defaults).forEach(function (key) { if (box.props[key] == null) { box.props[key] = defaults[key]; } });
            if (!was) { orderByPlace(box); }
        }

        /* The side that probably has to stay: the middle for a centered box, else the nearest edge. */
        function setFit(box, on) {
            box.props.stack_fit = on;
            if (!on || parentOf(box) || box.props.stack_anchor_h) { return; }
            var canvas = ed.canvas();
            function guess(at, length, room, names) {
                var before = at;
                var after = room - at - length;
                return Math.abs(before - after) <= Math.max(8, room * 0.08) ? "center" : names[before < after ? 0 : 1];
            }
            box.props.stack_anchor_h = guess(box.position.x, box.size.w, canvas.w, ["left", "right"]);
            box.props.stack_anchor_v = guess(box.position.y, box.size.h, canvas.h, ["top", "bottom"]);
        }

        /* Scaling a block scales what it goes back to as well. */
        function scaled(el, k) {
            var free = el.stack_free;
            if (!free) { return; }
            ["x", "y", "w", "h"].forEach(function (key) { if (free[key] != null) { free[key] *= k; } });
            ["offset_x", "offset_y"].forEach(function (key) {
                if (free.placement && free.placement[key]) { free.placement[key] = Math.round(free.placement[key] * k); }
            });
        }

        /* A JSON.stringify replacer that leaves out what was only measured: fonts that load late
           must not look like an unsaved change. */
        function withoutMeasured(model) {
            var byId = {};
            ((model && model.elements) || []).forEach(function (e) { if (e) { byId[e.id] = e; } });
            return function (holder, key, value) {
                if ((key !== "position" && key !== "size" && key !== "placement") || !holder || !holder.id || byId[holder.id] !== holder) { return value; }
                var parent = holder.parent_id ? byId[holder.parent_id] : null;
                var inRow = Layout.isArranged(holder, parent);
                var fits = Layout.boxFits(holder);
                var fills = Layout.fillsBox(holder, parent);
                if (fills) { return undefined; }
                if (key === "size") { return fits || Layout.textFits(holder, parent) ? undefined : value; }
                if (key === "placement") { return inRow ? undefined : value; }
                if (inRow || (parent && (fits || Layout.boxFits(parent)))) { return undefined; }
                if (!fits || !value || !holder.size) { return value; }
                return {
                    x: value.x + holder.size.w * Layout.anchorFactor(holder.props.stack_anchor_h),
                    y: value.y + holder.size.h * Layout.anchorFactor(holder.props.stack_anchor_v)
                };
            };
        }

        /* ------------------------------------------------------------ settings */

        function select(options, value, onPick) {
            var sel = document.createElement("select");
            options.forEach(function (o) {
                var op = document.createElement("option");
                op.value = o[0];
                op.textContent = o[1];
                op.selected = o[0] === value;
                sel.appendChild(op);
            });
            sel.addEventListener("change", function () { onPick(sel.value); });
            return sel;
        }

        function note(text) {
            var p = document.createElement("p");
            p.className = "ss-form-row__note";
            p.textContent = text;
            return p;
        }

        function toggle(label, on, onChange, tip) {
            return ed.checkboxRow(label, on, onChange, tip);
        }

        function numberRow(el, key, label, tip, high) {
            var input = ed.number(el.props[key], function (v) {
                var n = parseFloat(v);
                el.props[key] = Math.min(high, Math.max(0, isFinite(n) ? n : 0));
                ed.changed({ burst: true, panel: key === "stack_max_width" });
                return el.props[key];
            });
            input.min = 0;
            input.max = high;
            return key === "stack_max_width" ? ed.row(label, input, tip) : ed.exposeRow(el, key, label, input, tip);
        }

        var SIDES = { left: "left", center: "middle", right: "right", top: "top", bottom: "bottom" };

        /* Which side of a box on the canvas stays where it is. */
        function anchorGrid(el) {
            var grid = document.createElement("div");
            grid.className = "ss-placement-grid";
            grid.setAttribute("role", "group");
            grid.setAttribute("aria-label", "Stays in place");
            [["top", "↖↑↗"], ["center", "←◎→"], ["bottom", "↙↓↘"]].forEach(function (line) {
                ["left", "center", "right"].forEach(function (h, i) {
                    var v = line[0];
                    var on = (el.props.stack_anchor_h || "left") === h && (el.props.stack_anchor_v || "top") === v;
                    var btn = document.createElement("button");
                    btn.type = "button";
                    btn.className = "ss-placement-grid__btn" + (on ? " is-active" : "");
                    btn.textContent = line[1].charAt(i);
                    btn.title = h === "center" && v === "center" ? "Middle"
                        : SIDES[v].charAt(0).toUpperCase() + SIDES[v].slice(1) + " " + SIDES[h];
                    btn.setAttribute("aria-label", btn.title);
                    btn.setAttribute("aria-pressed", String(on));
                    btn.addEventListener("click", function () {
                        el.props.stack_anchor_h = h;
                        el.props.stack_anchor_v = v;
                        ed.changed({ panel: true });
                    });
                    grid.appendChild(btn);
                });
            });
            return grid;
        }

        function renderArrange(body, el) {
            var mode = Layout.direction(el);
            el.props = el.props || {};
            var p = el.props;
            body.appendChild(ed.row("Arrange", select(
                [["", "Free"], ["row", "Side by side"], ["column", "Top to bottom"]], mode, function (v) {
                    setArrange(el, v);
                    ed.changed({ panel: true, order: true });
                }
            ), "Free: every block stays where you put it. Side by side and Top to bottom line the blocks up, and the rest moves " +
                "along when a name gets longer or a block is hidden. Back to Free puts them where they were."));
            if (!mode) { return; }
            var row = mode === "row";
            body.appendChild(note("The first block in Layers comes first. Drag a block on the canvas or in Layers to change the order."));
            var pair = document.createElement("div");
            pair.className = "ss-prop-pairs";
            pair.appendChild(numberRow(el, "stack_gap", "Gap (px)", "Space between the blocks", 1000));
            pair.appendChild(numberRow(el, "stack_padding", "Padding (px)", "Space between the edge of the container and its blocks", 1000));
            body.appendChild(pair);
            function pick(key, panel) { return function (v) { p[key] = v; ed.changed({ panel: panel }); }; }
            body.appendChild(ed.row("Align", select(
                row ? [["start", "Top"], ["center", "Middle"], ["end", "Bottom"]] : [["start", "Left"], ["center", "Center"], ["end", "Right"]],
                p.stack_align || "center", pick("stack_align")
            ), row ? "How blocks of different heights line up" : "How blocks of different widths line up"));
            body.appendChild(toggle("Box fits its content", p.stack_fit === true, function (on) {
                setFit(el, on);
                ed.changed({ panel: true });
            }, "The container is as big as what is in it, and grows and shrinks with a longer or shorter name. " +
                "Dragging a handle or typing a size turns this off."));
            var limited = Number(p.stack_max_width) > 0;
            if (p.stack_fit === true) {
                body.appendChild(numberRow(el, "stack_max_width", "Max width (px)", "The widest the box can get. 0 is no limit.", 7680));
            }
            if (p.stack_fit !== true || limited) {
                body.appendChild(ed.row("If it doesn't fit", select(
                    [["wrap", row ? "Go on to the next line" : "Break the text into lines"], ["shrink", "Make everything smaller"]],
                    p.stack_overflow === "shrink" ? "shrink" : "wrap", pick("stack_overflow", true)
                ), "What happens when the blocks need more room than there is"));
            }
            if (p.stack_fit !== true || (row && limited && p.stack_overflow !== "shrink")) {
                body.appendChild(ed.row("Spread", select(
                    row ? [["start", "From the left"], ["center", "In the middle"], ["end", "From the right"], ["between", "Over the full width"]]
                        : [["start", "From the top"], ["center", "In the middle"], ["end", "From the bottom"], ["between", "Over the full height"]],
                    p.stack_justify || "start", pick("stack_justify")
                ), "Where the blocks go when there is room left"));
            }
            if (p.stack_fit === true && !flows(el)) {
                if (parentOf(el)) {
                    body.appendChild(note("The anchor under Position decides which side stays in place when the box grows."));
                } else {
                    body.appendChild(ed.row("Stays in place", anchorGrid(el),
                        "The side that doesn't move when the box gets bigger or smaller. Pick the right side for an alert " +
                        "at the right edge, or the middle for one in the middle."));
                }
            }
        }

        function placeRow(el, box) {
            var options = [["", Layout.direction(box) === "row" ? "In the row" : "In the column"], ["own", "Its own place"]];
            if (Layout.canFill(el)) { options.push(["fill", "Background, as big as the container"]); }
            return ed.row("Place", select(options, el.props.stack_place || "", function (v) {
                if (v) { el.props.stack_place = v; } else { delete el.props.stack_place; }
                ed.changed({ panel: true, order: true });
            }), "Its own place: the block stays where you put it, like a badge on a corner. " +
                "A background lies behind the others when it is below them in Layers.");
        }

        /* The Position section of a block in such a container. True when it has no X and Y of its own. */
        function renderPlace(body, el) {
            var box = parentOf(el);
            if (!Layout.direction(box) || !Layout.canBeArranged(el)) { return; }
            el.props = el.props || {};
            if (flows(el)) {
                var order = ids(arranged(box.id));
                var at = order.indexOf(el.id);
                var wrap = document.createElement("div");
                wrap.className = "ss-stack-order";
                [["Earlier", -1, at > 0], ["Later", 1, at < order.length - 1]].forEach(function (b) {
                    var btn = document.createElement("button");
                    btn.type = "button";
                    btn.className = "ss-btn ss-btn--sm";
                    btn.textContent = b[0];
                    btn.disabled = !b[2];
                    btn.addEventListener("click", function () {
                        if (move(el, b[1])) { ed.changed({ panel: true, order: true }); }
                    });
                    wrap.appendChild(btn);
                });
                body.appendChild(ed.row("Order: " + (at + 1) + " of " + order.length, wrap,
                    "Its place in “" + box.id + "”, which arranges its blocks. The arrow keys change it on the canvas."));
                if (Layout.canFitText(el)) {
                    body.appendChild(toggle("As wide as its text", Layout.textFits(el, box), function (on) {
                        el.props.stack_text_fit = on;
                        ed.changed({ panel: true });
                    }, "The block gets wider and narrower with what it says. Off: it keeps the width and height above."));
                }
            }
            body.appendChild(placeRow(el, box));
        }

        return {
            flows: flows,
            layout: layout,
            insertAt: insertAt,
            insertAtPointer: insertAtPointer,
            insertAfter: insertAfter,
            nudge: nudge,
            showInsert: showInsert,
            clearInsert: clearInsert,
            dragStart: dragStart,
            dragMove: dragMove,
            dragEnd: dragEnd,
            flagsOf: flagsOf,
            restoreFlags: restoreFlags,
            sized: sized,
            mover: mover,
            carrier: carrier,
            scaled: scaled,
            withoutMeasured: withoutMeasured,
            arranges: function (el) { return !!Layout.direction(el); },
            fits: function (el) { return Layout.boxFits(el); },
            renderArrange: renderArrange,
            renderPlace: renderPlace
        };
    }

    window.SporeStackEditor = { create: create };
})();
