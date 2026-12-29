// Control Center content: Wi-Fi, Bluetooth, DND and Night Light tiles,
// output/input volume sliders with device pickers, AirPods listening modes,
// and now playing. Network, Bluetooth and audio engines reuse Omarchy's
// first-party panels mounted headless so device handling stays in sync with
// upstream fixes.

import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Networking
import Quickshell.Services.Mpris
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "file:///usr/share/omarchy/shell/plugins/panels/audio/Model.js" as AudioModel
import "file:///usr/share/omarchy/shell/plugins/panels/bluetooth/Model.js" as BluetoothModel
import "file:///usr/share/omarchy/shell/plugins/panels/monitor/Model.js" as MonitorModel

ColumnLayout {
  id: cc

  property QtObject bar: null
  property bool open: false
  required property var netPanel
  required property var btPanel
  required property var audioPanel
  required property var monitorPanel

  property color colForeground: Commons.Color.foreground
  property color colDim: Qt.darker(Commons.Color.foreground, 1.4)
  property color colBorder: Style.normalBorderFor(Commons.Color.foreground, Commons.Color.accent)
  property color colSurface: Style.normalFillFor(Commons.Color.foreground, Commons.Color.accent)
  readonly property color colSurfaceHover: Qt.rgba(0.17, 0.17, 0.19, 0.94)
  property color colAccent: Commons.Color.accent
  property int cardRadius: Style.cornerRadius
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  // "", "network", "bluetooth", "display", "output" or "input".
  property string expanded: ""
  // The popup's key catcher must stand down while the passphrase field has focus.
  readonly property bool editing: netPanel.passwordSsid !== ""

  spacing: Style.space(8)

  onOpenChanged: {
    if (!open) {
      expanded = ""
      netPanel.cancelPasswordPrompt()
      passRevealed = false
    } else {
      refreshDnd()
      refreshNight()
      refreshAudioAvailability()
      monitorPanel.refresh()
    }
    syncWifiScanner()
  }

  onExpandedChanged: {
    if (expanded !== "network") {
      netPanel.cancelPasswordPrompt()
      passRevealed = false
    }
    syncWifiScanner()
  }

  function toggleExpanded(name) { expanded = expanded === name ? "" : name }

  Timer {
    interval: 2000
    repeat: true
    running: cc.open
    onTriggered: {
      cc.refreshDnd()
      cc.refreshNight()
    }
  }

  // ------------------------------------------------------------- network

  readonly property var wifiDevice: netPanel.wifiDevice
  readonly property bool wifiOn: Networking.wifiEnabled
  readonly property string networkLabel: {
    var parts = []
    if (netPanel.wiredDevice && netPanel.wiredDevice.connected) parts.push("Ethernet")
    if (netPanel.connectedWifiNetwork && netPanel.connectedWifiNetwork.name) parts.push(netPanel.connectedWifiNetwork.name)
    if (parts.length > 0) return parts.join(" · ")
    if (!wifiDevice) return "Disconnected"
    return wifiOn ? "Not connected" : "Off"
  }
  readonly property bool passwordEnterprise: {
    if (netPanel.passwordSsid === "") return false
    var net = netPanel.networkForSsid(netPanel.passwordSsid)
    return !!net && netPanel.isEnterpriseSecurity(net.security)
  }
  property bool passRevealed: false

  // scannerEnabled lives on the shared WifiDevice; only release the device this
  // control center switched on, so another open panel keeps its scan.
  property var scannerDevice: null
  function syncWifiScanner() {
    var want = open && expanded === "network" && wifiOn ? wifiDevice : null
    if (scannerDevice && scannerDevice !== want) scannerDevice.scannerEnabled = false
    if (want) want.scannerEnabled = true
    scannerDevice = want
  }
  onWifiOnChanged: {
    if (!wifiOn) {
      netPanel.cancelPasswordPrompt()
      passRevealed = false
    }
    syncWifiScanner()
  }
  onWifiDeviceChanged: syncWifiScanner()

  Connections {
    target: netPanel
    function onPasswordSsidChanged() {
      passRevealed = false
      if (netPanel.passwordSsid === "") {
        idField.text = ""
        passField.text = ""
        return
      }
      idField.text = netPanel.identityText || ""
      passField.text = netPanel.passwordText || ""
      var hasError = netPanel.failureReason !== "" && netPanel.failureSsid === netPanel.passwordSsid
      Qt.callLater(function() {
        if (!cc.open || cc.expanded !== "network" || netPanel.passwordSsid === "") return
        var field = cc.passwordEnterprise && !hasError ? idField : passField
        field.forceActiveFocus()
        if (hasError) field.selectAll()
      })
    }
  }

  function activateWifi(row) {
    if (netPanel.busy || !row) return
    if (row.connected) {
      netPanel.cancelPasswordPrompt()
      netPanel.disconnectRow(row.ssid)
      return
    }
    if (row.known || !netPanel.requiresCredentials(row.security)) {
      netPanel.cancelPasswordPrompt()
      netPanel.connectDirectly(row.ssid)
      return
    }
    if (netPanel.passwordSsid === row.ssid) {
      netPanel.cancelPasswordPrompt()
      return
    }
    netPanel.openPasswordPrompt(row.ssid)
  }

  function submitPassphrase() {
    if (netPanel.busy || netPanel.passwordSsid === "") return
    var secret = passField.text
    if (secret === "") return
    netPanel.passwordText = secret
    if (passwordEnterprise) {
      var identity = idField.text.trim()
      if (identity === "") {
        idField.forceActiveFocus()
        return
      }
      netPanel.identityText = identity
      netPanel.connectEnterprise(netPanel.passwordSsid, identity, secret)
    } else {
      netPanel.connectWithPassphrase(netPanel.passwordSsid, secret)
    }
  }

  // ----------------------------------------------------------- bluetooth

  readonly property var adapter: btPanel.adapter
  readonly property bool btOn: !!adapter && adapter.enabled
  readonly property bool btPanelActive: open && expanded === "bluetooth" && btOn
  property bool btOwesDiscoveryStop: false
  readonly property string btLabel: {
    if (!adapter) return "Unavailable"
    if (!btOn) return "Off"
    var rows = btPanel.connectedRows || []
    if (rows.length === 0) return "On"
    var names = []
    for (var i = 0; i < rows.length; i++) {
      names.push(btPanel.deviceLabel(rows[i]) || rows[i].address)
    }
    return names.join(", ")
  }

  readonly property var btAllRows: {
    if (!btPanelActive) return []
    var rows = []
    var connected = btPanel.connectedRows || []
    for (var c = 0; c < connected.length; c++) {
      if (BluetoothModel.rowKey(connected[c]))
        rows.push({ dev: connected[c], section: "connected" })
    }
    var scroll = btPanel.scrollRows || []
    for (var s = 0; s < scroll.length; s++) {
      if (BluetoothModel.rowKey(scroll[s].dev))
        rows.push({ dev: scroll[s].dev, section: scroll[s].section })
    }
    return rows
  }

  readonly property var btRowsByKey: {
    var map = new Map()
    for (var i = 0; i < btAllRows.length; i++) {
      var key = BluetoothModel.rowKey(btAllRows[i].dev)
      if (key) map.set(key, btAllRows[i])
    }
    return map
  }

  ListModel { id: btListModel }

  function refreshBtRows() {
    var rows = btAllRows
    var rowsByKey = btRowsByKey
    for (var i = btListModel.count - 1; i >= 0; i--) {
      if (!rowsByKey.has(btListModel.get(i).deviceKey)) btListModel.remove(i)
    }
    for (var index = 0; index < rows.length; index++) {
      var key = BluetoothModel.rowKey(rows[index].dev)
      var existing = index
      while (existing < btListModel.count && btListModel.get(existing).deviceKey !== key) existing++
      if (existing === btListModel.count)
        btListModel.insert(index, { deviceKey: key })
      else if (existing !== index)
        btListModel.move(existing, index, 1)
    }
  }

  function btSectionTitle(index) {
    var rows = btAllRows
    if (index < 0 || index >= rows.length) return ""
    if (index > 0 && rows[index - 1].section === rows[index].section) return ""
    if (rows[index].section === "connected") return "Connected"
    if (rows[index].section === "known") return "Paired"
    return "Available"
  }

  onBtRowsByKeyChanged: refreshBtRows()

  onBtPanelActiveChanged: {
    if (btPanelActive) {
      if (adapter !== null && adapter.discovering) btOwesDiscoveryStop = true
      btPanel.expandedDiscoveryGroups = ({})
    }
  }

  // Mirrors the first-party Bluetooth panel's discovery ownership: BlueZ
  // refuses StartDiscovery while powering up, and a discovery session leaked
  // after close leaves the radio in inquiry and stutters A2DP audio.
  Timer {
    id: btDiscoveryRetry
    interval: 1000
    repeat: true
    triggeredOnStart: true
    running: cc.btPanelActive && !!cc.adapter && !cc.adapter.discovering
    onTriggered: {
      cc.btOwesDiscoveryStop = true
      cc.adapter.discovering = true
    }
  }

  Timer {
    id: btDiscoveryStop
    interval: 1000
    repeat: true
    property int attempts: 0
    running: !cc.btPanelActive && cc.btOwesDiscoveryStop && !!cc.adapter && cc.adapter.discovering === true
    onRunningChanged: if (running) attempts = 0
    onTriggered: {
      attempts += 1
      if (attempts > 3) { cc.btOwesDiscoveryStop = false; return }
      cc.adapter.discovering = false
    }
  }

  Connections {
    target: cc.adapter
    function onDiscoveringChanged() {
      if (!cc.adapter.discovering) cc.btOwesDiscoveryStop = false
    }
  }

  Component.onCompleted: refreshBtRows()
  Component.onDestruction: {
    if (scannerDevice) scannerDevice.scannerEnabled = false
    if (btOwesDiscoveryStop && adapter !== null && adapter.discovering) adapter.discovering = false
  }

  function activateBluetooth(row) {
    if (!btPanelActive || !row) return
    if (row.groupKey) {
      btPanel.toggleDiscoveryGroup(row)
      return
    }
    var dev = btPanel.deviceFor(row)
    if (!dev || btPanel.pendingAction(dev.address) !== "") return
    if (dev.connected) btPanel.disconnectDevice(dev)
    else btPanel.connectDevice(dev)
  }

  function forgetBluetooth(row) {
    if (!btPanelActive || !row || row.groupKey) return
    var dev = btPanel.deviceFor(row)
    if (!dev || btPanel.pendingAction(dev.address) !== "") return
    btPanel.forgetDevice(dev)
  }

  // --------------------------------------------------------- do not disturb

  property bool dnd: false
  property bool wantDnd: false

  function refreshDnd() {
    if (dndProc.running) return
    var res = IpcRegistry.call("notifications", "isDnd", [])
    var state = res.ran ? res.output.trim() : ""
    if (state === "on" || state === "off") dnd = state === "on"
  }

  function toggleDnd() {
    dnd = !dnd
    wantDnd = dnd
    sendDnd()
  }

  function sendDnd() {
    if (dndProc.running) return
    dndProc.command = ["omarchy-shell", "notifications", "setDnd", wantDnd ? "on" : "off"]
    dndProc.running = true
  }

  Process {
    id: dndProc
    running: false
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        var state = String(text).trim()
        if (state !== "on" && state !== "off") return
        if ((state === "on") !== cc.wantDnd) Qt.callLater(cc.sendDnd)
        else cc.dnd = cc.wantDnd
      }
    }
  }

  // --------------------------------------------------------- night light

  // omarchy hands its first-party service proxies only to kind "bar" plugins,
  // so night light reads state in-process via IpcRegistry (avoiding socket
  // leaks from periodic omarchy-shell spawns).
  property bool nightKnown: false
  property bool nightOn: false
  property double nightHoldUntil: 0

  function refreshNight() {
    if (Date.now() < nightHoldUntil) return
    var result = IpcRegistry.call("nightlight", "status", [])
    try {
      nightOn = !!JSON.parse(result.ran ? result.output : "").enabled
      nightKnown = true
    } catch (e) {
      nightKnown = false
    }
  }

  function toggleNight() {
    nightOn = !nightOn
    nightHoldUntil = Date.now() + 1500
    Quickshell.execDetached(["omarchy-shell", "-q", "nightlight", nightOn ? "enable" : "disable"])
  }

  // ------------------------------------------------------------- display

  readonly property var activeDisplay: monitorPanel.current
  readonly property int displayBrightness: monitorPanel.currentBrightness
  readonly property bool hasBrightness: displayBrightness >= 0 && !!activeDisplay
  readonly property int activeDisplayTransform: {
    if (!activeDisplay) return 0
    var list = monitorPanel.displays || []
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].name === activeDisplay.name) return (Number(list[i].transform) || 0) % 4
    }
    return 0
  }
  readonly property string activeRefreshRate: {
    if (!activeDisplay || !activeDisplay.refreshes) return ""
    var cur = Math.round(activeDisplay.refreshRate)
    for (var i = 0; i < activeDisplay.refreshes.length; i++) {
      if (Math.round(Number(activeDisplay.refreshes[i].rate)) === cur) return activeDisplay.refreshes[i].rate
    }
    return ""
  }

  // --------------------------------------------------------------- audio

  readonly property var sinkRows: open && expanded === "output" ? audioPanel.rowSnapshot(audioPanel.audioSinks) : []
  readonly property var sourceRows: open && expanded === "input" ? audioPanel.rowSnapshot(audioPanel.audioSources) : []

  function refreshAudioAvailability() {
    if (!sinkAvailProc.running) sinkAvailProc.running = true
    if (!sourceAvailProc.running) sourceAvailProc.running = true
  }

  Process {
    id: sinkAvailProc
    command: ["omarchy-audio-sink-availability"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: audioPanel.sinkAvailability = AudioModel.parseSinkAvailability(text)
    }
  }

  Process {
    id: sourceAvailProc
    command: ["omarchy-audio-sink-availability", "sources"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: audioPanel.sourceAvailability = AudioModel.parseSinkAvailability(text)
    }
  }

  // AirPods listening modes and per-bud battery while the popup is open.
  property var airpodsState: ({})
  readonly property bool hasListeningModes: airpodsState.mode !== undefined
  readonly property var airpodsModeOptions: {
    if (!hasListeningModes) return []
    var opts = [{ value: "anc", label: "ANC" }]
    if (audioPanel.hasAdaptive) opts.push({ value: "adaptive", label: "Adaptive" })
    opts.push({ value: "transparency", label: "Transparency" })
    return opts
  }
  readonly property string airpodsBattery: {
    var battery = airpodsState.battery || {}
    var parts = []
    if (battery.left !== undefined) parts.push("L " + battery.left + "%")
    if (battery.right !== undefined) parts.push("R " + battery.right + "%")
    if (battery.single !== undefined) parts.push(battery.single + "%")
    return parts.join(" · ")
  }

  function setAirpodsMode(mode) {
    if (airpodsLink.object) airpodsLink.object.write(mode + "\n")
  }

  Instantiator {
    id: airpodsLink
    model: cc.open && audioPanel.airpodsAddress !== "" ? [audioPanel.airpodsAddress] : []
    onObjectRemoved: cc.airpodsState = ({})

    delegate: Process {
      required property string modelData
      command: ["omarchy-audio-airpods", modelData]
      running: true
      stdinEnabled: true
      stdout: SplitParser {
        onRead: function(line) {
          try { cc.airpodsState = JSON.parse(line) } catch (e) {}
        }
      }
      onExited: cc.airpodsState = ({})
    }
  }

  // --------------------------------------------------------------- media

  readonly property var players: Mpris.players ? Mpris.players.values : []
  readonly property var player: {
    var fallback = null
    for (var i = 0; i < players.length; i++) {
      var p = players[i]
      if (!p || !(p.trackTitle || p.trackArtist)) continue
      if (p.isPlaying) return p
      if (!fallback) fallback = p
    }
    return fallback
  }
  readonly property bool hasMedia: !!player
  readonly property bool playing: hasMedia && player.isPlaying

  // ---------------------------------------------------------- components

  component Glyph: Text {
    textFormat: Text.PlainText
    font.family: cc.fontFamily
    font.pixelSize: Style.font.body
    color: cc.colForeground
    verticalAlignment: Text.AlignVCenter
  }

  component IconButton: BorderSurface {
    id: ib
    property string glyph: ""
    property real glyphSize: Style.font.body
    signal clicked()
    implicitWidth: Style.space(26)
    implicitHeight: Style.space(26)
    radius: Math.min(Style.space(6), cc.cardRadius)
    color: ibArea.containsMouse ? cc.colBorder : "transparent"
    Glyph {
      anchors.centerIn: parent
      text: ib.glyph
      font.pixelSize: ib.glyphSize
    }
    MouseArea {
      id: ibArea
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: ib.clicked()
    }
  }

  component Tile: BorderSurface {
    id: tile
    property string glyph: ""
    property string title: ""
    property string subtitle: ""
    property bool active: false
    property bool expandable: false
    property bool isExpanded: false
    signal toggled()
    signal expandToggled()

    Layout.fillWidth: true
    Layout.preferredWidth: 1
    Layout.preferredHeight: Style.space(48)
    radius: Math.min(Style.space(12), cc.cardRadius + Style.space(6))
    color: active ? cc.colAccent : (tileArea.containsMouse ? cc.colSurfaceHover : cc.colSurface)
    borderSpec: Border.flat(active ? cc.colAccent : cc.colBorder, Style.normalBorderWidth)

    readonly property color ink: active ? Commons.Color.background : cc.colForeground

    MouseArea {
      id: tileArea
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: tile.toggled()
    }

    RowLayout {
      anchors.fill: parent
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(4)
      spacing: Style.space(8)

      Glyph {
        text: tile.glyph
        color: tile.ink
        font.pixelSize: Style.font.title
      }

      ColumnLayout {
        Layout.fillWidth: true
        spacing: 0
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: tile.title
          font.family: cc.fontFamily
          font.pixelSize: Style.font.bodySmall
          font.bold: true
          color: tile.ink
          elide: Text.ElideRight
        }
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: tile.subtitle
          visible: text !== ""
          font.family: cc.fontFamily
          font.pixelSize: Style.font.caption
          color: tile.active ? Commons.Color.background : cc.colDim
          elide: Text.ElideRight
        }
      }

      Item {
        visible: tile.expandable
        Layout.preferredWidth: Style.space(26)
        Layout.fillHeight: true
        Glyph {
          anchors.centerIn: parent
          text: tile.isExpanded ? "󰅃" : "󰅀"
          color: tile.ink
        }
        MouseArea {
          anchors.fill: parent
          cursorShape: Qt.PointingHandCursor
          onClicked: tile.expandToggled()
        }
      }
    }
  }

  component ListRow: BorderSurface {
    id: lr
    property string glyph: ""
    property string label: ""
    property string detail: ""
    property color detailColor: cc.colDim
    property bool current: false
    signal clicked()
    Layout.fillWidth: true
    implicitHeight: Style.space(28)
    radius: Math.min(Style.space(6), cc.cardRadius)
    color: lrArea.containsMouse ? cc.colBorder : "transparent"

    RowLayout {
      anchors.fill: parent
      anchors.leftMargin: Style.space(8)
      anchors.rightMargin: Style.space(8)
      spacing: Style.space(8)
      Glyph {
        text: lr.glyph
        visible: text !== ""
        color: lr.current ? cc.colAccent : cc.colDim
      }
      Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        text: lr.label
        font.family: cc.fontFamily
        font.pixelSize: Style.font.bodySmall
        font.bold: lr.current
        color: lr.current ? cc.colAccent : cc.colForeground
        elide: Text.ElideRight
      }
      Text {
        textFormat: Text.PlainText
        text: lr.detail
        visible: text !== ""
        font.family: cc.fontFamily
        font.pixelSize: Style.font.caption
        color: lr.detailColor
      }
    }
    MouseArea {
      id: lrArea
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: lr.clicked()
    }
  }

  component ListBox: BorderSurface {
    default property alias rows: rowsColumn.data
    property real maxHeight: Style.space(220)
    Layout.fillWidth: true
    implicitHeight: Math.min(rowsColumn.implicitHeight + Style.space(8), maxHeight)
    radius: Math.min(Style.space(8), cc.cardRadius)
    color: cc.colSurface
    borderSpec: Border.flat(cc.colBorder, Style.normalBorderWidth)
    clip: true
    Flickable {
      anchors.fill: parent
      anchors.margins: Style.space(4)
      contentHeight: rowsColumn.implicitHeight
      boundsBehavior: Flickable.StopAtBounds
      ColumnLayout {
        id: rowsColumn
        width: parent.width
        spacing: 0
      }
    }
  }

  component ChipGroup: Flow {
    id: cg
    property var options: []
    property string value: ""
    signal changed(string value)
    Layout.fillWidth: true
    spacing: Style.space(6)

    Repeater {
      model: cg.options
      delegate: Button {
        required property var modelData
        readonly property string optVal: typeof modelData === "object" ? String(modelData.value) : String(modelData)
        readonly property string optLabel: typeof modelData === "object" && modelData.label !== undefined ? String(modelData.label) : optVal
        text: optLabel
        bordered: true
        selected: optVal === cg.value
        foreground: cc.colForeground
        accent: cc.colAccent
        fontFamily: cc.fontFamily
        fontSize: Style.font.caption
        verticalPadding: Style.spacing.xs
        onClicked: cg.changed(optVal)
      }
    }
  }

  component SectionCaption: Text {
    Layout.fillWidth: true
    textFormat: Text.PlainText
    font.family: cc.fontFamily
    font.pixelSize: Style.font.caption
    font.bold: true
    font.letterSpacing: 1
    color: cc.colDim
  }

  component CompactToggle: BorderSurface {
    id: ct
    property string glyph: ""
    property string title: ""
    property bool active: false
    property bool available: true
    signal toggled()

    Layout.fillWidth: true
    Layout.preferredWidth: 1
    Layout.preferredHeight: Style.space(32)
    radius: Math.min(Style.space(10), cc.cardRadius + Style.space(4))
    color: active ? cc.colAccent : (ctArea.containsMouse ? cc.colSurfaceHover : cc.colSurface)
    borderSpec: Border.flat(active ? cc.colAccent : cc.colBorder, Style.normalBorderWidth)
    opacity: available ? 1 : 0.45

    readonly property color ink: active ? Commons.Color.background : cc.colForeground

    MouseArea {
      id: ctArea
      anchors.fill: parent
      hoverEnabled: true
      enabled: ct.available
      cursorShape: ct.available ? Qt.PointingHandCursor : Qt.ArrowCursor
      onClicked: ct.toggled()
    }

    RowLayout {
      anchors.fill: parent
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(10)
      spacing: Style.space(6)

      Glyph {
        text: ct.glyph
        color: ct.ink
        font.pixelSize: Style.font.body
      }
      Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        text: ct.title
        font.family: cc.fontFamily
        font.pixelSize: Style.font.caption
        font.bold: true
        color: ct.ink
        elide: Text.ElideRight
      }
    }
  }

  component DisplayLayoutMap: Item {
    id: map
    Layout.fillWidth: true

    readonly property var bounds: {
      var rects = monitorPanel.shownRects || []
      var b = { x: 0, y: 0, w: 1, h: 1 }
      if (rects.length === 0) return b
      var right = -Infinity
      var bottom = -Infinity
      b.x = Infinity
      b.y = Infinity
      for (var i = 0; i < rects.length; i++) {
        b.x = Math.min(b.x, rects[i].x)
        b.y = Math.min(b.y, rects[i].y)
        right = Math.max(right, rects[i].x + rects[i].w)
        bottom = Math.max(bottom, rects[i].y + rects[i].h)
      }
      b.w = Math.max(1, right - b.x)
      b.h = Math.max(1, bottom - b.y)
      return b
    }
    readonly property real ratio: Math.min(width * 0.85 / bounds.w, Style.space(96) / bounds.h)
    readonly property real stackStep: Style.space(6)
    readonly property int stackDepth: {
      var depth = 0
      var rects = monitorPanel.shownRects || []
      for (var i = 0; i < rects.length; i++)
        depth = Math.max(depth, (monitorPanel.mirroredBy[rects[i].name] || []).length)
      return depth
    }
    implicitHeight: Math.max(Style.space(48), bounds.h * ratio + stackDepth * stackStep + Style.space(8))
    readonly property real offsetX: (width - bounds.w * ratio - stackDepth * stackStep) / 2
    readonly property real offsetY: (height - bounds.h * ratio + stackDepth * stackStep) / 2

    Repeater {
      model: monitorPanel.shownRects || []

      Rectangle {
        id: screenRect
        required property var modelData

        readonly property bool isCurrent: monitorPanel.layoutMovable && !!cc.activeDisplay && cc.activeDisplay.name === modelData.name
        property real dragX: 0
        property real dragY: 0
        property real pressX: 0
        property real pressY: 0
        readonly property bool dragging: dragX !== 0 || dragY !== 0

        x: map.offsetX + (modelData.x - map.bounds.x) * map.ratio + dragX
        y: map.offsetY + (modelData.y - map.bounds.y) * map.ratio + dragY
        width: Math.max(4, modelData.w * map.ratio - 2)
        height: Math.max(4, modelData.h * map.ratio - 2)
        z: dragging ? 1 : 0
        radius: Math.min(Style.space(4), cc.cardRadius)
        color: isCurrent ? Qt.rgba(cc.colAccent.r, cc.colAccent.g, cc.colAccent.b, 0.25) : cc.colSurface
        border.width: isCurrent ? 2 : 1
        border.color: isCurrent ? cc.colAccent : cc.colBorder

        Repeater {
          model: monitorPanel.mirroredBy[screenRect.modelData.name] || []

          Rectangle {
            required property int index
            x: (index + 1) * map.stackStep
            y: -(index + 1) * map.stackStep
            z: -1 - index
            width: screenRect.width
            height: screenRect.height
            radius: screenRect.radius
            color: cc.colSurface
            border.width: 1
            border.color: cc.colBorder
          }
        }

        Text {
          anchors.centerIn: parent
          width: parent.width - Style.space(6)
          horizontalAlignment: Text.AlignHCenter
          textFormat: Text.PlainText
          text: [screenRect.modelData.name].concat(monitorPanel.mirroredBy[screenRect.modelData.name] || []).join(" + ")
          color: cc.colForeground
          font.family: cc.fontFamily
          font.pixelSize: Style.font.caption
          font.bold: screenRect.isCurrent
          elide: Text.ElideRight
        }

        MouseArea {
          readonly property bool canDrag: monitorPanel.layoutMovable && !monitorPanel.pendingRects
          anchors.fill: parent
          cursorShape: !canDrag ? Qt.ArrowCursor : (pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor)
          preventStealing: true
          onPressed: function(mouse) {
            var point = mapToItem(map, mouse.x, mouse.y)
            screenRect.pressX = point.x
            screenRect.pressY = point.y
          }
          onPositionChanged: function(mouse) {
            if (!canDrag || !(pressedButtons & Qt.LeftButton)) return
            var point = mapToItem(map, mouse.x, mouse.y)
            screenRect.dragX = point.x - screenRect.pressX
            screenRect.dragY = point.y - screenRect.pressY
          }
          onReleased: {
            var name = screenRect.modelData.name
            var moved = Math.abs(screenRect.dragX) + Math.abs(screenRect.dragY) > 3
            var x = map.bounds.x + (screenRect.x - map.offsetX) / map.ratio
            var y = map.bounds.y + (screenRect.y - map.offsetY) / map.ratio
            screenRect.dragX = 0
            screenRect.dragY = 0
            var snap = Style.space(8) / map.ratio
            if (moved) monitorPanel.applyLayout(function() { return MonitorModel.dropDisplay(monitorPanel.layoutRects, name, x, y, snap) })
            else monitorPanel.selectDisplay(name)
          }
          onCanceled: {
            screenRect.dragX = 0
            screenRect.dragY = 0
          }
        }
      }
    }
  }

  component VolumeRow: RowLayout {
    id: vr
    property string glyph: ""
    property real value: 0
    property bool muted: false
    property bool available: true
    property bool isExpanded: false
    signal moved(real v)
    signal muteToggled()
    signal expandToggled()
    Layout.fillWidth: true
    spacing: Style.space(6)

    IconButton {
      glyph: vr.glyph
      opacity: vr.muted ? 0.5 : 1
      onClicked: vr.muteToggled()
    }
    PanelSlider {
      bar: cc.bar
      Layout.fillWidth: true
      Layout.preferredHeight: Style.space(24)
      minimum: 0
      maximum: 1
      step: 0.05
      value: vr.value
      enabled: vr.available
      opacity: vr.muted ? 0.5 : 1
      onMoved: function(v) { vr.moved(v) }
      onRightClicked: vr.muteToggled()
    }
    Text {
      Layout.preferredWidth: Style.space(34)
      horizontalAlignment: Text.AlignRight
      textFormat: Text.PlainText
      text: vr.muted ? "Muted" : Math.round(vr.value * 100) + "%"
      font.family: cc.fontFamily
      font.pixelSize: Style.font.caption
      color: cc.colDim
    }
    IconButton {
      glyph: vr.isExpanded ? "󰅃" : "󰅀"
      onClicked: vr.expandToggled()
    }
  }

  // -------------------------------------------------------------- layout

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(8)

    Tile {
      glyph: netPanel.icon
      title: "Wi-Fi"
      subtitle: cc.networkLabel
      active: cc.wifiOn
      expandable: true
      isExpanded: cc.expanded === "network"
      onToggled: netPanel.toggleNetwork()
      onExpandToggled: cc.toggleExpanded("network")
    }

    Tile {
      glyph: btPanel.icon || "󰂲"
      title: "Bluetooth"
      subtitle: cc.btLabel
      active: cc.btOn
      expandable: true
      isExpanded: cc.expanded === "bluetooth"
      onToggled: btPanel.toggleBluetooth()
      onExpandToggled: cc.toggleExpanded("bluetooth")
    }
  }

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(8)

    CompactToggle {
      glyph: cc.dnd ? "󰂛" : "󰂚"
      title: "Do Not Disturb"
      active: cc.dnd
      onToggled: cc.toggleDnd()
    }

    CompactToggle {
      glyph: "󰔎"
      title: "Night Light"
      active: cc.nightOn
      available: cc.nightKnown
      onToggled: cc.toggleNight()
    }
  }

  ListBox {
    visible: cc.expanded === "network"
    maxHeight: Style.space(260)

    ListRow {
      visible: netPanel.hasCaptivePortal
      glyph: "󰤩"
      label: "Sign in to Wi-Fi network"
      detail: "Open"
      detailColor: Commons.Color.urgent
      onClicked: netPanel.openCaptivePortal()
    }

    ListRow {
      visible: netPanel.wifiNetworks.length === 0
      label: !cc.wifiDevice ? "No Wi-Fi adapter" : (cc.wifiOn ? "Scanning…" : "Wi-Fi is off")
    }

    Repeater {
      model: cc.expanded === "network" ? netPanel.wifiNetworks : []
      delegate: ColumnLayout {
        required property var modelData
        required property int index

        readonly property string sectionTitle: netPanel.wifiSectionTitle(index)
        readonly property bool isBusy: netPanel.actionKind !== "" && netPanel.actionSsid === modelData.ssid
        readonly property bool isFailed: netPanel.failureReason !== "" && netPanel.failureSsid === modelData.ssid
        readonly property bool secured: netPanel.requiresCredentials(modelData.security)
        readonly property bool canForget: netPanel.canForgetNetwork(modelData) && !netPanel.busy

        Connections {
          target: netPanel.networkForSsid(modelData.ssid)
          function onConnectionFailed(reason) {
            var ours = netPanel.actionKind === "connect" && netPanel.actionSsid === (modelData.ssid || "")
            netPanel.failNetworkAction(netPanel.networkForSsid(modelData.ssid), reason)
            if (ours && netPanel.shouldRepromptPassphrase(reason, secured, netPanel.isEnterpriseSecurity(modelData.security)))
              netPanel.openPasswordPrompt(modelData.ssid)
          }
        }

        Layout.fillWidth: true
        spacing: 0

        Text {
          visible: sectionTitle !== ""
          Layout.fillWidth: true
          Layout.leftMargin: Style.space(8)
          Layout.rightMargin: Style.space(8)
          Layout.topMargin: index > 0 ? Style.space(6) : Style.space(2)
          Layout.bottomMargin: Style.space(2)
          textFormat: Text.PlainText
          text: sectionTitle
          font.family: cc.fontFamily
          font.pixelSize: Style.font.caption
          font.bold: true
          font.letterSpacing: 1
          color: cc.colDim
        }

        BorderSurface {
          Layout.fillWidth: true
          implicitHeight: Style.space(28)
          radius: Math.min(Style.space(6), cc.cardRadius)
          color: wifiRowHover.hovered ? cc.colBorder : "transparent"

          HoverHandler { id: wifiRowHover }

          MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: cc.activateWifi(modelData)
          }

          RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Style.space(8)
            anchors.rightMargin: Style.space(6)
            spacing: Style.space(8)

            Glyph {
              text: modelData.connected ? "󰄬" : (secured && !modelData.known ? "󰌾" : netPanel.wifiIconFor(modelData.signal))
              color: modelData.connected || netPanel.passwordSsid === modelData.ssid ? cc.colAccent : cc.colDim
            }

            Text {
              Layout.fillWidth: true
              textFormat: Text.PlainText
              text: modelData.ssid
              font.family: cc.fontFamily
              font.pixelSize: Style.font.bodySmall
              font.bold: modelData.connected || netPanel.passwordSsid === modelData.ssid
              color: modelData.connected || netPanel.passwordSsid === modelData.ssid ? cc.colAccent : cc.colForeground
              elide: Text.ElideRight
            }

            Text {
              textFormat: Text.PlainText
              text: isBusy
                ? (netPanel.actionKind === "disconnect" ? "Disconnecting…" : (netPanel.actionKind === "forget" ? "Forgetting…" : "Connecting…"))
                : (isFailed ? netPanel.failureReason
                  : (modelData.connected ? "Connected" : (modelData.known ? "Saved" : modelData.signal + "%")))
              visible: text !== ""
              font.family: cc.fontFamily
              font.pixelSize: Style.font.caption
              color: isFailed ? Commons.Color.urgent : (isBusy ? cc.colForeground : cc.colDim)
            }

            PanelActionButton {
              visible: canForget && wifiRowHover.hovered
              iconText: "󰅙"
              tooltipText: "Forget"
              foreground: cc.colDim
              hoverColor: cc.colForeground
              fontFamily: cc.fontFamily
              fontSize: Style.font.caption
              onClicked: netPanel.forget(modelData)
            }
          }
        }
      }
    }
  }

  // Kept outside the scrollable ListBox so the passphrase field stays visible
  // regardless of how many networks are in range and keeps focus across scans.
  BorderSurface {
    visible: cc.expanded === "network" && netPanel.passwordSsid !== ""
    Layout.fillWidth: true
    implicitHeight: passColumn.implicitHeight + Style.space(16) + borderTop + borderBottom
    radius: Math.min(Style.space(8), cc.cardRadius)
    color: cc.colSurface
    borderSpec: Border.flat(cc.colAccent, Style.normalBorderWidth)

    ColumnLayout {
      id: passColumn
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.margins: Style.space(8)
      spacing: Style.space(6)

      RowLayout {
        Layout.fillWidth: true
        spacing: Style.space(6)

        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: "Join " + netPanel.passwordSsid
          font.family: cc.fontFamily
          font.pixelSize: Style.font.caption
          font.bold: true
          color: cc.colForeground
          elide: Text.ElideRight
        }

        PanelActionButton {
          iconText: "✕"
          fontSize: Style.font.caption
          tooltipText: "Cancel"
          foreground: cc.colDim
          fontFamily: cc.fontFamily
          enabled: !netPanel.busy
          onClicked: netPanel.cancelPasswordPrompt()
        }
      }

      TextField {
        id: idField
        visible: cc.passwordEnterprise
        Layout.fillWidth: true
        placeholderText: "Username"
        foreground: cc.colForeground
        accent: cc.colAccent
        font.pixelSize: Style.font.bodySmall
        verticalPadding: Style.spacing.xs
        enabled: !netPanel.busy
        onAccepted: passField.forceActiveFocus()
        Keys.onEscapePressed: function(event) {
          event.accepted = true
          if (!netPanel.busy) netPanel.cancelPasswordPrompt()
        }
      }

      RowLayout {
        Layout.fillWidth: true
        spacing: Style.space(6)

        TextField {
          id: passField
          Layout.fillWidth: true
          password: true
          revealed: cc.passRevealed
          placeholderText: "Passphrase"
          foreground: cc.colForeground
          accent: cc.colAccent
          font.pixelSize: Style.font.bodySmall
          verticalPadding: Style.spacing.xs
          enabled: !netPanel.busy
          onAccepted: cc.submitPassphrase()
          Keys.onEscapePressed: function(event) {
            event.accepted = true
            if (!netPanel.busy) netPanel.cancelPasswordPrompt()
          }
        }

        PanelActionButton {
          iconText: cc.passRevealed ? "󰈉" : "󰈈"
          tooltipText: cc.passRevealed ? "Hide password" : "Show password"
          foreground: cc.colForeground
          fontFamily: cc.fontFamily
          enabled: !netPanel.busy
          onClicked: cc.passRevealed = !cc.passRevealed
        }

        Button {
          text: netPanel.busy ? "Joining…" : "Join"
          bordered: true
          enabled: !netPanel.busy && passField.text.length > 0 && (!cc.passwordEnterprise || idField.text.trim().length > 0)
          opacity: enabled ? 1 : 0.45
          foreground: cc.colForeground
          accent: cc.colAccent
          fontFamily: cc.fontFamily
          fontSize: Style.font.caption
          verticalPadding: Style.spacing.xs
          onClicked: cc.submitPassphrase()
        }
      }

      Text {
        visible: netPanel.failureReason !== "" && netPanel.failureSsid === netPanel.passwordSsid
        Layout.fillWidth: true
        textFormat: Text.PlainText
        text: netPanel.failureReason
        font.family: cc.fontFamily
        font.pixelSize: Style.font.caption
        color: Commons.Color.urgent
        wrapMode: Text.WordWrap
      }
    }
  }

  ListBox {
    visible: cc.expanded === "bluetooth"
    maxHeight: Style.space(260)

    ListRow {
      visible: !cc.adapter || !cc.btOn || btListModel.count === 0
      label: !cc.adapter ? "No Bluetooth adapter" : (!cc.btOn ? "Bluetooth is off" : "Scanning for devices…")
    }

    Repeater {
      model: btListModel
      delegate: ColumnLayout {
        required property string deviceKey
        required property int index

        readonly property var entry: cc.btRowsByKey.get(deviceKey)
        readonly property var dev: entry ? entry.dev : null
        readonly property string section: entry ? entry.section : ""
        readonly property string sectionTitle: cc.btSectionTitle(index)
        readonly property bool isGroup: !!(dev && dev.groupKey)
        readonly property bool isConnected: !!(dev && dev.connected)
        readonly property int devState: dev && dev.state !== undefined ? dev.state : -1
        readonly property string action: dev && !isGroup ? btPanel.pendingAction(dev.address) : ""
        readonly property bool isBusy: action !== "" || devState === 2 || devState === 3 || !!(dev && dev.pairing)
        readonly property bool canForget: !isGroup && !isBusy && (section === "connected" || section === "known")
        readonly property string detailText: {
          if (!dev || isGroup) return ""
          if (action === "forgetting") return "Forgetting…"
          if (action === "disconnecting" || devState === 2) return "Disconnecting…"
          if (action === "connecting" || devState === 3 || dev.pairing === true) return "Connecting…"
          if (isConnected) {
            return (dev.batteryAvailable ? Math.round(dev.battery * 100) + "% · " : "") + "Connected"
          }
          if (dev.showAddress) return dev.address
          return section === "known" ? "Connect" : "Pair"
        }

        Layout.fillWidth: true
        spacing: 0

        Text {
          visible: sectionTitle !== ""
          Layout.fillWidth: true
          Layout.leftMargin: Style.space(8)
          Layout.rightMargin: Style.space(8)
          Layout.topMargin: index > 0 ? Style.space(6) : Style.space(2)
          Layout.bottomMargin: Style.space(2)
          textFormat: Text.PlainText
          text: sectionTitle.toUpperCase()
          font.family: cc.fontFamily
          font.pixelSize: Style.font.caption
          font.bold: true
          font.letterSpacing: 1
          color: cc.colDim
        }

        BorderSurface {
          Layout.fillWidth: true
          implicitHeight: Style.space(28)
          radius: Math.min(Style.space(6), cc.cardRadius)
          color: btRowHover.hovered ? cc.colBorder : "transparent"

          HoverHandler { id: btRowHover }

          MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.LeftButton | Qt.RightButton
            cursorShape: Qt.PointingHandCursor
            onClicked: function(mouse) {
              if (!dev) return
              if (mouse.button === Qt.RightButton) {
                if (isConnected) cc.activateBluetooth(dev)
                else if (section === "known") cc.forgetBluetooth(dev)
                return
              }
              cc.activateBluetooth(dev)
            }
          }

          RowLayout {
            anchors.fill: parent
            anchors.leftMargin: Style.space(8)
            anchors.rightMargin: Style.space(6)
            spacing: Style.space(8)

            Glyph {
              text: isGroup ? (dev.expanded ? "⌄" : "›") : (isConnected ? "󰂱" : "󰂯")
              color: isConnected ? cc.colAccent : cc.colDim
            }

            Text {
              Layout.fillWidth: true
              textFormat: Text.PlainText
              text: !dev ? "" : (isGroup
                ? btPanel.deviceLabel(dev) + " (" + dev.groupCount + ")"
                : (btPanel.deviceLabel(dev) || dev.address))
              font.family: cc.fontFamily
              font.pixelSize: Style.font.bodySmall
              font.bold: isConnected
              color: isConnected ? cc.colAccent : cc.colForeground
              elide: Text.ElideRight
            }

            Text {
              textFormat: Text.PlainText
              text: detailText
              visible: text !== ""
              font.family: cc.fontFamily
              font.pixelSize: Style.font.caption
              color: isBusy ? cc.colForeground : cc.colDim
            }

            PanelActionButton {
              visible: canForget && btRowHover.hovered
              iconText: "󰅙"
              tooltipText: "Forget"
              foreground: cc.colDim
              hoverColor: cc.colForeground
              fontFamily: cc.fontFamily
              fontSize: Style.font.caption
              onClicked: cc.forgetBluetooth(dev)
            }
          }
        }
      }
    }

    Text {
      visible: cc.btPanelActive && btListModel.count > 0 && btPanel.discoveredRows.length === 0
      Layout.fillWidth: true
      Layout.leftMargin: Style.space(8)
      Layout.rightMargin: Style.space(8)
      Layout.topMargin: Style.space(4)
      Layout.bottomMargin: Style.space(2)
      textFormat: Text.PlainText
      text: "Scanning for nearby devices…"
      font.family: cc.fontFamily
      font.pixelSize: Style.font.caption
      color: cc.colDim
    }
  }

  RowLayout {
    Layout.fillWidth: true
    spacing: Style.space(6)

    IconButton {
      glyph: "󰃠"
      opacity: cc.hasBrightness ? 1 : 0.5
      onClicked: cc.toggleExpanded("display")
    }
    PanelSlider {
      bar: cc.bar
      Layout.fillWidth: true
      Layout.preferredHeight: Style.space(24)
      minimum: 1
      maximum: 100
      step: 5
      value: cc.hasBrightness ? cc.displayBrightness : 0
      enabled: cc.hasBrightness
      opacity: cc.hasBrightness ? 1 : 0.45
      onMoved: function(v) { if (cc.activeDisplay) monitorPanel.previewBrightness(cc.activeDisplay.name, v) }
    }
    Text {
      Layout.preferredWidth: Style.space(34)
      horizontalAlignment: Text.AlignRight
      textFormat: Text.PlainText
      text: cc.hasBrightness ? cc.displayBrightness + "%" : "--"
      font.family: cc.fontFamily
      font.pixelSize: Style.font.caption
      color: cc.colDim
    }
    IconButton {
      glyph: cc.expanded === "display" ? "󰅃" : "󰅀"
      onClicked: cc.toggleExpanded("display")
    }
  }

  ListBox {
    visible: cc.expanded === "display"
    maxHeight: Style.space(340)

    ColumnLayout {
      Layout.fillWidth: true
      Layout.margins: Style.space(6)
      spacing: Style.space(10)

      ChipGroup {
        visible: monitorPanel.segments.length > 1
        options: {
          var opts = []
          var segs = monitorPanel.segments || []
          for (var i = 0; i < segs.length; i++)
            opts.push({ value: segs[i].name, label: segs[i].title })
          return opts
        }
        value: cc.activeDisplay ? cc.activeDisplay.name : ""
        onChanged: function(name) { monitorPanel.selectDisplay(name) }
      }

      RowLayout {
        visible: !!cc.activeDisplay
        Layout.fillWidth: true
        spacing: Style.space(6)

        Text {
          textFormat: Text.PlainText
          text: cc.activeDisplay ? cc.activeDisplay.title : ""
          font.family: cc.fontFamily
          font.pixelSize: Style.font.bodySmall
          font.bold: true
          color: cc.colForeground
        }
        Item { Layout.fillWidth: true }
        Text {
          textFormat: Text.PlainText
          text: cc.activeDisplay ? cc.activeDisplay.specs : ""
          font.family: cc.fontFamily
          font.pixelSize: Style.font.caption
          color: cc.colDim
          elide: Text.ElideRight
        }
      }

      ColumnLayout {
        visible: !!cc.activeDisplay && cc.activeDisplay.scales.length > 0
        Layout.fillWidth: true
        spacing: Style.space(4)
        SectionCaption { text: "SCALE" }
        ChipGroup {
          options: {
            if (!cc.activeDisplay) return []
            var opts = []
            for (var i = 0; i < cc.activeDisplay.scales.length; i++)
              opts.push({ value: cc.activeDisplay.scales[i], label: cc.activeDisplay.scales[i] + "×" })
            return opts
          }
          value: cc.activeDisplay && cc.activeDisplay.scaleIndex >= 0 ? cc.activeDisplay.scales[cc.activeDisplay.scaleIndex] : ""
          onChanged: function(s) { if (cc.activeDisplay) monitorPanel.setScale(cc.activeDisplay.name, s) }
        }
      }

      ColumnLayout {
        visible: !!cc.activeDisplay && cc.activeDisplay.resolutions.length > 0
        Layout.fillWidth: true
        spacing: Style.space(4)
        SectionCaption { text: "RESOLUTION" }
        ChipGroup {
          options: {
            if (!cc.activeDisplay) return []
            var opts = []
            for (var i = 0; i < cc.activeDisplay.resolutions.length; i++)
              opts.push({ value: cc.activeDisplay.resolutions[i], label: MonitorModel.resolutionLabel(cc.activeDisplay.resolutions[i]) })
            return opts
          }
          value: cc.activeDisplay ? cc.activeDisplay.current : ""
          onChanged: function(r) { if (cc.activeDisplay) monitorPanel.setResolution(cc.activeDisplay.name, r) }
        }
      }

      ColumnLayout {
        visible: !!cc.activeDisplay && cc.activeDisplay.refreshes.length > 0
        Layout.fillWidth: true
        spacing: Style.space(4)
        SectionCaption { text: "REFRESH RATE" }
        ChipGroup {
          options: {
            if (!cc.activeDisplay) return []
            var opts = []
            for (var i = 0; i < cc.activeDisplay.refreshes.length; i++)
              opts.push({ value: cc.activeDisplay.refreshes[i].rate, label: cc.activeDisplay.refreshes[i].label + " Hz" })
            return opts
          }
          value: cc.activeRefreshRate
          onChanged: function(rate) { if (cc.activeDisplay) monitorPanel.setResolution(cc.activeDisplay.name, cc.activeDisplay.current + "@" + rate) }
        }
      }

      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.space(4)
        RowLayout {
          Layout.fillWidth: true
          SectionCaption { text: "TEXT SIZE" }
          Text {
            textFormat: Text.PlainText
            text: monitorPanel.displayedTextPx() + " px"
            font.family: cc.fontFamily
            font.pixelSize: Style.font.caption
            color: cc.colDim
          }
        }
        PanelSlider {
          bar: cc.bar
          Layout.fillWidth: true
          Layout.preferredHeight: Style.space(22)
          minimum: 0
          maximum: Math.max(0, monitorPanel.textSizeStops.length - 1)
          step: 1
          value: monitorPanel.currentTextIndex()
          onMoved: function(v) { monitorPanel.applyTextSizeStop(v) }
        }
      }

      ColumnLayout {
        visible: monitorPanel.layoutShown
        Layout.fillWidth: true
        spacing: Style.space(4)

        RowLayout {
          Layout.fillWidth: true
          SectionCaption { text: "ARRANGEMENT" }
          Text {
            visible: monitorPanel.layoutMovable
            textFormat: Text.PlainText
            text: "Drag to arrange"
            font.family: cc.fontFamily
            font.pixelSize: Style.font.caption
            color: cc.colDim
          }
        }

        DisplayLayoutMap {}

        ChipGroup {
          visible: monitorPanel.mirrorAvailable
          options: [
            { value: "extend", label: "Extend" },
            { value: "mirror", label: "Mirror" }
          ]
          value: monitorPanel.mirrorEnabled ? "mirror" : "extend"
          onChanged: function(m) { monitorPanel.setMirror(m === "mirror") }
        }
      }

      ColumnLayout {
        visible: !!cc.activeDisplay
        Layout.fillWidth: true
        spacing: Style.space(4)
        SectionCaption { text: "ROTATION" }
        ChipGroup {
          options: [
            { value: "0", label: "0°" },
            { value: "90", label: "90°" },
            { value: "180", label: "180°" },
            { value: "270", label: "270°" }
          ]
          value: String(cc.activeDisplayTransform * 90)
          onChanged: function(deg) { if (cc.activeDisplay) monitorPanel.setRotation(cc.activeDisplay.name, Number(deg)) }
        }
      }
    }
  }

  VolumeRow {
    glyph: audioPanel.outputIcon()
    value: audioPanel.outputVolume
    muted: audioPanel.outputMuted
    available: audioPanel.hasOutput
    isExpanded: cc.expanded === "output"
    onMoved: function(v) { audioPanel.setOutputVolume(v) }
    onMuteToggled: audioPanel.toggleOutputMute()
    onExpandToggled: cc.toggleExpanded("output")
  }

  RowLayout {
    visible: cc.hasListeningModes
    Layout.fillWidth: true
    spacing: Style.space(8)

    ButtonGroup {
      options: cc.airpodsModeOptions
      value: cc.airpodsState.mode || ""
      foreground: cc.colForeground
      accent: cc.colAccent
      fontFamily: cc.fontFamily
      fontSize: Style.font.caption
      focusable: false
      onChanged: function(mode) { cc.setAirpodsMode(mode) }
    }

    Item { Layout.fillWidth: true }

    Text {
      visible: cc.airpodsBattery !== ""
      textFormat: Text.PlainText
      text: cc.airpodsBattery
      font.family: cc.fontFamily
      font.pixelSize: Style.font.caption
      color: cc.colDim
    }
  }

  ListBox {
    visible: cc.expanded === "output"
    Repeater {
      model: cc.sinkRows
      delegate: ListRow {
        required property var modelData
        readonly property var node: audioPanel.nodeFor(modelData)
        glyph: audioPanel.sinkGlyph(node)
        label: audioPanel.sinkLabel(node)
        current: AudioModel.isActiveSink(audioPanel.sink, node, audioPanel.selectedSinkName)
        onClicked: if (node) audioPanel.setDefaultSink(node)
      }
    }
  }

  VolumeRow {
    glyph: audioPanel.inputIcon()
    value: audioPanel.inputVolume
    muted: audioPanel.inputMuted
    available: audioPanel.hasInput
    isExpanded: cc.expanded === "input"
    onMoved: function(v) { audioPanel.setInputVolume(v) }
    onMuteToggled: audioPanel.toggleInputMute()
    onExpandToggled: cc.toggleExpanded("input")
  }

  ListBox {
    visible: cc.expanded === "input"
    Repeater {
      model: cc.sourceRows
      delegate: ListRow {
        required property var modelData
        readonly property var node: audioPanel.nodeFor(modelData)
        glyph: audioPanel.sourceGlyph(node)
        label: audioPanel.nodeLabel(node)
        current: !!node && !!audioPanel.source && node.id === audioPanel.source.id
        onClicked: if (node) audioPanel.setDefaultSource(node)
      }
    }
  }

  BorderSurface {
    visible: cc.hasMedia
    Layout.fillWidth: true
    implicitHeight: Style.space(56)
    radius: Math.min(Style.space(12), cc.cardRadius + Style.space(6))
    color: cc.colSurface
    borderSpec: Border.flat(cc.colBorder, Style.normalBorderWidth)

    RowLayout {
      anchors.fill: parent
      anchors.margins: Style.space(8)
      spacing: Style.space(10)

      Item {
        Layout.preferredWidth: Style.space(40)
        Layout.preferredHeight: Style.space(40)
        Image {
          id: art
          anchors.fill: parent
          source: cc.hasMedia ? (cc.player.trackArtUrl || "") : ""
          fillMode: Image.PreserveAspectCrop
          asynchronous: true
          sourceSize.width: Style.space(80)
          sourceSize.height: Style.space(80)
          visible: status === Image.Ready
        }
        Glyph {
          anchors.centerIn: parent
          visible: art.status !== Image.Ready
          text: "󰝚"
          font.pixelSize: Style.font.title
          color: cc.colDim
        }
      }

      ColumnLayout {
        Layout.fillWidth: true
        spacing: 0
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: cc.hasMedia ? (cc.player.trackTitle || cc.player.identity || "") : ""
          font.family: cc.fontFamily
          font.pixelSize: Style.font.bodySmall
          font.bold: true
          color: cc.colForeground
          elide: Text.ElideRight
        }
        Text {
          Layout.fillWidth: true
          textFormat: Text.PlainText
          text: cc.hasMedia ? (cc.player.trackArtist || "") : ""
          visible: text !== ""
          font.family: cc.fontFamily
          font.pixelSize: Style.font.caption
          color: cc.colDim
          elide: Text.ElideRight
        }
      }

      IconButton {
        glyph: "󰒮"
        opacity: cc.hasMedia && cc.player.canGoPrevious ? 1 : 0.4
        onClicked: if (cc.hasMedia && cc.player.canGoPrevious) cc.player.previous()
      }
      IconButton {
        glyph: cc.playing ? "󰏤" : "󰐊"
        glyphSize: Style.font.title
        opacity: cc.hasMedia && cc.player.canTogglePlaying ? 1 : 0.4
        onClicked: if (cc.hasMedia && cc.player.canTogglePlaying) cc.player.togglePlaying()
      }
      IconButton {
        glyph: "󰒭"
        opacity: cc.hasMedia && cc.player.canGoNext ? 1 : 0.4
        onClicked: if (cc.hasMedia && cc.player.canGoNext) cc.player.next()
      }
    }
  }
}
