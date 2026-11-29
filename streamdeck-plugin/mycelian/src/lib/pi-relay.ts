// Copyright (c) 2024-2026 Mycelian. SPDX-License-Identifier: MIT

import { mycelianFetch, PairingError } from "./mycelian-http";
import { DEFAULT_SERVER_URL, parseServerConfig } from "./server-config";

/**
 * Requests from the property inspector (the action's settings page) go through the plugin:
 * Mycelian refuses Stream Deck calls made from a web page, and the settings page is one.
 */
export type PiFetchRequest = {
	event: "mycelianFetch";
	id: string | number;
	serverUrl?: string;
	path: string;
	method?: string;
	body?: unknown;
};

export type PiFetchResult = {
	event: "mycelianFetchResult";
	id: string | number;
	ok: boolean;
	status: number;
	data: unknown;
	pairing?: boolean;
};

export function isPiFetchRequest(payload: unknown): payload is PiFetchRequest {
	const p = payload as PiFetchRequest | null;
	return !!p && typeof p === "object" && p.event === "mycelianFetch" && typeof p.path === "string";
}

/** Run one settings-page request. Only Stream Deck routes can be reached. */
export async function runPiFetch(req: PiFetchRequest): Promise<PiFetchResult> {
	const base = { event: "mycelianFetchResult" as const, id: req.id };
	if (!req.path.startsWith("/api/streamdeck/")) {
		return { ...base, ok: false, status: 400, data: { success: false, message: "Not a Stream Deck route" } };
	}
	const server = parseServerConfig(req.serverUrl || DEFAULT_SERVER_URL);
	const method = (req.method || "GET").toUpperCase() === "POST" ? "POST" : "GET";
	try {
		const response = await mycelianFetch(server, req.path, {
			method,
			headers: method === "POST" ? { "Content-Type": "application/json" } : {},
			body: method === "POST" ? JSON.stringify(req.body ?? {}) : undefined,
		});
		let data: unknown = null;
		try {
			data = await response.json();
		} catch {
			data = null;
		}
		return { ...base, ok: response.ok, status: response.status, data };
	} catch (error) {
		if (error instanceof PairingError) {
			return { ...base, ok: false, status: 401, data: { success: false }, pairing: true };
		}
		return { ...base, ok: false, status: 0, data: { success: false, message: String(error) } };
	}
}
