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
    [ ] - Persisted counters: sporeDbGet returns the whole reply when it has no data field, so saved counter docs pick up junk keys (path, request_id, data: null). The counts are right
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
    [] - Add connection checking logic to all services (Twitch, OBS (already exists), PSN, Spotify, etc etc) that will monitor the connection stat and if the service is disconnected, it should automatically try to reconnect (IE: if the user loses internet). This should have some logic to test the validity of the user's internet connection first before attempting to connect to any disconnected services, as its pointless without it. Note: The database is unique because the user can be on a local database, which should never disconnect.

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
-Added a quick search (Ctrl+K, or the new search button up top). Type anything to jump straight to a tab, setting, chatbot command, connector, template or help page
-Added a Status Center to the notifications panel. It shows if any of your connected services are having problems, with a button to jump to that service's settings
-Added a first-time setup wizard to help new users connect Twitch and OBS, add an overlay to OBS, and send a test alert
-Ctrl+S now saves whatever you are currently editing
-The app now warns you before closing if you have unsaved changes anywhere, including Spore Studio
-Added icons to the main tabs and the Chatbot tabs
-Added undo when clearing notifications or removing an action from a connector
-Connector actions can now be dragged to reorder them
-Added better keyboard navigation throughout the app
-Alerts can now show a random image from a folder each time they play
-Each alert can now have its own message text, instead of sharing one message for the whole alert type
-Added rules for each alert type: priority (higher priority alerts play first or can interrupt), minimum amounts, minimum resub months, skip anonymous alerts, and ignored users
-Added voice settings for text-to-speech, including more natural sounding Microsoft voices, a minimum amount to be read out, a max message length, and a blocked words filter
-Added new Spore Studio blocks: Emote Rain, Train Meter (follows the hype train, or make your own follow/sub/bits trains), Leaderboard, Credits Roll, Subathon Timer, Raid Shoutout Card, Instant Replay, Song Requests, Q&A Card, and Games
-Subathon timers save their time, so they keep going through OBS reloads and app restarts
-The Raid Shoutout card shows the raider's avatar, the game they last played, and plays one of their recent clips
-Added more animations to Spore Studio (bounce, typewriter, flip, zoom, spring, blur), and a "Then play" option to chain extra effects after something appears
-Added ready-made Starting Soon, Be Right Back, and Stream Ending templates
-Countdown timers can now switch your OBS scene when they hit zero
-Spore Studio templates can now be shared and imported as a single .mycelian file (includes its images, sounds and fonts)
-Added a Q&A queue to the chatbot. Viewers use !ask, mods can approve questions, and you can show them on stream one at a time
-Added chat mini-games: Trivia, Marble Race, and Bits Race
-Added Spotify song requests (!sr and !skip) with limits, cooldowns, an explicit filter, and a blocklist. Off by default
-Added Spotify playback controls (play/pause, skip, volume, etc) to connectors, Stream Deck, and Source Controls. Requires Spotify Premium, and you will need to reconnect Spotify once
-Added logic to connectors: If/otherwise, pick at random, wait until, and global variables/counters that can be used in connectors and chatbot responses
-Added a ton of new OBS connector actions: filters, media sources, replay buffer, virtual camera, studio mode, screenshots, and changing text sources. Also added a "Replay saved" trigger
-Added instant replay. Save your OBS replay buffer and play it right on your overlay
-Added new Twitch connector actions to create clips and change channel point rewards
-Added new Twitch connector triggers for charity donations, Shield Mode, bans/timeouts, unbans, and VIPs/mods being added or removed. You will need to reconnect Twitch once to use these
-Added a Stream Health OBS dock that shows your bitrate, dropped frames, CPU, viewers, uptime, next ad, and this stream's follows/subs/bits/etc all in one place
-YouTube can now use a separate bot account to send chatbot and connector messages
-Added heart rate support for Pulsoid and HypeRate. Show it on stream, use it in chat messages, or trigger connectors when it goes above/below a number
-Added hotkeys for built-in actions (pause alerts, skip alert, mute, instant replay, etc) without needing to make a connector
-Added pause alerts, mute alert sounds, skip current alert, and clear alert queue to the tray icon menu
-Added a phone remote. Control alerts, instant replay, Spotify, Q&A and your Stream Deck connectors from your phone on the same wifi. Off by default and protected with a PIN
-Added Chat Plinko! Viewers type !drop to drop balls down a peg board into point slots. Cheering bits or redeeming channel points drops bonus balls. Show it on stream with the new Plinko block in Spore Studio
-Added a Live Chart widget to Spore Studio. It graphs any number over time, like your heart rate, viewers or bits (line, area or bar style)
-Added a Reactive Cam Frame widget to Spore Studio. It's a border for your webcam that pulses on alerts, can glow during a hype train, and can beat along with your heart rate
-Added chat moderation filters (Chatbot > Moderation): links (with !permit), caps, spam and banned words. Each filter can delete the message, time out, ban or just warn, with an option to warn first
-Added connector actions to time out, ban and unban viewers, and to delete a chat message
-Added a viewer queue for viewer games (Chatbot > Queue). Viewers use !join and !leave, and you pick who's next from the app, a new OBS dock, Source Controls or Stream Deck. Show the line on stream with the new Viewer Queue block
-Added an ad manager (Chatbot > Ads). It warns chat before Twitch ads, says when the break starts and ends, and has a new Ad Countdown block for your overlay plus an OBS dock with Snooze and Run Ad buttons
-Added two new OBS docks: Viewer Queue and Ad Manager (Settings > OBS > OBS docks)
-Added Discord triggers for connectors: a message posted in a channel, and someone joining your server (turn them on in Settings > Discord)
-Added an automatic end-of-stream recap post to Discord with your stream's follows, subs, bits, raids and chat totals
-Added Kick! Kick chat can show in the chat overlay (off by default), and subs, gifted subs and hosts play your alerts and show in the Activity Feed with a Kick badge. Chatbot commands work in Kick chat and can reply there, connectors have Kick triggers, and you can add a separate Kick bot account
-Stream Deck keys now need a pairing code, so websites can't press your buttons for you. On the same PC it pairs by itself; for a Stream Deck on another PC, copy the code from Settings > App Settings. Reinstall the Stream Deck plugin after updating

