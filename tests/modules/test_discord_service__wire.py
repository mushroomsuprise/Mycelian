# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/discord_service.py against a stand-in Discord, through the real discord.py."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, Path(__file__).resolve().parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import pytest  # noqa: E402

from _discord_wire import DiscordServer  # noqa: E402
from _twitch_wire import wait_until  # noqa: E402
from modules import discord_service as ds  # noqa: E402
from modules.dataobjects import DiscordData  # noqa: E402

CHAT, NEWS = "290926798999357250", "290926798999357251"


def target(channel_id):
    return {"guild_id": "197038439483310086", "channel_id": channel_id}


class Bot:
    def __init__(self, server, monkeypatch) -> None:
        self.server = server
        self.monkeypatch = monkeypatch
        self.data = DiscordData(listen_messages=True, listen_members=True)
        self.events = []
        self.intents_notices = []
        monkeypatch.setattr(ds.state_manager, "get_discord_data", lambda: self.data)
        monkeypatch.setattr(ds.state_manager, "update_discord_field", lambda *a, **k: True, raising=False)
        monkeypatch.setattr(ds.DiscordService, "_persist_status_fields", lambda self, token=None: None)
        monkeypatch.setattr(ds, "_emit_discord_event", lambda kind, fields, data=None: self.events.append((kind, fields)))
        monkeypatch.setattr(ds, "_notify_intents_needed", lambda: self.intents_notices.append(1))
        server.install(monkeypatch)
        self.service = ds.DiscordService()

    def connect(self) -> "Bot":
        assert self.service.connect_with_token("bot-token") is True
        return self

    def next_event(self, count: int = 1):
        wait_until(lambda: len(self.events) >= count, what=f"event {count}")
        return self.events[count - 1]

    def settled(self):
        """All events so far: a last message is sent and waited for, then left out."""
        self.server.message(id="999", content="last")
        wait_until(lambda: self.events and self.events[-1][1].get("message_id") == "999", what="the last message")
        return self.events[:-1]


@pytest.fixture
def bot(monkeypatch):
    server = DiscordServer().start()
    bot = Bot(server, monkeypatch)
    yield bot
    bot.service.disconnect()
    server.stop()


def test_it_connects_and_lists_servers_and_text_channels(bot):
    bot.connect()
    assert bot.service.is_connected()
    guild = {"id": "197038439483310086", "name": "Discord Testers"}
    assert bot.service.list_guilds() == [guild]
    assert [(c["id"], c["name"]) for c in bot.service.list_text_channels(guild["id"])] == [
        (NEWS, "announcements"), (CHAT, "stream-chat")]


def test_a_wrong_token_is_a_sign_in_problem(bot):
    assert bot.service.connect_with_token("other") is False
    assert bot.service.get_status()["status"] == "Auth Failed"


def test_intents_that_are_off_in_the_portal_are_reported(bot):
    bot.server.allowed_intents = 0
    assert bot.service.connect_with_token("bot-token") is False
    assert bot.service.get_status()["status"] == "Intents needed" and bot.intents_notices == [1]


def test_only_the_wanted_events_are_asked_for(bot):
    from _discord_wire import MEMBERS, MESSAGE_CONTENT

    bot.data.listen_messages = bot.data.listen_members = False
    bot.connect()
    assert not bot.server.identified["intents"] & (MEMBERS | MESSAGE_CONTENT)


def test_a_message_reaches_the_connectors(bot):
    bot.connect()
    bot.server.message(content="!Clip now")
    assert bot.next_event() == ("discord_message", {
        "username": "mason", "display_name": "NOT API SUPPORT", "user_id": "53908099506183680", "message": "!Clip now",
        "message_clean": "!Clip now", "attachment_urls": "",
        "is_command": True, "command": "Clip", "channel_id": CHAT, "channel_name": "stream-chat",
        "guild_id": "197038439483310086", "guild_name": "Discord Testers", "message_id": "334385199974967042"})


