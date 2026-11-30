// Copyright (c) 2024-2026 Mycelian. SPDX-License-Identifier: MIT

export type ServerConfig = {
	host: string;
	port: number;
};

export const DEFAULT_SERVER_URL = "127.0.0.1:5000";

/**
 * Parse server URL string into host and port components.
 *
 * Accepts "host", "host:port" and full URLs such as "http://192.168.1.5:5000/" (the
 * scheme and any path are ignored, since requests always go to http://host:port).
 */
export function parseServerConfig(serverUrl: string): ServerConfig {
	const text = String(serverUrl || "")
		.trim()
		.replace(/^[a-z][a-z0-9+.-]*:\/\//i, "")
		.replace(/[/?#].*$/, "");
	const parts = text.split(":");
	if (parts.length === 2) {
		const port = parseInt(parts[1], 10);
		return {
			host: parts[0] || "127.0.0.1",
			port: Number.isInteger(port) && port > 0 && port <= 65535 ? port : 5000,
		};
	}
	if (parts.length === 1) {
		return {
			host: parts[0] || "127.0.0.1",
			port: 5000,
		};
	}
	console.warn(`Invalid server URL format: ${serverUrl}, using defaults`);
	return {
		host: "127.0.0.1",
		port: 5000,
	};
}

export function apiUrl(serverConfig: ServerConfig, path: string): string {
	return `http://${serverConfig.host}:${serverConfig.port}${path}`;
}