-Spore Studio's Data Feed is redesigned. Each feed is set up in a full-size editor in four steps (Source, Filter, Value, Action), a block can have several feeds and each feed several actions, and values can use formulas like gift subs x 60 seconds. A test panel shows exactly what a feed will do, and recipes set up common feeds in one click. Your existing templates are converted automatically when you update (a backup is kept)
-Added a bunch of new connector triggers: Spore Studio template results (like a wheel landing, a timer finishing, a goal being reached or a subathon ending), giveaways, the viewer queue, Q&A, mini-games, song requests and chat polls
-Added more connector triggers for Twitch watch streaks, creator goals, subs ending, upcoming ads and ad breaks ending, YouTube going live or offline, Spotify song changes, alerts starting and finishing, variables changing, and OBS virtual camera, studio mode and replay buffer
-Added new connector actions to pause, skip, clear and mute alerts, clear the chat banner, and control giveaways, the viewer queue, Q&A, mini-games and song requests
-Added Twitch connector actions to run an ad, change chat modes (slow, followers only, emote only, sub only, unique messages) and add or remove VIPs and mods. Reconnect Twitch once to use the VIP option
-Added connector actions to run another connector, turn a connector on or off, and delete a variable
-Connectors can now be exported to a file and imported, so you can share them. Imported connectors start switched off
-Connector cards now update by themselves after a connector runs, and show a red dot when the last run had a problem. Each connector also has a History section showing its recent runs
-You can now test, run, or turn connectors on/off right from the quick search (Ctrl+K)
-Connector cards can now be dragged to reorder them, and moved into a folder from the card menu
-OBS stream and recording triggers have a new option to also run while starting or stopping
-Stream Deck connector keys now show why they didn't work (OFF, GONE, WAIT), and switched-off connectors still show in the Stream Deck list
-The phone remote now shows switched-off connectors greyed out
-Testing a connector now works while it's switched off, and tells you exactly why it didn't run (conditions, cooldown, or game not ready)
-Web request actions now give up after 15 seconds by default (you can change this)
-Esc now closes the connector editor, and closing it with unsaved changes now gives you a Save option
-Made webhook connectors more secure
-Spore Studio's canvas can now zoom (10% to 800%) like a design app: Ctrl/Cmd + mouse wheel or pinch to zoom, Space + drag or middle-drag to pan, Shift+1 to fit and Shift+0 for 100%. Each template remembers its zoom, and the zoom bar shows where your mouse is on the canvas in pixels
-Added an Outlines switch to Spore Studio's canvas. Turn it off to see your template exactly as the overlay will look
Bugfixes:
-Tab switching is much faster, and the app does a lot less unnecessary reloading
-Spore Studio no longer reloads every time you switch back to its tab
-Reduced resource usage while the app is minimized to the tray, and restoring it is quicker
-Fixed the tray icon crashing on macOS when minimizing
-Fixed "Clear alert queue" from Source Controls and Stream Deck not doing anything
-Cleaned up buttons and dialogs so they look and act the same across the app (no more all caps buttons)
-Channel Points alert settings are now in the same order as the other alerts
-Spore Studio alerts filtered to a kind (like Bits) now match real Twitch cheers, Power-ups and Kick Kicks, and a feed listening to alerts no longer runs twice for the same alert
-Fixed the Giveaway template's row template setting doing nothing, the panel staying up after a sync with nothing running, and the winner card staying up after a clear
-Fixed the Bit Counter template counting every alert instead of only bits, and it now keeps its total across reloads
-Fixed the song queue and viewer queue icons showing a broken character
-Fixed Twitch connectors (follows, bits, raids, channel points, chat, hype trains and going live) sometimes not running until Twitch reconnected
-Fixed connectors that couldn't be loaded being deleted the next time any connector was saved
-Fixed one slow connector (like one with a delay or a web request) holding up every other connector
-Fixed saved variables sometimes being wiped if the database was slow to load at startup
-Fixed the "Prediction started" trigger running twice
-Fixed OBS stream and recording triggers running several times for a single start or stop
-Fixed testing a connector using up its cooldown and counting as a real run
-Fixed "Change volume" always changing your default speakers instead of the device you picked
-Fixed key press actions sometimes leaving Ctrl, Alt or Shift stuck down
-Fixed time out, ban and delete message actions picking the wrong person when the trigger came from Kick or YouTube, or when a viewer's display name is different from their login
-Fixed Kick chat connectors triggering themselves when replying in Kick chat
-Fixed chat commands from Kick and Discord not matching the same way as Twitch (upper/lower case)
-Fixed greeting actions that couldn't be saved, and "Send greeting" sending the wrong greeting
-Fixed chat message actions saying they worked when the message wasn't actually sent
-Fixed "Play an alert" showing things like {message} as text, and raids and gift subs always using the lowest alert tier
-Fixed If and Pick at random blocks inside other blocks running when they shouldn't
-Fixed viewers being able to sneak saved variables into your stream title through title and category commands
-Spore Studio's canvas now looks the same as the overlay: text no longer gets extra padding or a tinted background, and settings like uppercase, no-wrap, shadows and padding now show on the canvas, as do images and videos
-Fixed progress bars showing in the wrong place in the Spore Studio editor when a template has more than one
-Fixed borders set in Spore Studio not showing on the overlay unless a border style was also set
-Confetti and emote rain no longer block clicks on the blocks underneath them in Spore Studio
-Fixed "Any event" connectors also running on hotkeys and Stream Deck presses
-Fixed floating folder windows jumping back to their default spot after any change
-Fixed dragging cards inside a folder window pulling them out of the folder
-Fixed old schedule and hotkey connectors opening empty in the editor
-Fixed the connector editor asking about unsaved changes you didn't make
-Fixed Kick and Discord connectors showing generic icons on their cards
-Fixed duplicated connectors running alongside the original right away. Copies now start switched off with a new webhook key
-Removed the "Was gifted" option from sub triggers since it was never true. Use the Gift subs trigger instead
-Updated the connector help pages with Kick, Discord, Games Tracker, heart rate and everything new
-Fixed not being able to open folders when choosing a folder of sounds or images (like a random alert sound folder). Folders now have an open button, and folders that only hold other folders are no longer greyed out
