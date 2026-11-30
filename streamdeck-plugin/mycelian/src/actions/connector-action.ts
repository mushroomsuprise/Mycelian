// Copyright (c) 2024-2026 Mycelian. SPDX-License-Identifier: MIT

import {
	action,
	DidReceiveSettingsEvent,
	KeyDownEvent,
	SingletonAction,
	WillAppearEvent,
} from "@elgato/streamdeck";
import {
	DEFAULT_SERVER_URL,
	parseServerConfig,
} from "../lib/server-config";
import { mycelianFetch, PairingError, titleForError } from "../lib/mycelian-http";

/** How long a failure word (OFF, GONE, …) stays on the key before the name comes back. */
const ERROR_TITLE_MS = 2500;
const LINE_WIDTH = 12;

type ConnectorActionSettings = {
	serverUrl?: string;
	connectorId?: string;
	connectorName?: string;
};

type TriggerReply = { success?: boolean; message?: string; reason?: string };

/** Short word for the key when Mycelian says why a press didn't run the connector. */
const REASON_TITLES: Record<string, string> = {
	disabled: "OFF",
	not_found: "GONE",
	not_ready: "WAIT",
	wrong_trigger: "NOT SD",
	missing_id: "NOT SET",
};

/** Connector name on up to two key lines; long names are cut with an ellipsis. */
export function connectorTitle(name: string | undefined, width: number = LINE_WIDTH): string {
	const clean = (name || "").trim() || "Connector";
	if (clean.length <= width) {
		return clean;
	}
	let cut = clean.lastIndexOf(" ", width);
	if (cut <= 0) {
		cut = width;
	}
	const first = clean.slice(0, cut).trimEnd();
	let rest = clean.slice(cut).trimStart();
	if (rest.length > width) {
		rest = rest.slice(0, width - 1).trimEnd() + "…";
	}
	return `${first}\n${rest}`;
}

/** First key line of the name, for "<name>\nOFF" style titles. */
function firstLine(name: string | undefined): string {
	return connectorTitle(name).split("\n")[0];
}

/** Key word for a failed press: Mycelian's reason first, then the HTTP status. */
export function failureWord(reply: TriggerReply | undefined, status: number): string {
	const reason = (reply && reply.reason) || "";
	if (REASON_TITLES[reason]) {
		return REASON_TITLES[reason];
	}
	if (status === 404) {
		return "GONE";
	}
	if (status === 503) {
		return "WAIT";
	}
	return "ERROR";
}

@action({ UUID: "com.mushroomsuprise.mycelian.connector" })
export class ConnectorAction extends SingletonAction<ConnectorActionSettings> {
	override async onWillAppear(
		ev: WillAppearEvent<ConnectorActionSettings>,
	): Promise<void> {
		await this.updateButtonTitle(ev.action, ev.payload.settings);
		await this.syncName(ev.action, ev.payload.settings);
	}

	override async onKeyDown(
		ev: KeyDownEvent<ConnectorActionSettings>,
	): Promise<void> {
		const { settings } = ev.payload;

		if (!settings.connectorId) {
			await ev.action.setTitle("NOT SET");
			await alert(ev.action);
			return;
		}

		const serverConfig = parseServerConfig(
			settings.serverUrl || DEFAULT_SERVER_URL,
		);

		try {
			const response = await mycelianFetch(serverConfig, "/api/streamdeck/trigger_connector",
				{
					method: "POST",
					headers: { "Content-Type": "application/json" },
					body: JSON.stringify({ connectorId: settings.connectorId }),
				},
			);

			let result: TriggerReply | undefined;
			try {
				result = (await response.json()) as TriggerReply;
			} catch {
				result = undefined;
			}
			if (!response.ok || !result || !result.success) {
				const word = failureWord(result, response.status);
				console.error(
					"Failed to trigger connector:",
					(result && result.message) || `HTTP ${response.status}`,
				);
				await this.showFailure(ev.action, settings, word);
				return;
			}

			await ev.action.setTitle(connectorTitle(settings.connectorName));
			await ok(ev.action);
		} catch (error) {
			console.error("Failed to trigger connector:", error);
			const word = error instanceof PairingError ? titleForError(error, "ERROR") : "ERROR";
			await this.showFailure(ev.action, settings, word, error instanceof PairingError);
		}
	}

	override async onDidReceiveSettings(
		ev: DidReceiveSettingsEvent<ConnectorActionSettings>,
	): Promise<void> {
		await this.updateButtonTitle(ev.action, ev.payload.settings);
	}

	/** Show why a press failed, flash the alert, then put the name back. */
	private async showFailure(
		action: any,
		settings: ConnectorActionSettings,
		word: string,
		whole = false,
	): Promise<void> {
		await action.setTitle(whole || word.includes("\n") ? word : `${firstLine(settings.connectorName)}\n${word}`);
		await alert(action);
		setTimeout(() => {
			void this.updateButtonTitle(action, settings);
		}, ERROR_TITLE_MS);
	}

	/** Pick up a rename (or a deleted connector) from Mycelian. Quiet when Mycelian can't be reached. */
	private async syncName(action: any, settings?: ConnectorActionSettings): Promise<void> {
		if (!settings || !settings.connectorId) {
			return;
		}
		try {
			const server = parseServerConfig(settings.serverUrl || DEFAULT_SERVER_URL);
			const response = await mycelianFetch(server, "/api/streamdeck/get_connectors?include_off=1");
			if (!response.ok) {
				return;
			}
			const result = (await response.json()) as {
				success?: boolean;
				connectors?: { connector_id: string; name: string; enabled?: boolean }[];
			};
			if (!result.success || !Array.isArray(result.connectors)) {
				return;
			}
			const match = result.connectors.find((c) => c.connector_id === settings.connectorId);
			if (!match) {
				await action.setTitle(`${firstLine(settings.connectorName)}\nGONE`);
				return;
			}
			if (match.name && match.name !== settings.connectorName) {
				const updated = { ...settings, connectorName: match.name };
				if (typeof action.setSettings === "function") {
					await action.setSettings(updated);
				}
				await action.setTitle(connectorTitle(match.name));
			}
		} catch {
			// Mycelian not running yet: keep the saved name.
		}
	}

	private async updateButtonTitle(
		action: any,
		settings?: ConnectorActionSettings,
	): Promise<void> {
		try {
			const current =
				settings || ((await action.getSettings()) as ConnectorActionSettings);

			if (!current.connectorId) {
				await action.setTitle("NOT SET");
				return;
			}
			await action.setTitle(connectorTitle(current.connectorName));
		} catch (error) {
			console.error("Failed to update connector button title:", error);
			await action.setTitle("ERROR");
		}
	}
}

async function alert(action: any): Promise<void> {
	if (typeof action.showAlert === "function") {
		await action.showAlert();
	}
}

async function ok(action: any): Promise<void> {
	if (typeof action.showOk === "function") {
		await action.showOk();
	}
}
