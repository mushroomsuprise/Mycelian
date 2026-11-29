// Copyright (c) 2024-2026 Mycelian. SPDX-License-Identifier: MIT

import { apiUrl, ServerConfig } from "./server-config";

/** Header Mycelian checks on every /api/streamdeck/* request. */
export const PAIRING_HEADER = "X-Mycelian-Pairing";

let typedCode = "";
let fileCode = "";

/** The code typed into an action's settings (global setting `pairingCode`). Wins over the file. */
export function setTypedPairingCode(code: unknown): void {
	typedCode = typeof code === "string" ? code.trim() : "";
}

/** The code Mycelian wrote into this plugin's folder (same-PC auto pairing). */
export function setFilePairingCode(code: unknown): void {
	fileCode = typeof code === "string" ? code.trim() : "";
}

export function pairingCode(): string {
	return typedCode || fileCode;
}

/** Thrown for a 401 from Mycelian: the pairing code is missing or wrong. */
export class PairingError extends Error {
	constructor(message = "Pairing code missing or wrong") {
		super(message);
		this.name = "PairingError";
	}
}

/** Key title for a failed request: asks for pairing when that's the problem. */
export function titleForError(error: unknown, fallback: string): string {
	return error instanceof PairingError ? "PAIR\nCODE?" : fallback;
}

/**
 * fetch() against Mycelian with the pairing header added. Requests come from the plugin's
 * Node process, which sends no Origin header, so Mycelian accepts them.
 */
export async function mycelianFetch(
	server: ServerConfig,
	path: string,
	init: { method?: string; headers?: Record<string, string>; body?: string } = {},
): Promise<Response> {
	const headers: Record<string, string> = { ...(init.headers || {}) };
	const code = pairingCode();
	if (code) {
		headers[PAIRING_HEADER] = code;
	}
	const response = await fetch(apiUrl(server, path), { ...init, headers });
	if (response.status === 401) {
		throw new PairingError();
	}
	return response;
}
