Legacy Templates:
    [x] - Recreate the "memecalc" and "ttimers" in Spore Studio as a trial. Change them to a default "bitcounter" and "subcounter"

Twitch:
    [x] - Fix new sub filter logic. it appears all new subs are still not being played

Spore Studio:
    [x] - Add additional widgets to make creating custom templates easier (primarily fill gaps from current custom templates that can't easily be done in Spore Studio)
    [x] - Add more instructions to the integrated help system. Define each widget into a category, inside the category, it should break down what every property and setting the widget has, what they do, and how to configure them.
    [x] - Add a more detailed break-out of the Advanced JS tab to the help system. Explain more what can be done, how to hook in custom logic, and more.
    [x] - Add in an editor dialog for the Advanced JS text. This will be in addition to the small box already present in the right panel. This will be for users that have a lot of custom code. This dialog should appear like a simple IDE editor.
    [x] - Cleanup the "Source" field of the Text widget's "Counter Rules" panel. There are a lot of duplicates. Ex: there is a chatbot segment that has duplicate values. There are also missing fields from the Alerts payload that could be added.
    [x] - Add missing additional fields from the same Counter Rules panel. Ex: setting Alert Type for the source does not give a field to pick the alert type from. It appears only the "Subscriptions" segment has the proper additional fields.
    [x] - Make widget block categories collapsable so they can take up less UI space
    [x] - Add in an interactive walkthrough. This will basically be a brief walkthrough where the app will disable most of the UI, point to areas of importance and explain what they do, and the user clicks a next button to proceed through. This should be triggerable from a button next to the "RELOAD EDITOR" button.
    [x] - Unify how every block gets data. One Data feed category (source, filters, formatting, timing) for all widgets, plus dynamically discovered template outputs such as the roulette result. Widget-specific options stay in their own section. Codegen writes each widget's results into the template JSON outputs block.
    [x] - Split Counter and Data Display out of the Text widget (optional scroll). Migrate old text modes on the next save, and notify when a template still needs that save. Data feed filters and field lists follow the events that are turned on.
    [x] - Redesign the Data Feed panel: Source > Filter > Value > Action, several feeds and several actions per feed, formula-based values (e.g. {gift_qty} * 60 added as seconds), a full-size dialog with a test panel, and read-only flow cards in the properties panel. Convert every shipped template and auto-convert user templates at startup (with backups).
    [ ] - Data feed cards: show "Fired N times this session / last fired" (needs the overlay or preview to report feed runs back to the editor)
    [ ] - Template codegen: elements that use the same font file share one font alias (the last element's), so per-element Font family settings stop working (seen in giveaway: keyword, count, closed and winner heading)
    [x] - Persisted counters: sporeDbGet returns the whole reply when it has no data field, so saved counter docs pick up junk keys (path, request_id, data: null). The counts are right
    [ ] - List codegen still writes the old data-spore-list-source / -event / -alert-type attributes; remove them with the old list binder

Chat Template:
    [x] - Add ability to display new Twitch GIFs. Create enable/disable toggle and have it disabled by default (keep current behavior when off), and add setting to scale the size.
    [x] - Fix colorized usernames when a chatter does not have a specific global color picked out. It is currently making them all white.
    [x] - Fix stream streak event messages not being displayed
    [x] - Fix channel point icon so it displays the custom icon made by the user, and not the generic Twitch icon (unless no custom icon is set). Need to check the docs for where to get it.
    [x] - Add a "banners" feature. This should display announcement messages from Twitch, or any can be triggered via the Connectors system. For the connectors, it should be added as an action, with the ability to display a message, with live data formatting capabilities using variables, as well as duration options (including permanent). In the chatbot module, we should add in options to switch the output to a display a banner instead of a chat message for commands/events. We should also add in a toggle option to display the winner(s) from the giveaway as a banner. Lastly, add in some dynamic controls for setting a banner manually, and its duration. In the main settings, we should add a new segment called "Banner Options" and set this up with its own background color options, font selection/size/color options, animations, and where it should appear on the chat (top vs bottom). It should not "cover" messages if it set to the bottom. Add in ability for templates to output a banner to the chat template (ex: roulette template can display the results as a banner). This should have its own payload with styling options to differentiate them. Banners should have a global enable/disable toggle (enabled by default) in the chat template, and enabled by default for twitch announcements only in other areas.
    [x] - Add settings toggles to Alerts to allow alerts to display as banners instead of media rich alert events.

Alerts: 
    [x] - Make stored alerts "repoll" the alert data so they get updated alert data when being replayed
    [x] - Fix test alerts not following the animation settings for the configured alert
    [x] - Fix new sub filter. This filter should build a database of users that have been seen in chat with any subscriber badge,or have sent a sub alert. The filter should monitor the "on_new_sub" endpoint from the Twitch EventSub loop, and if it fires, it should check if the user is in this database. If they are, it should silently skip alerts and adding to the activity feeds. If they are not, it should trigger a new sub alert (1 month sub).
    [x] - Add toggle setting to the alerts template that will let users switch the alert gif to be the "gigantified emote" when it comes from that reward (default off). Also add a setting toggle to display the gigantifed emote larger (default 3x larger) in the alert message chat (default off). We will need to set up a way that tells the template that it is a gigantified emote and not just a normal bit donation.

Web Engine:
    [x] - Add a local-only filter for access to the served routes. Since we listen on all connections now, we should make sure any external addresses are blocked, and only local connections can be made.

OBS Integration:
    [x] - Add a button to the cards on the Settings>About page's template routes, to add them as browser sources to OBS. Clicking this button should either throw an error if OBS websocket is not configured and/or connected, or open a small dialog to allow the user to select what Scene to add the source to, its resolution values, and checkboxes for the 4 OBS options (Control audio via OBS, Use custom frame rate, Shutdown source when not visible, Refresh browser source when scene becomes active). Custom CSS should be empty for Mycelian sources. "Add to OBS" button should be placed to the right of the copy URL button, and should just show the OBS icon instead of text

Containers:
    [x] - Add a "container" system that will allow users to merge multiple templates into a single web route. This will need to be setup in Spore Studio. Note: this should not physically combine them into a single HTML file, but instead just load each HTML file into a single route. 
    [x] - Templates should be placed in a grid layout. This should be a grid system for positioning only, not necessarily fixed perfect rows/columns due to the desired dynamic size adjustments. For example: template 2 is below template 1, template 3 is to the right of template 1, but template 3 can size change into the same "row" template 2 is in, without influencing the other template locations.
    [x] - Container system should allow "dynamic" adjustment of the nested templates. Example: if 2 templates are stacked one on top of the other and the container source has a vertical resolution of 1080, then if one template continually changes size it should shrink the other's vertical height to compensate and so on.
    [x] -  "dynamic" setup should be user selectable on which template takes size priority, as well as minimum sizes as percentages and pixels.
    [x] - The container route should be user definable for the path, and should appear in the Settings>About page the same way as the other routes do. This should have its own badge on those cards to denote that it is a container, and show the number of templates that are combined together.
    [x] - Any templates should be able to be containerized, not just spore studio templates.
    [x] - Add options to mute audio from specific templates when containerized.


General:
    [x] - Fix built-in activity feed still drawing a blank window. This seems to happen once a user is live and gets alerts past midnight, and persists between restarts until a long period of time happens. There has been many attempts to fix this with no success so far.
    [x] - Add in options to trim stored alert data automatically to the Settings>App Settings tab. There should be a toggle to turn on the auto-trim, the quantity of past alerts to keep, an timeframe to keep them, and an option to trim based on quantity or based on time or both.
    [x] - Add persistant storage of condensed feed list filters
    [x] - Add settings to App Settings for "Minimal" footer badges (toggle switch). These minimal badges will just be the service icon, with a ring that matches the color scheme of the different status conditions. this ring will display the color of that service's status. This setting should persist and also reload its value between restarts.
    [x] - Remove "New" button from the Source Settings UI
    [x] - Add in a "Duplicate" button to the Source Settings UI. This will open a dialog that will allow the user to choose a new name for the duplicated template. This will then create a copy of the selected template's HTML file and JSON config file with the new name (also the Spore Studio sidecar file if present). Will need to refresh the options in the drop down file to show the new template.
    [x] - Condense the Source Settings UI buttons/fields to be one row at the top. Currently the template drop down, and refresh button are above the delete/search/reset/save fields. this should all be in one row.
    [x] - Remove the "Configuration: {name}" label from the Source Settings UI
    [x] - Fix button styling of the "duplicate" in every sub tab for the Alerts tab. They are all in full caps and the icon appears too large
    [x] - In the Source Controls UI, move the search option to be in the same row/height as the refresh button
    [x] - Add connection checking logic to all services (Twitch, OBS (already exists), PSN, Spotify, etc etc) that will monitor the connection stat and if the service is disconnected, it should automatically try to reconnect (IE: if the user loses internet). This should have some logic to test the validity of the user's internet connection first before attempting to connect to any disconnected services, as its pointless without it. Note: The database is unique because the user can be on a local database, which should never disconnect.

YouTube Integration:
    [x] - Add secondary credentials system for YouTube to have a "chatbot", similar to the Twitch system

Kick Integration:
    [x] - Add in Kick integration service
    [x] - Add in chat messages so they appear in the main chat box. Make this a toggle option in the JSON file. Default to being off.
    [x] - Add Kick to the alerts alerts, matching up the Kick equivalent to the current Twitch configurations
    [x] - Add options to the chatbot and connectors that parity Twitch options to allow platform specific targetting for Chatbot and Connectors
    [x] - Add as a send target to the chatbot
    [x] - Add Kick specific badging to activity feeds
    [x] - Add secondary credentials system for Kick to have a "chatbot", similar to the Twitch system

Game Tracker:
    [x] - Create a whole new tab for the game tracker in Settings (Place just to the right of Game Hooks). Display each game in a similar fashion to the Game Hooks tab, but provide trophy/acheivement stats, platform icon, and a settings option (at least for PSN titles to adjust game title and/or NPWRID like what is availabe on the game cache tab)
    [x] - Have the PSN API load in the data of all games played into the game cache, resolve NPWR ID's, store progress, expose values to Stastitics (only deltas after initial load, do not bomb the stats with the initial load). Expose to the chatbot command/events engine, and to the connectors system. Move the PSN Game cache setup to the new Games Tracker tab, with all options to adjust
    [x] - Repeat above, but for Steam games (will need to get API details).
    [x] - Get game cover art pics via the services, and cache them with a TTL

Future Ideas - Integrations:
    [] - TikTok LIVE integration: gifts, likes, follows, shares and chat into alerts, the activity feed and connectors (e.g. via the TikTokLive library)
    [] - More tip platforms via webhook: Ko-fi, Throne, Fourthwall and Patreon feeding the existing donation alert pipeline
    [x] - Two-way Discord: Discord triggers (message in a channel, member joined) and an automatic end-of-stream recap post

Future Ideas - Chatbot:
    [x] - Moderation filters and actions: link, caps, spam and banned-word filters; connector actions to time out, ban and delete messages
    [x] - Viewer queue (join list): !join and !leave, a dock to pick the next viewer, and an overlay list for viewer games
    [x] - Ad manager: dock and overlay countdown before ads, chat warning and a snooze button (ad break trigger and snooze action already exist)

Security:
    [x] - Stream Deck HTTP routes (/api/streamdeck/*): keep them open to the local network only (as now; internet addresses are already refused, and a Stream Deck on a second PC must keep working), but add protection against websites opened in a browser on the network calling them (e.g. a pairing token the Stream Deck plugin sends, and no wildcard CORS on these routes)

Connectors:
    [x] - Go through the whole Connectors system and fix bugs, gaps and UI issues (backend, actions, editor, cards, help pages, Stream Deck key)
    [x] - Add new triggers: Spore Studio template results, giveaways, viewer queue, Q&A, mini-games, song requests, chat polls, Twitch watch streaks/creator goals/subs ending/ad warnings, YouTube live/offline, Spotify song changed, alerts started/finished, variable changed, more OBS events
    [x] - Add new actions: alert controls, clear banner, giveaway/viewer queue/Q&A/mini-game/song request controls, run an ad, chat modes, VIP/mod, run another connector, turn a connector on/off, delete a variable
    [x] - Export/import connectors, run history with last error, cards that update live, Ctrl+K test/run/toggle, card drag reorder and "Move to folder"


Next Release Notes:
New Features:
-Added the Hype Cup! A new Spore Studio block (and a ready-made template) with a cup that fills up as viewers support you. Follows, subs, gift subs, bits, tips and raids drop marbles that bounce and pile up, using cheermotes, sub badges, profile pictures, your alert's own image or your own picture
-The Hype Cup can be a jar, mug, trophy, bowl or your own pictures, with settings for marble size and weight, bounciness, a fill goal, counters, name popups, and what happens when it's full
-The Hype Cup can break! Big alerts, hard hits, heavy marbles or running out of hit points can crack and smash it, or you can make it unbreakable
-Channel point rewards can control the Hype Cup: shake it, start an earthquake, smash it, launch the marbles, turn on low gravity or slow motion, repair it and more, each with its own cooldown
-Added Hype Cup modifiers, which are if/then rules for marbles (for example, Tier 3 subs smash the cup, or gift subs explode into smaller marbles). Comes with 19 ready-made recipes
-Added Archipelago support (Settings > Archipelago). Connect to your multiworld room to show who found which item for whom, plus hints, goals and more. Mycelian joins as a text-only viewer, so it never affects your game
-Archipelago can also follow a room without joining it (Follow without joining, off by default). It reads the room's page on archipelago.gg, so items, hints and goals show 1 to 3 minutes late
-Added an Archipelago Console block to Spore Studio, with a ready-made template. Pick which messages show, filter by item type, and change the colors, fonts and layout
-The chat overlay can also show Archipelago messages, with your own message formats and colors. Off by default (Source Settings > chat)
-Alerts can now be tied to a template with the new "Tied overlay" option in the Alerts tab. That template shows the alert instead of the main alerts overlay, and other alerts wait until it's done
-Channel point rewards that were matched to a template by name are tied to it automatically when you update. From now on, the alert's Duration sets how long it lasts, not the template's
-You can now export a template as a .mycelian file right from Spore Studio (Template settings > Share & export), to your Downloads or a folder you choose
-Chatbot commands, mini-games, Q&A, song requests and the viewer queue can now work in YouTube chat. Off by default (Settings > YouTube)
-Added chatbot events for Kick (chat messages, follows, subs, gifted subs, hosts and Kicks) and Discord (messages and new members). Off by default, turn them on in the Kick and Discord settings
-Added a switch to turn chatbot commands off for Kick chat
-You can open OBS before Mycelian now! Browser sources that came up blank load by themselves a few seconds after Mycelian starts. Needs OBS WebSocket, or the new OBS helper if you don't use it (Settings > OBS > Install OBS helper)
-Browser sources update by themselves when you save a template, change its files or update Mycelian. They reload once, and wait for a playing alert to finish

Bugfixes:
-Chat moderation filters now hide caught messages from Kick chat too
-Fixed Kick chat and events not being counted in Statistics
-Fixed tips and Super Chats not being counted in Statistics
-Fixed Twitch staying disconnected for up to 45 minutes after a long internet or Twitch outage
-Online services now start reconnecting within seconds of your internet coming back or your computer waking up, and one stuck service no longer holds up the others
-A Spotify, PSN, Streamlabs or chatbot outage no longer looks like a sign-in problem
-Fixed browser sources staying blank when OBS opened before your internet was up, and missing updates after Mycelian restarted
-Discord stays disconnected after you click Disconnect, until you connect again or restart Mycelian
-Fixed alerts, chatbot replies and connectors running twice when Twitch sends the same event twice
-Reworked how events from every platform are handled behind the scenes, so they all work the same way
