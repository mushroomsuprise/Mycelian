/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Style settings a block can have on top of its plain CSS settings: text effect, shadow, picture
 * fit, rotation, long texts, number format and the direction of a slide.
 *
 * Shared by the Spore Studio editor (loaded with a <script> tag) and every overlay
 * (spore_data_codegen.load_data_runtime_js puts it in front of the data runtime), so the canvas
 * and the live overlay do exactly the same. modules/spore_studio/block_style.py is the other half:
 * it writes the attributes and the CSS. Tests compare the two.
 */
(function (root) {
    'use strict';

    var TEXT_EFFECT_PX = 3;
    var SHADOW_PX = 12;
    var CHOICES = {
        text_effect: ['none', 'shadow', 'outline', 'glow'],
        shadow: ['none', 'shadow', 'glow'],
        text_fit: ['wrap', 'shrink', 'cut'],
        num_separator: ['none', 'comma', 'dot', 'space', 'apostrophe']
    };
    var SIDES = ['left', 'right', 'top', 'bottom'];
    var DISTANCES = ['short', 'long', 'off'];
    var PICTURE_SHADOW = { image: 1, video: 1, divider: 1 };
    var NUMBER_TYPES = { counter: 1, data_display: 1, stat_card: 1, progress_bar: 1 };
    var TEXT_FIT_TYPES = { text: 1, counter: 1, data_display: 1 };
    var BORDER_TYPES = {
        list: 1, leaderboard: 1, credits: 1, subathon_timer: 1, train_meter: 1, trivia: 1, marble_race: 1, bar_race: 1,
        plinko: 1, ad_countdown: 1, live_chart: 1, now_playing: 1, game_panel: 1, archipelago_feed: 1, qr: 1, embed: 1,
        emote_combo: 1, stream_schedule: 1, bingo_card: 1, splits: 1, chat_box: 1, slideshow: 1
    };

    function choice(value, list) {
        var v = String(value == null ? '' : value).trim().toLowerCase();
        return list.indexOf(v) >= 0 ? v : '';
    }

    function number(value, fallback) {
        if (value === '' || value == null || typeof value === 'boolean') { return fallback; }
        var n = Number(value);
        return isFinite(n) ? n : fallback;
    }

    function plain(n) { return String(Math.round(n * 10000) / 10000); }

    /* ------------------------------------------------------------ numbers */

    var MARKS = { comma: [',', '.'], dot: ['.', ','], space: ['\u00a0', ','], apostrophe: ["'", '.'] };

    /* Adds 1 to the last digit of a row of digits. */
    function carry(digits) {
        var out = digits.split('');
        for (var i = out.length - 1; i >= 0; i--) {
            if (out[i] !== '9') { out[i] = String(Number(out[i]) + 1); return out.join(''); }
            out[i] = '0';
        }
        return '1' + out.join('');
    }

    /* A number the way the block shows it; anything but a plain number comes back as it is.
       Rounds the digits as written (1.005 to 1.01), like format_number in block_style.py. */
    function formatNumber(value, decimals, separator) {
        if (value == null) { return ''; }
        var text = String(value);
        if (typeof value === 'number' && isFinite(value) && text.indexOf('e-') > 0) { text = value.toFixed(20).replace(/\.?0+$/, ''); }
        var marks = MARKS[separator] || null;
        var fixed = number(decimals, null);
        if ((fixed === null && !marks) || !/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(text.trim())) { return text; }
        var bits = text.trim().replace('-', '').split('.');
        var whole = bits[0], part = bits[1] || '';
        if (fixed !== null) {
            fixed = Math.max(0, Math.min(6, Math.trunc(fixed)));
            var up = part.length > fixed && part.charAt(fixed) >= '5';
            part = (part + '000000').slice(0, fixed);
            if (up) {
                var all = carry(whole + part);
                whole = all.slice(0, all.length - fixed);
                part = all.slice(all.length - fixed);
            }
        }
        var sign = text.trim().charAt(0) === '-' && /[1-9]/.test(whole + part) ? '-' : '';
        if (marks) { whole = whole.replace(/\B(?=(?:\d{3})+$)/g, marks[0]); }
        return sign + whole + (part ? (marks ? marks[1] : '.') + part : '');
    }

    function numberFormat(el) {
        if (!el || !el.getAttribute) { return null; }
        var decimals = number(el.getAttribute('data-spore-num-decimals'), null);
        var separator = choice(el.getAttribute('data-spore-num-separator'), CHOICES.num_separator);
        if (separator === 'none') { separator = ''; }
        return decimals === null && !separator ? null : { decimals: decimals, separator: separator };
    }

    /* A value as the block *el* shows it. */
    function numberText(el, value) {
        var format = numberFormat(el);
        if (!format) { return value == null ? '' : String(value); }
        return formatNumber(value, format.decimals, format.separator);
    }

    /* The same inside a finished text ("Ann cheered 1000"): the last place the value stands alone. */
    function numberInText(el, text, value) {
        if (!numberFormat(el) || value == null || value === '') { return text; }
        var raw = String(value), at = text.lastIndexOf(raw);
        if (at < 0 || /[\d.,]$/.test(text.slice(0, at)) || /^[.,]?\d/.test(text.slice(at + raw.length))) { return text; }
        return text.slice(0, at) + numberText(el, value) + text.slice(at + raw.length);
    }

    /* A number on its way up: whole steps, or steps of the last decimal the block shows. */
    function tickStep(el, n) {
        var format = numberFormat(el);
        var digits = format && format.decimals ? Math.max(0, Math.min(6, Math.trunc(format.decimals))) : 0;
        var f = Math.pow(10, digits);
        return Math.round(n * f) / f;
    }

    /* The text on a progress bar. */
    function barText(template, current, max, el) {
        var words = {
            value: numberText(el, current), max: numberText(el, max),
            left: numberText(el, Math.max(0, Math.round((max - current) * 1e6) / 1e6)),
            percent: String(max > 0 ? Math.floor(current / max * 100 + 1e-9) : 0)
        };
        return String(template == null ? '' : template).replace(/\{(value|max|left|percent)\}/g, function (all, key) { return words[key]; });
    }

    function paintBarText(el, current, max) {
        var host = el && el.querySelector ? el.querySelector('.spore-progress-text') : null;
        if (host) { host.textContent = barText(el.getAttribute('data-spore-bar-text'), current, max, el); }
    }

    /* ------------------------------------------------------------ long texts */

    var SMALLEST_PX = 6;

    function fitMode(el) {
        var mode = el && el.getAttribute ? el.getAttribute('data-spore-text-fit') : '';
        return mode === 'shrink' || mode === 'cut' ? mode : '';
    }

    /* The element a block's text is written into. */
    function textHost(el) {
        var box = el && el._sporeFitBox;
        return box && box.parentNode === el ? box : el;
    }

    function wrapText(el) {
        if (textHost(el) !== el) { return el._sporeFitBox; }
        var box = el.ownerDocument.createElement('div');
        box.className = 'spore-fit-text';
        while (el.firstChild) { box.appendChild(el.firstChild); }
        el.appendChild(box);
        el._sporeFitBox = box;
        return box;
    }

    function px(v) { var n = parseFloat(v); return isFinite(n) ? n : 0; }

    function room(el) {
        var css = root.getComputedStyle(el);
        return {
            w: el.clientWidth - px(css.paddingLeft) - px(css.paddingRight),
            h: el.clientHeight - px(css.paddingTop) - px(css.paddingBottom),
            font: px(css.fontSize) || 16, line: css.lineHeight, gap: css.letterSpacing
        };
    }

    function shrinkText(box, space) {
        function size(k) {
            box.style.fontSize = k === 1 ? '' : (k * 100).toFixed(2) + '%';
            box.style.lineHeight = k === 1 || !/px$/.test(space.line) ? '' : (px(space.line) * k).toFixed(2) + 'px';
            box.style.letterSpacing = k === 1 || !/px$/.test(space.gap) ? '' : (px(space.gap) * k).toFixed(3) + 'px';
            return box.offsetHeight <= space.h + 1 && box.scrollWidth <= space.w + 1;
        }
        if (size(1)) { return; }
        var low = Math.min(1, SMALLEST_PX / space.font), high = 1;
        for (var i = 0; i < 8; i++) {
            var mid = (low + high) / 2;
            if (size(mid)) { low = mid; } else { high = mid; }
        }
        size(low);
    }

    function cutText(box, space) {
        box.style.fontSize = box.style.lineHeight = box.style.letterSpacing = '';
        box.classList.add('is-cut', 'is-one-line');
        var css = root.getComputedStyle(box);
        var line = box.offsetHeight - px(css.paddingTop) - px(css.paddingBottom);
        var lines = line > 0 ? Math.max(1, Math.floor((space.h + 1) / line)) : 1;
        if (lines < 2) { return; }
        box.classList.remove('is-one-line');
        box.style.setProperty('--spore-fit-lines', String(lines));
    }

    /* Makes the block's text fit now. A hidden block has no size: it is done when it shows. */
    function fitText(el) {
        var mode = fitMode(el);
        if (!mode) { return; }
        var box = wrapText(el);
        watch(el, box);
        if (!el.clientWidth || !el.clientHeight) { el._sporeFitSize = ''; return; }
        box.classList.remove('is-cut', 'is-one-line');
        if (mode === 'shrink') { shrinkText(box, room(el)); } else { cutText(box, room(el)); }
        el._sporeFitSize = sizeKey(el);
    }

    function sizeKey(el) {
        var box = textHost(el);
        return [el.clientWidth, el.clientHeight, box.offsetWidth, box.offsetHeight].join('x');
    }

    /* The text was written. While a number ticks up the size stays (see holdText). */
    function textChanged(el) {
        if (fitMode(el) && !el._sporeFitHold) { fitText(el); }
    }

    /* Before a number ticks up: fits the longest text it will show, once, and then no more until
       releaseText. write(text) puts a text in the block. */
    function holdText(el, texts, write) {
        if (!fitMode(el)) { return; }
        var longest = texts.reduce(function (a, b) { return String(b).length > String(a).length ? b : a; }, '');
        el._sporeFitHold = false;
        write(longest);
        el._sporeFitHold = true;
    }

    function releaseText(el) { if (el) { el._sporeFitHold = false; } }

    /* A new size (also from hidden to shown), another font size, or a script that wrote over the text. */
    var resized = null;
    function watch(el, box) {
        if (el._sporeFitWatched === box) { return; }
        el._sporeFitWatched = box;
        box._sporeFitFor = el;
        if (typeof root.ResizeObserver === 'function') {
            resized = resized || new root.ResizeObserver(function (entries) {
                entries.forEach(function (entry) {
                    var own = entry.target._sporeFitFor, block = own || entry.target;
                    if (block._sporeFitHold || !block.isConnected || sizeKey(block) === block._sporeFitSize) { return; }
                    /* The text's own size may not change again inside this callback. */
                    if (own) { root.requestAnimationFrame(function () { textChanged(block); }); } else { fitText(block); }
                });
            });
            resized.observe(el);
            resized.observe(box);
        }
        if (typeof root.MutationObserver === 'function' && !el._sporeFitWrites) {
            el._sporeFitWrites = new root.MutationObserver(function () {
                if (textHost(el) === el && fitMode(el)) { fitText(el); }
            });
            el._sporeFitWrites.observe(el, { childList: true });
        }
    }

    function fitAll(scope) {
        var els = (scope || root.document).querySelectorAll('[data-spore-text-fit]');
        for (var i = 0; i < els.length; i++) { textChanged(els[i]); }
    }

    /* Once per page: fonts that arrive late change how wide the text is. */
    var fontsWatched = false;
    function watchFonts() {
        var fonts = root.document && root.document.fonts;
        if (fontsWatched || !fonts) { return; }
        fontsWatched = true;
        if (fonts.addEventListener) { fonts.addEventListener('loadingdone', function () { fitAll(); }); }
        if (fonts.ready && fonts.ready.then) { fonts.ready.then(function () { fitAll(); }); }
    }

    /* ------------------------------------------------------------ rotation */

    /* A block's whole transform: what a rule gave it, then its own rotation around its middle. */
    function withRotation(el, css, origin) {
        var turned = number(el && el.getAttribute ? el.getAttribute('data-spore-rotate') : null, 0);
        if (!turned) { return css || ''; }
        var own = 'rotate(' + plain(turned) + 'deg)';
        if (!css) { return own; }
        var at = String(origin || '').trim().split(/\s+/);
        var words = { left: '0%', top: '0%', center: '50%', right: '100%', bottom: '100%' };
        var x = 50 - parseFloat(words[at[0]] || at[0] || '50%'), y = 50 - parseFloat(words[at[1]] || at[1] || '50%');
        if (!x && !y || isNaN(x) || isNaN(y)) { return css + ' ' + own; }
        return css + ' translate(' + x + '%, ' + y + '%) ' + own + ' translate(' + (-x) + '%, ' + (-y) + '%)';
    }

    /* ------------------------------------------------------------ slides */

    var ZERO = 'translate(0, 0) ';
    var TF = 'var(--spore-tf, scale(1))';
    function moved(part) {
        return part ? 'translate(calc(var(--spore-sl-x) * ' + part + '), calc(var(--spore-sl-y) * ' + part + ')) ' + TF : ZERO + TF;
    }
    function frames(list) {
        return list.map(function (f) {
            return f[0] + ' { transform: ' + moved(f[1]) + ';' + (f[2] ? ' opacity: ' + f[2] + ';' : '') + ' }';
        }).join(' ');
    }
    var SEEN = 'var(--spore-op, 1)', GONE = 'var(--spore-sl-o, 0)';
    var SLIDE_CSS = [
        '.spore-element { --spore-sl-x: initial; --spore-sl-y: initial; --spore-sl-o: initial; }',
        '@keyframes sporeSlideFrom { ' + frames([['from', 1, GONE], ['to', 0]]) + ' }',
        '@keyframes sporeSlideTo { ' + frames([['from', 0], ['to', 1, GONE]]) + ' }',
        '@keyframes sporeBounceFrom { ' + frames([['0%', 1, GONE], ['50%', -0.2, SEEN], ['70%', 0.1], ['85%', -0.05], ['100%', 0]]) + ' }',
        '@keyframes sporeBounceTo { ' + frames([['0%', 0], ['25%', -0.17, SEEN], ['100%', 1, GONE]]) + ' }',
        '@keyframes sporeEmphBounceTo { ' + frames([['0%, 20%, 53%, 80%, 100%', 0], ['40%, 43%', 1], ['70%', 0.5], ['90%', 0.17]]) + ' }',
        '@keyframes sporeShakeTo { ' + frames([['0%, 100%', 0], ['20%', 1], ['40%', -1], ['60%', 0.67], ['80%', -0.67]]) + ' }',
        '.spore-slide-in.spore-anim-slidein, .spore-slide-in.spore-value-slide-in { animation-name: sporeSlideFrom; }',
        '.spore-slide-out.spore-anim-slideout { animation-name: sporeSlideTo; }',
        '.spore-slide-in.spore-anim-bounce-in { animation-name: sporeBounceFrom; }',
        '.spore-slide-out.spore-anim-bounce-out { animation-name: sporeBounceTo; }',
        '.spore-slide-effect.spore-emph-bounce { animation-name: sporeEmphBounceTo; }',
        '.spore-slide-effect.spore-emph-shake { animation-name: sporeShakeTo; }'
    ].join('\n');

    function addSlideCss(doc) {
        if (doc.getElementById('spore-slide-css')) { return; }
        var tag = doc.createElement('style');
        tag.id = 'spore-slide-css';
        tag.textContent = SLIDE_CSS;
        (doc.head || doc.body).appendChild(tag);
    }

    /* How far a block has to go to be off the canvas on that side. */
    function wayOut(el, side) {
        var canvas = el.ownerDocument.getElementById('sporeRoot') || el.ownerDocument.getElementById('ss-stage');
        if (!canvas || !el.getBoundingClientRect) { return 2000; }
        var name = el.style.animationName;
        el.style.animationName = 'none';
        var a = el.getBoundingClientRect(), c = canvas.getBoundingClientRect();
        el.style.animationName = name;
        var k = canvas.offsetWidth ? c.width / canvas.offsetWidth : 1;
        var far = side === 'left' ? a.right - c.left : side === 'right' ? c.right - a.left : side === 'top' ? a.bottom - c.top : c.bottom - a.top;
        /* A little more, for a shadow or an outline. */
        return Math.max(0, far / (k || 1)) + 30;
    }

    /* "left long" -> { side, distance } */
    function slideSpec(text) {
        var bits = String(text || '').trim().split(/\s+/);
        return { side: choice(bits[0], SIDES), distance: choice(bits[1], DISTANCES) };
    }

    var USUAL = {
        slideIn: ['left', 30, 150], slideOut: ['right', 30, 150], value: ['left', 30, 150],
        'bounce in': ['top', 60, 200], 'bounce out': ['bottom', 60, 200],
        'bounce effect': ['top', 18, 60], 'shake effect': ['left', 6, 24]
    };

    /* Prepares the block's next slide or bounce. dir: in, out or effect; type: the animation. With
       no side and no distance the block moves the way it always did. */
    function slide(el, dir, type, side, distance) {
        if (!el || !el.classList) { return; }
        var mark = 'spore-slide-' + dir;
        el.classList.remove(mark);
        if (type === 'slideIn' || type === 'slideOut') { type = dir === 'in' ? 'slideIn' : 'slideOut'; }
        var usual = USUAL[type === 'bounce' || type === 'shake' ? type + ' ' + dir : type];
        side = choice(side, SIDES);
        distance = choice(distance, DISTANCES) || 'short';
        if (!usual || (!side && distance === 'short')) { return; }
        side = side || usual[0];
        addSlideCss(el.ownerDocument);
        var way = distance === 'off' ? wayOut(el, side) : usual[distance === 'long' ? 2 : 1];
        if (side === 'left' || side === 'top') { way = -way; }
        var flat = side === 'left' || side === 'right';
        el.style.setProperty('--spore-sl-x', (flat ? plain(way) : '0') + 'px');
        el.style.setProperty('--spore-sl-y', (flat ? '0' : plain(way)) + 'px');
        /* From outside the canvas there is nothing to fade. */
        if (distance === 'off') { el.style.setProperty('--spore-sl-o', SEEN); } else { el.style.removeProperty('--spore-sl-o'); }
        el.classList.add(mark);
    }

    /* ------------------------------------------------------------ the editor's canvas */

    /* Same as rotation() in block_style.py. */
    function rotationOf(el) {
        var d = Math.round((number(el && el.rotation, 0) % 360) * 100) / 100;
        if (d > 180) { d -= 360; } else if (d <= -180) { d += 360; }
        return Math.round(d * 100) / 100 || 0;
    }

    function slideAttr(anims, key) {
        var type = anims && anims['anim_' + key];
        if (type !== 'slideIn' && type !== 'slideOut' && type !== 'bounce') { return ''; }
        var side = choice(anims['anim_' + key + '_side'], SIDES);
        var distance = choice(anims['anim_' + key + '_distance'], DISTANCES) || 'short';
        if (!side && distance === 'short') { return ''; }
        var usual = USUAL[type === 'bounce' ? 'bounce ' + key : key === 'in' ? 'slideIn' : 'slideOut'];
        return (side || usual[0]) + ' ' + distance;
    }

    /* The attributes block_attrs in block_style.py writes for this block. */
    function attributes(el) {
        var props = el.props || {}, type = el.type || 'container', out = {};
        var effect = type === 'archipelago_feed' ? '' : choice(props.text_effect, CHOICES.text_effect);
        if (effect) { out['data-spore-text-effect'] = effect; }
        var drawn = choice(props.shadow, CHOICES.shadow);
        if (drawn) {
            out['data-spore-shadow'] = drawn;
            if (PICTURE_SHADOW[type] || (type === 'progress_bar' && String(props.bar_shape || '').trim().toLowerCase() === 'ring')) { out['data-spore-shadow-on'] = 'picture'; }
        }
        var turned = rotationOf(el);
        if (turned) { out['data-spore-rotate'] = plain(turned); }
        var fit = TEXT_FIT_TYPES[type] && !props.scroll ? choice(props.text_fit, CHOICES.text_fit) : '';
        if (fit) { out['data-spore-text-fit'] = fit; }
        if (NUMBER_TYPES[type]) {
            var decimals = number(props.num_decimals, null);
            if (decimals !== null) { out['data-spore-num-decimals'] = String(Math.max(0, Math.min(6, Math.trunc(decimals)))); }
            var separator = choice(props.num_separator, CHOICES.num_separator);
            if (separator) { out['data-spore-num-separator'] = separator; }
        }
        ['in', 'out'].forEach(function (key) {
            var way = slideAttr(el.animations, key);
            if (way) { out['data-spore-slide-' + key] = way; }
        });
        return out;
    }

    function drawsNewBorder(el) {
        var props = (el && el.props) || {};
        return !!BORDER_TYPES[el.type] && el.border_inside === true && number(props.border_width, 0) > 0 && !props.border_style;
    }

    /* Paints these settings on a block of the canvas (its plain CSS is there already). scale: the
       block's own scale, for the sizes that aren't set. */
    function paint(node, el, scale) {
        var props = el.props || {}, attrs = attributes(el);
        Object.keys(attrs).forEach(function (name) { node.setAttribute(name, attrs[name]); });
        function size(name, value, usual) {
            node.style.setProperty(name, plain(Math.max(0, number(value, usual * (scale || 1)))) + 'px');
        }
        if (attrs['data-spore-text-effect']) {
            size('--spore-tx', props.text_effect_strength, TEXT_EFFECT_PX);
            node.style.setProperty('--spore-tx-color', props.text_effect_color || 'initial');
        }
        if (attrs['data-spore-shadow']) {
            size('--spore-bs', props.shadow_strength, SHADOW_PX);
            node.style.setProperty('--spore-bs-color', props.shadow_color || 'initial');
        }
        if (el.type === 'text' && props.line_breaks === true && !props.white_space) { node.style.whiteSpace = 'pre-line'; }
        if (drawsNewBorder(el)) { node.style.borderStyle = 'solid'; }
    }

    root.SporeBlockStyle = {
        CHOICES: CHOICES, SIDES: SIDES, DISTANCES: DISTANCES, BORDER_TYPES: BORDER_TYPES, NUMBER_TYPES: NUMBER_TYPES,
        TEXT_FIT_TYPES: TEXT_FIT_TYPES, PICTURE_SHADOW: PICTURE_SHADOW, TEXT_EFFECT_PX: TEXT_EFFECT_PX, SHADOW_PX: SHADOW_PX,
        formatNumber: formatNumber, numberFormat: numberFormat, numberText: numberText, numberInText: numberInText,
        tickStep: tickStep, barText: barText, paintBarText: paintBarText,
        fitMode: fitMode, textHost: textHost, fitText: fitText, textChanged: textChanged, holdText: holdText,
        releaseText: releaseText, fitAll: fitAll, watchFonts: watchFonts,
        withRotation: withRotation, rotationOf: rotationOf,
        slide: slide, slideSpec: slideSpec, SLIDE_CSS: SLIDE_CSS,
        attributes: attributes, drawsNewBorder: drawsNewBorder, paint: paint
    };
    if (typeof module !== 'undefined' && module.exports) { module.exports = root.SporeBlockStyle; }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
