#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Names of the Spore Studio "How do I…?" guides, for the app's own search (Ctrl+K).

The guides themselves live in ``assets/default_assets/spore_studio/guides.js``; a test
compares the two lists, so a new guide has to be added here as well.
"""

from __future__ import annotations

from typing import NamedTuple, Tuple


class GuideEntry(NamedTuple):
    id: str
    question: str
    keywords: str


# Words people wrap a question in. The search needs every other word to match, so
# "how can i make a sub goal" finds the guide and "make" alone finds none of them.
FILLER = frozenset(("how do does can could i my me we you should would make making create add build get set up show put a an the to "
          "for on in at of with when whenever and or is it stream twitch overlay obs screen spore studio guide tutorial walkthrough").split())

GUIDES: Tuple[GuideEntry, ...] = (
    GuideEntry("follow_alert", "How do I make a follow alert?",
               "follower sub subscriber raid bits cheer popup notification alerts sound"),
    GuideEntry("sub_goal", "How do I make a sub goal?",
               "subscriber subs follow follower followers bits counter progress bar target tracker count"),
    GuideEntry("latest_follower", "How do I show my latest follower?",
               "last newest recent follow sub cheer raid name label"),
    GuideEntry("starting_soon", "How do I make a starting soon countdown?",
               "timer start brb be right back intro waiting count down clock"),
    GuideEntry("chat_poll", "How do I run a poll that chat votes on?", "vote voting let chat decide"),
    GuideEntry("chat_box", "How do I show my chat on screen?", "chatbox messages emotes badges youtube kick live"),
    GuideEntry("slideshow", "How do I show my sponsors or socials one after another?",
               "slideshow slides sponsor logo rotate carousel social media discord instagram message every minutes"),
    GuideEntry("raid_confetti", "How do I throw confetti when I get raided?",
               "raid raids celebrate celebration particles fireworks sub follow"),
    GuideEntry("death_counter", "How do I make a death counter?",
               "deaths count wins fails button stream deck key tally"),
    GuideEntry("subathon", "How do I make a subathon timer?", "marathon clock time subs extend"),
    GuideEntry("heart_rate", "How do I show my heart rate as a chart?", "bpm pulse heartbeat graph monitor"),
    GuideEntry("giveaway", "How do I make a giveaway screen?", "raffle wheel spin winner prize draw"),
    GuideEntry("scene", "How do I put chat and alerts together?",
               "scene combine one browser source chatbox several overlays"),
    GuideEntry("not_reacting", "Why doesn't my overlay react?",
               "broken not working nothing happens fix problem doesnt alert showing update"),
)

GUIDE_IDS = frozenset(entry.id for entry in GUIDES)
