# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Help Content Database

Topic metadata for the Mycelian help system. Each topic's page body lives in
``content/<topic_id>.html`` (see ``help_render`` for the authoring format).
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class HelpCategory(Enum):
    """Categories for help topics"""

    GETTING_STARTED = "getting_started"
    CONNECTION_GUIDES = "connection_guides"
    ALERTS = "alerts"
    TEMPLATES = "templates"
    SPORE_STUDIO = "spore_studio"
    CHATBOT = "chatbot"
    CONNECTORS = "connectors"
    INTEGRATIONS = "integrations"
    SETTINGS = "settings"
    TROUBLESHOOTING = "troubleshooting"


@dataclass
class HelpTopic:
    """Single help topic/article. The page body is loaded from content/<id>.html."""

    id: str
    title: str
    category: HelpCategory
    summary: str
    keywords: List[str] = field(default_factory=list)
    related_topics: List[str] = field(default_factory=list)
    video_url: Optional[str] = None
    ui_context: Optional[str] = None  # Which UI element this relates to

    @property
    def content(self) -> str:
        """Raw HTML body of the topic."""
        from .help_render import load_raw_html

        return load_raw_html(self.id)

    @property
    def plain_text(self) -> str:
        """Body text with markup removed (search and reading time)."""
        from .help_render import topic_plain_text

        return topic_plain_text(self.id)


