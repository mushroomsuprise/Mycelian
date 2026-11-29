// Copyright (c) 2024-2026 Mycelian. SPDX-License-Identifier: MIT
//
// Settings pages reach Mycelian through the plugin: Mycelian refuses Stream Deck calls made
// from a web page (which this page is), and only the plugin knows the pairing code.
// mycelianFetch(url) takes the same URL the page used to fetch() and answers with a small
// Response-like object ({ ok, status, json() }).
(function () {
    "use strict";

    var pending = {};
    var nextId = 1;
    var subscribed = false;
    var TIMEOUT_MS = 10000;

    function client() {
        return window.SDPIComponents && window.SDPIComponents.streamDeckClient;
    }

    function subscribe() {
        var c = client();
        if (subscribed || !c || !c.sendToPropertyInspector) {
            return;
        }
        subscribed = true;
        c.sendToPropertyInspector.subscribe(function (msg) {
            var p = msg && msg.payload;
            if (!p || p.event !== "mycelianFetchResult" || !pending[p.id]) {
                return;
            }
            var done = pending[p.id];
            delete pending[p.id];
            done(p);
        });
    }

    function showPairingHint(show) {
        var hint = document.getElementById("mycelian-pairing-hint");
        if (!hint) {
            var field = document.querySelector('[setting="pairingCode"]');
            if (!field || !field.parentNode) {
                return;
            }
            hint = document.createElement("div");
            hint.id = "mycelian-pairing-hint";
            hint.className = "status-message error";
            hint.textContent =
                "Mycelian needs the pairing code. Find it in Mycelian under Settings > App Settings > " +
                "Stream Deck plugin and type it above.";
            field.parentNode.insertBefore(hint, field.nextSibling);
        }
        hint.style.display = show ? "block" : "none";
    }

    function splitUrl(url) {
        var m = /^https?:\/\/([^/]+)(\/.*)$/.exec(String(url || ""));
        return m ? { serverUrl: m[1], path: m[2] } : { serverUrl: "", path: String(url || "") };
    }

    window.mycelianFetch = function (url, init) {
        subscribe();
        var c = client();
        var parts = splitUrl(url);
        var id = String(nextId++);
        return new Promise(function (resolve, reject) {
            if (!c) {
                reject(new Error("Stream Deck connection not ready"));
                return;
            }
            var timer = setTimeout(function () {
                delete pending[id];
                reject(new Error("No answer from the Mycelian plugin"));
            }, TIMEOUT_MS);
            pending[id] = function (result) {
                clearTimeout(timer);
                showPairingHint(!!result.pairing);
                if (result.status === 0) {
                    reject(new Error("Couldn't reach Mycelian"));
                    return;
                }
                resolve({
                    ok: !!result.ok,
                    status: result.status,
                    pairing: !!result.pairing,
                    json: function () { return Promise.resolve(result.data); },
                });
            };
            c.send("sendToPlugin", {
                event: "mycelianFetch",
                id: id,
                serverUrl: parts.serverUrl,
                path: parts.path,
                method: (init && init.method) || "GET",
                body: init && init.body ? JSON.parse(init.body) : undefined,
            });
        });
    };
})();
