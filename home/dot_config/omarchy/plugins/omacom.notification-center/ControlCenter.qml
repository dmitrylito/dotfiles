// Control-center block at the top of the notification-center popup: Wi-Fi,
// Bluetooth, DND and night-light tiles, output/input volume, and now playing.
// It stands in for the separate network, Bluetooth and audio bar buttons, so a
// tile's chevron expands an inline list rather than opening those panels: a
// bar-widget panel can only be summoned while its widget sits on the bar.
//
// No Repeater here holds a PipeWire, BlueZ or NetworkManager object. Rows are
// primitive snapshots refreshed on a timer, and every action looks the live
// object up again at click time. A delegate still bound to a PwNode that
// PipeWire removed mid-signal segfaults the shell (see the first-party audio
// panel), and the same discipline costs nothing for the other two.

import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Networking
import Quickshell.Services.Mpris
import Quickshell.Services.Pipewire
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "file:///usr/share/omarchy/shell/plugins/panels/bluetooth" as OfficialBluetooth
import "file:///usr/share/omarchy/shell/plugins/panels/bluetooth/Model.js" as BluetoothModel

ColumnLayout {
  id: cc

  property QtObject bar: null
  property bool open: false
  property bool dnd: false
  signal dndToggleRequested()

  property color colForeground: Commons.Color.foreground
  property color colDim: Qt.darker(Commons.Color.foreground, 1.4)
  property color colBorder: Style.normalBorderFor(Commons.Color.foreground, Commons.Color.accent)
  property color colSurface: Style.normalFillFor(Commons.Color.foreground, Commons.Color.accent)
  property color colAccent: Commons.Color.accent
  property int cardRadius: Style.cornerRadius
  readonly property string fontFamily: bar ? bar.fontFamily : ""

  // "", "network", "bluetooth", "output" or "input".
  property string expanded: ""
  // The popup's key catcher must stand down while the passphrase field has focus.
  readonly property bool editing: passwordSsid !== ""

  spacing: Style.space(8)

  onOpenChanged: {
    if (!open) {
      expanded = ""
      cancelPasswordPrompt()
      wifiError = ""
    } else {
      refreshMute()
      refreshNight()
      resolveVolumeSink()
    }
    syncScanner()
  }
  onExpandedChanged: {
    cancelPasswordPrompt()
    wifiError = ""
    syncScanner()
    refreshLists()
  }

  function toggleExpanded(name) { expanded = expanded === name ? "" : name }

  function refreshLists() {
    if (expanded === "network") snapshotWifi()
    else if (expanded === "output" || expanded === "input") {
      if (!deviceProc.running) deviceProc.running = true
    }
  }

  Timer {
    interval: 2000
    repeat: true
    running: cc.open
    onTriggered: {
      cc.refreshMute()
      cc.refreshNight()
      cc.refreshLists()
    }
  }

  // ------------------------------------------------------------- network

  readonly property var netDevices: Networking.devices ? Networking.devices.values : []
  readonly property var wifiDevice: findDevice(DeviceType.Wifi)
  readonly property var wiredDevice: findDevice(DeviceType.Wired)
  readonly property bool wifiOn: Networking.wifiEnabled
  readonly property var wifiNetworks: wifiDevice && wifiDevice.networks ? wifiDevice.networks.values : []
  readonly property string connectedSsid: {
    for (var i = 0; i < wifiNetworks.length; i++) {
      if (wifiNetworks[i] && wifiNetworks[i].connected) return wifiNetworks[i].name || ""
    }
    return ""
  }
  readonly property bool wiredUp: !!wiredDevice && wiredDevice.connected
  readonly property string networkLabel: {
    var parts = []
    if (wiredUp) parts.push("Ethernet")
    if (connectedSsid !== "") parts.push(connectedSsid)
    if (parts.length > 0) return parts.join(" · ")
    if (!wifiDevice) return "Disconnected"
    return wifiOn ? "Not connected" : "Off"
  }

  function findDevice(type) {
    var fallback = null
    for (var i = 0; i < netDevices.length; i++) {
      var d = netDevices[i]
      if (!d || d.type !== type) continue
      if (d.connected) return d
      if (!fallback) fallback = d
    }
    return fallback
  }

  function needsPassphrase(net) {
    return net.security !== WifiSecurityType.Open && net.security !== WifiSecurityType.Owe
  }

  function isEnterprise(net) {
    return !!net && (net.security === WifiSecurityType.Wpa2Eap || net.security === WifiSecurityType.WpaEap)
  }

  property var wifiRows: []
  property string passwordSsid: ""
  property bool passwordEnterprise: false
  property bool passRevealed: false
  property string wifiActionSsid: ""
  property string wifiActionKind: ""
  property bool wifiActionUsedPassphrase: false
  property bool wifiActionSecured: false
  property bool wifiActionEnterprise: false
  property string wifiError: ""
  readonly property bool wifiBusy: wifiAction.running

  function snapshotWifi() {
    var seen = Object.create(null)
    var heldPlace = Object.create(null)
    if (passwordSsid !== "") {
      for (var h = 0; h < wifiRows.length; h++) heldPlace[wifiRows[h].ssid] = h
    }
    var rows = []
    for (var i = 0; i < wifiNetworks.length; i++) {
      var n = wifiNetworks[i]
      if (!n || !n.name || seen[n.name]) continue
      seen[n.name] = true
      var ssid = String(n.name)
      var strength = Math.round((n.signalStrength || 0) * 100)
      if (ssid in heldPlace) strength = wifiRows[heldPlace[ssid]].strength
      rows.push({
        ssid: ssid,
        connected: !!n.connected,
        known: !!n.known,
        secured: needsPassphrase(n),
        enterprise: isEnterprise(n),
        strength: strength
      })
    }
    rows.sort(function(a, b) {
      if (a.connected !== b.connected) return a.connected ? -1 : 1
      if (a.known !== b.known) return a.known ? -1 : 1
      if (passwordSsid !== "") {
        var aHeld = a.ssid in heldPlace
        var bHeld = b.ssid in heldPlace
        if (aHeld !== bHeld) return aHeld ? -1 : 1
        if (aHeld) return heldPlace[a.ssid] - heldPlace[b.ssid]
      }
      return b.strength - a.strength
    })
    if (JSON.stringify(rows) !== JSON.stringify(wifiRows)) wifiRows = rows
  }

  // scannerEnabled lives on the shared WifiDevice; only release the device this
  // block switched on, so a first-party network panel open elsewhere keeps its scan.
  property var scannerDevice: null
  function syncScanner() {
    var want = open && expanded === "network" && wifiOn ? wifiDevice : null
    if (scannerDevice && scannerDevice !== want) scannerDevice.scannerEnabled = false
    if (want) want.scannerEnabled = true
    scannerDevice = want
  }
  onWifiOnChanged: {
    if (!wifiOn) {
      cancelPasswordPrompt()
      wifiError = ""
    }
    syncScanner()
  }
  onWifiDeviceChanged: syncScanner()
  onWifiNetworksChanged: if (open && expanded === "network") snapshotWifi()

  function focusPasswordInput(selectExisting) {
    Qt.callLater(function() {
      if (!cc.open || cc.expanded !== "network" || cc.passwordSsid === "") return
      var field = cc.passwordEnterprise && !selectExisting ? idField : passField
      field.forceActiveFocus()
      if (selectExisting) field.selectAll()
    })
  }

  function openPasswordPrompt(ssid, enterprise, errorMessage) {
    var same = passwordSsid === ssid
    passwordSsid = ssid
    passwordEnterprise = !!enterprise
    passRevealed = false
    wifiError = errorMessage || ""
    if (!same) {
      idField.text = ""
      passField.text = ""
    }
    focusPasswordInput(same && !!errorMessage)
  }

  function cancelPasswordPrompt() {
    passwordSsid = ""
    passwordEnterprise = false
    passRevealed = false
    idField.text = ""
    passField.text = ""
  }

  function wifiConnectCommand(ssid, extraArgs) {
    var cmd = ["omarchy-network-wifi", "connect"]
    if (extraArgs) {
      for (var i = 0; i < extraArgs.length; i++) cmd.push(extraArgs[i])
    }
    if (wifiDevice && wifiDevice.name) {
      cmd.push("--interface")
      cmd.push(wifiDevice.name)
    }
    cmd.push("--")
    cmd.push(ssid)
    return cmd
  }

  function wifiErrorText(raw, usedPassphrase) {
    var msg = String(raw || "").trim()
    if (msg.indexOf("Secrets were required") >= 0) {
      return usedPassphrase ? "Wrong password" : "Passphrase required"
    }
    msg = msg.replace(/^omarchy-network-wifi:\s*/i, "")
    msg = msg.replace(/^Error:\s*/i, "")
    msg = msg.replace(/^Connection activation failed:\s*/i, "")
    var firstLine = msg.split(/\r?\n/)[0].trim()
    return firstLine || "Failed to connect"
  }

  function runWifiAction(kind, ssid, command, secret, secured, enterprise) {
    if (wifiAction.running) return
    wifiError = ""
    wifiActionKind = kind
    wifiActionSsid = ssid
    wifiActionUsedPassphrase = secret !== undefined
    wifiActionSecured = !!secured
    wifiActionEnterprise = !!enterprise
    wifiAction.sendSecret = secret !== undefined
    wifiAction.secret = secret !== undefined ? secret : ""
    wifiAction.command = command
    wifiAction.running = true
  }

  function activateWifi(row) {
    if (wifiAction.running) return
    wifiError = ""
    if (row.connected) {
      cancelPasswordPrompt()
      var cmd = wifiDevice && wifiDevice.name
        ? ["omarchy-network-wifi", "disconnect", "--", wifiDevice.name]
        : ["omarchy-network-wifi", "disconnect"]
      runWifiAction("disconnect", row.ssid, cmd, undefined, row.secured, row.enterprise)
      return
    }
    if (row.known || !row.secured) {
      cancelPasswordPrompt()
      runWifiAction("connect", row.ssid, wifiConnectCommand(row.ssid), undefined, row.secured, row.enterprise)
      return
    }
    if (passwordSsid === row.ssid) {
      cancelPasswordPrompt()
      return
    }
    openPasswordPrompt(row.ssid, row.enterprise, "")
  }

  function submitPassphrase() {
    if (wifiAction.running || passwordSsid === "") return
    var secret = passField.text
    if (secret === "") return
    var extra = ["--password-stdin"]
    if (passwordEnterprise) {
      var identity = idField.text.trim()
      if (identity === "") {
        idField.forceActiveFocus()
        return
      }
      extra = ["--identity", identity, "--password-stdin"]
    }
    runWifiAction(
      "connect",
      passwordSsid,
      wifiConnectCommand(passwordSsid, extra),
      secret,
      true,
      passwordEnterprise
    )
  }

  // Passphrases travel over stdin, never argv.
  Process {
    id: wifiAction
    property string secret: ""
    property bool sendSecret: false
    stdinEnabled: true
    stderr: StdioCollector { id: wifiActionStderr; waitForEnd: true }
    onStarted: {
      if (sendSecret) write(secret + "\n")
      secret = ""
      sendSecret = false
    }
    onExited: function(exitCode) {
      var ssid = cc.wifiActionSsid
      var kind = cc.wifiActionKind
      var usedPass = cc.wifiActionUsedPassphrase
      var secured = cc.wifiActionSecured
      var enterprise = cc.wifiActionEnterprise
      var errText = String(wifiActionStderr.text || "").trim()
      secret = ""
      sendSecret = false
      cc.wifiActionSsid = ""
      cc.wifiActionKind = ""
      cc.wifiActionUsedPassphrase = false
      cc.wifiActionSecured = false
      cc.wifiActionEnterprise = false

      if (exitCode === 0) {
        cc.wifiError = ""
        if (kind === "connect" && cc.passwordSsid === ssid) cc.cancelPasswordPrompt()
      } else if (cc.open && cc.expanded === "network") {
        var reason = cc.wifiErrorText(errText, usedPass)
        if (kind === "connect" && secured && (usedPass || errText.indexOf("Secrets were required") >= 0)) {
          cc.openPasswordPrompt(ssid, enterprise, reason)
        } else {
          cc.wifiError = reason
        }
      }
      cc.snapshotWifi()
    }
  }

  // ----------------------------------------------------------- bluetooth

  // Mount Omarchy's first-party Bluetooth panel headless so device filtering,
  // duplicate-name grouping, pending actions, omarchy-bluetooth commands, and
  // PipeWire audio-sink switching stay identical to the official panel. bar: null
  // prevents its BarIconButton from registering click targets on the bar, and
  // stubbing open/close/toggle blocks its hidden KeyboardPanel from mapping if
  // anything invokes the omarchy.bluetooth IPC target.
  Item {
    visible: false
    width: 0
    height: 0
    OfficialBluetooth.Panel {
      id: btPanel
      bar: null
      function open() {}
      function close() {}
      function toggle() {}
    }
  }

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
    if (btOwesDiscoveryStop && adapter !== null && adapter.discovering) adapter.discovering = false
  }

  function toggleBluetooth() {
    btPanel.toggleBluetooth()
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

  // --------------------------------------------------------- night light

  // omarchy hands its first-party service proxies (night light, media) only to
  // kind "bar" plugins, never to a bar-widget, so night light goes through the
  // service's IPC target and media through MPRIS directly.
  property bool nightKnown: false
  property bool nightOn: false
  // The service applies the temperature asynchronously, so a status poll right
  // after a toggle still reports the old state.
  property double nightHoldUntil: 0

  // In-process, not omarchy-shell: each of its calls leaks a Socket in the
  // shell until exit (see BarWidget.qml pollState).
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

  // --------------------------------------------------------------- audio

  readonly property var pwNodes: Pipewire.nodes ? Pipewire.nodes.values : []
  readonly property var sink: Pipewire.defaultAudioSink
  readonly property var source: Pipewire.defaultAudioSource

  // omarchy-audio-output-sink resolves the default output through any tuning
  // filter to the physical sink whose volume the keys and OSD use.
  property string volumeSinkName: ""
  readonly property var volumeSink: {
    if (volumeSinkName === "" || !sink) return sink
    if (volumeSinkName === String(sink.name)) return sink
    for (var i = 0; i < pwNodes.length; i++) {
      var n = pwNodes[i]
      if (n && n.isSink && !n.isStream && String(n.name) === volumeSinkName && n.audio) return n
    }
    return sink
  }
  onSinkChanged: resolveVolumeSink()

  PwObjectTracker {
    objects: [cc.volumeSink, cc.source].filter(function(n) { return !!n })
  }

  readonly property real outputVolume: volumeSink && volumeSink.audio ? volumeSink.audio.volume : 0
  readonly property real inputVolume: source && source.audio ? source.audio.volume : 0

  // Mute state comes from the audio server, not the PwNodes: Quickshell can keep
  // unbound nodes around after a USB reconnect.
  readonly property string masterControl: Quickshell.env("HOME") + "/.config/omarchy/plugins/omacom.notification-center/audio-master-control"
  property bool outputMuted: false
  property bool inputMuted: false

  function refreshMute() { if (!muteProc.running) muteProc.running = true }
  function resolveVolumeSink() { if (!volumeSinkProc.running) volumeSinkProc.running = true }

  function runMute(action) {
    muteProc.command = [masterControl, action]
    muteProc.running = true
  }
  function toggleOutputMute() { if (!muteProc.running) runMute("sink-toggle") }
  function toggleInputMute() { if (!muteProc.running) runMute("source-toggle") }

  function setOutputVolume(v) {
    if (volumeSink && volumeSink.audio) volumeSink.audio.volume = Math.max(0, Math.min(1, v))
  }
  function setInputVolume(v) {
    if (source && source.audio) source.audio.volume = Math.max(0, Math.min(1, v))
  }

  function outputGlyph() {
    if (outputMuted || outputVolume <= 0) return "󰝟"
    if (outputVolume < 0.34) return "󰕿"
    if (outputVolume < 0.67) return "󰖀"
    return "󰕾"
  }

  property var sinkRows: []
  property var sourceRows: []
  property string defaultSinkName: ""
  property string defaultSourceName: ""

  function loadDevices(raw) {
    var parts = String(raw || "").split("\n@@\n")
    var sinks = [], sources = []
    try {
      JSON.parse(parts[0] || "[]").forEach(function(s) {
        sinks.push({ id: String(s.properties["object.id"] || ""), name: s.name, label: s.description || s.name })
      })
      JSON.parse(parts[1] || "[]").forEach(function(s) {
        if (s.properties["device.class"] === "monitor") return
        sources.push({ id: String(s.properties["object.id"] || ""), name: s.name, label: s.description || s.name })
      })
    } catch (e) {
      return
    }
    defaultSinkName = String(parts[2] || "").trim()
    defaultSourceName = String(parts[3] || "").trim()
    sinkRows = sinks
    sourceRows = sources
  }

  function selectDevice(kind, row) {
    if (!row.id || !row.name) return
    Quickshell.execDetached([kind === "output" ? "omarchy-audio-output-set-default" : "omarchy-audio-input-set-default", row.id, row.name])
    if (kind === "output") defaultSinkName = row.name
    else defaultSourceName = row.name
  }

  Process {
    id: muteProc
    command: [cc.masterControl, "status"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        var f = String(text).trim().split(/\s+/)
        if (f.length < 3) return
        cc.outputMuted = f[1] !== "1"
        cc.inputMuted = f[2] !== "1"
      }
    }
    onExited: command = [cc.masterControl, "status"]
  }

  Process {
    id: volumeSinkProc
    command: ["omarchy-audio-output-sink"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: cc.volumeSinkName = String(text).trim()
    }
  }

  Process {
    id: deviceProc
    command: ["bash", "-c", "pactl -f json list sinks; printf '\\n@@\\n'; pactl -f json list sources; printf '\\n@@\\n'; pactl get-default-sink; printf '\\n@@\\n'; pactl get-default-source"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: cc.loadDevices(text)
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
    Layout.preferredHeight: Style.space(48)
    radius: Math.min(Style.space(12), cc.cardRadius + Style.space(6))
    color: active ? cc.colAccent : (tileArea.containsMouse ? cc.colBorder : cc.colSurface)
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
        text: lr.detail
        visible: text !== ""
        font.family: cc.fontFamily
        font.pixelSize: Style.font.caption
        color: cc.colDim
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
    property real maxHeight: Style.space(180)
    Layout.fillWidth: true
    implicitHeight: Math.min(rowsColumn.implicitHeight + Style.space(8), maxHeight)
    radius: Math.min(Style.space(8), cc.cardRadius)
    color: "transparent"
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

  GridLayout {
    Layout.fillWidth: true
    columns: 2
    columnSpacing: Style.space(8)
    rowSpacing: Style.space(8)

    Tile {
      glyph: cc.wiredUp && cc.connectedSsid === "" ? "󰈀" : (cc.wifiOn ? "󰖩" : "󰖪")
      title: "Wi-Fi"
      subtitle: cc.networkLabel
      active: cc.wifiOn
      expandable: true
      isExpanded: cc.expanded === "network"
      onToggled: Networking.wifiEnabled = !Networking.wifiEnabled
      onExpandToggled: cc.toggleExpanded("network")
    }

    Tile {
      glyph: btPanel.icon || "󰂲"
      title: "Bluetooth"
      subtitle: cc.btLabel
      active: cc.btOn
      expandable: true
      isExpanded: cc.expanded === "bluetooth"
      onToggled: cc.toggleBluetooth()
      onExpandToggled: cc.toggleExpanded("bluetooth")
    }

    Tile {
      glyph: cc.dnd ? "󰂛" : "󰂚"
      title: "Do Not Disturb"
      subtitle: cc.dnd ? "On" : "Off"
      active: cc.dnd
      onToggled: cc.dndToggleRequested()
    }

    Tile {
      glyph: "󰔎"
      title: "Night Light"
      subtitle: !cc.nightKnown ? "Unavailable" : (cc.nightOn ? "On" : "Off")
      active: cc.nightOn
      onToggled: if (cc.nightKnown) cc.toggleNight()
    }
  }

  ListBox {
    visible: cc.expanded === "network"

    ListRow {
      visible: cc.wifiRows.length === 0
      label: !cc.wifiDevice ? "No Wi-Fi adapter" : (cc.wifiOn ? "Scanning…" : "Wi-Fi is off")
    }

    Repeater {
      model: cc.wifiRows
      delegate: ListRow {
        required property var modelData
        readonly property bool isBusy: cc.wifiBusy && cc.wifiActionSsid === modelData.ssid
        glyph: modelData.connected ? "󰄬" : (modelData.secured && !modelData.known ? "󰌾" : "󰤨")
        label: modelData.ssid
        detail: isBusy
          ? (cc.wifiActionKind === "disconnect" ? "Disconnecting…" : "Connecting…")
          : (modelData.connected ? "Connected" : (modelData.known ? "Saved" : modelData.strength + "%"))
        current: modelData.connected || cc.passwordSsid === modelData.ssid
        onClicked: cc.activateWifi(modelData)
      }
    }
  }

  // Kept outside the scrollable ListBox so the passphrase field stays visible
  // regardless of how many networks are in range and keeps focus across scans.
  BorderSurface {
    visible: cc.expanded === "network" && cc.passwordSsid !== ""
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
          text: "Join " + cc.passwordSsid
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
          enabled: !cc.wifiBusy
          onClicked: cc.cancelPasswordPrompt()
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
        enabled: !cc.wifiBusy
        onAccepted: passField.forceActiveFocus()
        Keys.onEscapePressed: function(event) {
          event.accepted = true
          if (!cc.wifiBusy) cc.cancelPasswordPrompt()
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
          enabled: !cc.wifiBusy
          onAccepted: cc.submitPassphrase()
          Keys.onEscapePressed: function(event) {
            event.accepted = true
            if (!cc.wifiBusy) cc.cancelPasswordPrompt()
          }
        }

        PanelActionButton {
          iconText: cc.passRevealed ? "󰈉" : "󰈈"
          tooltipText: cc.passRevealed ? "Hide password" : "Show password"
          foreground: cc.colForeground
          fontFamily: cc.fontFamily
          enabled: !cc.wifiBusy
          onClicked: cc.passRevealed = !cc.passRevealed
        }

        Button {
          text: cc.wifiBusy ? "Joining…" : "Join"
          bordered: true
          enabled: !cc.wifiBusy && passField.text.length > 0 && (!cc.passwordEnterprise || idField.text.trim().length > 0)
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
        visible: cc.wifiError !== ""
        Layout.fillWidth: true
        textFormat: Text.PlainText
        text: cc.wifiError
        font.family: cc.fontFamily
        font.pixelSize: Style.font.caption
        color: Commons.Color.urgent
        wrapMode: Text.WordWrap
      }
    }
  }

  Text {
    visible: cc.expanded === "network" && cc.passwordSsid === "" && cc.wifiError !== ""
    Layout.fillWidth: true
    Layout.leftMargin: Style.space(4)
    Layout.rightMargin: Style.space(4)
    textFormat: Text.PlainText
    text: cc.wifiError
    font.family: cc.fontFamily
    font.pixelSize: Style.font.caption
    color: Commons.Color.urgent
    wrapMode: Text.WordWrap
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
          id: btRow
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

  VolumeRow {
    glyph: cc.outputGlyph()
    value: cc.outputVolume
    muted: cc.outputMuted
    available: !!cc.volumeSink
    isExpanded: cc.expanded === "output"
    onMoved: function(v) { cc.setOutputVolume(v) }
    onMuteToggled: cc.toggleOutputMute()
    onExpandToggled: cc.toggleExpanded("output")
  }

  ListBox {
    visible: cc.expanded === "output"
    Repeater {
      model: cc.sinkRows
      delegate: ListRow {
        required property var modelData
        glyph: "󰓃"
        label: modelData.label
        current: modelData.name === cc.defaultSinkName
        onClicked: cc.selectDevice("output", modelData)
      }
    }
  }

  VolumeRow {
    glyph: cc.inputMuted ? "󰍭" : "󰍬"
    value: cc.inputVolume
    muted: cc.inputMuted
    available: !!cc.source
    isExpanded: cc.expanded === "input"
    onMoved: function(v) { cc.setInputVolume(v) }
    onMuteToggled: cc.toggleInputMute()
    onExpandToggled: cc.toggleExpanded("input")
  }

  ListBox {
    visible: cc.expanded === "input"
    Repeater {
      model: cc.sourceRows
      delegate: ListRow {
        required property var modelData
        glyph: "󰍬"
        label: modelData.label
        current: modelData.name === cc.defaultSourceName
        onClicked: cc.selectDevice("input", modelData)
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
          text: cc.hasMedia ? (cc.player.trackTitle || cc.player.identity || "") : ""
          font.family: cc.fontFamily
          font.pixelSize: Style.font.bodySmall
          font.bold: true
          color: cc.colForeground
          elide: Text.ElideRight
        }
        Text {
          Layout.fillWidth: true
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
