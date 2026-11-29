// Copyright (c) 2024-2026 Mycelian. SPDX-License-Identifier: MIT

import streamDeck, { type JsonObject, LogLevel } from "@elgato/streamdeck";

import { ConnectorAction } from "./actions/connector-action";
import { GameGoalAction } from "./actions/game-goal";
import { TemplateAction } from "./actions/template-action";
import { ToggleAlerts } from "./actions/toggle-alerts";
import { setTypedPairingCode } from "./lib/mycelian-http";
import { watchPairingFile } from "./lib/pairing-file";
import { isPiFetchRequest, runPiFetch } from "./lib/pi-relay";

// We can enable "trace" logging so that all messages between the Stream Deck, and the plugin are recorded. When storing sensitive information
streamDeck.logger.setLevel(LogLevel.TRACE);

// Register the toggle alerts action.
streamDeck.actions.registerAction(new ToggleAlerts());

// Register the template action.
streamDeck.actions.registerAction(new TemplateAction());

// Register the connector action.
streamDeck.actions.registerAction(new ConnectorAction());

// Register the game goal action (count a Games Tracker goal up or down).
streamDeck.actions.registerAction(new GameGoalAction());

// Pairing: Mycelian on this PC writes its code into the plugin folder; a code typed into
// an action's settings (global setting "pairingCode") wins, for a Stream Deck on another PC.
watchPairingFile();
streamDeck.settings?.onDidReceiveGlobalSettings?.((ev: { settings: { pairingCode?: unknown } }) => {
	setTypedPairingCode(ev.settings?.pairingCode);
});

// Settings pages ask Mycelian through the plugin (Mycelian refuses calls from web pages).
streamDeck.ui?.onSendToPlugin?.((ev: { payload: unknown }) => {
	if (!isPiFetchRequest(ev.payload)) {
		return;
	}
	void runPiFetch(ev.payload).then((result) =>
		streamDeck.ui.current?.sendToPropertyInspector(result as unknown as JsonObject),
	);
});

// Finally, connect to the Stream Deck.
streamDeck.connect();
void streamDeck.settings
	?.getGlobalSettings?.()
	.then((settings: { pairingCode?: unknown }) => setTypedPairingCode(settings?.pairingCode))
	.catch(() => undefined);
