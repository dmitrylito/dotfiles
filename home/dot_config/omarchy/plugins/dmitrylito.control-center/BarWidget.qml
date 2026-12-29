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

  readonly property color colForeground: Qt.rgba(1, 1, 1, 0.94)
  readonly property color colDim: Qt.rgba(1, 1, 1, 0.65)
  readonly property color colBorder: Qt.rgba(1, 1, 1, 0.14)
  readonly property color colSurface: Qt.rgba(0.10, 0.10, 0.11, 0.90)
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
    borderSpec: Border.flat(Qt.rgba(1, 1, 1, 0.18), Math.max(1, Style.normalBorderWidth))
    contentWidth: popup.fittedContentWidth(Style.space(380))
    contentHeight: popup.fittedContentHeight(controls.implicitHeight, Style.space(760))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      blocked: controls.editing
      onCloseRequested: root.close()
      onTextKey: root.close()
      onMoveRequested: root.close()
      onActivateRequested: root.close()
      onDeleteRequested: root.close()
      onTabRequested: root.close()

      // KeyboardPanel's BorderSurface card is keyCatcher.parent (contentHolder).parent;
      // tint it as smoked grey/black glass so Hyprland frosts the backdrop through it.
      Binding {
        target: keyCatcher.parent ? keyCatcher.parent.parent : null
        property: "color"
        value: Qt.rgba(0.08, 0.08, 0.09, 0.28)
        when: !!(keyCatcher.parent && keyCatcher.parent.parent)
      }
      Binding {
        target: keyCatcher.parent ? keyCatcher.parent.parent : null
        property: "fillGradient"
        value: null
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
