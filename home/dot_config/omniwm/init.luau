--!strict

-- OmniWM has no per-window "always on top" level, so re-raise floating windows whenever a
-- Bambu Studio window takes focus; its dialogs float and would otherwise sink behind the main window.
omniwm.on("window.active", function()
    omniwm.dispatch(omniwm.cmd.raiseAllFloatingWindows())
end, { filter = { bundleId = "com.bambulab.bambu-studio" } })
