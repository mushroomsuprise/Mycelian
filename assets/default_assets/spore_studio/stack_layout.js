/*
 * Containers that arrange their blocks (Arrange: side by side or top to bottom).
 *
 * css() is the CSS for one block: the same sums as modules/spore_studio/stack_layout.py, which
 * writes it into saved overlays (a test compares the two). The editor canvas uses it from here.
 * shrink() makes the blocks of a container smaller until they fit ("If it doesn't fit: make
 * everything smaller"). Overlays with such a container load this file; the canvas uses it too.
 *
 * No editor state in here, and nothing newer than OBS's oldest browser (Chromium 103).
 */
(function () {
    "use strict";

    var NEVER_ARRANGED = { audio: true, confetti: true, emote_rain: true };
    var BACKDROPS = { shape: true, gradient: true, image: true, video: true };
    var TEXT_FIT = { text: true, counter: true, data_display: true, clock: false, timer: false };
    var DEFAULT_GAP = 8;
    var REACH = 10000;
    var FLEX = { start: "flex-start", center: "center", end: "flex-end", between: "space-between" };
    var FACTOR = { left: 0, top: 0, center: 0.5, right: 1, bottom: 1 };
    /* Smaller than this nobody can read it: then it sticks out. */
    var SMALLEST = 0.15;

    function num(value, fallback, low, high) {
        var n = typeof value === "string" && !value.trim() ? NaN : value == null || typeof value === "object" ? NaN : Number(value);
        if (!isFinite(n)) { return fallback; }
        if (low != null) { n = Math.max(low, n); }
        return high != null ? Math.min(high, n) : n;
    }

    function px(n) { return (Math.round(n * 100) / 100 || 0) + "px"; }

    function propsOf(el) { return (el && el.props) || {}; }
    function typeOf(el) { return String((el && el.type) || "container").toLowerCase(); }

    /* "row", "column" or "" (Free). */
    function direction(el) {
        var value = el && typeOf(el) === "container" ? propsOf(el).stack : "";
        return value === "row" || value === "column" ? value : "";
    }

    function boxFits(el) { return !!direction(el) && propsOf(el).stack_fit === true; }

    function canBeArranged(el) { return !!el && !NEVER_ARRANGED[typeOf(el)]; }

    /* The container decides where this block goes. */
    function isArranged(el, parent) {
        return !!direction(parent) && canBeArranged(el) && ["own", "fill"].indexOf(propsOf(el).stack_place) < 0;
    }

    function canFill(el) { return !!el && !!BACKDROPS[typeOf(el)]; }

    /* A background: behind or over the arranged blocks, as big as their container. */
    function fillsBox(el, parent) { return !!direction(parent) && canFill(el) && propsOf(el).stack_place === "fill"; }

    function canFitText(el) {
        return TEXT_FIT.hasOwnProperty(typeOf(el)) && !(propsOf(el).scroll && typeOf(el) !== "text");
    }

    function textFits(el, parent) {
        if (!canFitText(el) || !isArranged(el, parent)) { return false; }
        var wanted = propsOf(el).stack_text_fit;
        return typeof wanted === "boolean" ? wanted : TEXT_FIT[typeOf(el)];
    }

    function shrinks(el) {
        return !!direction(el) && propsOf(el).stack_overflow === "shrink" &&
            (!boxFits(el) || num(propsOf(el).stack_max_width, 0, 0) > 0);
    }

    /* What a border adds to W and H; blocks made since border_inside count it in. */
    function outsideBorder(el) {
        var props = propsOf(el);
        if (!el || el.border_inside === true || /^(none|hidden)$/i.test(String(props.border_style || "").trim())) { return 0; }
        return num(props.border_width, 0, 0) * 2;
    }

    /* {order, z} per child in model (back to front) order: the first row in Layers comes first. */
    function childSlots(container, children) {
        if (!direction(container)) { return children.map(function () { return null; }); }
        var flows = children.map(function (ch) { return isArranged(ch, container); });
        var left = flows.filter(Boolean).length;
        return flows.map(function (flow, z) {
            if (flow) { left -= 1; }
            return { order: flow ? left : 0, z: z };
        });
    }

    function anchorFactor(anchor) {
        var f = FACTOR[anchor];
        return f === undefined ? 0 : f;
    }

    /* Hold one side (or the middle) of a box in place while its size changes. offset: pixels
       from that side of the container; null when ``at``, the place itself, counts. */
    function axis(start, end, anchor, offset, at) {
        var f = anchorFactor(anchor);
        if (f === 0) { return [[start, px(offset === null ? at : offset)], [end, "auto"]]; }
        if (f === 1) { return [[start, "auto"], [end, offset === null ? "calc(100% - " + px(at) + ")" : px(-offset)]]; }
        var sides = offset === null
            ? [[start, px(at - REACH)], [end, "calc(100% - " + px(at + REACH) + ")"]]
            : [[start, "calc(50% + " + px(offset - REACH) + ")"], [end, "calc(50% - " + px(offset + REACH) + ")"]];
        return sides.concat([["margin-" + start, "auto"], ["margin-" + end, "auto"]]);
    }

    function word(value, fallback) { return String(value || fallback).trim().toLowerCase(); }

    function heldInPlace(el, parent) {
        var props = propsOf(el);
        var size = el.size || {};
        var pos = el.position || {};
        var placement = parent && el.placement && typeof el.placement === "object" ? el.placement : null;
        var border = outsideBorder(el);
        var out = [];
        [["left", "right", "w", "h", "x"], ["top", "bottom", "h", "v", "y"]].forEach(function (a) {
            var anchor;
            if (placement) {
                anchor = word(placement["anchor_" + a[3]], a[0]);
                out = out.concat(axis(a[0], a[1], anchor, num(placement["offset_" + a[4]], 0) + border * anchorFactor(anchor), 0));
                return;
            }
            anchor = word(props["stack_anchor_" + a[3]], a[0]);
            out = out.concat(axis(a[0], a[1], anchor, null,
                num(pos[a[4]], 0) + (num(size[a[2]], 0, 0) + border) * anchorFactor(anchor)));
        });
        return out;
    }

    function containerCss(el, arranged) {
        var props = propsOf(el);
        var row = direction(el) === "row";
        var fits = boxFits(el);
        var pad = px(num(props.stack_padding, 0, 0, 1000));
        var widest = fits ? num(props.stack_max_width, 0, 0, 7680) : 0;
        var wraps = row && props.stack_overflow !== "shrink" && (!fits || widest > 0 || arranged);
        var align = FLEX[props.stack_align] || "center";
        if (align === "space-between") { align = "center"; }
        function inner(n) {
            return el.border_inside === true || pad === "0px" ? px(n) : "calc(" + px(n) + " - 2 * " + pad + ")";
        }
        var out = [
            ["display", "flex"],
            ["flex-direction", row ? "row" : "column"],
            ["flex-wrap", wraps ? "wrap" : "nowrap"],
            ["gap", px(num(props.stack_gap, DEFAULT_GAP, 0, 1000))],
            ["align-items", align],
            ["align-content", align],
            ["justify-content", FLEX[props.stack_justify] || "flex-start"],
            ["padding", pad],
            ["isolation", "isolate"]
        ];
        if (!fits) {
            var size = el.size || {};
            return out.concat([["width", inner(num(size.w, 0, 0))], ["height", inner(num(size.h, 0, 0))]]);
        }
        var room = "none";
        if (arranged) { room = pad === "0px" || el.border_inside === true ? "100%" : "calc(100% - 2 * " + pad + ")"; }
        if (widest > 0) { room = arranged ? "min(" + inner(widest) + ", " + room + ")" : inner(widest); }
        return out.concat([["width", "max-content"], ["height", "max-content"], ["max-width", room]]);
    }

    /* [[property, value], ...] that arranging adds to a block; empty when it has no part in it. */
    function css(el, parent, slot) {
        var out = [];
        var arranged = isArranged(el, parent);
        if (direction(el)) { out = containerCss(el, arranged); }
        if (arranged) {
            out = out.concat([["position", "relative"], ["left", "0px"], ["top", "0px"], ["flex", "none"]]);
            if (textFits(el, parent)) {
                out = out.concat([["width", "max-content"], ["height", "auto"], ["box-sizing", "border-box"],
                    ["max-width", "100%"], ["overflow-wrap", "break-word"]]);
            }
        } else if (fillsBox(el, parent)) {
            out = out.concat([["left", "0px"], ["top", "0px"], ["width", "100%"], ["height", "100%"], ["box-sizing", "border-box"]]);
        } else if (boxFits(el) || (boxFits(parent) && canBeArranged(el))) {
            out = out.concat(heldInPlace(el, parent));
        }
        if (direction(parent) && slot) { out = out.concat([["order", String(slot.order)], ["z-index", String(slot.z)]]); }
        return out;
    }

    /* ---------------------------------------------------- make everything smaller */

    function side(cs, a, b) { return (parseFloat(cs[a]) || 0) + (parseFloat(cs[b]) || 0); }

    /* The blocks in the row: not the hidden ones, nor what has its own place (or is the editor's). */
    function rowBlocks(node) {
        return Array.prototype.filter.call(node.children || [], function (kid) {
            var cs = window.getComputedStyle(kid);
            return cs.position !== "absolute" && cs.display !== "none";
        });
    }

    /*
     * Zoom the blocks of ``node`` so they fit: its widest size when the box fits its content, else
     * the box itself. Returns the zoom (1 = as designed). Only reads the container's own size,
     * which every browser reports the same way; sizes of zoomed blocks differ between them.
     */
    function shrink(node) {
        if (!node.offsetWidth && !node.offsetHeight) { return num(node.__sporeStackZoom, 1); }
        var cs = window.getComputedStyle(node);
        var padX = side(cs, "paddingLeft", "paddingRight");
        var padY = side(cs, "paddingTop", "paddingBottom");
        var fits = node.getAttribute("data-spore-stack-fit") === "true";
        var limitW = node.clientWidth - padX;
        var limitH = node.clientHeight - padY;
        if (fits) {
            // Padding (and the border) count inside a widest size that is for the border box.
            var inside = cs.boxSizing === "border-box" ? padX + side(cs, "borderLeftWidth", "borderRightWidth") : 0;
            limitH = Infinity;
            limitW = Infinity;
            // "500px", or "min(500px, 100%)" inside another row; "none" and "100%" are no limit of its own.
            var widest = /^(?:min\()?([\d.]+)px/.exec(cs.maxWidth);
            if (widest) { limitW = parseFloat(widest[1]) - inside; }
        }
        var kids = Array.prototype.filter.call(node.children || [], function (kid) {
            return window.getComputedStyle(kid).position !== "absolute";
        });
        var style = node.style;
        var keep = [style.width, style.height, style.maxWidth];
        style.width = style.height = "max-content";
        style.maxWidth = "none";
        function zoomTo(k) { kids.forEach(function (kid) { kid.style.zoom = k === 1 ? "" : String(k); }); }
        var gap = parseFloat(cs.columnGap) || 0;
        var gaps = gap * Math.max(0, rowBlocks(node).length - 1);
        var row = cs.flexDirection !== "column";
        var k = 1;
        zoomTo(1);
        for (var i = 0; i < 8; i++) {
            var w = node.clientWidth - padX;
            var h = node.clientHeight - padY;
            if ((w <= limitW && h <= limitH) || k <= SMALLEST) { break; }
            // The space between blocks stays as it is: only the blocks give way.
            var gapW = row ? gaps : 0;
            var gapH = row ? 0 : gaps;
            var byW = w > limitW ? Math.max(0, limitW - gapW) / Math.max(1, w - gapW) : 1;
            var byH = h > limitH ? Math.max(0, limitH - gapH) / Math.max(1, h - gapH) : 1;
            k = Math.max(SMALLEST, Math.floor(k * Math.min(byW, byH, 0.998) * 1000) / 1000);
            zoomTo(k);
        }
        style.width = keep[0];
        style.height = keep[1];
        style.maxWidth = keep[2];
        node.__sporeStackZoom = k;
        return k;
    }

    /* In an overlay: fit again whenever something in such a container changes. Inner boxes go
       first, because the outer one counts with their size. */
    function watch(root) {
        var boxes = Array.prototype.slice.call(root.querySelectorAll("[data-spore-stack-shrink]")).reverse();
        boxes.forEach(shrink);
        if (!boxes.length) { return; }
        function fitAround(nodes) {
            boxes.filter(function (box) {
                return nodes.some(function (n) { return box.contains(n); });
            }).forEach(shrink);
        }
        function targets(list) { return Array.prototype.map.call(list, function (e) { return e.target; }); }
        // Another text, or a block shown or hidden: before the page is drawn again.
        if (typeof MutationObserver === "function") {
            var changes = new MutationObserver(function (list) { fitAround(targets(list)); });
            boxes.forEach(function (box) {
                changes.observe(box, {
                    childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ["data-spore-hidden", "src"]
                });
            });
        }
        // Anything else that changes a size: a font or picture that finished loading.
        if (typeof ResizeObserver === "function") {
            var sizes = new ResizeObserver(function (list) { fitAround(targets(list)); });
            boxes.forEach(function (box) {
                sizes.observe(box);
                Array.prototype.forEach.call(box.children, function (kid) { sizes.observe(kid); });
            });
        }
    }

    window.SporeStackLayout = {
        DEFAULT_GAP: DEFAULT_GAP,
        direction: direction,
        boxFits: boxFits,
        isArranged: isArranged,
        canBeArranged: canBeArranged,
        canFill: canFill,
        fillsBox: fillsBox,
        canFitText: canFitText,
        textFits: textFits,
        shrinks: shrinks,
        outsideBorder: outsideBorder,
        anchorFactor: anchorFactor,
        childSlots: childSlots,
        css: css,
        shrink: shrink,
        watch: watch
    };

    function start() {
        var root = document.getElementById("sporeRoot");
        if (root) { watch(root); }
    }
    if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", start); } else { start(); }
})();
