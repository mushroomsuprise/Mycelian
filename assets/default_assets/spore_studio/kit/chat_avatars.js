/* Copyright (c) 2024-2026 Mycelian
 * SPDX-License-Identifier: MIT
 *
 * Chat avatars block: everyone who chats gets an avatar that walks along the bottom, shows what they
 * say, and jumps or dances on command. Subs, gifts, cheers and tips make them celebrate; a raid
 * brings a crowd running in.
 *
 * An avatar is the viewer's round profile picture, or a small mushroom. Pictures come with the
 * message (YouTube) or are asked for by name (viewer_pictures_request: Twitch and Kick); until one is
 * there, and for viewers without one, the circle shows their initial.
 */
(function (root) {
    var K = root && root.SporeKit;
    if (!K || K.get("chat_avatars")) { return; }

    var FIELDS = [
        { key: "avt_style", label: "Show viewers as", type: "select", default: "picture",
          options: [{ value: "picture", label: "Their profile picture" }, { value: "mushroom", label: "A mushroom" }],
          tooltip: "Profile pictures come from Twitch, YouTube and Kick. Viewers without one show their initial." },
        { key: "avt_max", label: "Most at once", type: "number", default: 15, min: 1, max: 60,
          tooltip: "When it is full, the one who has been quiet longest makes way for someone new" },
        { key: "avt_minutes", label: "Leaves after (quiet minutes)", type: "number", default: 5, min: 1, max: 240, tooltip: "How long a viewer's avatar stays after their last message" },
        { key: "avt_ignore", label: "Never show", type: "text", default: "nightbot, streamelements, streamlabs, moobot, fossabot",
          tooltip: "Names that never get an avatar, separated by commas. Add your bot's name here." },
        { key: "avt_bubbles", label: "Show what they say", type: "checkbox", default: true, tooltip: "A speech bubble with the message. Commands (starting with !) never show." },
        { key: "avt_bubble_s", label: "Bubble stays for (seconds)", type: "number", default: 6, min: 1, max: 60, tooltip: "How long a message shows" },
        { key: "avt_bubble_max", label: "Longest message (letters)", type: "number", default: 80, min: 10, max: 300, tooltip: "Longer messages are cut off with \u2026" },
        { key: "avt_emotes", label: "All emotes as pictures", type: "checkbox", default: false,
          tooltip: "On: also those from Kick, 7TV, BetterTTV and FrankerFaceZ. Off: only Twitch emotes are pictures, the others are words." },
        { key: "avt_commands", label: "Viewers can move them", type: "checkbox", default: true, tooltip: "The chat commands below make a viewer's own avatar jump or dance" },
        { key: "avt_jump", label: "Jump command", type: "text", default: "!jump", tooltip: "What to type in chat" },
        { key: "avt_dance", label: "Dance command", type: "text", default: "!dance", tooltip: "What to type in chat" },
        { key: "avt_react", label: "Celebrate support", type: "checkbox", default: true, tooltip: "Everyone jumps for a sub, gift, cheer or tip, and the supporter's own avatar dances" },
        { key: "avt_raid", label: "Raiders run in", type: "checkbox", default: true, tooltip: "A raid brings a crowd that runs across the screen" },
        { key: "avt_raid_max", label: "Most raiders shown", type: "number", default: 25, min: 1, max: 100, tooltip: "One avatar per raider, up to this many" },
        { key: "avt_size", label: "Size (px)", type: "number", default: 90, min: 24, max: 400, tooltip: "Height of an avatar" },
        { key: "avt_speed", label: "Walking speed (%)", type: "number", default: 100, min: 0, max: 400, tooltip: "0 makes them stand still" },
        { key: "avt_ring", label: "Ring around pictures (px)", type: "number", default: 4, min: 0, max: 40, tooltip: "0 shows no ring. Its color is the next setting." },
        { key: "avt_colors", label: "Avatar color", type: "select", default: "chat",
          options: [{ value: "chat", label: "Their name color in chat" }, { value: "own", label: "A fixed color for each viewer" }],
          tooltip: "The ring around a picture, or the mushroom's cap. Viewers without a name color always get a fixed color of their own." },
        { key: "avt_names", label: "Names", type: "select", default: "always",
          options: [{ value: "always", label: "Always" }, { value: "talking", label: "Only while they talk" }, { value: "never", label: "Never" }],
          tooltip: "When the name shows under an avatar" },
        { key: "avt_bubble_bg", label: "Bubble color", type: "color", default: "#ffffff", tooltip: "Fill of the speech bubbles" },
        { key: "avt_bubble_color", label: "Bubble text color", type: "color", default: "#1f2937", tooltip: "Text in the speech bubbles" }
    ];

    var CAPS = ["#ef4444", "#f97316", "#eab308", "#22c55e", "#14b8a6", "#3b82f6", "#8b5cf6", "#ec4899"];
    var SUPPORT = ["sub", "resub", "giftsub", "gift", "bit", "bits", "cheer", "donation", "tip", "superchat", "super_chat"];
    var ASK_AGAIN = 5 * 60000;   /* a viewer whose picture could not be found is asked about again after this */
    var GRAVITY = 1900, WALK = 38, RUN = 260;

    var CSS = ".spore-kit-chat_avatars { overflow: hidden; }\n" +
        ".spore-avt { position: absolute; left: 0; bottom: 0; display: flex; flex-direction: column; align-items: center; width: 0; will-change: transform; transition: opacity .4s ease; }\n" +
        ".spore-avt.is-gone { opacity: 0; }\n" +
        ".spore-avt-body { flex: none; transform-origin: 50% 100%; }\n" +
        ".spore-avt-body svg { display: block; height: 100%; width: auto; overflow: visible; }\n" +
        ".spore-avt.is-walking .spore-avt-body { animation: sporeAvtWalk .55s ease-in-out infinite; }\n" +
        ".spore-avt.is-running .spore-avt-body { animation: sporeAvtWalk .26s ease-in-out infinite; }\n" +
        ".spore-avt.is-dancing .spore-avt-body { animation: sporeAvtDance .5s ease-in-out infinite; }\n" +
        ".spore-avt-pic { position: relative; display: flex; align-items: center; justify-content: center; height: 100%; aspect-ratio: 1; border-radius: 50%; overflow: hidden; box-sizing: border-box; border: 0 solid; color: #fff; font-weight: 700; line-height: 1; text-shadow: 0 1px 3px rgba(0, 0, 0, .5); box-shadow: 0 2px 6px rgba(0, 0, 0, .35); }\n" +
        ".spore-avt-pic img, .spore-avt-pic svg { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }\n" +
        "@keyframes sporeAvtWalk { 0%, 100% { transform: rotate(-4deg); } 50% { transform: rotate(4deg) translateY(-3%); } }\n" +
        "@keyframes sporeAvtDance { 0%, 100% { transform: rotate(-14deg) scaleY(.92); } 25% { transform: translateY(-9%); } 50% { transform: rotate(14deg) scaleY(.92); } 75% { transform: translateY(-9%); } }\n" +
        ".spore-avt-name { flex: none; height: 1.35em; line-height: 1.35; font-weight: 700; white-space: nowrap; transform: translateX(var(--avt-in, 0px)); text-shadow: 0 1px 3px rgba(0, 0, 0, .8), 0 0 2px rgba(0, 0, 0, .8); }\n" +
        ".spore-avt-bubble { position: relative; flex: none; width: max-content; max-width: 13em; margin-bottom: .55em; padding: .35em .65em; border-radius: .8em; box-sizing: border-box; line-height: 1.25; overflow-wrap: anywhere; text-align: center; transform: translateX(var(--avt-in, 0px)); animation: sporeAvtSay .2s ease-out; }\n" +
        ".spore-avt-bubble::after { content: ''; position: absolute; left: calc(50% - var(--avt-arrow, 0px)); bottom: -.4em; margin-left: -.4em; border: .4em solid transparent; border-bottom: 0; border-top-color: var(--avt-bubble); }\n" +
        ".spore-avt-bubble img { height: 1.4em; vertical-align: middle; }\n" +
        "@keyframes sporeAvtSay { from { opacity: 0; transform: translateX(var(--avt-in, 0px)) translateY(.4em) scale(.9); } }";

    /* A mushroom: one of three caps, with spots, eyes and feet. */
    function drawing(color, seed) {
        var caps = ["M6 46 C6 14 28 4 50 4 C72 4 94 14 94 46 C94 54 6 54 6 46 Z",
            "M4 48 C10 22 34 2 50 2 C66 2 90 22 96 48 C96 55 4 55 4 48 Z",
            "M8 44 C2 20 26 8 50 8 C74 8 98 20 92 44 C88 55 12 55 8 44 Z"];
        var spots = [[[30, 26, 7], [58, 17, 6], [74, 35, 6], [46, 39, 4]], [[50, 18, 7], [28, 38, 6], [72, 38, 6]], [[36, 20, 5], [64, 24, 8], [22, 38, 5], [48, 40, 5], [82, 39, 4]]];
        var pick = seed % 3;
        return '<svg viewBox="0 0 100 110" aria-hidden="true"><ellipse cx="38" cy="104" rx="10" ry="5.5" fill="#d6b98c"/><ellipse cx="62" cy="104" rx="10" ry="5.5" fill="#d6b98c"/>' +
            '<path d="M32 48 C30 72 26 84 28 94 C30 104 70 104 72 94 C74 84 70 72 68 48 Z" fill="#fdf2dc"/>' +
            '<path d="' + caps[pick] + '" fill="' + color + '"/>' +
            spots[pick].map(function (s) { return '<circle cx="' + s[0] + '" cy="' + s[1] + '" r="' + s[2] + '" fill="#fff" opacity=".85"/>'; }).join("") +
            '<circle cx="42" cy="70" r="3.6" fill="#1f2937"/><circle cx="58" cy="70" r="3.6" fill="#1f2937"/>' +
            '<path d="M45 78 Q50 83 55 78" fill="none" stroke="#1f2937" stroke-width="2.4" stroke-linecap="round"/>' +
            '<circle cx="35" cy="77" r="3.4" fill="#fca5a5" opacity=".7"/><circle cx="65" cy="77" r="3.4" fill="#fca5a5" opacity=".7"/></svg>';
    }

    /* A round picture: the initial on the viewer's color, and the picture over it once it has loaded. */
    function portrait(name, color, cfg) {
        var pic = K.make("div", "spore-avt-pic", (Array.from(String(name || "").trim())[0] || "?").toUpperCase());
        pic.style.background = color;
        pic.style.borderColor = color;
        pic.style.borderWidth = Math.min(cfg.avt_ring, cfg.avt_size / 4) + "px";
        pic.style.fontSize = Math.round(cfg.avt_size * 0.45) + "px";
        return pic;
    }

    /* The editor's sample viewers have no picture of their own. */
    var PERSON = '<svg viewBox="0 0 100 100" aria-hidden="true"><rect width="100" height="100" fill="#fff" opacity=".22"/><circle cx="50" cy="40" r="19" fill="#fff" opacity=".9"/><path d="M12 100 C14 68 86 68 88 100 Z" fill="#fff" opacity=".9"/></svg>';

    function picturePlatform(name) { name = String(name || "").toLowerCase(); return name === "twitch" || name === "kick" ? name : ""; }

    function Garden(host, cfg) {
        this.pictures = Object.create(null);   /* "platform:name" -> { url, at } */
        this.wanted = Object.create(null);     /* platform -> { name: true }, asked for together */
        this.ask = null;                       /* asks Mycelian for pictures; null in the editor */
        this.host = host;
        this.cfg = cfg;
        this.list = [];
        this.ignore = K.names(cfg.avt_ignore);
        this.last = 0;
        this.looping = false;
    }

    function keyOf(name) { return String(name || "").trim().toLowerCase(); }

    /* The block's width: read once per frame, every avatar needs it. */
    Garden.prototype.wide = function () { return this.now || this.width(); };

    Garden.prototype.width = function () { return this.host.clientWidth || this.host.offsetWidth || 800; };

    Garden.prototype.find = function (name) {
        var key = keyOf(name);
        return this.list.filter(function (a) { return a.key === key && !a.runner; })[0] || null;
    };

    Garden.prototype.cap = function (name, color) {
        var chat = this.cfg.avt_colors === "chat" && /^#[0-9a-f]{3,8}$/i.test(String(color || "")) ? color : "";
        return chat || CAPS[K.hash(keyOf(name)) % CAPS.length];
    };

    Garden.prototype.make = function (name, color, x) {
        var cfg = this.cfg, node = K.make("div", "spore-avt");
        var body = K.make("div", "spore-avt-body");
        body.style.height = cfg.avt_size + "px";
        var pic = cfg.avt_style === "picture" ? portrait(name, this.cap(name, color), cfg) : null;
        if (pic) { body.appendChild(pic); } else { body.innerHTML = drawing(this.cap(name, color), K.hash(keyOf(name))); }
        var label = K.make("div", "spore-avt-name", name);
        node.appendChild(body);
        node.appendChild(label);
        node.style.setProperty("--avt-bubble", cfg.avt_bubble_bg);
        this.host.appendChild(node);
        var a = { key: keyOf(name), name: name, node: node, body: body, pic: pic, url: "", label: label, bubble: null, x: x, y: 0, vy: 0,
            dir: Math.random() < 0.5 ? -1 : 1, pace: 0.7 + Math.random() * 0.6, walking: true, change: 0, seen: Date.now(), dance: 0, jumps: 0, runner: false };
        this.list.push(a);
        this.names(a);
        this.place(a);
        return a;
    };

    /* Puts a picture in the avatar's circle. A link that doesn't load leaves the initial. */
    Garden.prototype.show = function (a, url) {
        if (!a.pic || !/^https:\/\//i.test(String(url || "")) || a.url === url) { return; }
        a.url = url;
        var img = K.make("img");
        img.alt = "";
        img.referrerPolicy = "no-referrer";
        img.onload = function () {
            if (a.url !== url) { return; }
            Array.prototype.slice.call(a.pic.querySelectorAll("img")).forEach(function (old) { a.pic.removeChild(old); });
            a.pic.appendChild(img);
        };
        img.onerror = function () { if (a.url === url) { a.url = ""; } };
        img.src = url;
    };

    /* Finds the picture for an avatar: given with the event, known already, or asked for. */
    Garden.prototype.portray = function (a, platform, login, given) {
        if (!a.pic) { return; }
        if (given) { this.show(a, given); return; }
        platform = picturePlatform(platform);
        login = keyOf(login || a.name);
        if (!platform || !login) { return; }
        a.from = platform + ":" + login;
        var known = this.pictures[a.from], self = this;
        if (known && (known.url || Date.now() - known.at < ASK_AGAIN)) { this.show(a, known.url); return; }
        if (!this.ask) { return; }
        this.pictures[a.from] = { url: "", at: Date.now() };
        (this.wanted[platform] = this.wanted[platform] || Object.create(null))[login] = true;
        if (this.asking) { return; }
        this.asking = setTimeout(function () {
            var wanted = self.wanted;
            self.asking = null;
            self.wanted = Object.create(null);
            Object.keys(wanted).forEach(function (p) { self.ask(p, Object.keys(wanted[p])); });
        }, 200);
    };

    /* The answer: { platform, pictures: { name: link } } */
    Garden.prototype.learn = function (data) {
        var self = this, platform = picturePlatform(data && data.platform), found = (data && data.pictures) || {};
        if (!platform) { return; }
        Object.keys(found).forEach(function (name) {
            var key = platform + ":" + keyOf(name), url = String(found[name] || "");
            self.pictures[key] = { url: url, at: Date.now() };
            self.list.forEach(function (a) { if (a.from === key) { self.show(a, url); } });
        });
        var keys = Object.keys(this.pictures);
        keys.slice(0, Math.max(0, keys.length - 500)).forEach(function (key) { delete self.pictures[key]; });
    };

    /* The viewer's avatar, made when they don't have one yet. null for ignored names. */
    Garden.prototype.join = function (name, color) {
        var key = keyOf(name), self = this;
        if (!key || this.ignore.indexOf(key) >= 0) { return null; }
        var a = this.find(name);
        if (!a) {
            var own = this.list.filter(function (b) { return !b.runner; });
            if (own.length >= this.cfg.avt_max) {
                own.sort(function (p, q) { return p.seen - q.seen; });
                own.slice(0, own.length - this.cfg.avt_max + 1).forEach(function (b) { self.remove(b); });
            }
            var half = this.cfg.avt_size / 2;
            a = this.make(name, color, half + Math.random() * Math.max(0, this.width() - half * 2));
            a.y = Math.min(260, this.cfg.avt_size * 2);   /* drops in from above */
        }
        a.seen = Date.now();
        this.run();
        return a;
    };

    Garden.prototype.remove = function (a) {
        this.list = this.list.filter(function (b) { return b !== a; });
        clearTimeout(a.hush);
        a.node.classList.add("is-gone");
        setTimeout(function () { if (a.node.parentNode) { a.node.parentNode.removeChild(a.node); } }, 420);
    };

    Garden.prototype.names = function (a) {
        var when = this.cfg.avt_names;
        a.label.style.visibility = when === "always" || (when === "talking" && a.bubble) ? "" : "hidden";
        a.label.style.display = when === "never" || a.runner ? "none" : "";
        a.measured = false;
    };

    /* Half the width of the avatar's name and bubble, for keepIn. Read in the next frame, before
       anything moves, so a busy chat doesn't lay the page out once per message. */
    Garden.prototype.measure = function (a) {
        a.measured = true;
        a.label._half = a.runner || a.label.style.visibility ? 0 : (a.label.offsetWidth || 0) / 2;
        if (a.bubble) { a.bubble._half = (a.bubble.offsetWidth || 0) / 2; }
    };

    /* A name or bubble that would stick out at a side moves in; the bubble's arrow stays over its avatar. */
    Garden.prototype.keepIn = function (a, node) {
        var half = node._half, width, by = 0;
        if (half && !a.runner) {
            width = this.wide();
            if (a.x + half > width) { by = width - half - a.x; }
            if (a.x + by - half < 0) { by = half - a.x; }
        }
        by = Math.round(by);
        if (by === (node._in || 0)) { return; }
        node._in = by;
        node.style.setProperty("--avt-in", by + "px");
        var far = Math.max(0, half - 16);   /* not past the bubble's round corner */
        node.style.setProperty("--avt-arrow", Math.max(-far, Math.min(far, by)) + "px");
    };

    Garden.prototype.say = function (a, parts) {
        var self = this, left = this.cfg.avt_bubble_max, bubble = K.make("div", "spore-avt-bubble");
        parts.forEach(function (p) {
            if (left <= 0) { return; }
            if (p.url) {
                var img = K.make("img");
                img.alt = p.text;
                img.onload = function () { if (a.bubble === bubble) { a.measured = false; } };
                img.src = p.url;
                bubble.appendChild(img);
                left -= 2;
                return;
            }
            var chars = Array.from(p.text);
            bubble.appendChild(document.createTextNode(chars.length > left ? chars.slice(0, left).join("") + "\u2026" : p.text));
            left -= chars.length;
        });
        if (!bubble.childNodes.length) { return; }
        bubble.style.background = this.cfg.avt_bubble_bg;
        bubble.style.color = this.cfg.avt_bubble_color;
        this.hush(a);
        a.bubble = bubble;
        a.node.insertBefore(bubble, a.body);
        this.names(a);
        a.hush = setTimeout(function () { self.hush(a); }, this.cfg.avt_bubble_s * 1000);
    };

    Garden.prototype.hush = function (a) {
        clearTimeout(a.hush);
        if (a.bubble && a.bubble.parentNode) { a.bubble.parentNode.removeChild(a.bubble); }
        a.bubble = null;
        this.names(a);
    };

    Garden.prototype.jump = function (a, times) {
        a.jumps = Math.max(a.jumps, times || 1);
        this.run();
    };

    Garden.prototype.dance = function (a, seconds) {
        a.dance = Date.now() + (seconds || 5) * 1000;
        this.run();
    };

    /* One chat message: its sender's avatar comes, talks, jumps or dances. */
    Garden.prototype.chat = function (raw) {
        raw = raw || {};
        var cfg = this.cfg, text = String(raw.message || "").trim();
        var a = this.join(raw.username, raw.color);
        if (!a) { return; }
        a.id = String(raw.userid || raw.user_id || a.id || "");
        a.platform = String(raw.platform || "");
        if (!raw.simulated) { this.portray(a, raw.platform || raw.source || "twitch", raw.user_login, raw.avatar); }
        var command = text.split(/\s+/)[0].toLowerCase();
        if (cfg.avt_commands && command && command === cfg.avt_jump.trim().toLowerCase()) { this.jump(a, 1); return; }
        if (cfg.avt_commands && command && command === cfg.avt_dance.trim().toLowerCase()) { this.dance(a, 6); return; }
        if (cfg.avt_bubbles && text && text.charAt(0) !== "!") {
            var all = cfg.avt_emotes;
            this.say(a, K.messageParts(raw, { kick: all, "7tv": all, bttv: all, ffz: all }));
            a.message = String(raw.id || raw.twmsgid || "");   /* what the bubble shows, for deleted messages */
        }
    };

    /* A deleted message loses its bubble; a timed out or banned viewer goes. */
    Garden.prototype.moderate = function (data) {
        var self = this, act = (data && data.actions) || {};
        if (act.delete && act.delete.message_id) {
            this.list.forEach(function (a) { if (a.message && a.message === String(act.delete.message_id)) { self.hush(a); } });
        }
        [act.timeout, act.ban].forEach(function (t) {
            if (!t) { return; }
            self.list.slice().forEach(function (a) {
                /* Another platform can have a viewer with the same name or id. */
                if (data.platform && a.platform && a.platform !== data.platform) { return; }
                if ((t.user_id && a.id === String(t.user_id)) || (t.user_name && a.key === keyOf(t.user_name))) { self.remove(a); }
            });
        });
    };

    Garden.prototype.alert = function (alert) {
        alert = alert || {};
        var self = this, cfg = this.cfg, type = String(alert.alert_type || alert.alerttype || alert.type || "").toLowerCase();
        if (type === "raid") {
            if (cfg.avt_raid) { this.raid(alert.raider_count || alert.viewers || alert.amount, alert.username, alert); }
            return;
        }
        if (!cfg.avt_react || SUPPORT.indexOf(type) < 0) { return; }
        var star = alert.username && !alert.anonymous && !/^anonymous$/i.test(alert.username) ? this.join(alert.username, "") : null;
        this.everyone(function (a) { self.jump(a, 2); });
        if (star) { this.dance(star, 8); this.fromAlert(star, alert, type); }
    };

    /* An alert brings the picture itself. A name given with a tip is anyone's, so it is never looked up. */
    Garden.prototype.fromAlert = function (a, alert, type) {
        var given = alert.images && alert.images.avatar;
        a.alert = String(alert.alert_id || "");
        if (given) { this.show(a, given); return; }
        if (type === "donation" || type === "tip" || alert.simulated) { return; }
        this.portray(a, alert.platform || alert.source || "twitch", alert.user_login || alert.username, "");
    };

    /* Pictures that had to be looked up first (alert_images). */
    Garden.prototype.late = function (data) {
        var self = this, id = String((data && data.alert_id) || ""), url = data && data.images && data.images.avatar;
        if (id && url) { this.list.forEach(function (a) { if (a.alert === id) { self.show(a, url); } }); }
    };

    /* Raiders wear the picture of the channel they come from. Without a channel (the "A crowd runs in"
     * action) the crowd is made of the viewers already here, or mushrooms when nobody is. */
    Garden.prototype.raid = function (viewers, name, alert) {
        var self = this, here = this.list.filter(function (a) { return !a.runner && a.url; }), half = this.cfg.avt_size / 2;
        var n = Math.max(1, Math.min(this.cfg.avt_raid_max, Math.round(Number(viewers) || 1)));
        for (var i = 0; i < n; i++) {
            var a = this.make((name || "raider") + " " + (i + 1), "", 0);
            if (a.pic && name) { this.fromAlert(a, alert || {}, "raid"); }
            if (a.pic && !name && here.length) { this.show(a, here[i % here.length].url); }
            if (a.pic && !name && !here.length) {
                K.clear(a.body);
                a.pic = null;
                a.body.innerHTML = drawing(this.cap(a.name, ""), K.hash(a.key));
            }
            a.runner = true;
            a.dir = 1;
            a.x = -half - i * this.cfg.avt_size * 0.55 - Math.random() * half;
            a.pace = 0.85 + Math.random() * 0.3;
            a.hop = Math.random() * 2;
            self.names(a);
            self.place(a);
        }
        this.run();
    };

    Garden.prototype.everyone = function (fn) { this.list.filter(function (a) { return !a.runner; }).forEach(fn); };

    Garden.prototype.place = function (a) {
        a.node.style.transform = "translate(" + a.x.toFixed(1) + "px, " + (-a.y).toFixed(1) + "px)";
        this.keepIn(a, a.label);
        if (a.bubble) { this.keepIn(a, a.bubble); }
    };

    Garden.prototype.step = function (a, dt, now, width) {
        var cfg = this.cfg, half = cfg.avt_size / 2, dancing = a.dance > now;
        /* Up and down */
        if (a.y > 0 || a.vy > 0) {
            a.y += a.vy * dt;
            a.vy -= GRAVITY * dt;
            if (a.y <= 0) { a.y = 0; a.vy = 0; }
        } else if (a.jumps > 0) {
            a.jumps--;
            a.vy = Math.sqrt(2 * GRAVITY * cfg.avt_size * 0.75);
        } else if (a.runner) {
            a.hop -= dt;
            if (a.hop <= 0) { a.hop = 0.5 + Math.random() * 1.5; a.jumps = 1; }
        }
        /* Left and right */
        if (a.runner) {
            a.x += RUN * a.pace * dt;
            if (a.x > width + cfg.avt_size) { this.remove(a); return; }
        } else {
            if (now > a.change) {
                a.change = now + 2000 + Math.random() * 6000;
                a.walking = Math.random() < 0.65;
                if (Math.random() < 0.5) { a.dir = -a.dir; }
            }
            if (a.walking && !dancing) { a.x += WALK * (cfg.avt_speed / 100) * a.pace * a.dir * dt; }
            if (a.x < half) { a.x = Math.min(half, width / 2); a.dir = 1; }
            if (a.x > width - half) { a.x = Math.max(width - half, width / 2); a.dir = -1; }
            if (now - a.seen > cfg.avt_minutes * 60000) { this.remove(a); return; }
        }
        a.node.classList.toggle("is-dancing", dancing);
        a.node.classList.toggle("is-running", a.runner);
        a.node.classList.toggle("is-walking", !dancing && !a.runner && a.walking && cfg.avt_speed > 0);
        this.place(a);
    };

    Garden.prototype.tick = function (time) {
        var self = this, now = Date.now(), width = this.width();
        var dt = Math.min(0.05, Math.max(0, (time - (this.last || time)) / 1000));
        this.last = time;
        this.now = width;
        this.list.forEach(function (a) { if (!a.measured) { self.measure(a); } });
        this.list.slice().forEach(function (a) { self.step(a, dt, now, width); });
        this.now = 0;
    };

    /* Runs only while someone is there. */
    Garden.prototype.run = function () {
        var self = this;
        if (this.looping || !root.requestAnimationFrame) { return; }
        this.looping = true;
        this.last = 0;
        root.requestAnimationFrame(function frame(time) {
            self.tick(time);
            if (self.list.length) { root.requestAnimationFrame(frame); } else { self.looping = false; }
        });
    };

    K.define("chat_avatars", {
        fields: FIELDS,
        css: CSS,
        editor: {
            size: { w: 1600, h: 320 },
            style: { font_size: 18, color: "#ffffff", font_family: "Arial" },
            settings: [["Who shows", ["avt_max", "avt_minutes", "avt_ignore"]],
                ["Messages", ["avt_bubbles", "avt_emotes", "avt_bubble_s", "avt_bubble_max"]],
                ["Commands", ["avt_commands", "avt_jump", "avt_dance"]],
                ["Alerts", ["avt_react", "avt_raid", "avt_raid_max"]]],
            start: { avt_emotes: true },
            design: [["Avatars", ["avt_style", "avt_size", "avt_ring", "avt_colors", "avt_names", "avt_speed"]], ["Bubbles", ["avt_bubble_bg", "avt_bubble_color"]]],
            note: "Preview shows sample viewers. In the overlay everyone who chats gets an avatar with their own picture."
        },
        mount: function (host, cfg, ctx) {
            var garden = new Garden(host, cfg);
            if (ctx.socket) {
                /* The preview's viewers are made up: never look up a stranger's picture for them. */
                if (!ctx.preview) {
                    garden.ask = function (platform, names) { ctx.socket.emit("viewer_pictures_request", { platform: platform, names: names }); };
                    ctx.socket.on("viewer_pictures", function (data) { garden.learn(data); });
                }
                ctx.socket.on("alert_images", function (data) { garden.late(data); });
                ctx.socket.on("new-message", function (raw) { garden.chat(raw); });
                ctx.socket.on("message_moderation", function (data) { garden.moderate(data); });
                ctx.socket.on("instant_alert", function (alert) { garden.alert(alert); });
                /* The preview's alert buttons send whichever kind of alert the template uses. */
                if (ctx.preview) { ctx.socket.on("next_alert", function (alert) { garden.alert(alert); }); }
            }
            return {
                garden: garden,
                action: function (target, item, raw, opt) {
                    if (target === "avatars_jump") { garden.everyone(function (a) { garden.jump(a, 1); }); }
                    if (target === "avatars_dance") { garden.everyone(function (a) { garden.dance(a, (opt && opt.seconds) || 6); }); }
                    if (target === "avatars_raid") { garden.raid((opt && opt.count) || 20); }
                    if (target === "avatars_clear") { garden.list.slice().forEach(function (a) { garden.remove(a); }); }
                }
            };
        },
        sample: function (host, cfg, size) {
            var garden = new Garden(host, cfg);
            garden.width = function () { return size.w; };
            [["MossyMika", "#ef4444", "Hello everyone!"], ["SporeKid", "#22c55e", ""], ["GlowShroom", "#3b82f6", "This is so cozy"], ["PixelPip", "#eab308", ""], ["Capella", "#a855f7", ""]]
                .slice(0, cfg.avt_max).forEach(function (s, i, all) {
                    var a = garden.make(s[0], s[1], size.w * (i + 0.5) / all.length);
                    if (a.pic) { a.pic.textContent = ""; a.pic.innerHTML = PERSON; }
                    if (s[2] && cfg.avt_bubbles) { garden.say(a, [{ text: s[2] }]); clearTimeout(a.hush); }
                });
        }
    });
})(typeof window !== "undefined" ? window : null);
