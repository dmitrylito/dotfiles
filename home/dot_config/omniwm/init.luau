--!strict

-- OmniWM has no per-window "always on top" level, so re-raise floating windows whenever a
-- Bambu Studio window takes focus; its dialogs float and would otherwise sink behind the main window.
omniwm.on("window.active", function()
    omniwm.dispatch(omniwm.cmd.raiseAllFloatingWindows())
end, { filter = { bundleId = "com.bambulab.bambu-studio" } })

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
