#!/usr/bin/env python3
"""
MIT License

Copyright (c) 2024-2026 Mycelian

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

"""
API Credentials Manager for Mycelian

This module handles the storage and management of default API credentials
for various services like Twitch and Spotify.

The credentials are stored encrypted in a separate JSON configuration file.
"""

import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Dict, Any, Optional
from dataclasses import dataclass, asdict

from .encryption_utils import (
    encrypt_value,
    decrypt_value,
    ensure_encrypted,
    ensure_decrypted,
)
from .hub_safe_lock import HubSafeLock
from .json_file import read_json_file
from .notification_engine import notify_critical
from .path_utils import get_data_path

logger = logging.getLogger(__name__)


@dataclass
class APICredentials:
    """API credentials structure"""

    # Twitch API credentials
    twitch_client_id: str = ""
    twitch_client_secret: str = ""

    # Twitch Chatbot API credentials
    chatbot_client_id: str = ""
    chatbot_client_secret: str = ""

    # Spotify API credentials
    spotify_client_id: str = ""
    spotify_client_secret: str = ""

    # YouTube OAuth credentials (live chat / memberships / Super Chats)
    youtube_client_id: str = ""
    youtube_client_secret: str = ""

    # Streamlabs OAuth credentials (donation alerts only)
    streamlabs_client_id: str = ""
    streamlabs_client_secret: str = ""

    # Configuration metadata
    config_version: str = "1.0"
    last_updated: str = ""


class APICredentialsManager:
    """Manages API credentials stored in encrypted configuration files"""

    def __init__(self, config_path: str = "api_credentials.json"):
        # The default file lives with the other data files (next to the exe when frozen)
        if config_path == "api_credentials.json":
            self.config_path = Path(get_data_path(config_path))
        else:
            self.config_path = Path(config_path)
        self._credentials: Optional[APICredentials] = None
        self._initialized = False
        # Why the stored credentials aren't in memory: "" (they are), "unreadable" (locked or
        # not allowed; nothing is saved over them) or "damaged" (a copy is kept on the next save).
        self._load_problem = ""
        self._save_lock = HubSafeLock()

    def initialize(self) -> bool:
        """Initialize the API credentials manager"""
        try:
            if self._initialized:
                return True

            logger.info("Initializing API credentials manager...")

            # Try to load existing config
            if self.config_path.exists():
                logger.info(f"Loading existing credentials from {self.config_path}")
                self._credentials = self._load_credentials()
            else:
                logger.info("No existing credentials found, creating empty credentials")
                self._credentials = self._create_empty_credentials()
                self._save_credentials()

            # Still unreadable: every later use tries to read the file again.
            self._initialized = self._load_problem != "unreadable"
            logger.info("API credentials initialized successfully")
            return True

        except Exception as e:
            logger.error(
                f"Failed to initialize API credentials manager: {str(e)}", exc_info=True
            )
            notify_critical(
                "Saved API keys can't be loaded or saved.",
                source="app",
                title="Couldn't open Mycelian's API credentials file",
                hint="Check that the file and the Mycelian data folder are writable, then restart Mycelian.",
                details=f"{self.config_path}: {e}",
                dedupe_key="api_creds:init_failed",
            )
            return False

    def _load_credentials(self) -> APICredentials:
        """Load credentials from file"""
        try:
            credentials_data = read_json_file(self.config_path)

            # Debug logging
            logger.debug(
                f"Raw JSON loaded, chatbot_client_id length: {len(credentials_data.get('chatbot_client_id', ''))}"
            )
            logger.debug(
                f"Raw JSON loaded, chatbot_client_secret length: {len(credentials_data.get('chatbot_client_secret', ''))}"
            )

            # Validate and create APICredentials object
            # Filter out any unknown fields to handle config upgrades
            valid_fields = {
                field.name for field in APICredentials.__dataclass_fields__.values()
            }
            filtered_data = {
                k: v for k, v in credentials_data.items() if k in valid_fields
            }

            # Debug logging after filtering
            logger.debug(
                f"After filtering, chatbot_client_id length: {len(filtered_data.get('chatbot_client_id', ''))}"
            )
            logger.debug(
                f"After filtering, chatbot_client_secret length: {len(filtered_data.get('chatbot_client_secret', ''))}"
            )

            credentials = APICredentials(**filtered_data)

            # Debug logging after dataclass creation
            logger.debug(
                f"After dataclass creation, chatbot_client_id length: {len(credentials.chatbot_client_id) if credentials.chatbot_client_id else 0}"
            )
            logger.debug(
                f"After dataclass creation, chatbot_client_secret length: {len(credentials.chatbot_client_secret) if credentials.chatbot_client_secret else 0}"
            )

            logger.debug("Loaded API credentials from file")
            self._load_problem = ""
            return credentials

        except Exception as e:
            logger.error(f"Error loading credentials from {self.config_path}: {str(e)}")
            logger.info("Using empty credentials due to load failure")
            self._load_problem = "unreadable" if isinstance(e, OSError) else "damaged"
            if self._load_problem == "unreadable":
                message = "Mycelian can't sign in to your services without them. They aren't changed or lost."
                hint = "Close other programs that may have the file open, then restart Mycelian."
            else:
                message = "The file is damaged, so the client IDs and secrets in it can't be used."
                hint = "Enter them again in Settings. Mycelian keeps a copy of the damaged file when you save."
            notify_critical(
                message,
                source="app",
                title="Couldn't read your saved API keys",
                hint=hint,
                details=f"{self.config_path}: {e}",
                dedupe_key="api_creds:load_failed",
                dedupe_cooldown_sec=3600,
            )
            return self._create_empty_credentials()

    def _create_empty_credentials(self) -> APICredentials:
        """Create empty API credentials"""
        from datetime import datetime

        credentials = APICredentials()
        credentials.last_updated = datetime.now().isoformat()

        logger.info("Created empty API credentials")
        return credentials

    def _save_credentials(self) -> bool:
        """Save credentials to file"""
        try:
            if not self._credentials:
                logger.error("No credentials to save")
                return False

            if self._load_problem == "unreadable":
                raise OSError("The saved API keys couldn't be read first, so they weren't replaced.")

            # Update timestamp
            from datetime import datetime

            with self._save_lock:
                self._credentials.last_updated = datetime.now().isoformat()

                # Create directory if it doesn't exist
                self.config_path.parent.mkdir(parents=True, exist_ok=True)

                if self._load_problem == "damaged" and self.config_path.exists():
                    stamp = time.strftime("%Y%m%d-%H%M%S")
                    shutil.copy2(self.config_path, self.config_path.with_name(f"{self.config_path.name}.damaged-{stamp}"))
                self._load_problem = ""

                credentials_dict = asdict(self._credentials)
                tmp_path = self.config_path.with_name(self.config_path.name + ".tmp")
                try:
                    with open(tmp_path, "w", encoding="utf-8") as f:
                        json.dump(credentials_dict, f, indent=2, sort_keys=True)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp_path, self.config_path)
                except Exception:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except Exception:
                        pass
                    raise

            logger.debug(f"Saved credentials to {self.config_path}")
            return True

        except Exception as e:
            logger.error(
                f"Error saving credentials to {self.config_path}: {str(e)}",
                exc_info=True,
            )
            notify_critical(
                "Your API keys weren't saved, so they'll be lost when Mycelian restarts.",
                source="files",
                title="Couldn't save your API keys",
                hint="Check that no other program has the file open, the Mycelian data folder is writable and "
                "the disk isn't full, then save again.",
                details=f"{self.config_path}: {e}",
                dedupe_key="api_creds:save_failed",
                dedupe_cooldown_sec=600,
            )
            return False

    def get_credentials(self) -> Optional[APICredentials]:
        """Get the current API credentials"""
        if not self._initialized:
            self.initialize()
        return self._credentials

    def get_twitch_credentials(self) -> Dict[str, str]:
        """Get Twitch API credentials (decrypted)"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            return {"client_id": "", "client_secret": ""}

        return {
            "client_id": ensure_decrypted(self._credentials.twitch_client_id),
            "client_secret": ensure_decrypted(self._credentials.twitch_client_secret),
        }

    def get_chatbot_credentials(self) -> Dict[str, str]:
        """Get Twitch Chatbot API credentials (decrypted)"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            return {"client_id": "", "client_secret": ""}

        # Debug logging
        raw_client_id = self._credentials.chatbot_client_id
        raw_client_secret = self._credentials.chatbot_client_secret
        logger.debug(
            f"Raw chatbot_client_id length: {len(raw_client_id) if raw_client_id else 0}"
        )
        logger.debug(
            f"Raw chatbot_client_secret length: {len(raw_client_secret) if raw_client_secret else 0}"
        )

        decrypted_client_id = ensure_decrypted(raw_client_id)
        decrypted_client_secret = ensure_decrypted(raw_client_secret)

        logger.debug(
            f"Decrypted chatbot_client_id length: {len(decrypted_client_id) if decrypted_client_id else 0}"
        )
        logger.debug(
            f"Decrypted chatbot_client_secret length: {len(decrypted_client_secret) if decrypted_client_secret else 0}"
        )

        return {
            "client_id": decrypted_client_id,
            "client_secret": decrypted_client_secret,
        }

    def get_spotify_credentials(self) -> Dict[str, str]:
        """Get Spotify API credentials (decrypted)"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            return {"client_id": "", "client_secret": ""}

        return {
            "client_id": ensure_decrypted(self._credentials.spotify_client_id),
            "client_secret": ensure_decrypted(self._credentials.spotify_client_secret),
        }

    def update_twitch_credentials(
        self, client_id: str = None, client_secret: str = None
    ) -> bool:
        """Update Twitch API credentials"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            logger.error("No credentials available to update")
            return False

        updated = False
        if client_id is not None:
            self._credentials.twitch_client_id = ensure_encrypted(client_id)
            updated = True

        if client_secret is not None:
            self._credentials.twitch_client_secret = ensure_encrypted(client_secret)
            updated = True

        if updated:
            logger.info("Updated Twitch credentials")
            return self._save_credentials()

        return True

    def update_chatbot_credentials(
        self, client_id: str = None, client_secret: str = None
    ) -> bool:
        """Update Twitch Chatbot API credentials"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            logger.error("No credentials available to update")
            return False

        updated = False
        if client_id is not None:
            self._credentials.chatbot_client_id = ensure_encrypted(client_id)
            updated = True

        if client_secret is not None:
            self._credentials.chatbot_client_secret = ensure_encrypted(client_secret)
            updated = True

        if updated:
            logger.info("Updated Chatbot credentials")
            return self._save_credentials()

        return True

    def update_spotify_credentials(
        self, client_id: str = None, client_secret: str = None
    ) -> bool:
        """Update Spotify API credentials"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            logger.error("No credentials available to update")
            return False

        updated = False
        if client_id is not None:
            self._credentials.spotify_client_id = ensure_encrypted(client_id)
            updated = True

        if client_secret is not None:
            self._credentials.spotify_client_secret = ensure_encrypted(client_secret)
            updated = True

        if updated:
            logger.info("Updated Spotify credentials")
            return self._save_credentials()

        return True

    def get_youtube_credentials(self) -> Dict[str, str]:
        """Get YouTube OAuth client credentials (decrypted)"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            return {"client_id": "", "client_secret": ""}

        return {
            "client_id": ensure_decrypted(self._credentials.youtube_client_id),
            "client_secret": ensure_decrypted(self._credentials.youtube_client_secret),
        }

    def update_youtube_credentials(
        self, client_id: str = None, client_secret: str = None
    ) -> bool:
        """Update YouTube OAuth client credentials"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            logger.error("No credentials available to update")
            return False

        updated = False
        if client_id is not None:
            self._credentials.youtube_client_id = ensure_encrypted(client_id)
            updated = True

        if client_secret is not None:
            self._credentials.youtube_client_secret = ensure_encrypted(client_secret)
            updated = True

        if updated:
            logger.info("Updated YouTube OAuth credentials")
            return self._save_credentials()

        return True

    def get_streamlabs_credentials(self) -> Dict[str, str]:
        """Get Streamlabs OAuth client credentials (decrypted)"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            return {"client_id": "", "client_secret": ""}

        return {
            "client_id": ensure_decrypted(self._credentials.streamlabs_client_id),
            "client_secret": ensure_decrypted(self._credentials.streamlabs_client_secret),
        }

    def update_streamlabs_credentials(
        self, client_id: str = None, client_secret: str = None
    ) -> bool:
        """Update Streamlabs OAuth client credentials"""
        if not self._initialized:
            self.initialize()

        if not self._credentials:
            logger.error("No credentials available to update")
            return False

        updated = False
        if client_id is not None:
            self._credentials.streamlabs_client_id = ensure_encrypted(client_id)
            updated = True

        if client_secret is not None and str(client_secret).strip():
            self._credentials.streamlabs_client_secret = ensure_encrypted(client_secret)
            updated = True

        if updated:
            logger.info("Updated Streamlabs credentials")
            return self._save_credentials()

        return True

    def clear_service_credentials(self, service: str) -> bool:
        """Blank one service's client ID and secret ("twitch", "chatbot", "spotify", "youtube",
        "streamlabs"). The update_* methods keep a secret when given a blank one; this doesn't."""
        if not self._initialized:
            self.initialize()
        if not self._credentials:
            return False
        names = (f"{service}_client_id", f"{service}_client_secret")
        if not all(hasattr(self._credentials, n) for n in names):
            raise ValueError(f"Unknown API credentials service: {service}")
        for name in names:
            setattr(self._credentials, name, "")
        logger.info("Cleared saved %s API credentials", service)
        return self._save_credentials()

    def export_credentials(self, export_path: str) -> bool:
        """Export credentials to a different file"""
        try:
            if not self._credentials:
                logger.error("No credentials to export")
                return False

            export_path_obj = Path(export_path)
            export_path_obj.parent.mkdir(parents=True, exist_ok=True)

            credentials_dict = asdict(self._credentials)
            with open(export_path_obj, "w", encoding="utf-8") as f:
                json.dump(credentials_dict, f, indent=2, sort_keys=True)

            logger.info(f"Exported credentials to {export_path}")
            return True

        except Exception as e:
            logger.error(
                f"Error exporting credentials to {export_path}: {str(e)}", exc_info=True
            )
            return False

    def import_credentials(self, import_path: str) -> bool:
        """Import credentials from a different file"""
        try:
            import_path_obj = Path(import_path)
            if not import_path_obj.exists():
                logger.error(f"Import file not found: {import_path}")
                return False

            credentials_data = read_json_file(import_path_obj)

            # Validate and create APICredentials object
            valid_fields = {
                field.name for field in APICredentials.__dataclass_fields__.values()
            }
            filtered_data = {
                k: v for k, v in credentials_data.items() if k in valid_fields
            }

            imported_credentials = APICredentials(**filtered_data)

            # Update current credentials
            self._credentials = imported_credentials

            if self._save_credentials():
                logger.info(f"Imported credentials from {import_path}")
                return True
            else:
                logger.error(f"Failed to save imported credentials")
                return False

        except Exception as e:
            logger.error(
                f"Error importing credentials from {import_path}: {str(e)}",
                exc_info=True,
            )
            return False


