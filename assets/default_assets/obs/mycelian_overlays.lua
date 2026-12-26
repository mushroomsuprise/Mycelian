-- Mycelian overlay helper for OBS Studio
-- Copyright (c) 2024-2026 Mycelian
-- SPDX-License-Identifier: MIT
--
-- Reloads Mycelian browser sources that opened before Mycelian was running.
-- Mycelian installs this script (Settings > OBS) and writes a small status file
-- next to it that lists which overlay pages are connected. A source that should
-- be open but isn't gets OBS's own "Refresh cache of current page". Sources that
-- are connected, and sources from other sites, are never touched.

local obs = obslua

local STATUS_FILE = "mycelian_overlays_status.json"
local TICK_MS = 2000
local STALE_SEC = 20             -- status older than this: Mycelian is not running
local MISSING_SEC = 6            -- how long a source must be missing before a refresh
local RETRY_SEC = { 15, 45 }     -- waits before the 2nd and 3rd try
local MAX_TRIES = 3

local LOCAL_HOSTS = { ["localhost"] = true, ["127.0.0.1"] = true, ["::1"] = true, ["0.0.0.0"] = true }

local instance = ""
local routes_state = {}          -- route -> { missing_since, pressed_at, tries, next_at }

function script_description()
    return "Reloads Mycelian overlays that opened before Mycelian was running.\n\n"
        .. "Installed by Mycelian. Remove it in Mycelian under Settings > OBS, or here with the minus button."
end

-- Mycelian URL -> port, route ("127.0.0.1:5000/alerts.html?x=1" -> 5000, "alerts")
local function parse_url(url)
    local rest = url:gsub("^%s+", ""):lower()
    if rest:find("^https?://") then
        rest = rest:gsub("^https?://", "")
    elseif rest:find("://", 1, true) then
        return nil
    end
    rest = rest:gsub("[?#].*$", "")
    local hostport, path = rest:match("^([^/]+)/(.*)$")
    if not hostport then return nil end
    local host, port = hostport:match("^(.-):(%d+)$")
    if not host then host, port = hostport, "80" end
    host = host:gsub("[%[%]]", "")
    if not LOCAL_HOSTS[host] then return nil end
    path = path:gsub("%%(%x%x)", function(hex) return string.char(tonumber(hex, 16)) end)
    path = path:gsub("/+$", ""):gsub("%.html?$", "")
    if path == "" then return nil end
    return tonumber(port), path
end

local function refresh(source)
    local props = obs.obs_source_properties(source)
    if props == nil then return end
    local button = obs.obs_properties_get(props, "refreshnocache")
    if button ~= nil then
        obs.obs_property_button_clicked(button, source)
        obs.script_log(obs.LOG_INFO, "Reloaded " .. obs.obs_source_get_name(source))
    end
    obs.obs_properties_destroy(props)
end

-- Calls fn(source, route) for each Mycelian source that has a page open right now.
local function each_open_source(port, routes, fn)
    local sources = obs.obs_enum_sources()
    if sources == nil then return end
    for _, source in ipairs(sources) do
        if obs.obs_source_get_unversioned_id(source) == "browser_source" then
            local settings = obs.obs_source_get_settings(source)
            local is_file = obs.obs_data_get_bool(settings, "is_local_file")
            local url = obs.obs_data_get_string(settings, "url") or ""
            local shutdown = obs.obs_data_get_bool(settings, "shutdown")
            obs.obs_data_release(settings)
            if not is_file then
                local url_port, route = parse_url(url)
                if url_port == port and route and obs.obs_data_has_user_value(routes, route)
                    and (not shutdown or obs.obs_source_showing(source)) then
                    fn(source, route)
                end
            end
        end
    end
    obs.source_list_release(sources)
end

local function check(status)
    local now = os.time()
    if now - obs.obs_data_get_int(status, "time") > STALE_SEC then
        routes_state = {}
        return
    end
    local id = obs.obs_data_get_string(status, "instance")
    if id ~= instance then
        instance = id
        routes_state = {}
    end
    -- Mycelian does this itself while it is connected to OBS WebSocket.
    if not obs.obs_data_get_bool(status, "active") then
        routes_state = {}
        return
    end
    local port = obs.obs_data_get_int(status, "port")
    local routes = obs.obs_data_get_obj(status, "routes")
    if routes == nil then return end

    local wanted = {}
    each_open_source(port, routes, function(_, route) wanted[route] = (wanted[route] or 0) + 1 end)

    local due, any_due = {}, false
    for route, count in pairs(wanted) do
        local info = obs.obs_data_get_obj(routes, route)
        local open = obs.obs_data_get_int(info, "open")
        local served = obs.obs_data_get_int(info, "served")
        obs.obs_data_release(info)
        local st = routes_state[route]
        if open >= count then
            routes_state[route] = nil
        elseif st == nil then
            routes_state[route] = { missing_since = now, pressed_at = 0, tries = 0, next_at = now + MISSING_SEC }
        elseif st.pressed_at > 0 and served >= st.pressed_at then
            st.tries = MAX_TRIES     -- the page did load after the refresh; leave it alone
        elseif st.tries < MAX_TRIES and now >= st.next_at then
            st.tries = st.tries + 1
            st.pressed_at = now
            st.next_at = now + (RETRY_SEC[st.tries] or 60)
            due[route] = true
            any_due = true
        end
    end
    if any_due then
        each_open_source(port, routes, function(source, route)
            if due[route] then refresh(source) end
        end)
    end
    obs.obs_data_release(routes)
end

local status_path = nil

function mycelian_tick()
    local status = obs.obs_data_create_from_json_file(status_path)
    if status == nil then return end
    local ok, err = pcall(check, status)
    obs.obs_data_release(status)
    if not ok then
        obs.script_log(obs.LOG_WARNING, "check failed: " .. tostring(err))
    end
end

function script_load(settings)
    status_path = script_path() .. STATUS_FILE
    obs.timer_add(mycelian_tick, TICK_MS)
end

function script_unload()
    obs.timer_remove(mycelian_tick)
end
