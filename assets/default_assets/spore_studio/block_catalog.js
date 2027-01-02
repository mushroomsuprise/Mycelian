/*
 * Spore Studio block catalog: the words and pictures behind the Add panel.
 *
 * For every block type: a one-line description (on the card), a longer one (the card's
 * tooltip), search synonyms ("goal" finds Progress bar, "vote" finds Poll ...) and a small
 * illustrative thumbnail drawn as inline SVG. The thumbnails use CSS classes (bt-*) so they
 * follow the editor's colour tokens in the dark and light themes.
 *
 * Which types exist, their names and their groups stay in editor.js (BLOCK_PALETTE,
 * BLOCK_LABELS); this file only describes them. editor.js works without it (plain cards).
 *
 *   window.SporeBlockCatalog.info(type)        -> { description, tip, synonyms } or null
 *   window.SporeBlockCatalog.thumb(type)       -> SVG markup string ("" when unknown)
 *   window.SporeBlockCatalog.score(entry, q)   -> relevance of {type,name,description,group,synonyms} for q (0 = no match)
 *   window.SporeBlockCatalog.search(entries, q) -> matching entries, best first
 */
(function () {
    "use strict";

    var INFO = {
        text: {
            description: "Words, names and labels. Can show live info.",
            tip: "A text box. Type anything. To show live values, like the latest follower's name, give it a rule on the Behavior tab.",
            synonyms: ["label", "words", "title", "heading", "caption", "name", "username", "message", "font", "writing", "type"]
        },
        counter: {
            description: "A number that goes up or down on events.",
            tip: "Counts things like subs, bits or follows during the stream, and can show a target like 42/75.",
            synonyms: ["count", "sub count", "subs", "sub", "subscriber", "subscribers", "follower", "followers", "follows",
                "bits", "number", "tally", "score", "death counter", "deaths", "wins"]
        },
        data_display: {
            description: "Shows one live value, like the latest follower.",
            tip: "Shows a single piece of live data, like the name of whoever set off the latest alert. It updates by itself.",
            synonyms: ["live value", "latest follower", "last follower", "recent sub", "info", "variable", "value", "data"]
        },
        stat_card: {
            description: "A labelled number in a card.",
            tip: "A small card with an icon, a label and a live number, like the follows, subs or bits so far this stream.",
            synonyms: ["stat", "stats", "statistic", "card", "total", "followers", "number card", "kpi"]
        },
        marquee: {
            description: "Text that scrolls across the screen.",
            tip: "Scrolling ticker text, like a news crawl. Good for announcements, schedules or sponsor lines.",
            synonyms: ["ticker", "scroll", "scrolling text", "crawl", "news", "banner", "announcement", "sponsor"]
        },
        clock: {
            description: "Shows the current time.",
            tip: "A live clock in 24 or 12 hours, with the weekday or date if you like. Your own time, or the time in another place.",
            synonyms: ["time", "local time", "watch", "hour", "24 hour", "12 hour", "time zone", "date", "weekday"]
        },
        timer: {
            description: "A countdown or a stopwatch.",
            tip: "Counts down or up, or down to a clock time or a date. Start it from a Stream Deck key, a chat command or an alert. Handy for breaks and challenges.",
            synonyms: ["countdown", "count down", "stopwatch", "count up", "break", "starting soon", "brb", "time", "clock"]
        },
        subathon_timer: {
            description: "A countdown that grows with every sub.",
            tip: "A subathon clock: each new sub adds time, and you can add other events too. It can have a cap and an ending message.",
            synonyms: ["subathon", "marathon", "extend", "add time", "sub timer", "countdown", "timer"]
        },
        confetti: {
            description: "A burst of confetti when something happens.",
            tip: "Fires a confetti burst when a giveaway winner is drawn, or on any other event you choose.",
            synonyms: ["celebration", "celebrate", "party", "burst", "particles", "effect"]
        },
        emote_rain: {
            description: "Chat emotes falling down the screen.",
            tip: "Emotes from chat, or ones you pick, rain down the screen when messages or alerts arrive.",
            synonyms: ["emotes", "emote", "rain", "falling", "chat emotes", "particles", "effect", "7tv", "bttv", "betterttv", "ffz", "frankerfacez", "kick"]
        },
        shoutout_card: {
            description: "A shoutout for a raider, with their clip.",
            tip: "When someone raids you, shows their name, what they last played and one of their clips.",
            synonyms: ["shoutout", "shout out", "so", "raid", "raider", "raids", "host", "clip", "welcome"]
        },
        instant_replay: {
            description: "Replays the last moments of your stream.",
            tip: "Plays back OBS's replay buffer, the last moments of your stream, when triggered. Great for big plays.",
            synonyms: ["replay", "clip", "highlight", "rewind", "playback", "video", "moment"]
        },
        ad_countdown: {
            description: "Warns viewers before an ad break.",
            tip: "Counts down to the next ad break, then shows how long the ads have left, so viewers know when you're back.",
            synonyms: ["ad", "ads", "ad break", "commercial", "commercials", "advert", "countdown", "midroll", "break", "timer"]
        },
        progress_bar: {
            description: "Fills up toward a sub, bit or follow goal.",
            tip: "A goal bar that fills as a number grows: subs, bits, followers, donations or anything you track.",
            synonyms: ["goal", "goal bar", "bar", "meter", "fill", "target", "progress", "sub goal", "follower goal",
                "donation goal", "bit goal"]
        },
        train_meter: {
            description: "Follows the hype train level and progress.",
            tip: "Shows the hype train level and how close it is to the next one, with the time left.",
            synonyms: ["hype train", "hype", "train", "level", "combo", "meter"]
        },
        leaderboard: {
            description: "Ranks top cheerers, gifters or chatters.",
            tip: "A ranked list of your top supporters by bits, gift subs, subs, donations, raids, chat messages, redeems or watch streaks.",
            synonyms: ["top", "rank", "ranking", "top cheerers", "top gifters", "scoreboard", "mvp", "best"]
        },
        hype_cup: {
            description: "A cup that fills with marbles as viewers support you.",
            tip: "Every follow, sub, cheer, tip and raid drops a marble: cheermotes, sub badges, avatars or your own pictures. "
                + "Big ones are heavier, and a really big one breaks the cup.",
            synonyms: ["hype cup", "tip jar", "tipjar", "jar", "cup", "mug", "glass", "goblet", "fishbowl", "marbles", "marble", "bits",
                "cheermotes", "physics", "explode", "break"]
        },
        chat_box: {
            description: "Your chat on screen: Twitch, YouTube and Kick.",
            tip: "Shows chat messages with badges, emotes and name colors. Deleted messages disappear, and you choose the look and how long messages stay.",
            synonyms: ["chat", "chatbox", "chat box", "chat overlay", "messages", "twitch chat", "youtube chat", "kick chat", "live chat", "badges", "emotes", "7tv", "bttv", "ffz"]
        },
        slideshow: {
            description: "Sponsors, socials or tips, one after another.",
            tip: "Slides with a picture, a text or both that take turns: sponsors, your socials, rules or tips. All the time, or for a while every few minutes.",
            synonyms: ["slides", "slide show", "carousel", "rotator", "sponsors", "sponsor", "socials", "social media", "ads", "banner", "tips", "rules", "gallery", "pictures", "logos", "logo"]
        },
        emote_combo: {
            description: "Pops up when viewers spam the same emote.",
            tip: "Counts how many different viewers send the same emote or word and shows it with a growing number.",
            synonyms: ["emote", "combo", "streak", "spam", "hype", "counter", "emote counter", "chat combo", "7tv", "bttv", "betterttv", "ffz", "frankerfacez"]
        },
        stream_schedule: {
            description: "Your next streams, from your Twitch schedule.",
            tip: "Lists your coming streams with day, time, title and category, straight from your Twitch schedule. Good on a starting or ending scene.",
            synonyms: ["schedule", "calendar", "next stream", "upcoming", "when", "plan", "week"]
        },
        clip_player: {
            description: "Plays your Twitch clips, for example on a break.",
            tip: "Plays your most viewed, newest or random clips one after another and starts over, so a break scene is never empty.",
            synonyms: ["clips", "clip", "twitch clips", "highlights", "break", "brb", "player"]
        },
        bingo_card: {
            description: "A bingo board that viewers play along with.",
            tip: "Squares get ticked when something happens on stream, by itself or by you. Viewers type !bingo to get their squares.",
            synonyms: ["bingo", "stream bingo", "board", "squares", "game", "chat game"]
        },
        splits: {
            description: "Your speedrun splits and timer, live from LiveSplit.",
            tip: "Shows every split with how far ahead or behind you are, gold splits and the running clock. Turn it on in Settings \u2192 LiveSplit.",
            synonyms: ["livesplit", "speedrun", "speedrunning", "run", "timer", "segments", "personal best", "pb", "gold", "any%"]
        },
        chat_avatars: {
            description: "Your chatters walk around as their profile pictures.",
            tip: "Everyone who chats gets an avatar (their profile picture or a mushroom) that walks along the bottom, shows their messages and jumps, dances or celebrates.",
            synonyms: ["avatar", "avatars", "stream avatars", "characters", "mushroom", "profile picture", "pfp", "pets", "walking", "viewers", "crowd"]
        },
        archipelago_feed: {
            description: "Your Archipelago room's console: items found and sent.",
            tip: "Shows who found which item for whom in your Archipelago multiworld, like the Text Client, plus hints, goals "
                + "and chat if you want them. Set up your room in Settings \u2192 Archipelago.",
            synonyms: ["archipelago", "multiworld", "randomizer", "rando", "ap", "items", "item feed", "item log", "text client",
                "console", "log", "sent", "found", "hints"]
        },
        live_chart: {
            description: "A live line chart, like heart rate.",
            tip: "Draws a live number over time as a line, area or bar chart, like your heart rate.",
            synonyms: ["chart", "graph", "heart rate", "heartrate", "bpm", "line", "trend", "plot", "stats", "history"]
        },
        image: {
            description: "A picture, logo or GIF.",
            tip: "Shows an image from your Media files or a web address. PNG, JPG, GIF and WebP all work.",
            synonyms: ["picture", "photo", "logo", "gif", "png", "jpg", "jpeg", "icon", "graphic", "sticker", "webp", "img"]
        },
        video: {
            description: "Plays a video clip.",
            tip: "Plays a video file from your Media. Loop it as a background or play it on alerts.",
            synonyms: ["clip", "movie", "mp4", "webm", "animation", "background video", "film"]
        },
        audio: {
            description: "Plays a sound.",
            tip: "Plays a sound or music file, for example when an alert fires. You choose the volume.",
            synonyms: ["sound", "sounds", "sfx", "sound effect", "mp3", "wav", "ogg", "noise", "jingle", "voice"]
        },
        embed: {
            description: "Shows a web page inside the overlay.",
            tip: "Embeds any web page or widget by its address, and can refresh it every so often.",
            synonyms: ["web page", "webpage", "website", "iframe", "url", "browser", "widget", "link", "site"]
        },
        qr: {
            description: "A scannable code for a link.",
            tip: "Turns a link into a QR code viewers can scan with their phone: socials, merch or donations.",
            synonyms: ["qr code", "barcode", "link", "scan", "url", "merch", "phone", "socials"]
        },
        now_playing: {
            description: "Shows the song that's playing.",
            tip: "The song title, artist, album art and progress from Spotify.",
            synonyms: ["music", "song", "track", "spotify", "playing", "artist", "album", "tune"]
        },
        game_panel: {
            description: "Your game's cover, trophies and goals.",
            tip: "A panel about the game you're playing: cover art, trophies or achievements, goals and speedrun times. It can rotate between games.",
            synonyms: ["game", "achievements", "achievement", "trophies", "trophy", "speedrun", "cover", "steam", "playing"]
        },
        poll: {
            description: "Chat votes and the results show live.",
            tip: "Viewers vote in chat. The bars show the results as they come in, and the winner at the end.",
            synonyms: ["vote", "votes", "voting", "survey", "choice", "choose", "options", "ballot"]
        },
        prediction: {
            description: "A Twitch prediction with live points.",
            tip: "Shows your Twitch prediction: each outcome, the channel points on it and the result.",
            synonyms: ["bet", "bets", "betting", "predict", "odds", "gamble", "channel points", "wager", "points"]
        },
        wheel: {
            description: "Spins and lands on a prize.",
            tip: "A spinning prize wheel. Fill it with your own choices or chat entries, and spin it from an alert or a key.",
            synonyms: ["spin", "spinner", "wheel of fortune", "random", "prize", "giveaway", "raffle", "roulette", "pick",
                "draw", "winner"]
        },
        trivia: {
            description: "Quiz questions chat can answer.",
            tip: "Asks trivia questions. Viewers answer in chat, and the top scores show at the end.",
            synonyms: ["quiz", "question", "questions", "answer", "chat game", "game", "minigame"]
        },
        marble_race: {
            description: "Chat joins and marbles race to the finish.",
            tip: "Viewers type !join to get a marble. The race runs on screen and the winner is announced.",
            synonyms: ["race", "marbles", "marble", "join", "chat game", "game", "minigame"]
        },
        plinko: {
            description: "Balls drop through pegs for points.",
            tip: "A plinko board: viewers drop balls through the pegs and land in score slots.",
            synonyms: ["pegs", "drop", "ball", "pachinko", "chat game", "game", "minigame"]
        },
        bar_race: {
            description: "Teams race by cheering bits.",
            tip: "Two or more teams race as bars. Bits or points push each team forward.",
            synonyms: ["bits race", "race", "teams", "team", "battle", "versus", "vs", "tug of war", "cheer", "game"]
        },
        list: {
            description: "A running list of recent events.",
            tip: "Recent followers, subs, cheers or any other event, newest first, each row in your own words.",
            synonyms: ["recent", "recent events", "latest", "feed", "history", "followers", "event list", "log", "rows"]
        },
        viewer_queue: {
            description: "Viewers join a line to play with you.",
            tip: "A queue viewers join with a chat command. Handy for viewer games and community nights.",
            synonyms: ["queue", "line", "join", "waitlist", "wait list", "viewer games", "play with viewers", "lobby"]
        },
        qa_card: {
            description: "Shows a viewer's question from chat.",
            tip: "Viewers ask with !ask. The card shows the current question and how many are waiting.",
            synonyms: ["q&a", "qa", "question", "questions", "ask", "ama", "chat question"]
        },
        song_queue: {
            description: "Song requests from chat, up next.",
            tip: "Shows the song playing now and what chat has asked for next.",
            synonyms: ["song requests", "song request", "requests", "sr", "songs", "queue", "playlist"]
        },
        credits: {
            description: "End-of-stream credits that roll.",
            tip: "Rolls credits naming the stream's followers, subs, raiders and cheerers, like the end of a film.",
            synonyms: ["roll", "thanks", "thank you", "outro", "ending", "end screen", "supporters", "end"]
        },
        container: {
            description: "A box that groups blocks together.",
            tip: "Holds other blocks so you can move, show or hide them together, with its own background and border.",
            synonyms: ["group", "box", "frame", "folder", "layout", "panel", "wrapper"]
        },
        shape: {
            description: "A rectangle or an ellipse.",
            tip: "A plain rectangle or ellipse with a fill, border and rounded corners, for backgrounds, cards and accents.",
            synonyms: ["rectangle", "square", "circle", "oval", "box", "background", "rect", "ellipse", "panel"]
        },
        divider: {
            description: "A line that separates things.",
            tip: "A straight horizontal or vertical line. You choose its color and thickness.",
            synonyms: ["line", "separator", "rule", "hr", "border", "split"]
        },
        gradient: {
            description: "A smooth fade between colors.",
            tip: "A background that fades between two or more colors, in a straight line or a circle.",
            synonyms: ["fade", "colors", "colours", "color", "colour", "background", "blend", "ombre"]
        },
        cam_frame: {
            description: "A webcam frame that reacts to alerts.",
            tip: "A styled border for your camera that pulses or changes color when alerts happen.",
            synonyms: ["webcam", "camera", "cam", "facecam", "face cam", "frame", "border", "glow"]
        }
    };

    /* ------------------------------------------------------------ thumbnails */

    var uid = 0;
    var MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";

    function t(x, y, size, cls, text, extra) {
        return '<text x="' + x + '" y="' + y + '" font-size="' + size + '" class="' + cls + '"' + (extra || "") + ">" +
            text + "</text>";
    }
    function r(x, y, w, h, rx, cls, extra) {
        return '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="' + rx + '"' +
            (cls ? ' class="' + cls + '"' : "") + (extra || "") + "/>";
    }
    function c(cx, cy, rad, cls, extra) {
        return '<circle cx="' + cx + '" cy="' + cy + '" r="' + rad + '"' + (cls ? ' class="' + cls + '"' : "") + (extra || "") + "/>";
    }
    function p(d, cls, extra) {
        return '<path d="' + d + '"' + (cls ? ' class="' + cls + '"' : "") + (extra || "") + "/>";
    }
    var MID = ' text-anchor="middle"';
    var END = ' text-anchor="end"';
    var BOLD = ' font-weight="700"';
    var HEAVY = ' font-weight="800"';
    var FILL = function (color) { return ' fill="' + color + '"'; };

    function bar(x, y, w, h, frac, fillCls, fillExtra) {
        return r(x, y, w, h, h / 2, "bt-track") + r(x, y, Math.max(h, Math.round(w * frac)), h, h / 2, fillCls, fillExtra);
    }

    function face(cx, cy, color) {
        return c(cx, cy, 6.5, "", FILL(color)) + c(cx - 2.2, cy - 1.2, 0.95, "", FILL("#1f2937")) +
            c(cx + 2.2, cy - 1.2, 0.95, "", FILL("#1f2937")) +
            p("M" + (cx - 3) + " " + (cy + 1.6) + " Q" + cx + " " + (cy + 4.6) + " " + (cx + 3) + " " + (cy + 1.6),
                "", ' fill="none" stroke="#1f2937" stroke-width="1" stroke-linecap="round"');
    }

    function heart(x, y, s, color) {
        return '<path transform="translate(' + x + " " + y + ") scale(" + s + ')" d="M0 -2 C0 -6 -6 -6 -6 -2 C-6 2 0 5 0 7 ' +
            'C0 5 6 2 6 -2 C6 -6 0 -6 0 -2Z" fill="' + color + '"/>';
    }

    function wedges(cx, cy, rad, colors) {
        var out = "";
        var n = colors.length;
        for (var i = 0; i < n; i++) {
            var a0 = (i / n) * Math.PI * 2 - Math.PI / 2;
            var a1 = ((i + 1) / n) * Math.PI * 2 - Math.PI / 2;
            var x0 = (cx + rad * Math.cos(a0)).toFixed(2);
            var y0 = (cy + rad * Math.sin(a0)).toFixed(2);
            var x1 = (cx + rad * Math.cos(a1)).toFixed(2);
            var y1 = (cy + rad * Math.sin(a1)).toFixed(2);
            out += p("M" + cx + " " + cy + " L" + x0 + " " + y0 + " A" + rad + " " + rad + " 0 0 1 " + x1 + " " + y1 + "Z",
                "", FILL(colors[i]));
        }
        return out;
    }

    /* A 15x15 grid: the three corner finder squares plus a fixed scatter reads as a QR code at a glance. */
    function qrModules(x0, y0, cell) {
        var n = 15;
        var out = "";
        function sq(col, row) {
            out += '<rect x="' + (x0 + col * cell).toFixed(1) + '" y="' + (y0 + row * cell).toFixed(1) +
                '" width="' + cell + '" height="' + cell + '" fill="#111827"/>';
        }
        function inFinder(col, row) {
            return (col < 8 && row < 8) || (col >= n - 8 && row < 8) || (col < 8 && row >= n - 8);
        }
        [[0, 0], [n - 7, 0], [0, n - 7]].forEach(function (f) {
            for (var i = 0; i < 7; i++) {
                for (var j = 0; j < 7; j++) {
                    var ring = i === 0 || j === 0 || i === 6 || j === 6;
                    var core = i >= 2 && i <= 4 && j >= 2 && j <= 4;
                    if (ring || core) { sq(f[0] + i, f[1] + j); }
                }
            }
        });
        for (var row = 0; row < n; row++) {
            for (var col = 0; col < n; col++) {
                if (inFinder(col, row)) { continue; }
                if ((col * 7 + row * 13 + col * row) % 5 < 2) { sq(col, row); }
            }
        }
        return out;
    }

    var CONFETTI = [[14, 14, "#f59e0b", 20], [26, 40, "#22c55e", -30], [38, 22, "#38bdf8", 45], [48, 48, "#f43f5e", 10],
        [58, 12, "#a855f7", -20], [64, 34, "#facc15", 60], [76, 18, "#22c55e", 15], [84, 44, "#38bdf8", -45],
        [94, 26, "#f43f5e", 30], [104, 12, "#facc15", -10], [106, 40, "#a855f7", 50], [20, 28, "#a855f7", 70],
        [70, 50, "#f59e0b", -60], [44, 34, "#f43f5e", -15]];

    var THUMBS = {
        text: function () {
            return t(60, 39, 23, "bt-fg", '<tspan class="bt-acc">Aa</tspan> Text', MID + HEAVY);
        },
        counter: function () {
            return t(60, 41, 27, "bt-fg", '42<tspan class="bt-acc">/75</tspan>', MID + HEAVY);
        },
        data_display: function () {
            return r(12, 19, 96, 23, 11.5, "bt-card") + heart(25, 30, 0.9, "#a855f7") +
                t(35, 34.5, 10, "bt-fg", "CoolRaider", BOLD);
        },
        stat_card: function () {
            return r(24, 8, 72, 44, 7, "bt-card") + t(33, 24, 10, "bt-acc", "★") +
                t(45, 23, 8, "bt-mute", "Followers", BOLD) + t(33, 44, 17, "bt-fg", "1,284", HEAVY);
        },
        marquee: function () {
            return r(0, 19, 120, 22, 0, "bt-track") + p("M7 30 l7 -5 v10z", "bt-acc") +
                t(19, 34.5, 11, "bt-fg", "Thanks for the raid · Next up: ranked", BOLD);
        },
        clock: function () {
            return c(30, 30, 13, "bt-acc-stroke", ' stroke-width="2.5"') +
                p("M30 30 V22 M30 30 L36 33", "bt-fg-stroke", ' stroke-width="2.2" stroke-linecap="round" fill="none"') +
                t(52, 37, 19, "bt-fg", "21:45", HEAVY);
        },
        timer: function () {
            return t(60, 37, 24, "bt-fg", "04:59", MID + HEAVY + ' font-family="' + MONO + '"') +
                bar(28, 45, 64, 3.5, 0.66, "bt-acc");
        },
        subathon_timer: function () {
            return t(55, 36, 20, "bt-fg", "5:59:12", MID + HEAVY + ' font-family="' + MONO + '"') +
                r(88, 7, 26, 13, 6.5, "bt-acc") + t(101, 16.5, 8.5, "", "+30s", MID + BOLD + FILL("#fff")) +
                t(55, 51, 8, "bt-mute", "SUBATHON", MID + BOLD + ' letter-spacing="1"');
        },
        confetti: function () {
            return CONFETTI.map(function (q) {
                return '<rect x="' + (q[0] - 2.5) + '" y="' + (q[1] - 1.2) + '" width="5" height="2.6" rx="0.6" fill="' + q[2] +
                    '" transform="rotate(' + q[3] + " " + q[0] + " " + q[1] + ')"/>';
            }).join("");
        },
        emote_rain: function () {
            var trail = ' stroke-width="1.4" stroke-linecap="round" opacity="0.35"';
            return p("M24 6 V16 M60 4 V22 M96 8 V20 M42 24 V34 M80 26 V38", "bt-stroke", trail) +
                face(24, 22, "#facc15") + face(60, 28, "#facc15") + heart(96, 27, 0.95, "#a855f7") +
                face(42, 42, "#fb923c") + face(80, 46, "#facc15");
        },
        shoutout_card: function () {
            return r(8, 12, 104, 36, 8, "bt-card") + c(25, 30, 10, "bt-acc") +
                p("M21 34 a5 5 0 0 1 8 0 M25 24 a3 3 0 1 1 0 6 a3 3 0 1 1 0 -6", "", ' fill="#fff" opacity="0.85"') +
                t(41, 27, 10, "bt-fg", "CoolRaider", BOLD) + t(41, 40, 8.5, "bt-mute", "raided with 52");
        },
        instant_replay: function () {
            return r(16, 7, 88, 46, 5, "bt-track") + p("M54 22 L69 30 L54 38Z", "bt-fg") +
                r(20, 11, 40, 12, 3, "", FILL("#ef4444")) + t(40, 20.2, 8, "", "REPLAY", MID + HEAVY + FILL("#fff")) +
                r(16, 49, 88, 4, 0, "bt-track") + r(16, 49, 52, 4, 0, "", FILL("#ef4444"));
        },
        ad_countdown: function () {
            return t(60, 29, 11, "bt-fg", 'Ad break in <tspan fill="#f59e0b">0:30</tspan>', MID + BOLD) +
                bar(18, 37, 84, 5, 0.62, "", FILL("#f59e0b"));
        },
        progress_bar: function () {
            return t(17, 24, 10, "bt-fg", "Sub goal", BOLD) + t(103, 24, 10, "bt-mute", "42/75", END + BOLD) +
                bar(17, 31, 86, 10, 0.56, "bt-acc");
        },
        train_meter: function () {
            var segs = "";
            for (var i = 0; i < 5; i++) {
                segs += r(50 + i * 12, 22, 9, 15, 2, i < 3 ? "" : "bt-track", i < 3 ? FILL("#facc15") : "");
            }
            return t(14, 35, 14, "bt-fg", "Lv 3", HEAVY) + segs +
                t(60, 53, 8, "bt-mute", "HYPE TRAIN", MID + BOLD + ' letter-spacing="1"');
        },
        leaderboard: function () {
            var rows = [["#facc15", 44, "1,200"], ["#cbd5e1", 34, "850"], ["#d97706", 24, "400"]];
            return rows.map(function (row, i) {
                var y = 15 + i * 15;
                return c(20, y, 5.5, "", FILL(row[0])) + t(20, y + 2.6, 7, "", String(i + 1), MID + HEAVY + FILL("#1f2937")) +
                    r(31, y - 2.5, row[1], 5, 2.5, "bt-fg", ' opacity="' + (0.75 - i * 0.15) + '"') +
                    t(106, y + 3, 8, "bt-mute", row[2], END + BOLD);
            }).join("");
        },
        hype_cup: function () {
            var balls = [[49, 45, 5.5, "#a78bfa"], [60, 46, 5, "#facc15"], [71, 45, 5.5, "#38bdf8"], [54, 36, 5, "#fb7185"],
                [65, 36, 5.5, "#4ade80"], [60, 27, 4.5, "#a78bfa"]];
            return c(60, 7, 4.5, "", FILL("#facc15")) + balls.map(function (b) { return c(b[0], b[1], b[2], "", FILL(b[3])); }).join("") +
                p("M40 14 L44 50 Q44.5 53 48 53 H72 Q75.5 53 76 50 L80 14", "bt-stroke", ' fill="none" stroke-width="2" stroke-linecap="round"');
        },
        chat_box: function () {
            return [["#f87171", 20, 52], ["#4ade80", 26, 34], ["#60a5fa", 16, 60]].map(function (row, i) {
                var y = 9 + i * 15.5;
                return r(14, y, 92, 12, 3, "bt-track") + r(18, y + 3, 6, 6, 1.5, "bt-acc") + r(27, y + 4, row[1], 4, 2, "", FILL(row[0])) +
                    r(27 + row[1] + 3, y + 4, Math.min(row[2], 72 - row[1]), 4, 2, "bt-fg", ' opacity="0.7"');
            }).join("");
        },
        slideshow: function () {
            return r(6, 14, 16, 26, 3, "bt-track") + r(98, 14, 16, 26, 3, "bt-track") + r(28, 7, 64, 38, 4, "bt-acc") +
                c(42, 20, 4.5, "", FILL("#ffffff")) + p("M34 38 L50 25 L60 33 L68 27 L84 38 Z", "", FILL("#ffffff") + ' opacity="0.8"') +
                c(53, 52, 2, "bt-fg") + c(60, 52, 2, "bt-fg", ' opacity="0.4"') + c(67, 52, 2, "bt-fg", ' opacity="0.4"');
        },
        emote_combo: function () {
            return c(40, 30, 14, "", FILL("#facc15")) + c(35, 27, 2, "", FILL("#1f2937")) + c(45, 27, 2, "", FILL("#1f2937")) +
                p("M33 34 Q40 41 47 34", "", ' fill="none" stroke="#1f2937" stroke-width="2" stroke-linecap="round"') +
                t(62, 36, 22, "bt-fg", "x12", HEAVY) + t(63, 46, 7, "bt-acc", "COMBO", BOLD + ' letter-spacing="1"');
        },
        stream_schedule: function () {
            return [["Today", "19:30", 40], ["Wed", "19:30", 32], ["Sat", "14:00", 36]].map(function (row, i) {
                var y = 8 + i * 15.5;
                return r(12, y, 96, 13, 3, "bt-track") + (i ? "" : r(12, y, 2.5, 13, 1, "bt-acc")) +
                    t(19, y + 9, 7, "bt-acc", row[0], BOLD) + t(42, y + 9, 7, "bt-fg", row[1]) + r(66, y + 4.5, row[2], 4, 2, "bt-fg", ' opacity="0.45"');
            }).join("");
        },
        clip_player: function () {
            return r(20, 7, 80, 46, 5, "", FILL("#312e81")) + p("M54 21 L54 37 L69 29 Z", "", FILL("#ffffff")) +
                r(20, 43, 46, 10, 0, "", FILL("#000000") + ' opacity="0.6"') + r(25, 46, 34, 4, 2, "", FILL("#ffffff"));
        },
        bingo_card: function () {
            var out = "";
            for (var i = 0; i < 9; i++) {
                var x = 37 + (i % 3) * 16, y = 7 + Math.floor(i / 3) * 16, on = i === 0 || i === 4 || i === 8 || i === 5;
                out += r(x, y, 14, 14, 2.5, "bt-track") + (on ? c(x + 7, y + 7, 4.6, "", FILL("#22c55e")) : r(x + 3, y + 6, 8, 2, 1, "bt-fg", ' opacity="0.4"'));
            }
            return out;
        },
        splits: function () {
            return [["#22c55e", 40], ["#facc15", 32], ["#f87171", 46]].map(function (row, i) {
                var y = 9 + i * 9;
                return r(18, y, row[1], 3.5, 1.7, "bt-fg", ' opacity="0.7"') + r(74, y, 11, 3.5, 1.7, "", FILL(row[0])) + r(90, y, 13, 3.5, 1.7, "bt-fg");
            }).join("") + t(103, 52, 15, "", "12:34.5", HEAVY + ' text-anchor="end"' + FILL("#22c55e"));
        },
        chat_avatars: function () {
            return r(40, 6, 40, 13, 5, "bt-fg", ' opacity="0.9"') + r(46, 11, 28, 3, 1.5, "bt-track") +
                [[28, "#ef4444"], [60, "#22c55e"], [92, "#3b82f6"]].map(function (m) {
                    return c(m[0], 40, 12, "", FILL(m[1])) + c(m[0], 36.5, 4, "", FILL("#ffffff")) +
                        p("M" + (m[0] - 7.5) + " 48.5 a7.5 7 0 0 1 15 0 Z", "", FILL("#ffffff"));
                }).join("") + r(8, 53, 104, 1.5, 0, "bt-track");
        },
        archipelago_feed: function () {
            var rows = [["#ee00ee", 22, "#00eeee", 26, "#00ff7f", 30], ["#fafad2", 18, "#af99ef", 30, "#00ff7f", 24],
                ["#ee00ee", 20, "#6d8be8", 22, "#00ff7f", 34]];
            return r(12, 8, 96, 44, 4, "", FILL("#0b0f1a")) + rows.map(function (row, i) {
                var y = 13 + i * 13;
                var x2 = 17 + row[1] + 3, x3 = x2 + row[3] + 3;
                return r(17, y, row[1], 5, 2, "", FILL(row[0])) + r(x2, y, row[3], 5, 2, "", FILL(row[2])) +
                    r(x3, y, Math.min(row[5], 104 - x3), 5, 2, "", FILL(row[4]) + ' opacity="0.8"') +
                    r(12, y + 9, 96, 1, 0, "", FILL("#1b2a4a"));
            }).join("");
        },
        live_chart: function () {
            var pts = "10,44 22,38 32,41 44,26 56,31 68,17 80,25 92,13 110,20";
            return p("M10 50 H110", "bt-stroke", ' stroke-width="1" opacity="0.5"') +
                p("M" + pts.replace(/ /g, " L") + " L110 50 L10 50Z", "bt-acc", ' opacity="0.22"') +
                '<polyline points="' + pts + '" class="bt-acc-stroke" stroke-width="2.2" fill="none" stroke-linejoin="round"/>' +
                c(110, 20, 3, "bt-acc");
        },
        image: function () {
            var id = "ss-bt-clip-" + (++uid);
            return '<clipPath id="' + id + '">' + r(30, 8, 60, 44, 6, "") + "</clipPath>" +
                r(30, 8, 60, 44, 6, "bt-track") + '<g clip-path="url(#' + id + ')">' + c(47, 22, 5.5, "", FILL("#facc15")) +
                p("M26 56 L50 30 L62 42 L72 34 L94 56Z", "bt-acc") + "</g>";
        },
        video: function () {
            return r(20, 7, 80, 40, 5, "bt-track") + c(60, 27, 10, "bt-fg", ' opacity="0.14"') +
                p("M56 21 L67 27 L56 33Z", "bt-fg") + r(20, 51, 80, 3, 1.5, "bt-track") + r(20, 51, 32, 3, 1.5, "bt-acc") +
                c(52, 52.5, 3.2, "bt-acc");
        },
        audio: function () {
            var hs = [8, 16, 26, 14, 30, 20, 10, 22, 12];
            var bars = hs.map(function (h, i) { return r(52 + i * 6.5, 30 - h / 2, 3.5, h, 1.75, "bt-acc"); }).join("");
            return p("M18 25 H25 L34 17 V43 L25 35 H18Z", "bt-fg") +
                p("M39 23 Q43 30 39 37", "bt-stroke", ' stroke-width="2" fill="none" stroke-linecap="round"') + bars;
        },
        embed: function () {
            return r(14, 8, 92, 44, 6, "bt-card") + p("M14 18 H106", "bt-stroke", ' stroke-width="1" opacity="0.5"') +
                c(21, 13, 1.8, "", FILL("#f43f5e")) + c(27, 13, 1.8, "", FILL("#f59e0b")) + c(33, 13, 1.8, "", FILL("#22c55e")) +
                r(40, 10.5, 58, 5, 2.5, "bt-track") + t(60, 41, 15, "bt-acc", "&lt;/&gt;", MID + HEAVY);
        },
        qr: function () {
            return r(37, 7, 46, 46, 4, "", FILL("#ffffff") + ' stroke="rgba(0,0,0,0.12)"') + qrModules(40, 10, 2.666);
        },
        now_playing: function () {
            return r(8, 12, 104, 36, 7, "bt-card") + r(13, 17, 26, 26, 4, "", FILL("#1db954")) +
                p("M29 23 V34 a3 3 0 1 1 -2 -2.8 V25 L23 26 V22Z", "", FILL("#fff")) +
                t(45, 27, 9.5, "bt-fg", "Song title", BOLD) + t(45, 36, 8, "bt-mute", "Artist") +
                r(45, 40, 60, 3, 1.5, "bt-track") + r(45, 40, 26, 3, 1.5, "", FILL("#1db954"));
        },
        game_panel: function () {
            return r(8, 8, 104, 44, 7, "bt-card") + r(13, 13, 24, 34, 3, "bt-acc") +
                p("M47 15 h9 v4 a4.5 4.5 0 0 1 -9 0z M49.5 24 h4 v3 h2 v2 h-8 v-2 h2z", "", FILL("#facc15")) +
                t(60, 23, 9, "bt-fg", "12/40", BOLD) + bar(44, 33, 62, 4, 0.3, "", FILL("#38bdf8")) +
                bar(44, 41, 62, 4, 0.7, "bt-acc");
        },
        poll: function () {
            var rows = [[0.72, "58%", "bt-acc"], [0.42, "29%", "bt-mute"], [0.22, "13%", "bt-mute"]];
            return rows.map(function (row, i) {
                var y = 10 + i * 15;
                return r(12, y, 96, 11, 3, "bt-track") + r(12, y, Math.round(96 * row[0]), 11, 3, row[2],
                    row[2] === "bt-mute" ? ' opacity="0.55"' : "") +
                    t(104, y + 8.2, 7.5, "bt-fg", row[1], END + BOLD);
            }).join("");
        },
        prediction: function () {
            return t(60, 15, 9, "bt-fg", "Win the round?", MID + BOLD) +
                r(10, 22, 60, 16, 4, "", FILL("#38bdf8")) + r(72, 22, 38, 16, 4, "", FILL("#f43f5e")) +
                t(40, 33.5, 9, "", "Yes 62%", MID + HEAVY + FILL("#fff")) + t(91, 33.5, 9, "", "No 38%", MID + HEAVY + FILL("#fff")) +
                t(40, 49, 7.5, "bt-mute", "12.4K pts", MID) + t(91, 49, 7.5, "bt-mute", "7.6K pts", MID);
        },
        wheel: function () {
            return wedges(60, 32, 22, ["#a855f7", "#38bdf8", "#22c55e", "#facc15", "#f97316", "#f43f5e"]) +
                c(60, 32, 4.5, "bt-card") + p("M55 4 H65 L60 12Z", "bt-fg");
        },
        trivia: function () {
            var opts = [["A", 12, 26, false], ["B", 62, 26, true], ["C", 12, 41, false], ["D", 62, 41, false]];
            return t(60, 15, 9, "bt-fg", "Capital of France?", MID + BOLD) + opts.map(function (o) {
                return r(o[1], o[2], 46, 12, 3, o[3] ? "" : "bt-track", o[3] ? FILL("#22c55e") : "") +
                    t(o[1] + 6, o[2] + 8.8, 7.5, o[3] ? "" : "bt-mute", o[0], HEAVY + (o[3] ? FILL("#fff") : ""));
            }).join("");
        },
        marble_race: function () {
            var flag = "";
            for (var i = 0; i < 4; i++) {
                flag += r(104, 12 + i * 9, 4.5, 4.5, 0, "bt-fg") + r(108.5, 16.5 + i * 9, 4.5, 4.5, 0, "bt-fg");
            }
            return r(8, 12, 96, 36, 18, "bt-track") + flag +
                c(30, 22, 4.5, "", FILL("#38bdf8")) + c(52, 30, 4.5, "", FILL("#f43f5e")) + c(74, 24, 4.5, "", FILL("#facc15")) +
                c(88, 38, 4.5, "", FILL("#a855f7")) + c(20, 38, 4.5, "", FILL("#22c55e"));
        },
        plinko: function () {
            var pegs = "";
            for (var row = 0; row < 4; row++) {
                for (var k = 0; k <= row + 2; k++) {
                    pegs += c(60 - (row + 2) * 6 + k * 12, 14 + row * 9, 1.5, "bt-mute");
                }
            }
            var slots = ["#38bdf8", "#22c55e", "#facc15", "#22c55e", "#38bdf8"].map(function (col, i) {
                return r(31 + i * 12, 48, 10, 6, 1.5, "", FILL(col));
            }).join("");
            return pegs + slots + c(66, 8, 3.6, "bt-acc");
        },
        bar_race: function () {
            var teams = [["#a855f7", 0.82, "Team A"], ["#38bdf8", 0.6, "Team B"], ["#f97316", 0.4, "Team C"]];
            return p("M104 6 V54", "bt-stroke", ' stroke-width="1.4" stroke-dasharray="3 2"') + teams.map(function (tm, i) {
                var y = 10 + i * 15;
                return r(10, y, Math.round(90 * tm[1]), 11, 3, "", FILL(tm[0])) +
                    t(14, y + 8.2, 7, "", tm[2], HEAVY + FILL("#fff"));
            }).join("");
        },
        list: function () {
            var rows = [["CoolRaider", "followed"], ["Mia", "subscribed"], ["Jo", "cheered 100"]];
            return rows.map(function (row, i) {
                var y = 17 + i * 14;
                var op = ' opacity="' + (1 - i * 0.25) + '"';
                return '<g' + op + ">" + c(16, y - 3, 3, "bt-acc") +
                    t(24, y, 9, "bt-fg", row[0] + ' <tspan class="bt-mute" font-weight="400">' + row[1] + "</tspan>", BOLD) + "</g>";
            }).join("");
        },
        viewer_queue: function () {
            var names = ["CoolRaider", "Mia", "Jo"];
            return t(12, 15, 9, "bt-acc", "Queue", HEAVY) + r(82, 5, 30, 13, 6.5, "bt-track") +
                t(97, 14.8, 8, "bt-mute", "!join", MID + BOLD) + names.map(function (n, i) {
                    var y = 28 + i * 11;
                    return t(14, y, 8.5, "bt-mute", String(i + 1), HEAVY) + t(24, y, 8.5, "bt-fg", n, BOLD);
                }).join("");
        },
        qa_card: function () {
            return p("M10 10 H110 a4 4 0 0 1 4 4 V40 a4 4 0 0 1 -4 4 H34 L24 52 V44 H10 a4 4 0 0 1 -4 -4 V14 a4 4 0 0 1 4 -4Z",
                    "bt-card") + c(23, 27, 9, "", FILL("#22c55e")) + t(23, 31, 12, "", "?", MID + HEAVY + FILL("#fff")) +
                t(38, 23, 8, "bt-mute", "Mia asks") + t(38, 35, 9.5, "bt-fg", "What's next?", BOLD);
        },
        song_queue: function () {
            return p("M20 14 V34 a4 4 0 1 1 -2.5 -3.7 V18 L30 15.5 V31 a4 4 0 1 1 -2.5 -3.7 V19.5 L20 21Z", "", FILL("#1db954")) +
                t(40, 20, 9, "bt-fg", "Now: Song title", BOLD) + t(40, 33, 8, "bt-mute", "Next: Another one") +
                t(40, 44, 8, "bt-mute", "Then: Request #3", ' opacity="0.6"') + r(11, 43, 22, 11, 5.5, "bt-track") +
                t(22, 51.5, 8, "bt-mute", "!sr", MID + BOLD);
        },
        credits: function () {
            return t(60, 13, 8, "bt-mute", "THANKS!", MID + BOLD + ' letter-spacing="1"') +
                t(60, 25, 9, "bt-acc", "Followers", MID + HEAVY) + t(60, 36, 8.5, "bt-fg", "CoolRaider", MID + BOLD) +
                t(60, 46, 8.5, "bt-fg", "Mia · Jo", MID + BOLD, ' opacity="0.7"') +
                p("M108 40 V18 M104 22 L108 17 L112 22", "bt-stroke", ' stroke-width="1.6" fill="none" stroke-linecap="round"');
        },
        container: function () {
            return r(14, 8, 92, 44, 6, "bt-acc-stroke", ' fill="none" stroke-width="1.6" stroke-dasharray="4 3"') +
                r(22, 16, 34, 28, 4, "bt-track") + r(62, 16, 36, 12, 3, "bt-track") + r(62, 32, 36, 12, 3, "bt-track");
        },
        shape: function () {
            return r(22, 15, 36, 30, 6, "bt-acc") + '<ellipse cx="82" cy="30" rx="17" ry="14" fill="#38bdf8"/>';
        },
        divider: function () {
            return r(30, 14, 60, 5, 2.5, "bt-track") + p("M12 30 H108", "bt-stroke", ' stroke-width="2"') +
                p("M60 25 L65 30 L60 35 L55 30Z", "bt-acc") + r(36, 41, 48, 5, 2.5, "bt-track");
        },
        gradient: function () {
            var id = "ss-bt-grad-" + (++uid);
            return '<linearGradient id="' + id + '" x1="0" y1="0" x2="1" y2="1">' +
                '<stop offset="0" stop-color="#7c3aed"/><stop offset="0.55" stop-color="#ec4899"/>' +
                '<stop offset="1" stop-color="#f59e0b"/></linearGradient>' + r(12, 9, 96, 42, 7, "", ' fill="url(#' + id + ')"');
        },
        cam_frame: function () {
            return r(28, 6, 64, 48, 11, "bt-track") + c(60, 25, 7.5, "bt-mute", ' opacity="0.7"') +
                p("M43 54 C43 39 77 39 77 54Z", "bt-mute", ' opacity="0.7"') +
                r(28, 6, 64, 48, 11, "bt-acc-stroke", ' fill="none" stroke-width="5" opacity="0.3"') +
                r(28, 6, 64, 48, 11, "bt-acc-stroke", ' fill="none" stroke-width="2.4"');
        }
    };

    function thumb(type) {
        var fn = THUMBS[type];
        if (!fn) { return ""; }
        return '<svg class="ss-bthumb" viewBox="0 0 120 60" width="120" height="60" aria-hidden="true" focusable="false">' +
            fn() + "</svg>";
    }

    function info(type) {
        return Object.prototype.hasOwnProperty.call(INFO, type) ? INFO[type] : null;
    }

    /* ------------------------------------------------------------ search */

    function norm(s) {
        return String(s == null ? "" : s).toLowerCase().replace(/[_\-]+/g, " ").replace(/\s+/g, " ").trim();
    }

    function words(s) { return norm(s).split(/[^a-z0-9&]+/).filter(Boolean); }

    function startsWord(text, token) {
        var ws = words(text);
        for (var i = 0; i < ws.length; i++) {
            if (ws[i].indexOf(token) === 0) { return true; }
        }
        return false;
    }

    /*
     * A word of ``text`` starts with ``token``, and the token is a fair part of it: a short
     * token only counts when it covers half the word ("sub" finds "subs" but "gif" doesn't
     * find "gifters", and one letter doesn't match every synonym).
     */
    function startsWordFairly(text, token) {
        var ws = words(text);
        for (var i = 0; i < ws.length; i++) {
            if (ws[i].indexOf(token) === 0 && (token.length >= 4 || token.length * 2 >= ws[i].length)) { return true; }
        }
        return false;
    }

    /* How well one query word fits an entry. */
    function wordScore(entry, token) {
        var name = norm(entry.name);
        var best = 0;
        function take(n) { if (n > best) { best = n; } }
        if (name === token) { take(120); }
        else if (name.indexOf(token) === 0) { take(100); }
        else if (startsWord(name, token)) { take(85); }
        else if (token.length >= 3 && name.indexOf(token) >= 0) { take(55); }
        // Synonyms match whole words or the start of one, never inside a word ("ticker" isn't "sticker").
        (entry.synonyms || []).forEach(function (syn) {
            var s = norm(syn);
            if (s === token) { take(100); }
            else if (startsWordFairly(s, token)) { take(s.indexOf(token) === 0 ? 60 : 50); }
        });
        var type = norm(entry.type);
        if (type === token) { take(110); }
        else if (token.length >= 3 && type.indexOf(token) >= 0) { take(40); }
        // One letter only finds names: "a" is in every description.
        if (token.length < 2) { return best; }
        if (startsWord(entry.group, token)) { take(20); }
        if (token.length >= 4 ? startsWord(entry.description, token) : words(entry.description).indexOf(token) >= 0) { take(14); }
        if (token.length >= 4 && startsWord(entry.tip, token)) { take(8); }
        return best;
    }

    /* A plural ("games", "emotes") also counts as its singular, a little lower. */
    function tokenScore(entry, token) {
        var best = wordScore(entry, token);
        if (token.length > 3 && token.charAt(token.length - 1) === "s") {
            best = Math.max(best, Math.round(wordScore(entry, token.slice(0, -1)) * 0.95));
        }
        return best;
    }

    /*
     * Relevance of an entry for a query: every word must match something (name, synonym,
     * type id, group or description); a whole-phrase hit on the name or a synonym counts most.
     */
    function score(entry, query) {
        var q = norm(query);
        if (!q || !entry) { return 0; }
        var tokens = q.split(" ");
        var total = 0;
        for (var i = 0; i < tokens.length; i++) {
            var s = tokenScore(entry, tokens[i]);
            if (!s) { return 0; }
            total += s;
        }
        if (tokens.length > 1) {
            if (norm(entry.name) === q || norm(entry.type) === q) { total += 150; }
            else if ((entry.synonyms || []).some(function (syn) { return norm(syn) === q; })) { total += 120; }
            else if (norm(entry.name).indexOf(q) === 0) { total += 80; }
        }
        return total;
    }

    function search(entries, query) {
        var scored = [];
        (entries || []).forEach(function (entry, index) {
            var s = score(entry, query);
            if (s > 0) { scored.push({ entry: entry, score: s, index: index }); }
        });
        scored.sort(function (a, b) { return b.score - a.score || a.index - b.index; });
        return scored.map(function (x) { return x.entry; });
    }

    window.SporeBlockCatalog = {
        info: info,
        thumb: thumb,
        score: score,
        search: search,
        types: function () { return Object.keys(INFO); }
    };
})();