# Global API credentials manager instance
api_credentials_manager = APICredentialsManager()


# Convenience functions for backward compatibility
def get_twitch_credentials() -> Dict[str, str]:
    """Get Twitch API credentials"""
    return api_credentials_manager.get_twitch_credentials()


def update_twitch_credentials(client_id: str = None, client_secret: str = None) -> bool:
    """Update Twitch API credentials"""
    return api_credentials_manager.update_twitch_credentials(client_id=client_id, client_secret=client_secret)


def get_chatbot_credentials() -> Dict[str, str]:
    """Get Twitch Chatbot API credentials"""
    return api_credentials_manager.get_chatbot_credentials()


def get_spotify_credentials() -> Dict[str, str]:
    """Get Spotify API credentials"""
    return api_credentials_manager.get_spotify_credentials()


def get_youtube_credentials() -> Dict[str, str]:
    """Get YouTube OAuth client credentials"""
    return api_credentials_manager.get_youtube_credentials()


def update_youtube_credentials(client_id: str = None, client_secret: str = None) -> bool:
    """Update YouTube OAuth client credentials"""
    return api_credentials_manager.update_youtube_credentials(
        client_id=client_id, client_secret=client_secret
    )


def get_streamlabs_credentials() -> Dict[str, str]:
    """Get Streamlabs OAuth client credentials"""
    return api_credentials_manager.get_streamlabs_credentials()


