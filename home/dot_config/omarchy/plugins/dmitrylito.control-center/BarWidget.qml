// Control Center bar widget: quick toggles (Wi-Fi, Bluetooth, DND, Night Light),
// inline Wi-Fi/Bluetooth/audio pickers backed by Omarchy's first-party panels,
// volume sliders, AirPods listening modes, and now playing.
// Left-click (or `omarchy-shell shell toggle dmitrylito.control-center`) opens
// the popup; right-click toggles output mute.

import QtQuick
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "file:///usr/share/omarchy/shell/plugins/panels/audio" as OfficialAudio
import "file:///usr/share/omarchy/shell/plugins/panels/bluetooth" as OfficialBluetooth
import "file:///usr/share/omarchy/shell/plugins/panels/monitor" as OfficialMonitor
import "file:///usr/share/omarchy/shell/plugins/panels/network" as OfficialNetwork

BarWidget {
  id: root
  moduleName: "dmitrylito.control-center"

  property bool popupOpen: false
  // open/close/opened is the contract shell.toggle uses to target the focused
  // monitor's copy.
  readonly property bool opened: popupOpen
  function open() { popupOpen = true }
  function close() { popupOpen = false }

  readonly property color colForeground: Commons.Color.foreground
  readonly property color colDim: Qt.darker(Commons.Color.foreground, 1.4)
  readonly property color colBorder: Style.normalBorderFor(Commons.Color.foreground, Commons.Color.accent)
  readonly property color colSurface: Style.normalFillFor(Commons.Color.foreground, Commons.Color.accent)
  readonly property color colAccent: Commons.Color.accent
  readonly property int cardRadius: Style.cornerRadius

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  // Mount Omarchy's first-party network, Bluetooth and audio panels headless
  // directly under BarWidget (not inside KeyboardPanel, whose `contentItem`
  // default alias shadows PanelWindow.contentItem and breaks child anchor
  // lookups). bar: null keeps their BarIconButtons from registering bar click
  // targets, and stubbing open/close/toggle prevents their hidden
  // KeyboardPanels from mapping on IPC calls.
  Item {
    visible: false
    width: 0
    height: 0

    OfficialNetwork.Panel {
      id: netPanel
      bar: null
      function open() {}
      function close() {}
      function toggle() {}
    }

    OfficialBluetooth.Panel {
      id: btPanel
      bar: null
      function open() {}
      function close() {}
      function toggle() {}
    }

    OfficialAudio.Panel {
      id: audioPanel
      bar: null
      function open() {}
      function close() {}
      function toggle() {}
    }

    OfficialMonitor.Panel {
      id: monitorPanel
      bar: null
      function open() {}
      function close() {}
      function toggle() {}
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󱕂"
    tooltipText: "Control Center"

    onPressed: function(b) {
      if (b === Qt.RightButton) audioPanel.toggleOutputMute()
      else root.popupOpen = !root.popupOpen
    }
  }

  KeyboardPanel {
    id: popup
    anchorItem: button
    bar: root.bar
    owner: root
    open: root.popupOpen
    focusTarget: keyCatcher
    // PluginBarApi omits barSizeFor(screen), so on notched displays barThickness
    // falls back to the un-notched barSize while anchorWindow carries the real height.
    gap: Style.gapsOut + Math.max(0, Math.round((popup.barPos === "left" || popup.barPos === "right" ? popup.barW : popup.barH) - popup.barThickness))
    contentWidth: popup.fittedContentWidth(Style.space(380))
    contentHeight: popup.fittedContentHeight(controls.implicitHeight, Style.space(760))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      blocked: controls.editing
      onCloseRequested: root.close()

      // KeyboardPanel's BorderSurface card is keyCatcher.parent (contentHolder).parent;
      // bind its color translucent so Hyprland blurs through the card backdrop.
      Binding {
        target: keyCatcher.parent ? keyCatcher.parent.parent : null
        property: "color"
        value: Util.alpha(Commons.Color.popups.background, 0.78)
        when: !!(keyCatcher.parent && keyCatcher.parent.parent)
      }

      ControlCenter {
        id: controls
        anchors.left: parent.left
        anchors.right: parent.right
        bar: root.bar
        open: root.popupOpen
        netPanel: netPanel
        btPanel: btPanel
        audioPanel: audioPanel
        monitorPanel: monitorPanel
        colForeground: root.colForeground
        colDim: root.colDim
        colBorder: root.colBorder
        colSurface: root.colSurface
        colAccent: root.colAccent
        cardRadius: root.cardRadius
        onEditingChanged: if (!editing && root.popupOpen) {
          Qt.callLater(function() {
            if (root.popupOpen && !controls.editing) keyCatcher.forceActiveFocus()
          })
        }
      }
    }
  }
}