def test_mentions_are_readable_and_attached_files_have_links(bot):
    bot.connect()
    nelly = {"id": "80351110224678999", "username": "nelly", "global_name": "Nelly", "discriminator": "0", "avatar": None}
    files = [{"id": str(n), "filename": name, "size": 3, "url": f"https://cdn.example/{name}",
              "proxy_url": f"https://proxy.example/{name}"} for n, name in enumerate(("cat.png", "dog.png"))]
    text = f"hey <@80351110224678999> look <:pog:123456789012345678> in <#{NEWS}>"
    bot.server.message(content=text, mentions=[nelly], attachments=files)
    fields = bot.next_event()[1]
    assert fields["message"] == text  # as it always was
    assert fields["message_clean"] == "hey @Nelly look :pog: in #announcements"
    assert fields["attachment_urls"] == "https://cdn.example/cat.png, https://cdn.example/dog.png"


def test_a_long_message_is_posted_in_parts(bot):
    bot.connect()
    text = " ".join(f"word{n}" for n in range(500))
    assert bot.service.send_to_channels(text, [target(CHAT)]) is True
    parts = [part for _channel, part in bot.server.sent]
    assert len(parts) == 2 and all(len(part) <= 2000 for part in parts) and " ".join(parts) == text


def test_bots_and_direct_messages_are_left_out(bot):
    bot.connect()
    bot.server.message(author=bot.server.data["user"])
    bot.server.message(author={**bot.server.data["user"], "id": "5"})
    bot.server.message(guild_id=None, member=None, channel_id="77")
    assert bot.settled() == []


@pytest.mark.parametrize("kind", [6, 7, 8])  # pinned a message, joined the server, boosted it
def test_messages_that_discord_writes_itself_are_left_out(bot, kind):
    bot.connect()
    bot.server.message(type=kind, content="")
    assert bot.settled() == []


def test_a_reply_is_an_ordinary_message(bot):
    bot.connect()
    bot.server.message(type=19, content="yes!")
    assert bot.next_event()[1]["message"] == "yes!"


def test_a_new_member_reaches_the_connectors(bot):
    bot.connect()
    bot.server.event("GUILD_MEMBER_ADD", bot.server.data["member_add"])
    assert bot.next_event() == ("discord_member_join", {
        "username": "new_viewer", "display_name": "New Viewer", "user_id": "53908099506183681",
        "guild_id": "197038439483310086", "guild_name": "Discord Testers", "member_count": 43})


def test_it_posts_to_each_channel(bot):
    bot.connect()
    assert bot.service.send_to_channels("Live now!", [target(CHAT), target(NEWS)]) is True
    assert bot.server.sent == [(CHAT, "Live now!"), (NEWS, "Live now!")]


def test_a_refused_post_says_why(bot):
    bot.connect()
    bot.server.refuse_send = True
    assert bot.service.send_to_channels("Live now!", [target(CHAT), target("123")]) is False
    refused, gone = bot.service.last_send_errors
    assert "Missing Permissions" in refused and "Unknown Channel" in gone


def test_it_resumes_when_discord_asks_for_a_reconnect(bot):
    bot.connect()
    bot.server.ask_to_reconnect()
    wait_until(lambda: bot.server.resumed and bot.service.is_connected(), what="the resumed session")
    bot.server.message()
    assert bot.next_event()[1]["message"] == "Supa Hot"


def test_switches_turned_off_count_without_a_reconnect(bot):
    bot.connect()
    bot.data = DiscordData(listen_messages=False, listen_members=False)  # Save
    bot.server.message(id="1", content="hi")
    bot.server.event("GUILD_MEMBER_ADD", bot.server.data["member_add"])
    bot.server.message(id="2", content="hi")
    time.sleep(0.3)
    assert bot.events == []
    bot.data = DiscordData(listen_messages=True, chatbot_events_enabled=True)
    used = []
    bot.monkeypatch.setattr(ds, "_emit_discord_event", lambda kind, fields, data=None: used.append(data.chatbot_events_enabled))
    bot.server.message(id="3", content="hi")
    wait_until(lambda: used, what="the message")
    assert used == [True]


def test_messages_turned_on_later_wait_for_a_reconnect(bot):
    """Discord leaves the text out until the login asks for it."""
    bot.data = DiscordData()
    bot.connect()
    bot.data = DiscordData(listen_messages=True)
    bot.server.message(id="1", content="")
    time.sleep(0.3)
    assert bot.events == []
