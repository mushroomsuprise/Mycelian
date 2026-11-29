// Copyright (c) 2024-2026 Mycelian. SPDX-License-Identifier: MIT

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";

import { setFilePairingCode } from "./mycelian-http";

const FILE_NAME = "pairing.json";
const REREAD_MS = 15000;

/** Folders that may hold this plugin's files (Stream Deck starts the plugin in its own folder). */
function candidateDirs(): string[] {
	if (typeof process === "undefined") {
		return [];
	}
	const dirs = [process.cwd()];
	const script = process.argv?.[1];
	if (script) {
		dirs.push(join(dirname(script), ".."));
	}
	return dirs;
}

/** Read the pairing code Mycelian writes into the plugin folder on the same PC. */
export function readPairingFile(): void {
	for (const dir of candidateDirs()) {
		try {
			const data = JSON.parse(readFileSync(join(dir, FILE_NAME), "utf8")) as { pairingCode?: unknown };
			setFilePairingCode(data.pairingCode);
			return;
		} catch {
			// not here; try the next folder
		}
	}
}

/** Read now and keep re-reading, so a new code made in Mycelian is picked up without a restart. */
export function watchPairingFile(): void {
	readPairingFile();
	setInterval(readPairingFile, REREAD_MS);
}
