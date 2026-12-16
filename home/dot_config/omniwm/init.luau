--!strict

-- Herdr lives in scratchpad 3 (Caps+S) as a centered float at 80%, like the Omarchy qconsole.
-- Re-centred every time it takes focus, so a manual resize lasts only until the next toggle.
local HERDR_SHARE = 0.80

local function centerHerdr(event: any)
    local id = event.id
    if not id then
        return
    end
    local window
    for _, row in event.windows or {} do
        if row.id == id then
            window = row
        end
    end
    if not window or not window.floating then
        return
    end
    local area
    for _, monitor in event.monitors or {} do
        if monitor.id == window.monitor or monitor.name == window.monitor or (area == nil and monitor.current) then
            area = monitor.visibleFrame or monitor.frame
        end
    end
    if not area then
        return
    end
    local width = math.floor(area.width * HERDR_SHARE)
    local height = math.floor(area.height * HERDR_SHARE)
    local x = area.x + math.floor((area.width - width) / 2)
    local y = area.y + math.floor((area.height - height) / 2)
    local frame = window.frame
    -- Skipping a frame already in place keeps the frame write from re-firing focus events in a loop.
    if frame and math.abs(frame.x - x) < 2 and math.abs(frame.y - y) < 2
        and math.abs(frame.width - width) < 2 and math.abs(frame.height - height) < 2 then
        return
    end
    omniwm.dispatch("window", "set-floating-frame", id, { x = x, y = y, width = width, height = height })
end

omniwm.on("window.active", centerHerdr, { reads = { "windows", "monitors", "frames" }, filter = { bundleId = "dev.herdr.app" } })

-- Caps+S (Herdr) and Caps+D (Spotify) toggle their scratchpads like Omarchy's Super+S / Super+D,
-- and start the app first when it has no window. The app rules put the new window in the slot;
-- it is revealed once it opens. These chords must stay Unassigned in settings.luau's hotkeys.
local SCRATCHPAD_APPS = {
    { chord = "Control+Option+Command+S", slot = 3, bundleId = "dev.herdr.app" },
    { chord = "Control+Option+Command+D", slot = 2, bundleId = "com.spotify.client" },
}
local revealOnOpen: { [string]: number } = {}

for _, entry in SCRATCHPAD_APPS do
    omniwm.keymap.set(entry.chord, function(ctx)
        for _, window in ctx.windows or {} do
            if window.bundleId == entry.bundleId then
                omniwm.dispatch(omniwm.cmd.scratchpad("toggle", entry.slot))
                return
            end
        end
        revealOnOpen[entry.bundleId] = entry.slot
        omniwm.openApp(entry.bundleId)
    end, { reads = { "windows" } })
end

omniwm.on("window.open", function(event)
    local bundleId = event.bundleId
    local slot = bundleId and revealOnOpen[bundleId]
    if not slot then
        return
    end
    revealOnOpen[bundleId] = nil
    -- Give the app rule a moment to park the window in its slot before toggling it into view.
    -- OmniWM rejects timers under 1 second.
    omniwm.timer({ afterSeconds = 1 }, function()
        omniwm.dispatch(omniwm.cmd.scratchpad("toggle", slot))
    end)
end, { filter = { bundleId = { "dev.herdr.app", "com.spotify.client" } } })
