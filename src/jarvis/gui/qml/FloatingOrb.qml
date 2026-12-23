import QtQuick
import QtQuick.Controls
import QtQuick.Window

Window {
    id: orbWindow

    width: 122
    height: 132
    visible: !jarvisBridge.expanded
    color: "transparent"
    title: "JARVIS Orb"

    flags: Qt.FramelessWindowHint | Qt.Tool
           | (jarvisBridge.orbAlwaysOnTop ? Qt.WindowStaysOnTopHint : 0)

    Component.onCompleted: {
        x = Math.max(24, Screen.desktopAvailableWidth - width - 24)
        y = Math.max(24, Screen.desktopAvailableHeight - height - 24)
    }

    Item {
        anchors.fill: parent

        ArcReactorCanvas {
            id: orbCanvas
            width: 108
            height: 108
            anchors.top: parent.top
            anchors.horizontalCenter: parent.horizontalCenter
            compact: true
            stateName: jarvisBridge.stateName
            audioLevel: Math.max(jarvisBridge.inputLevel, jarvisBridge.outputLevel)
            visionEnabled: jarvisBridge.visionEnabled
        }

        // Top compact status dots (Mute / Vision / Incognito)
        Row {
            anchors.top: parent.top
            anchors.topMargin: 4
            anchors.right: parent.right
            anchors.rightMargin: 8
            spacing: 4

            Rectangle {
                width: 9
                height: 9
                radius: 4.5
                visible: jarvisBridge.muted
                color: "#FF5252"
                border.color: "#080C14"
                border.width: 1.5
            }
            Rectangle {
                width: 9
                height: 9
                radius: 4.5
                visible: jarvisBridge.visionEnabled
                color: "#00E676"
                border.color: "#080C14"
                border.width: 1.5
            }
            Rectangle {
                width: 9
                height: 9
                radius: 4.5
                visible: jarvisBridge.incognito
                color: "#B388FF"
                border.color: "#080C14"
                border.width: 1.5
            }
        }

        // Compact state pill at bottom of orb
        Rectangle {
            anchors.bottom: parent.bottom
            anchors.horizontalCenter: parent.horizontalCenter
            height: 22
            width: Math.max(66, orbLabel.implicitWidth + 16)
            radius: 11
            color: "#EB080C14"
            border.width: 1
            border.color: orbCanvas.accentHex

            Text {
                id: orbLabel
                anchors.centerIn: parent
                text: jarvisBridge.stateLabel
                color: "#E6F4F8"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 10
                font.bold: true
                font.letterSpacing: 0.6
            }
        }

        MouseArea {
            id: dragArea
            anchors.fill: parent
            acceptedButtons: Qt.LeftButton | Qt.RightButton
            hoverEnabled: true

            property real pressX: 0
            property real pressY: 0
            property bool moved: false

            onPressed: function(mouse) {
                if (mouse.button === Qt.RightButton) {
                    orbContextMenu.popup()
                    return
                }
                pressX = mouse.x
                pressY = mouse.y
                moved = false
            }

            onPositionChanged: function(mouse) {
                if (!(mouse.buttons & Qt.LeftButton)) return
                var dx = mouse.x - pressX
                var dy = mouse.y - pressY
                if (Math.abs(dx) > 4 || Math.abs(dy) > 4) {
                    moved = true
                }
                if (moved) {
                    orbWindow.x += dx
                    orbWindow.y += dy
                }
            }

            onReleased: function(mouse) {
                if (mouse.button === Qt.LeftButton && !moved) {
                    jarvisBridge.setExpanded(true)
                }
            }
        }

        Menu {
            id: orbContextMenu
            MenuItem {
                text: "Expand Main HUD (" + jarvisBridge.hotkeyText + ")"
                onTriggered: jarvisBridge.setExpanded(true)
            }
            MenuItem {
                text: jarvisBridge.stateName === "sleeping" ? "Wake JARVIS" : "Go to Sleep"
                onTriggered: jarvisBridge.toggleSleepWake()
            }
            MenuItem {
                text: jarvisBridge.muted ? "Unmute Mic" : "Mute Mic"
                onTriggered: jarvisBridge.toggleMute()
            }
            MenuItem {
                text: jarvisBridge.visionEnabled ? "Turn Vision OFF" : "Turn Vision ON"
                onTriggered: jarvisBridge.toggleVision()
            }
            MenuSeparator {}
            MenuItem {
                text: "Quit JARVIS"
                onTriggered: jarvisBridge.requestQuit()
            }
        }
    }
}