# Help Topics Database
HELP_TOPICS: Dict[str, HelpTopic] = {
    # =========================================
    # Getting Started
    # =========================================
    'getting_started_intro': HelpTopic(
        id='getting_started_intro',
        title='Welcome to Mycelian',
        category=HelpCategory.GETTING_STARTED,
        summary='Learn the basics of Mycelian streaming toolkit',
        keywords=['start', 'begin', 'intro', 'overview', 'basics'],
        related_topics=['twitch_setup', 'first_alert_setup', 'alerts_overview', 'templates_intro', 'notifications'],
    ),
    'first_alert_setup': HelpTopic(
        id='first_alert_setup',
        title='Setting Up Your First Alert',
        category=HelpCategory.GETTING_STARTED,
        summary='Step-by-step guide to creating your first stream alert',
        keywords=['first', 'setup', 'beginner', 'start', 'create', 'alert', 'follow', 'test alert'],
        related_topics=['alerts_overview', 'twitch_setup', 'obs_setup'],
    ),
    'obs_setup': HelpTopic(
        id='obs_setup',
        title='Setting Up Browser Sources in OBS',
        category=HelpCategory.GETTING_STARTED,
        summary='How to add Mycelian browser sources to your OBS stream',
        keywords=['obs', 'browser source', 'overlay', 'stream', 'setup', 'dock', 'activity feed'],
        related_topics=['getting_started_intro', 'templates_intro', 'obs_websocket'],
        ui_context='templates',
    ),
    # =========================================
    # Connection Guides
    # =========================================
    'connection_guides_overview': HelpTopic(
        id='connection_guides_overview',
        title='Connection Guides',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Step-by-step setup for every service Mycelian connects to',
        keywords=['connect', 'setup', 'services', 'integrations', 'accounts', 'guide', 'link'],
        related_topics=['twitch_setup', 'obs_websocket', 'guide_spotify', 'guide_psn', 'status_footer'],
    ),
    'twitch_setup': HelpTopic(
        id='twitch_setup',
        title='Connect Twitch',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Create a Twitch app, then connect with Client ID and Client Secret',
        keywords=['twitch', 'connect', 'oauth', 'authentication', 'api', 'client id', 'client secret', 'redirect'],
        related_topics=['connection_guides_overview', 'integrations_twitch', 'alerts_overview', 'first_alert_setup', 'status_footer', 'troubleshooting_connections'],
        ui_context='settings.twitch',
    ),
    'obs_websocket': HelpTopic(
        id='obs_websocket',
        title='Connect OBS (WebSocket)',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Connect Mycelian to OBS so it can refresh its own browser sources',
        keywords=['obs', 'websocket', 'connection', 'port', 'password', '4455', 'stream health', 'dock', 'docks', 'dropped frames', 'bitrate'],
        related_topics=['connection_guides_overview', 'obs_setup', 'templates_intro', 'status_footer'],
        ui_context='settings',
    ),
    'guide_spotify': HelpTopic(
        id='guide_spotify',
        title='Connect Spotify',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Create a Spotify app and sign in so overlays and chat can show what is playing',
        keywords=['spotify', 'music', 'now playing', 'client id', 'client secret', 'redirect', 'developer dashboard'],
        related_topics=['connection_guides_overview', 'integrations_spotify', 'status_footer'],
    ),
    'guide_psn': HelpTopic(
        id='guide_psn',
        title='Connect PlayStation Network',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Sign in to PSN with an NPSSO token for trophy overlays and game info',
        keywords=['psn', 'playstation', 'npsso', 'trophies', 'sony', 'sign in'],
        related_topics=['connection_guides_overview', 'integrations_psn', 'status_footer'],
    ),
    'guide_steam': HelpTopic(
        id='guide_steam',
        title='Connect Steam',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Add a Steam Web API key and your profile for achievement overlays and game info',
        keywords=['steam', 'valve', 'api key', 'achievements', 'steamid', 'profile', 'pc gaming'],
        related_topics=['connection_guides_overview', 'integrations_steam', 'status_footer'],
    ),
    'guide_youtube': HelpTopic(
        id='guide_youtube',
        title='Connect YouTube',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Set up YouTube access for channel data and live chat',
        keywords=['bot account', 'youtube bot', 'youtube', 'google', 'api key', 'oauth', 'channel', 'live chat'],
        related_topics=['connection_guides_overview', 'integrations_youtube', 'status_footer'],
    ),
    'guide_discord': HelpTopic(
        id='guide_discord',
        title='Connect Discord',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Create a Discord bot, paste its token, and invite it to your server',
        keywords=['discord', 'bot', 'token', 'server', 'go live', 'announcements'],
        related_topics=['connection_guides_overview', 'integrations_discord', 'status_footer'],
    ),
    'guide_streamlabs': HelpTopic(
        id='guide_streamlabs',
        title='Connect Streamlabs',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Link Streamlabs so tips and donations trigger alerts',
        keywords=['streamlabs', 'donations', 'tips', 'socket token', 'api'],
        related_topics=['connection_guides_overview', 'integrations_streamlabs', 'status_footer'],
    ),
    'guide_streamelements': HelpTopic(
        id='guide_streamelements',
        title='Connect StreamElements',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Link StreamElements so tips trigger alerts',
        keywords=['streamelements', 'donations', 'tips', 'jwt', 'token'],
        related_topics=['connection_guides_overview', 'integrations_streamelements', 'status_footer'],
    ),
    'guide_streamdeck': HelpTopic(
        id='guide_streamdeck',
        title='Connect Stream Deck',
        category=HelpCategory.CONNECTION_GUIDES,
        summary='Install the Mycelian Stream Deck plugin and control Mycelian from your deck',
        keywords=['stream deck', 'elgato', 'plugin', 'buttons', 'actions'],
        related_topics=['connection_guides_overview', 'spore_studio_streamdeck', 'source_controls'],
    ),
    # =========================================
    # Alerts
    # =========================================
    'alerts_overview': HelpTopic(
        id='alerts_overview',
        title='Alert System Overview',
        category=HelpCategory.ALERTS,
        summary='Understanding how alerts work in Mycelian',
        keywords=['alerts', 'notifications', 'follow', 'sub', 'bits', 'raid'],
        related_topics=['first_alert_setup', 'alert_configuration', 'alert_media', 'alert_testing'],
    ),
    'alert_configuration': HelpTopic(
        id='alert_configuration',
        title='Configuring Alert Settings',
        category=HelpCategory.ALERTS,
        summary='How to set up and customize individual alerts',
        keywords=['alert', 'configuration', 'setup', 'settings', 'range', 'tier'],
        related_topics=['alerts_overview', 'alert_media'],
    ),
    'alert_media': HelpTopic(
        id='alert_media',
        title='Alert Media Configuration',
        category=HelpCategory.ALERTS,
        summary='Setting up GIFs, audio, and randomization for alerts',
        keywords=['gif', 'audio', 'sound', 'media', 'randomization', 'animation'],
        related_topics=['alerts_overview', 'alert_configuration'],
    ),
    'activity_feed': HelpTopic(
        id='activity_feed',
        title='Activity Feed',
        category=HelpCategory.ALERTS,
        summary='Watch events live, pause, skip or replay alerts, and use the feed as an OBS dock',
        keywords=['activity feed', 'feed', 'replay', 'skip', 'pause', 'mute', 'up next', 'now playing',
                  'queue', 'history', 'by person', 'dock', 'layout', 'ticker', 'cards',
                  'multi-month', 'gift months', 'prepaid sub'],
        related_topics=['alert_testing', 'alerts_overview', 'obs_setup', 'settings_overview', 'troubleshooting_alerts'],
        ui_context='activity_feed',
    ),
    'alert_testing': HelpTopic(
        id='alert_testing',
        title='Testing Your Alerts',
        category=HelpCategory.ALERTS,
        summary='How to test alerts before going live',
        keywords=['test', 'testing', 'preview', 'verify', 'check', 'debug', 'replay'],
        related_topics=['alerts_overview', 'alert_configuration', 'activity_feed'],
    ),
    # =========================================
    # Chatbot
    # =========================================
    'chatbot_commands': HelpTopic(
        id='chatbot_commands',
        title='Creating Chat Commands',
        category=HelpCategory.CHATBOT,
        summary='How to create and manage custom chat commands',
        keywords=['commands', 'chat', 'bot', 'custom', 'response', 'reply', 'variables', 'alias', 'aliases', 'counter', 'cooldown', 'permission', 'inputs', 'lookup', 'followage', 'uptime', 'shoutout', 'twitch api'],
        related_topics=['chatbot_events', 'chatbot_quotes', 'chatbot_greetings', 'chatbot_giveaways', 'chatbot_polls', 'chatbot_variables'],
    ),
    'chatbot_events': HelpTopic(
        id='chatbot_events',
        title='Chatbot Events and Automation',
        category=HelpCategory.CHATBOT,
        summary='Automated chatbot responses for stream events',
        keywords=['events', 'automation', 'welcome', 'messages', 'responses', 'follow', 'raid', 'bits', 'subs', 'timer', 'interval', 'time of day', 'chat message'],
        related_topics=['chatbot_commands', 'chatbot_quotes', 'chatbot_variables', 'chatbot_greetings'],
    ),
    'chatbot_quotes': HelpTopic(
        id='chatbot_quotes',
        title='Managing Quotes and Highlights',
        category=HelpCategory.CHATBOT,
        summary='How to collect and manage memorable chat moments',
        keywords=['quotes', 'highlights', 'memorable', 'moments', 'save', '!quote', 'add_quote', 'author', 'cooldown', 'renumber', 'reply format'],
        related_topics=['chatbot_commands', 'chatbot_events'],
    ),
    'chatbot_greetings': HelpTopic(
        id='chatbot_greetings',
        title='Chatbot Greetings',
        category=HelpCategory.CHATBOT,
        summary='Automatically greet viewers on their first chat message',
        keywords=['greetings', 'welcome', 'hello', 'chat', 'viewers', 'automatic', 'personal greeting', 'first message', 'greet again', 'regulars'],
        related_topics=['chatbot_commands', 'chatbot_events', 'chatbot_variables'],
    ),
    'chatbot_giveaways': HelpTopic(
        id='chatbot_giveaways',
        title='Chatbot Giveaways',
        category=HelpCategory.CHATBOT,
        summary='Keyword-based giveaways, draws, and winner announcements',
        keywords=['giveaway', 'giveaways', 'contest', 'winner', 'raffle', 'chatbot', 'announcement', 'entrants', 'draw', 'keyword', 'blocked', 'overlay', 'confetti', 'spore studio'],
        related_topics=['chatbot_commands', 'chatbot_variables', 'integrations_twitch'],
    ),
    'chatbot_polls': HelpTopic(
        id='chatbot_polls',
        title='Chatbot Polls',
        category=HelpCategory.CHATBOT,
        summary='Overlay polls driven by #keywords in Twitch and YouTube chat',
        keywords=['poll', 'polls', 'vote', 'votes', 'keyword', 'chatbot', 'banner', 'options', 'timer', 'overlay', 'startpoll'],
        related_topics=['chatbot_giveaways', 'chatbot_commands', 'spore_studio_widgets'],
    ),
    'chatbot_predictions': HelpTopic(
        id='chatbot_predictions',
        title='Chatbot Predictions',
        category=HelpCategory.CHATBOT,
        summary='Twitch predictions with channel points, a live overlay and result announcements',
        keywords=['prediction', 'predictions', 'bet', 'channel points', 'outcome', 'payout', 'refund', 'chatbot', 'overlay'],
        related_topics=['chatbot_polls', 'chatbot_giveaways', 'spore_studio_widgets'],
    ),
    'chatbot_qa': HelpTopic(
        id='chatbot_qa',
        title='Chatbot Q&A',
        summary='Viewers ask with !ask; approve questions and show them on stream one at a time',
        category=HelpCategory.CHATBOT,
        keywords=['q&a', 'qa', 'questions', 'ask', '!ask', 'question queue', 'approve', 'chatbot', 'overlay'],
        related_topics=['chatbot_giveaways', 'chatbot_polls', 'spore_studio_widgets', 'spore_studio_dynamic_controls'],
    ),
    'chatbot_songs': HelpTopic(
        id='chatbot_songs',
        title='Song requests (Spotify)',
        category=HelpCategory.CHATBOT,
        summary='Viewers add songs to your Spotify queue with !sr and vote to skip with !skip.',
        keywords=['song requests', 'sr', 'spotify', 'music', 'queue', 'skip', 'premium'],
        related_topics=['guide_spotify', 'spore_studio_widgets', 'chatbot_commands'],
    ),
    'integrations_kick': HelpTopic(
        id='integrations_kick',
        title='Kick',
        category=HelpCategory.INTEGRATIONS,
        summary='Kick chat, subs, gifted subs and hosts in alerts, the feed, the chatbot and connectors.',
        keywords=['kick', 'kick.com', 'chat', 'subs', 'gifted subs', 'host', 'kicks', 'bot account'],
        related_topics=['connector_triggers', 'chatbot_commands'],
    ),
    'chatbot_queue': HelpTopic(
        id='chatbot_queue',
        title='Viewer queue',
        category=HelpCategory.CHATBOT,
        summary='A join list for viewer games: !join and !leave, pick the next viewers, show the queue on stream.',
        keywords=['queue', 'viewer queue', 'join list', '!join', '!leave', 'viewer games', 'next', 'dock'],
        related_topics=['chatbot_games', 'spore_studio_widgets', 'spore_studio_dynamic_controls'],
    ),
    'chatbot_moderation': HelpTopic(
        id='chatbot_moderation',
        title='Chat moderation filters',
        category=HelpCategory.CHATBOT,
        summary='Remove links, caps, spam and banned words from Twitch chat; time out or ban automatically.',
        keywords=['moderation', 'filters', 'links', 'permit', 'caps', 'spam', 'banned words', 'timeout', 'ban',
                  'delete message', 'automod'],
        related_topics=['connector_actions', 'chatbot_commands'],
    ),
    'chatbot_ads': HelpTopic(
        id='chatbot_ads',
        title='Ad manager',
        category=HelpCategory.CHATBOT,
        summary='Warn chat before Twitch ads, show a countdown on stream, and snooze or run ads.',
        keywords=['ads', 'ad break', 'commercial', 'snooze', 'countdown', 'midroll', 'ad manager', 'dock'],
        related_topics=['spore_studio_widgets', 'spore_studio_dynamic_controls', 'connector_triggers'],
    ),
    'chatbot_games': HelpTopic(
        id='chatbot_games',
        title='Chatbot Games',
        summary='Trivia, Marble race, Bits race and Plinko: chat mini-games with overlays and winners',
        category=HelpCategory.CHATBOT,
        keywords=['games', 'mini-games', 'minigames', 'trivia', 'quiz', 'marble race', 'marbles', 'bits race', 'bar race',
                  'plinko', '!drop', 'pegs', 'teams', '!join', 'chatbot', 'overlay'],
        related_topics=['chatbot_qa', 'chatbot_giveaways', 'spore_studio_widgets', 'spore_studio_dynamic_controls'],
    ),
    'chatbot_variables': HelpTopic(
        id='chatbot_variables',
        title='Chatbot Variables',
        category=HelpCategory.CHATBOT,
        summary='Placeholders for chatbot commands, events and messages',
        keywords=['variables', 'placeholders', 'dynamic', 'text', 'formatting', 'custom', 'custom variables', 'date format', 'time format', 'math', 'statistics', 'quotes'],
        related_topics=['chatbot_commands', 'chatbot_greetings', 'chatbot_events'],
    ),
    # =========================================
    # Connectors
    # =========================================
    'connectors_intro': HelpTopic(
        id='connectors_intro',
        title='Connector System Introduction',
        category=HelpCategory.CONNECTORS,
        summary='Automate stream reactions: when an event happens, check conditions, run actions',
        keywords=['connectors', 'automation', 'triggers', 'actions', 'workflow', 'export', 'import', 'share', 'history', 'test', 'folder', 'duplicate'],
        related_topics=['connector_triggers', 'connector_conditions', 'connector_actions', 'connector_examples'],
    ),
    'connector_triggers': HelpTopic(
        id='connector_triggers',
        title='Connector Triggers',
        category=HelpCategory.CONNECTORS,
        summary='Available trigger types and how to configure them',
        keywords=['triggers', 'events', 'twitch', 'chat', 'hotkey', 'obs', 'youtube', 'stream deck', 'webhook', 'timer', 'schedule', 'cooldown', 'kick', 'discord', 'heart rate', 'games tracker', 'trophy', 'achievement', 'template result', 'giveaway', 'viewer queue', 'q&a', 'mini-game', 'song request', 'poll', 'watch streak', 'creator goal', 'ad break', 'spotify', 'alert started', 'variable changed', 'speedrun', 'livesplit', 'gold split', 'personal best', 'retroachievements'],
        related_topics=['connectors_intro', 'connector_actions'],
    ),
    'connector_actions': HelpTopic(
        id='connector_actions',
        title='Connector Actions',
        category=HelpCategory.CONNECTORS,
        summary='Available actions and how to configure them',
        keywords=['actions', 'responses', 'automation', 'effects', 'controls', 'variables', 'placeholders', 'date format', 'if', 'else', 'random', 'wait until', 'global variable', 'counter', 'obs filter', 'screenshot', 'virtual camera', 'replay buffer', 'studio mode', 'alert controls', 'banner', 'giveaway', 'viewer queue', 'q&a', 'mini-game', 'song request', 'run ad', 'chat mode', 'slow mode', 'vip', 'mod', 'run another connector', 'volume', 'key press', 'lights', 'hue', 'govee', 'wled', 'vtube studio', 'throw item'],
        related_topics=['connectors_intro', 'connector_triggers', 'game_hooks', 'obs_websocket'],
    ),
    'connector_conditions': HelpTopic(
        id='connector_conditions',
        title='Connector Conditions',
        category=HelpCategory.CONNECTORS,
        summary='Add conditional logic to your connector workflows',
        keywords=['conditions', 'logic', 'filter', 'if', 'when', 'compare', 'and', 'or', 'regex', 'case'],
        related_topics=['connectors_intro', 'connector_triggers', 'connector_actions'],
    ),
    'connector_examples': HelpTopic(
        id='connector_examples',
        title='Connector Examples',
        category=HelpCategory.CONNECTORS,
        summary='Complete example connectors you can rebuild',
        keywords=['examples', 'templates', 'recipes', 'ideas', 'use cases', 'workflows'],
        related_topics=['connectors_intro', 'connector_triggers', 'connector_actions', 'connector_conditions'],
    ),
    # =========================================
    # Templates
    # =========================================
    'templates_intro': HelpTopic(
        id='templates_intro',
        title='Template System Overview',
        category=HelpCategory.TEMPLATES,
        summary='Understanding browser source templates and customization',
        keywords=['templates', 'browser sources', 'overlays', 'obs', 'customization', 'spore studio'],
        related_topics=['template_configuration', 'template_title', 'template_custom_css', 'template_websocket', 'source_controls', 'spore_studio_overview', 'spore_studio_counters', 'spore_studio_dynamic_controls'],
    ),
    'template_title': HelpTopic(
        id='template_title',
        title='Title Overlay (Stream Category)',
        category=HelpCategory.TEMPLATES,
        summary='Sizing the Title browser source and keeping the category up to date',
        keywords=['title', 'category', 'game', 'stream title', 'font scaling', 'auto fit', 'browser source size', 'eventsub', 'obs sizing'],
        related_topics=['templates_intro', 'template_configuration', 'source_controls', 'obs_setup'],
    ),
    'template_configuration': HelpTopic(
        id='template_configuration',
        title='Configuring Template Settings',
        category=HelpCategory.TEMPLATES,
        summary='Edit template settings in the Source Settings tab',
        keywords=['share', 'import', 'export', 'bundle', '.mycelian', 'configuration', 'settings', 'customization', 'json', 'css', 'spore studio', 'source settings', 'preview', 'search settings', 'changed only', 'sample events', 'revert', 'discard'],
        related_topics=['templates_intro', 'source_controls', 'color_picker', 'template_custom_css', 'spore_studio_design', 'spore_studio_dynamic_controls'],
    ),
    'color_picker': HelpTopic(
        id='color_picker',
        title='Color Picker',
        category=HelpCategory.TEMPLATES,
        summary='Pick solid colors, transparency and gradients in Source Settings, the Theme tab and Spore Studio',
        keywords=['color', 'colour', 'color picker', 'colour picker', 'swatch', 'transparent', 'transparency', 'opacity', 'alpha', 'gradient', 'eyedropper', 'hex', 'rgba', 'theme', 'spore studio', 'source settings'],
        related_topics=['template_configuration', 'settings_overview', 'spore_studio_design', 'spore_studio_widgets'],
    ),
    'template_custom_css': HelpTopic(
        id='template_custom_css',
        title='Custom CSS for Templates',
        category=HelpCategory.TEMPLATES,
        summary='Restyle overlays with CSS in the OBS browser source',
        keywords=['css', 'styling', 'custom', 'design', 'colors', 'fonts', 'animation', 'obs', 'selectors'],
        related_topics=['templates_intro', 'template_configuration', 'obs_setup'],
    ),
    'template_websocket': HelpTopic(
        id='template_websocket',
        title='WebSocket Events',
        category=HelpCategory.TEMPLATES,
        summary='Socket.IO events overlays send and receive',
        keywords=['websocket', 'events', 'real-time', 'socket', 'javascript', 'api', 'spore studio', 'socket.io'],
        related_topics=['templates_intro', 'template_configuration', 'source_controls', 'spore_studio_bindings'],
    ),
    'source_controls': HelpTopic(
        id='source_controls',
        title='Real-time Source Controls',
        category=HelpCategory.TEMPLATES,
        summary='Control template elements in real-time during streams',
        keywords=['controls', 'real-time', 'live', 'stream', 'interactive', 'dynamic controls', 'spore studio', 'obs dock', 'dock', 'custom browser dock', 'dock link'],
        related_topics=['templates_intro', 'template_configuration', 'spore_studio_dynamic_controls', 'spore_studio_overview', 'obs_setup'],
    ),
    # =========================================
    # Spore Studio
    # =========================================
    'spore_studio_overview': HelpTopic(
        id='spore_studio_overview',
        title='Spore Studio Overview',
        category=HelpCategory.SPORE_STUDIO,
        summary='The visual overlay editor: home screen, editor layout, guides that build with you, your first overlay, ⌘K search, shortcuts, tour and saving',
        keywords=['spore studio', 'visual editor', 'template editor', 'overlay designer', 'canvas', 'blocks', 'browser source', 'counter', 'stream deck', 'home screen', 'starter', 'new template', 'duplicate template', 'delete template', 'command palette', 'ctrl+k', 'cmd+k', 'keyboard shortcuts', 'tour', 'walkthrough', 'how do i', 'how to', 'guide', 'step by step', 'floating toolbar', 'rail', 'inspector', 'design', 'behavior', 'motion', 'preview', 'save', 'template settings', 'scenes', 'zoom', 'snap', 'hand tool', 'rules', 'recipes', 'new rule', 'rule recipes'],
        related_topics=['spore_studio_design', 'spore_studio_widgets', 'spore_studio_bindings', 'spore_studio_data_feed', 'spore_studio_containers', 'spore_studio_examples', 'spore_studio_advanced', 'templates_intro', 'template_configuration', 'obs_setup'],
        ui_context='spore_studio',
    ),
    'spore_studio_containers': HelpTopic(
        id='spore_studio_containers',
        title='Scenes',
        category=HelpCategory.SPORE_STUDIO,
        summary='Put several templates on one OBS browser source and let boxes make room for each other',
        keywords=['scene', 'scenes', 'overlay container', 'container', 'combine templates', 'browser source', 'layout', 'shared space', 'fits its content', 'fills leftover space', 'pretend content', 'gap', 'mute', 'spore studio'],
        related_topics=['spore_studio_overview', 'spore_studio_advanced', 'templates_intro', 'obs_setup'],
        ui_context='spore_studio',
    ),
    'spore_studio_design': HelpTopic(
        id='spore_studio_design',
        title='Designing Templates in Spore Studio',
        category=HelpCategory.SPORE_STUDIO,
        summary='Add blocks, place them on the canvas, use containers and Layers, and set up the Design tab',
        keywords=['spore studio', 'add panel', 'blocks', 'recently used', 'search blocks', 'canvas', 'select', 'select block underneath', 'ghost', 'starts hidden', 'resize', 'handles', 'snap', 'guides', 'alt', 'nudge', 'zoom', 'pan', 'hand tool', 'outlines', 'floating toolbar', 'container', 'move to canvas', 'placement', 'arrange', 'side by side', 'top to bottom', 'line up', 'box fits its content', 'long names', 'max width', 'layers', 'z-order', 'bring forward', 'send backward', 'bring to front', 'send to back', 'hide in editor', 'lock', 'rename', 'layer group', 'category', 'design tab', 'content', 'style', 'position', 'visibility', 'element info', 'source settings', 'expose', 'font', 'color', 'gradient', 'transformations', 'media', 'assets', 'upload'],
        related_topics=['spore_studio_overview', 'spore_studio_bindings', 'spore_studio_widgets', 'spore_studio_data_feed', 'spore_studio_counters', 'spore_studio_data_sources', 'spore_studio_containers', 'color_picker', 'template_configuration', 'source_controls'],
    ),
    'spore_studio_widgets': HelpTopic(
        id='spore_studio_widgets',
        title='Blocks Reference',
        category=HelpCategory.SPORE_STUDIO,
        summary='Every block in the Add panel, grouped as the panel groups them: what it does, its Content settings, the rule it starts with, its recipes and actions',
        keywords=['instant replay', 'replay buffer', 'emote rain', 'emotes', 'subathon', 'subathon timer', 'shoutout', 'raid shoutout', 'q&a card', 'questions', 'trivia', 'marble race', 'bits race', 'plinko', 'mini-games', 'live chart', 'chart', 'graph', 'cam frame', 'webcam frame', 'camera border', 'leaderboard', 'top cheerers', 'credits', 'end credits', 'train meter', 'hype train', 'sub train', 'follow train', 'widget', 'blocks', 'list', 'wheel', 'qr', 'embed', 'now playing', 'stat card', 'poll', 'progress bar', 'ring', 'vertical bar', 'confetti', 'highlight', 'spore studio', 'add panel', 'starting rule', 'recipes', 'rules', 'start from a recipe', 'actions', 'burst confetti', 'game panel', 'data display', 'layer group', 'archipelago', 'archipelago console', 'multiworld', 'hype cup', 'tip jar', 'cup', 'marbles'],
        related_topics=['spore_studio_design', 'spore_studio_examples', 'spore_studio_counters', 'spore_studio_data_feed', 'spore_studio_data_sources', 'spore_studio_bindings', 'spore_studio_advanced_js'],
    ),
    'spore_studio_bindings': HelpTopic(
        id='spore_studio_bindings',
        title='Behavior: Rules & Motion',
        category=HelpCategory.SPORE_STUDIO,
        summary='Rules make a block react to stream events and Stream Deck keys: the Rules list, recipes, the rule window, every action, testing in Preview, the Motion tab and Starts hidden',
        keywords=['rules', 'rule', 'behavior', 'bindings', 'motion', 'motion tab', 'recipe', 'recipes', 'new rule', 'start from a recipe', 'rule window', 'start after', 'wait before acting', 'what happens', 'send to preview', 'test event', 'toggle visibility', 'show for a few seconds', 'live data', 'switched off', 'react when', 'alert rules updated', 'events', 'actions', 'filters', 'show for', 'play an animation', 'burst confetti', 'change a counter', 'set the text', 'easing', 'entrance', 'exit', 'animation', 'bounce', 'typewriter', 'flip', 'spring', 'blur', 'then play', 'pulse', 'starts hidden', 'visibility', 'stream deck key', 'test buttons', 'next_alert', 'instant_alert', 'twitch api', 'counter_adjust', 'websocket'],
        related_topics=['spore_studio_data_feed', 'spore_studio_counters', 'spore_studio_streamdeck', 'spore_studio_design', 'spore_studio_advanced', 'spore_studio_advanced_js', 'spore_studio_examples', 'template_websocket', 'connector_examples'],
    ),
    'spore_studio_advanced': HelpTopic(
        id='spore_studio_advanced',
        title='Template Settings, Preview & Legacy Templates',
        category=HelpCategory.SPORE_STUDIO,
        summary='Canvas size, how long it stays on screen, alert timing, transformations, sharing, live preview and legacy templates',
        keywords=['template settings', 'canvas size', 'duration', 'how long it stays on screen', 'when an alert is already playing', 'wait its turn', 'play right away', 'queue', 'instant', 'channel point', 'transformations', 'share', 'export', 'duplicate', 'overlay address', 'preview', 'mocks', 'mock', 'legacy', 'advanced js', 'stream deck'],
        related_topics=['spore_studio_advanced_js', 'spore_studio_bindings', 'spore_studio_streamdeck', 'spore_studio_examples', 'template_websocket', 'alerts_overview'],
    ),
    'spore_studio_advanced_js': HelpTopic(
        id='spore_studio_advanced_js',
        title='Advanced JS Reference',
        category=HelpCategory.SPORE_STUDIO,
        summary='How custom JavaScript is saved, which helpers you can call, and how to hook into live events',
        keywords=['advanced js', 'custom code', 'sporeShow', 'sporeCounterAdjust', 'alert_complete', 'user-begin', 'pop out', 'ctrl+s', 'custom javascript', 'spore studio'],
        related_topics=['spore_studio_advanced', 'spore_studio_bindings', 'spore_studio_widgets', 'spore_studio_counters', 'template_websocket', 'alerts_overview'],
    ),
    'spore_studio_examples': HelpTopic(
        id='spore_studio_examples',
        title='Spore Studio Recipes',
        category=HelpCategory.SPORE_STUDIO,
        summary='Step-by-step builds in the editor: follow alert with confetti, sub goal bar, giveaway, poll, starting soon countdown',
        keywords=['examples', 'recipes', 'tutorial', 'follow alert', 'bit counter', 'sub counter', 'walkthrough', 'spore studio', 'starting soon', 'be right back', 'brb', 'ending', 'scene kit', 'countdown', 'obs scene', 'giveaway', 'poll', 'sub goal', 'progress bar', 'confetti', 'rules', 'save rule'],
        related_topics=['spore_studio_overview', 'spore_studio_bindings', 'spore_studio_counters', 'spore_studio_dynamic_controls', 'first_alert_setup', 'source_controls', 'chatbot_giveaways', 'chatbot_polls'],
    ),
    'spore_studio_counters': HelpTopic(
        id='spore_studio_counters',
        title='Counters in Spore Studio',
        category=HelpCategory.SPORE_STUDIO,
        summary='Counter blocks: rules and recipes that change them, goals, remembering the value, value animation, progress bars, image ranges, and changing a counter from other blocks or Stream Deck keys',
        keywords=['counter', 'counters', 'bit counter', 'sub counter', 'increment', 'persist', 'remember the value', 'change a counter', 'counter rules', 'counter_adjust', 'tick_up', 'progressive goals', 'goal reached', 'progress bar', 'recipes', 'add up bits', 'count subs', 'amount', 'live data', 'spore studio'],
        related_topics=['spore_studio_design', 'spore_studio_data_sources', 'spore_studio_bindings', 'spore_studio_data_feed', 'spore_studio_streamdeck', 'spore_studio_examples'],
    ),
    'spore_studio_data_feed': HelpTopic(
        id='spore_studio_data_feed',
        title='Rules in Depth: Source, Filter & Value',
        category=HelpCategory.SPORE_STUDIO,
        summary='How a rule starts, which events count and what number or text it makes: Source tabs (events, live values, other templates, Stream Deck keys, Twitch API), checks and limits, formulas and text formats, the test panel, ⚠ messages and template outputs',
        keywords=['live data', 'feed', 'data feed', 'feed editor', 'rules in depth', 'rule window', 'source', 'react when', 'a live value', 'another template', 'stream deck key', 'twitch api', 'checks', 'add a check', 'alert kinds', 'sub tier', 'cooldown', 'functions', 'text formats', '{nothing}', 'what happens', 'problems', 'rule saved with problems', 'filter', 'formula', 'only if', 'recipe', 'test event', 'send to preview', 'add time', 'gift subs add time', 'template output', 'template outputs', 'roulette result', 'wheel result', 'formatting', 'plural', 'giveaway_sync', 'replace all rows', 'feed upgrade', 'spore studio'],
        related_topics=['spore_studio_bindings', 'spore_studio_data_sources', 'spore_studio_counters', 'spore_studio_streamdeck', 'spore_studio_widgets'],
        ui_context='spore_studio',
    ),
    'spore_studio_data_sources': HelpTopic(
        id='spore_studio_data_sources',
        title='Data Sources & Data Displays',
        category=HelpCategory.SPORE_STUDIO,
        summary="Live values a rule can read or use as a counter amount: alert values, chat, this stream's totals, Source Settings, the Database and Twitch API answers",
        keywords=['data source', 'data display', 'live value', 'a total from this stream', 'a source settings value', 'a value saved in the database', 'part of a twitch api answer', 'adjust counter', 're-read on events', 'stats.total_bits', 'alert.amt_cheered', 'spore studio'],
        related_topics=['spore_studio_data_feed', 'spore_studio_counters', 'spore_studio_bindings', 'spore_studio_dynamic_controls', 'spore_studio_design', 'template_configuration'],
    ),
    'spore_studio_streamdeck': HelpTopic(
        id='spore_studio_streamdeck',
        title='Stream Deck Keys in Spore Studio',
        category=HelpCategory.SPORE_STUDIO,
        summary='Add Stream Deck keys in Template settings, make blocks react to them with rules, and map physical buttons',
        keywords=['stream deck', 'streamdeck', 'add stream deck key', 'stream deck key', 'key id', 'rule source', 'action id', 'default_data', 'sample data', 'technical names', 'actionName', 'template action', 'event name', 'spore studio'],
        related_topics=['spore_studio_bindings', 'spore_studio_data_feed', 'spore_studio_advanced', 'spore_studio_dynamic_controls', 'spore_studio_examples', 'guide_streamdeck'],
    ),
    'spore_studio_dynamic_controls': HelpTopic(
        id='spore_studio_dynamic_controls',
        title='Source Controls for a Template',
        category=HelpCategory.SPORE_STUDIO,
        summary="Add buttons, counters, timers and sliders in the Template settings sheet that show in Mycelian's Source Controls tab",
        keywords=['dynamic controls', 'source controls tab', 'dynamic_controls', 'template settings', 'pause alerts', 'counter control', 'timer control', 'show or hide', 'slider', 'obs dock', 'button', 'toggle', 'spore studio'],
        related_topics=['source_controls', 'spore_studio_examples', 'spore_studio_design', 'spore_studio_counters', 'spore_studio_streamdeck', 'template_configuration'],
    ),
    # =========================================
    # Integrations
    # =========================================
    'integrations_twitch': HelpTopic(
        id='integrations_twitch',
        title='Twitch Integration',
        category=HelpCategory.INTEGRATIONS,
        summary='Events and options after your Twitch account is connected',
        keywords=['twitch', 'integration', 'oauth', 'events', 'alerts', 'shoutout'],
        related_topics=['twitch_setup', 'getting_started_intro', 'alerts_overview', 'connector_triggers', 'status_footer'],
    ),
    # =========================================
    # Settings
    # =========================================
    'settings_overview': HelpTopic(
        id='settings_overview',
        title='Application Settings Overview',
        category=HelpCategory.SETTINGS,
        summary='Understanding and configuring Mycelian settings',
        keywords=['hotkeys', 'shortcuts', 'tray menu', 'settings', 'configuration', 'preferences', 'setup', 'about', 'theme', 'database', 'backup'],
        related_topics=['integrations_twitch', 'getting_started_intro', 'game_hooks', 'database', 'status_footer', 'notifications', 'color_picker'],
    ),
    'settings_statistics': HelpTopic(
        id='settings_statistics',
        title='Statistics',
        category=HelpCategory.SETTINGS,
        summary='Streams, categories, community, emotes, clips, leaderboards and a shareable highlights image, in a layout you can change',
        keywords=['statistics', 'stats', 'analytics', 'leaderboard', 'highlights', 'export', 'chart', 'viewer', 'top chatters',
                  'emotes', '7tv', 'bttv', 'ffz', 'clips', 'category', 'regulars', 'followers', 'layout', 'cards', 'name change'],
        related_topics=['settings_overview', 'status_footer', 'chatbot_giveaways', 'chatbot_polls'],
        ui_context='settings.statistics',
    ),
    'status_footer': HelpTopic(
        id='status_footer',
        title='Status Footer',
        category=HelpCategory.SETTINGS,
        summary='What the colored badges and icon rings on the bottom status bar mean',
        keywords=['status', 'footer', 'badge', 'color', 'minimal', 'ring', 'connected', 'disconnected'],
        related_topics=['settings_overview', 'integrations_twitch', 'obs_websocket', 'notifications'],
        ui_context='settings.status_footer',
    ),
    'notifications': HelpTopic(
        id='notifications',
        title='Notifications',
        category=HelpCategory.SETTINGS,
        summary='Pop-ups, the notification centre, and choosing what you see and how it looks',
        keywords=['notification', 'notifications', 'pop-up', 'popup', 'toast', 'bell', 'notification centre', 'notification center',
                  'mute', 'silence', 'desktop', 'dock', 'repeat', 'error', 'warning'],
        related_topics=['settings_overview', 'status_footer', 'troubleshooting_connections', 'source_controls', 'obs_setup'],
        ui_context='settings.notifications',
    ),
    'database': HelpTopic(
        id='database',
        title='Database and Database Explorer',
        category=HelpCategory.SETTINGS,
        summary='Where Mycelian keeps your data, switching to Firebase or MongoDB, moving your data, and editing items in the Database Explorer',
        keywords=['database', 'sqlite', 'local file', 'mycelian.db', 'firebase', 'mongodb', 'mongo', 'migrate', 'move my data',
                  'explorer', 'json', 'backup', 'service account', 'connection string', 'timeout', 'retry', "can't connect"],
        related_topics=['settings_overview', 'notifications', 'troubleshooting_connections', 'game_hooks'],
        ui_context='settings.database',
    ),
    'game_hooks': HelpTopic(
        id='game_hooks',
        title='Game Hooks (live game data)',
        category=HelpCategory.SETTINGS,
        summary='Read party and battle stats from supported games, optional crowd-control writes, and browser overlays.',
        keywords=['ff7', 'factorio', 'memory', 'overlay', 'battle', 'gil', 'crowd control', 'connectors', 'game hooks', 'install mod', 'mod'],
        related_topics=['settings_overview', 'connector_actions', 'templates_intro', 'database'],
    ),
    'go_live': HelpTopic(
        id='go_live',
        title='Go Live checklist',
        category=HelpCategory.GETTING_STARTED,
        summary='Check your services, overlays, microphone and title before you stream.',
        keywords=['go live', 'checklist', 'before stream', 'ready', 'title', 'category', 'microphone', 'muted', 'rocket'],
        related_topics=['stream_profiles', 'obs_websocket', 'integrations_twitch', 'soundboard'],
    ),
    'stream_profiles': HelpTopic(
        id='stream_profiles',
        title='Stream profiles and title presets',
        category=HelpCategory.SETTINGS,
        summary='Turn connectors, commands and alerts on and off together, and set your title and category in one click.',
        keywords=['stream profile', 'profile', 'turn off alerts', 'mute alerts', 'stream preset', 'preset', 'title', 'category', 'game', 'tags', 'change title', 'change game'],
        related_topics=['go_live', 'integrations_twitch', 'phone_remote', 'connector_actions'],
    ),
    'stream_report': HelpTopic(
        id='stream_report',
        title='Stream report',
        category=HelpCategory.GETTING_STARTED,
        summary='How your stream went, compared with the last one, and all your past streams.',
        keywords=['stream report', 'recap', 'after stream', 'post-stream', 'past streams', 'regulars', 'first time chatters', 'clips', 'markers', 'summary'],
        related_topics=['raid_finder', 'settings_statistics', 'integrations_discord', 'connector_actions'],
    ),
    'raid_finder': HelpTopic(
        id='raid_finder',
        title='Raid finder',
        category=HelpCategory.GETTING_STARTED,
        summary='See which channels you follow are live, and raid one.',
        keywords=['raid', 'raid finder', 'who to raid', 'followed channels', 'end of stream', 'cancel raid'],
        related_topics=['stream_report', 'integrations_twitch', 'connector_actions'],
    ),
    'twitch_clips': HelpTopic(
        id='twitch_clips',
        title='Clips',
        category=HelpCategory.GETTING_STARTED,
        summary='Watch, sort and save the Twitch clips of your channel.',
        keywords=['clips', 'clip', 'watch clips', 'video player', 'full screen', 'favorites', 'download clip', 'save video', 'mp4', 'shuffle', 'highlights'],
        related_topics=['twitch_setup', 'settings_statistics', 'stream_report'],
    ),
    'overlay_packs': HelpTopic(
        id='overlay_packs',
        title='Template packs and gallery',
        category=HelpCategory.SPORE_STUDIO,
        summary='Install ready-made overlays, browse what others made, and share your own.',
        keywords=['packs', 'overlay packs', 'template packs', 'gallery', 'template gallery', 'theme', 'themes', 'speedrun layout', 'subathon', 'import', 'share', '.mycelian', 'neon', 'forest',
                  'starting soon', 'undo look', 'contains code'],
        related_topics=['spore_studio_overview', 'spore_studio_advanced', 'alerts_overview'],
    ),
    'event_simulator': HelpTopic(
        id='event_simulator',
        title='Event simulator',
        category=HelpCategory.ALERTS,
        summary='Try your alerts and overlays with pretend raids, subs, bits, hype trains and chat.',
        keywords=['simulator', 'simulate', 'test events', 'test alerts', 'fake raid', 'pretend', 'gift bomb', 'hype train', 'script', 'try overlays'],
        related_topics=['alerts_overview', 'go_live', 'soundboard'],
    ),
    'soundboard': HelpTopic(
        id='soundboard',
        title='Soundboard',
        category=HelpCategory.ALERTS,
        summary='Play your own sounds on stream from the app, a hotkey, your phone or a connector.',
        keywords=['soundboard', 'sound', 'sfx', 'sound effect', 'pad', 'play a sound', 'mp3', 'stop all', 'audio'],
        related_topics=['alerts_overview', 'connector_actions', 'phone_remote', 'go_live', 'troubleshooting_audio'],
    ),
    'bingo': HelpTopic(
        id='bingo',
        title='Stream bingo',
        category=HelpCategory.GETTING_STARTED,
        summary='One bingo board on stream that chat plays together, with squares that can tick themselves.',
        keywords=['bingo', 'stream bingo', 'board', 'squares', 'card', '!bingo', 'chat game', 'viewers play'],
        related_topics=['chatbot_games', 'spore_studio_widgets', 'connector_actions', 'connector_triggers'],
    ),
    'phone_remote': HelpTopic(
        id='phone_remote',
        title='Phone remote',
        category=HelpCategory.SETTINGS,
        summary='Control alerts, instant replay, Spotify and Stream Deck connectors from your phone (PIN protected).',
        keywords=['phone', 'remote', 'mobile', 'tablet', 'pin', 'qr code', 'wifi', 'lan'],
        related_topics=['settings_overview', 'guide_streamdeck', 'source_controls'],
    ),
    'now_playing': HelpTopic(
        id='now_playing',
        title='Now playing from any player',
        category=HelpCategory.SETTINGS,
        summary='Show the song from Spotify, or from any other player or browser on this computer.',
        keywords=['now playing', 'music', 'song', 'youtube music', 'apple music', 'tidal', 'vlc', 'browser', 'media controls', 'mpris', 'album art', 'without spotify'],
        related_topics=['guide_spotify', 'spore_studio_widgets', 'connector_triggers'],
    ),
    'heart_rate': HelpTopic(
        id='heart_rate',
        title='Heart rate (Pulsoid, HypeRate)',
        category=HelpCategory.SETTINGS,
        summary='Show your live BPM on stream, use it in chat and react to it with connectors.',
        keywords=['heart rate', 'bpm', 'pulsoid', 'hyperate', 'pulse', 'watch', 'chest strap'],
        related_topics=['spore_studio_data_feed', 'connector_triggers', 'chatbot_variables'],
    ),
    'vtube_studio': HelpTopic(
        id='vtube_studio',
        title='VTube Studio',
        category=HelpCategory.SETTINGS,
        summary='Press hotkeys, switch expressions and throw items at your model from connectors.',
        keywords=['vtube studio', 'vtuber', 'live2d', 'model', 'avatar', 'hotkey', 'expression', 'throw', 'items', 'plugin', 'allow'],
        related_topics=['connector_actions', 'connectors_intro', 'smart_lights'],
    ),
    'smart_lights': HelpTopic(
        id='smart_lights',
        title='Smart lights (Hue, Govee, WLED)',
        category=HelpCategory.SETTINGS,
        summary='Color, flash and switch your lights from stream events, then put them back.',
        keywords=['smart lights', 'hue', 'philips', 'govee', 'wled', 'led', 'lamp', 'bridge', 'lan control', 'flash', 'color', 'colour'],
        related_topics=['connector_actions', 'connector_examples', 'vtube_studio'],
    ),
    'livesplit': HelpTopic(
        id='livesplit',
        title='LiveSplit (live speedruns)',
        category=HelpCategory.SETTINGS,
        summary='Show your splits and timer on stream, and react to splits, golds and records.',
        keywords=['livesplit', 'speedrun', 'splits', 'timer', 'personal best', 'pb', 'gold split', 'tcp server', '16834', 'reset', 'attempts'],
        related_topics=['games_tracker', 'spore_studio_widgets', 'connector_triggers'],
    ),
    'retroachievements': HelpTopic(
        id='retroachievements',
        title='RetroAchievements',
        category=HelpCategory.SETTINGS,
        summary='Follow your unlocks in classic games in the Games Tracker, overlays, chat and connectors.',
        keywords=['retroachievements', 'retro', 'emulator', 'retroarch', 'hardcore', 'softcore', 'mastered', 'web api key', 'achievements', 'snes', 'nes'],
        related_topics=['games_tracker', 'connector_triggers', 'settings_statistics'],
    ),
    'archipelago': HelpTopic(
        id='archipelago',
        title='Archipelago (multiworld console)',
        category=HelpCategory.SETTINGS,
        summary="Show your Archipelago room's console on stream: who found which item for whom, hints and goals.",
        keywords=['archipelago', 'multiworld', 'randomizer', 'rando', 'ap', 'item feed', 'text client', 'slot',
                  'room', 'archipelago.gg', 'hints', 'items', 'chat overlay', 'archipelago in chat',
                  'follow without joining', 'tracker'],
        related_topics=['spore_studio_widgets', 'spore_studio_data_feed', 'template_configuration', 'settings_overview'],
    ),
    'games_tracker': HelpTopic(
        id='games_tracker',
        title='Games Tracker (PSN, Steam, RetroAchievements)',
        category=HelpCategory.SETTINGS,
        summary='Every PlayStation, Steam and RetroAchievements game you have played, with trophy and achievement progress, cover art, '
                'per-game settings, export images, and events for Statistics, the chatbot and connectors.',
        keywords=['games tracker', 'trophies', 'achievements', 'platinum', 'npwr', 'np title id', 'game cache', 'cover art',
                  'library', 'steam', 'psn', 'playstation', 'export image', 'milestone', 'baseline', 'spreadsheet', 'xlsx',
                  'excel', 'export'],
        related_topics=['integrations_psn', 'integrations_steam', 'retroachievements', 'livesplit', 'settings_statistics', 'connector_triggers', 'game_hooks'],
    ),
    # =========================================
    # Troubleshooting
    # =========================================
    'troubleshooting_alerts': HelpTopic(
        id='troubleshooting_alerts',
        title='Troubleshooting Alerts',
        category=HelpCategory.TROUBLESHOOTING,
        summary='Common alert issues and solutions',
        keywords=['troubleshoot', 'fix', 'problem', 'not working', 'issue', 'error'],
        related_topics=['alerts_overview', 'alert_testing', 'troubleshooting_audio', 'obs_setup'],
    ),
    'troubleshooting_connections': HelpTopic(
        id='troubleshooting_connections',
        title='Connection and Integration Issues',
        category=HelpCategory.TROUBLESHOOTING,
        summary='Fixing connection problems with Twitch and other services',
        keywords=['connection', 'network', 'integration', 'websocket', 'api'],
        related_topics=['integrations_twitch', 'twitch_setup', 'obs_websocket', 'connection_guides_overview', 'status_footer', 'notifications'],
    ),
    'troubleshooting_audio': HelpTopic(
        id='troubleshooting_audio',
        title='Audio Troubleshooting',
        category=HelpCategory.TROUBLESHOOTING,
        summary='Fix common audio issues with alerts and browser sources',
        keywords=['audio', 'sound', 'volume', 'music', 'mute', 'quiet', 'loud', 'crackling'],
        related_topics=['alert_media', 'troubleshooting_alerts', 'obs_setup'],
    ),
    'troubleshooting_performance': HelpTopic(
        id='troubleshooting_performance',
        title='Performance Issues and Optimization',
        category=HelpCategory.TROUBLESHOOTING,
        summary='Fixing lag, high CPU usage, and performance problems',
        keywords=['performance', 'lag', 'cpu', 'memory', 'optimization', 'speed'],
        related_topics=['obs_setup', 'template_configuration'],
    ),
    # =========================================
    # Integrations
    # =========================================
    'integrations_spotify': HelpTopic(
        id='integrations_spotify',
        title='Spotify Integration',
        category=HelpCategory.INTEGRATIONS,
        summary='Display currently playing music on your stream',
        keywords=['spotify', 'music', 'now playing', 'song', 'audio', 'integration'],
        related_topics=['templates_intro', 'obs_setup', 'status_footer', 'guide_spotify'],
        ui_context='settings.spotify',
    ),
    'integrations_psn': HelpTopic(
        id='integrations_psn',
        title='PlayStation Network Integration',
        category=HelpCategory.INTEGRATIONS,
        summary='Display PSN trophies and gaming activity on stream',
        keywords=['psn', 'playstation', 'trophy', 'gaming', 'ps4', 'ps5'],
        related_topics=['alerts_overview', 'templates_intro', 'status_footer', 'guide_psn'],
        ui_context='settings.psn',
    ),
    'integrations_steam': HelpTopic(
        id='integrations_steam',
        title='Steam Integration',
        category=HelpCategory.INTEGRATIONS,
        summary='Show the Steam game you are playing and its achievements on stream',
        keywords=['steam', 'achievements', 'gaming', 'pc', 'overlay', 'steam level'],
        related_topics=['templates_intro', 'status_footer', 'guide_steam', 'spore_studio_advanced_js'],
        ui_context='settings.steam',
    ),
    'integrations_youtube': HelpTopic(
        id='integrations_youtube',
        title='YouTube Integration',
        category=HelpCategory.INTEGRATIONS,
        summary='Monitor uploads, connect live chat via Google OAuth, and map memberships/Super Chats to alerts',
        keywords=['youtube', 'videos', 'channel', 'google', 'uploads', 'content', 'playlist', 'filter', 'oauth', 'live chat', 'super chat', 'membership', 'donation', 'exclude', 'api key'],
        related_topics=['templates_intro', 'obs_setup', 'status_footer', 'guide_youtube'],
        ui_context='settings.youtube',
    ),
    'integrations_discord': HelpTopic(
        id='integrations_discord',
        title='Discord Integration',
        category=HelpCategory.INTEGRATIONS,
        summary='Connect your own Discord bot to send chatbot replies, connector actions, and go-live announcements',
        keywords=['discord', 'bot', 'token', 'go live', 'announcement', 'channel', 'server', 'guild'],
        related_topics=['integrations_twitch', 'integrations_youtube', 'connector_actions', 'status_footer', 'guide_discord'],
        ui_context='settings.discord',
    ),
    'integrations_streamlabs': HelpTopic(
        id='integrations_streamlabs',
        title='Streamlabs Donations',
        category=HelpCategory.INTEGRATIONS,
        summary='Show Streamlabs cash tips as Mycelian donation alerts',
        keywords=['streamlabs', 'donation', 'tip', 'oauth', 'client id'],
        related_topics=['alerts_overview', 'integrations_streamelements', 'status_footer', 'guide_streamlabs'],
        ui_context='settings.streamlabs',
    ),
    'integrations_streamelements': HelpTopic(
        id='integrations_streamelements',
        title='StreamElements Donations',
        category=HelpCategory.INTEGRATIONS,
        summary='Show StreamElements tips as Mycelian donation alerts',
        keywords=['streamelements', 'donation', 'tip', 'jwt'],
        related_topics=['alerts_overview', 'integrations_streamlabs', 'status_footer', 'guide_streamelements'],
        ui_context='settings.streamelements',
    ),
}
