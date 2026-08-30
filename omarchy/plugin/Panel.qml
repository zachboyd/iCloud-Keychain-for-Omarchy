import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui

Panel {
  id: root
  moduleName: "icloud.keychain"
  ipcTarget: "icloud.keychain"
  manageIpc: true

  readonly property color foreground: bar ? bar.foreground : Color.foreground
  readonly property color urgent: bar ? bar.urgent : Color.urgent
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property color surface: Color.popups.background
  readonly property color accent: Color.accent
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property int fs: Math.round(13 * Style.fontScale)

  // Countdowns read this rather than Date.now() so an open panel keeps telling
  // the truth instead of freezing at the moment it was built.
  property double nowMs: Date.now()
  property string query: ""

  readonly property bool attention: data.needsAuth || data.stale
  // Each credential carries its own period and exact rollover second, so the
  // countdown is derived per row rather than assuming a shared 30s window.
  function secondsFor(entry) {
    var exp = Number(entry && entry.expires || 0)
    if (exp <= 0) return -1
    return Math.max(0, Math.round(exp - root.nowMs / 1000))
  }

  visible: !(root.setting("hideWhenHealthy", false) && !attention)
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }

  function relTime(seconds) {
    var s = Math.max(0, Math.floor(seconds))
    if (s < 90) return s + "s ago"
    if (s < 5400) return Math.round(s / 60) + "m ago"
    if (s < 172800) return Math.round(s / 3600) + "h ago"
    return Math.round(s / 86400) + "d ago"
  }

  readonly property string stateLabel: {
    if (!data.loaded) return "checking"
    if (!data.signedIn) return "signed out"
    if (data.needsAuth) return "needs you"
    if (data.stale) return "stale"
    return "synced"
  }
  readonly property color stateColor:
    (!data.signedIn || data.needsAuth) ? urgent
    : data.stale ? accent : foreground

  readonly property var filtered: {
    var q = query.trim().toLowerCase()
    var src = data.logins || []
    var out = []
    for (var i = 0; i < src.length && out.length < 40; i++) {
      var r = src[i]
      if (q === "" || String(r.title).toLowerCase().indexOf(q) >= 0
          || String(r.username).toLowerCase().indexOf(q) >= 0
          || String(r.domain).toLowerCase().indexOf(q) >= 0)
        out.push(r)
    }
    return out
  }

  Main { id: data; settings: root.settings }

  Timer {
    interval: Math.max(15, Number(root.setting("refreshIntervalSec", 60))) * 1000
    running: true; repeat: true
    onTriggered: data.refreshStatus()
  }
  Timer {
    interval: 1000; running: root.opened; repeat: true
    onTriggered: root.nowMs = Date.now()
  }
  Timer {
    // Codes roll every 30s; refetch just after each boundary.
    interval: 15000; running: root.opened; repeat: true
    onTriggered: data.refreshCodes()
  }

  onOpenedChanged: if (opened) {
    root.nowMs = Date.now()
    root.query = ""
    data.refreshStatus(); data.refreshCodes(); data.refreshLogins()
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󰌋"
    active: root.attention
    onPressed: function(buttonCode) {
      if (buttonCode === Qt.RightButton) data.syncNow()
      else root.toggle()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher
    contentWidth: panel.fittedContentWidth(Style.space(420))
    contentHeight: panel.fittedContentHeight(column.implicitHeight, Style.space(600))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent

      Flickable {
        anchors.fill: parent
        contentHeight: column.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds

        Column {
          id: column
          width: parent.width
          spacing: Style.space(14)

          // ------------------------------------------------------- header
          Item {
            width: parent.width
            implicitHeight: Math.max(title.implicitHeight, pill.implicitHeight)

            Column {
              id: title
              anchors.left: parent.left
              spacing: Style.space(2)
              Text {
                text: "iCloud Keychain"
                color: root.foreground
                font.family: root.fontFamily
                font.pixelSize: root.fs + 2
                font.weight: Font.DemiBold
              }
              Text {
                text: data.username || "not signed in"
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: root.fs - 1
                elide: Text.ElideRight
                width: Math.min(implicitWidth, column.width - Style.space(110))
              }
            }

            Rectangle {
              id: pill
              anchors.right: parent.right
              anchors.verticalCenter: title.verticalCenter
              radius: height / 2
              implicitWidth: pillText.implicitWidth + Style.space(16)
              implicitHeight: pillText.implicitHeight + Style.space(6)
              color: root.alpha(root.stateColor, 0.16)
              border.width: 1
              border.color: root.alpha(root.stateColor, 0.5)
              Text {
                id: pillText
                anchors.centerIn: parent
                text: root.stateLabel
                color: root.stateColor
                font.family: root.fontFamily
                font.pixelSize: root.fs - 2
              }
            }
          }

          // -------------------------------------------------------- stats
          Row {
            width: parent.width
            spacing: Style.space(20)

            Repeater {
              model: [
                { k: "logins",     v: data.credentials > 0 ? String(data.credentials) : "—" },
                { k: "codes",      v: data.totpCount > 0 ? String(data.totpCount) : "—" },
                { k: "synced",     v: data.vaultAge > 0 ? root.relTime(data.vaultAge) : "never" }
              ]
              Column {
                spacing: Style.space(1)
                Text {
                  text: modelData.v
                  color: root.foreground
                  font.family: root.fontFamily
                  font.pixelSize: root.fs + 1
                  font.weight: Font.DemiBold
                }
                Text {
                  text: modelData.k
                  color: root.dim
                  font.family: root.fontFamily
                  font.pixelSize: root.fs - 3
                }
              }
            }
          }

          Rectangle {
            width: parent.width; height: 1
            color: root.alpha(root.foreground, 0.12)
          }

          // ------------------------------------------------------ search
          Rectangle {
            width: parent.width
            implicitHeight: Style.space(32)
            radius: Style.space(5)
            color: root.alpha(root.foreground, 0.06)
            border.width: 1
            border.color: search.activeFocus ? root.alpha(root.accent, 0.6)
                                             : root.alpha(root.foreground, 0.12)

            TextInput {
              id: search
              anchors.fill: parent
              anchors.leftMargin: Style.space(10)
              anchors.rightMargin: Style.space(10)
              verticalAlignment: TextInput.AlignVCenter
              color: root.foreground
              font.family: root.fontFamily
              font.pixelSize: root.fs - 1
              selectByMouse: true
              clip: true
              onTextChanged: root.query = text

              Text {
                anchors.verticalCenter: parent.verticalCenter
                text: "Search " + (data.credentials || 0) + " logins…"
                color: root.dim
                font: parent.font
                visible: parent.text === ""
              }
            }
          }

          // ------------------------------------------------------ results
          Column {
            width: parent.width
            spacing: Style.space(2)
            visible: root.query.trim() !== ""

            Repeater {
              model: root.filtered
              Rectangle {
                width: parent.width
                implicitHeight: Style.space(30)
                radius: Style.space(5)
                color: rowHover.hovered ? root.alpha(root.foreground, 0.07) : "transparent"

                HoverHandler { id: rowHover }
                TapHandler {
                  onTapped: data.copySecret(modelData.domain, modelData.username, "password")
                }

                Column {
                  anchors.left: parent.left
                  anchors.leftMargin: Style.space(8)
                  anchors.verticalCenter: parent.verticalCenter
                  width: parent.width - Style.space(90)
                  spacing: 0
                  Text {
                    text: modelData.title
                    color: root.foreground
                    elide: Text.ElideRight
                    width: parent.width
                    font.family: root.fontFamily
                    font.pixelSize: root.fs - 1
                  }
                  Text {
                    text: modelData.username
                    color: root.dim
                    elide: Text.ElideRight
                    width: parent.width
                    font.family: root.fontFamily
                    font.pixelSize: root.fs - 3
                  }
                }
                Text {
                  anchors.right: parent.right
                  anchors.rightMargin: Style.space(8)
                  anchors.verticalCenter: parent.verticalCenter
                  text: rowHover.hovered ? "copy" : (modelData.has_totp ? "󰯄" : "")
                  color: root.dim
                  font.family: root.fontFamily
                  font.pixelSize: root.fs - 2
                }
              }
            }

            Text {
              visible: root.filtered.length === 0
              text: "No match"
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: root.fs - 1
            }
          }

          Rectangle {
            width: parent.width; height: 1
            color: root.alpha(root.foreground, 0.12)
          }

          // ------------------------------------------------------ actions
          Row {
            width: parent.width
            spacing: Style.space(8)

            Repeater {
              model: [
                { label: data.busy ? "Syncing…" : "Sync now", act: "sync" },
                { label: "Re-authenticate",                   act: "login" },
                { label: "Hide My Email",                     act: "show" }
              ]
              Rectangle {
                implicitWidth: actLabel.implicitWidth + Style.space(20)
                implicitHeight: Style.space(28)
                radius: Style.space(5)
                color: actHover.hovered ? root.alpha(root.accent, 0.18)
                                        : root.alpha(root.foreground, 0.07)
                border.width: 1
                border.color: root.alpha(root.foreground, 0.14)

                HoverHandler { id: actHover }
                TapHandler {
                  onTapped: {
                    if (modelData.act === "sync") data.syncNow()
                    else data.authenticate(modelData.act)
                    if (modelData.act !== "sync") root.close()
                  }
                }
                Text {
                  id: actLabel
                  anchors.centerIn: parent
                  text: modelData.label
                  color: root.foreground
                  font.family: root.fontFamily
                  font.pixelSize: root.fs - 2
                }
              }
            }
          }

          Text {
            width: parent.width
            visible: data.needsAuth
            text: "Apple is asking for a verification code. Re-authenticate to resume syncing."
            color: root.urgent
            wrapMode: Text.WordWrap
            font.family: root.fontFamily
            font.pixelSize: root.fs - 2
          }

          // ------------------------------------------- verification codes
          Column {
            width: parent.width
            spacing: Style.space(6)
            visible: (data.codes || []).length > 0

            Row {
              width: parent.width
              Text {
                text: "VERIFICATION CODES"
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: root.fs - 3
                font.letterSpacing: 1.2
              }
            }

            Repeater {
              model: data.codes || []
              Rectangle {
                width: parent.width
                implicitHeight: Style.space(30)
                radius: Style.space(5)
                color: codeHover.hovered ? root.alpha(root.foreground, 0.07) : "transparent"

                HoverHandler { id: codeHover }
                TapHandler {
                  onTapped: data.copySecret(modelData.domain, modelData.username, "totp")
                }

                Text {
                  anchors.left: parent.left
                  anchors.leftMargin: Style.space(8)
                  anchors.verticalCenter: parent.verticalCenter
                  width: parent.width - Style.space(100)
                  text: modelData.title + "  ·  " + modelData.username
                  color: root.foreground
                  elide: Text.ElideRight
                  font.family: root.fontFamily
                  font.pixelSize: root.fs - 1
                }
                Row {
                  anchors.right: parent.right
                  anchors.rightMargin: Style.space(8)
                  anchors.verticalCenter: parent.verticalCenter
                  spacing: Style.space(8)

                  Text {
                    text: modelData.code
                    color: root.accent
                    font.family: root.fontFamily
                    font.pixelSize: root.fs + 1
                    font.weight: Font.DemiBold
                  }
                  Text {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: root.secondsFor(modelData) >= 0
                    text: root.secondsFor(modelData) + "s"
                    color: root.secondsFor(modelData) <= 5 ? root.urgent : root.dim
                    font.family: root.fontFamily
                    font.pixelSize: root.fs - 3
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
