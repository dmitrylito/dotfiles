import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui

// A bar-widget gets no first-party service proxies, so this reads and writes the
// state file omarchy-toggle-idle keeps, which omarchy.idle watches.
BarIndicator {
  id: root

  property bool stayAwake: false

  active: stayAwake
  activeText: ""
  inactiveText: ""
  activeTooltipText: I18n.t("bar.allowIdleLock")
  inactiveTooltipText: I18n.t("bar.stayAwake")

  function refresh() {
    if (!statusProc.running) statusProc.running = true
  }

  Component.onCompleted: refresh()

  Connections {
    target: root.indicatorHost
    ignoreUnknownSignals: true
    function onRefreshRequested() { root.refresh() }
  }

  Timer {
    interval: 3000
    running: true
    repeat: true
    onTriggered: root.refresh()
  }

  Process {
    id: statusProc
    command: ["omarchy-toggle-idle", "status"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        try { root.stayAwake = !!JSON.parse(text).enabled } catch (e) {}
      }
    }
  }

  onPressed: function() {
    root.stayAwake = !root.stayAwake
    Quickshell.execDetached(["omarchy-toggle-idle", root.stayAwake ? "stay-awake" : "allow-idle"])
  }
}