def update_streamlabs_credentials(
    client_id: str = None, client_secret: str = None
) -> bool:
    """Update Streamlabs OAuth client credentials"""
    return api_credentials_manager.update_streamlabs_credentials(
        client_id=client_id, client_secret=client_secret
    )


def clear_service_credentials(service: str) -> bool:
    """Blank one service's client ID and secret (see APICredentialsManager.clear_service_credentials)."""
    return api_credentials_manager.clear_service_credentials(service)


def initialize_api_credentials() -> bool:
    """Initialize the API credentials manager"""
    return api_credentials_manager.initialize()


# For backward compatibility with the old global variables
def get_encrypted_twitch_client_id() -> str:
    """Get encrypted Twitch client ID"""
    if not api_credentials_manager._initialized:
        api_credentials_manager.initialize()
    if api_credentials_manager._credentials:
        return api_credentials_manager._credentials.twitch_client_id
    return ""


def get_encrypted_twitch_client_secret() -> str:
    """Get encrypted Twitch client secret"""
    if not api_credentials_manager._initialized:
        api_credentials_manager.initialize()
    if api_credentials_manager._credentials:
        return api_credentials_manager._credentials.twitch_client_secret
    return ""


def get_encrypted_spotify_client_id() -> str:
    """Get encrypted Spotify client ID"""
    if not api_credentials_manager._initialized:
        api_credentials_manager.initialize()
    if api_credentials_manager._credentials:
        return api_credentials_manager._credentials.spotify_client_id
    return ""


def get_encrypted_spotify_client_secret() -> str:
    """Get encrypted Spotify client secret"""
    if not api_credentials_manager._initialized:
        api_credentials_manager.initialize()
    if api_credentials_manager._credentials:
        return api_credentials_manager._credentials.spotify_client_secret
    return ""


def get_encrypted_youtube_client_id() -> str:
    """Get encrypted YouTube OAuth client ID"""
    if not api_credentials_manager._initialized:
        api_credentials_manager.initialize()
    if api_credentials_manager._credentials:
        return api_credentials_manager._credentials.youtube_client_id
    return ""


def get_encrypted_youtube_client_secret() -> str:
    """Get encrypted YouTube OAuth client secret"""
    if not api_credentials_manager._initialized:
        api_credentials_manager.initialize()
    if api_credentials_manager._credentials:
        return api_credentials_manager._credentials.youtube_client_secret
    return ""

