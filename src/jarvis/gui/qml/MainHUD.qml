import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

Window {
    id: hudWindow

    width: 540
    height: 760
    minimumWidth: 460
    minimumHeight: 620
    visible: jarvisBridge.expanded
    color: "transparent"
    title: "JARVIS HUD"

    flags: Qt.FramelessWindowHint | Qt.Window
           | (jarvisBridge.orbAlwaysOnTop ? Qt.WindowStaysOnTopHint : 0)

    Component.onCompleted: {
        x = Math.max(20, (Screen.desktopAvailableWidth - width) / 2)
        y = Math.max(20, (Screen.desktopAvailableHeight - height) / 2)
    }

    onClosing: function(close) {
        close.accepted = false
        jarvisBridge.setExpanded(false)
    }

    function tabIndex() {
        if (jarvisBridge.activeTab === "memory") return 1
        if (jarvisBridge.activeTab === "workflows") return 2
        if (jarvisBridge.activeTab === "audit") return 3
        if (jarvisBridge.activeTab === "plugins") return 4
        if (jarvisBridge.activeTab === "settings") return 5
        return 0
    }

    Rectangle {
        id: frame
        anchors.fill: parent
        radius: 18
        color: "#EB080C14"
        border.width: 1.5
        border.color: heroOrb.accentHex

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 14
            spacing: 10

            // ---- Top Title Bar (draggable) ----
            Rectangle {
                Layout.fillWidth: true
                height: 38
                radius: 10
                color: "#B00D1522"
                border.width: 1
                border.color: "#1E2D40"

                MouseArea {
                    anchors.fill: parent
                    property real px: 0
                    property real py: 0
                    onPressed: function(m) { px = m.x; py = m.y }
                    onPositionChanged: function(m) {
                        if (m.buttons & Qt.LeftButton) {
                            hudWindow.x += (m.x - px)
                            hudWindow.y += (m.y - py)
                        }
                    }
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 8
                    spacing: 8

                    Rectangle {
                        width: 9
                        height: 9
                        radius: 4.5
                        color: heroOrb.accentHex
                    }
                    Text {
                        text: "JARVIS"
                        color: "#F0F8FF"
                        font.family: jarvisBridge.tamilFont
                        font.pixelSize: 14
                        font.bold: true
                        font.letterSpacing: 1.6
                    }
                    Rectangle {
                        radius: 6
                        color: "#152334"
                        border.width: 1
                        border.color: heroOrb.accentHex
                        implicitWidth: stateBadge.implicitWidth + 12
                        implicitHeight: 20

                        Text {
                            id: stateBadge
                            anchors.centerIn: parent
                            text: jarvisBridge.stateLabel
                            color: "#DCEFF7"
                            font.pixelSize: 10
                            font.bold: true
                        }
                    }
                    Rectangle {
                        radius: 6
                        color: jarvisBridge.isOffline ? "#27173A" : "#121C2B"
                        border.width: 1
                        border.color: jarvisBridge.isOffline ? "#BA68C8" : "#273B52"
                        implicitWidth: modeToggleLabel.implicitWidth + 12
                        implicitHeight: 20

                        Text {
                            id: modeToggleLabel
                            anchors.centerIn: parent
                            text: jarvisBridge.isOffline ? "Go Online" : "Offline"
                            color: jarvisBridge.isOffline ? "#E6C7FF" : "#9CC0D6"
                            font.pixelSize: 10
                            font.bold: jarvisBridge.isOffline
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: jarvisBridge.toggleOfflineMode()
                        }
                    }

                    Rectangle {
                        radius: 6
                        color: "#121C2B"
                        border.width: 1
                        border.color: "#273B52"
                        implicitWidth: ttfaLabel.implicitWidth + 10
                        implicitHeight: 20

                        Text {
                            id: ttfaLabel
                            anchors.centerIn: parent
                            text: jarvisBridge.ttfaMs >= 0 ? ("TTFA " + jarvisBridge.ttfaMs + "ms") : "READY"
                            color: "#80C8DA"
                            font.pixelSize: 10
                        }
                    }

                    Item { Layout.fillWidth: true }

                    Button {
                        text: "Orb"
                        implicitWidth: 42
                        implicitHeight: 26
                        onClicked: jarvisBridge.setExpanded(false)
                        contentItem: Text {
                            text: parent.text
                            color: "#B4D6E8"
                            font.pixelSize: 11
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        background: Rectangle {
                            radius: 6
                            color: parent.hovered ? "#1E3048" : "#131F2E"
                            border.width: 1
                            border.color: "#2B4360"
                        }
                    }

                    Button {
                        text: "Quit"
                        implicitWidth: 44
                        implicitHeight: 26
                        onClicked: jarvisBridge.requestQuit()
                        contentItem: Text {
                            text: parent.text
                            color: "#FF9AA2"
                            font.pixelSize: 11
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        background: Rectangle {
                            radius: 6
                            color: parent.hovered ? "#3E1B24" : "#22131A"
                            border.width: 1
                            border.color: "#69313E"
                        }
                    }
                }
            }

            // ---- Command Center Navigation Tabs ----
            RowLayout {
                Layout.fillWidth: true
                spacing: 5

                Repeater {
                    model: [
                        {"id": "live", "label": "Live"},
                        {"id": "memory", "label": "Memory"},
                        {"id": "workflows", "label": "Workflows"},
                        {"id": "audit", "label": "Audit"},
                        {"id": "plugins", "label": "Plugins"},
                        {"id": "settings", "label": "Settings"}
                    ]
                    delegate: Button {
                        required property var modelData
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        implicitHeight: 28
                        text: modelData.label
                        onClicked: jarvisBridge.setActiveTab(modelData.id)
                        contentItem: Text {
                            text: parent.text
                            color: jarvisBridge.activeTab === modelData.id ? "#04161F" : "#BDD6E8"
                            font.pixelSize: 10
                            font.bold: jarvisBridge.activeTab === modelData.id
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                        }
                        background: Rectangle {
                            radius: 7
                            color: jarvisBridge.activeTab === modelData.id
                                   ? "#00E5FF"
                                   : (parent.hovered ? "#192A3E" : "#101A28")
                            border.width: 1
                            border.color: jarvisBridge.activeTab === modelData.id ? "#00E5FF" : "#243952"
                        }
                    }
                }
            }

            // ---- Tab Workspace Views ----
            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                currentIndex: hudWindow.tabIndex()

                // 0. Live Voice / Transcript HUD
                ColumnLayout {
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        Item {
                            width: 114
                            height: 114

                            ArcReactorCanvas {
                                id: heroOrb
                                anchors.fill: parent
                                compact: false
                                stateName: jarvisBridge.stateName
                                audioLevel: Math.max(jarvisBridge.inputLevel, jarvisBridge.outputLevel)
                                visionEnabled: jarvisBridge.visionEnabled
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    if (jarvisBridge.stateName === "thinking_speaking") {
                                        jarvisBridge.stopSpeaking()
                                    } else {
                                        jarvisBridge.toggleSleepWake()
                                    }
                                }
                            }
                        }

                        GridLayout {
                            Layout.fillWidth: true
                            columns: 2
                            columnSpacing: 6
                            rowSpacing: 6

                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 30
                                text: jarvisBridge.stateName === "sleeping" ? "Wake Up" : "Sleep"
                                onClicked: jarvisBridge.toggleSleepWake()
                                contentItem: Text {
                                    text: parent.text
                                    color: "#E8F6FC"
                                    font.pixelSize: 11
                                    font.bold: true
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 7
                                    color: jarvisBridge.stateName === "sleeping" ? "#153242" : "#122132"
                                    border.width: 1
                                    border.color: "#00B8D4"
                                }
                            }

                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 30
                                text: jarvisBridge.muted ? "Mic: MUTED" : "Mic: LIVE"
                                onClicked: jarvisBridge.toggleMute()
                                contentItem: Text {
                                    text: parent.text
                                    color: jarvisBridge.muted ? "#FF9E9E" : "#DDF3FA"
                                    font.pixelSize: 11
                                    font.bold: true
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 7
                                    color: jarvisBridge.muted ? "#3B1B24" : "#122132"
                                    border.width: 1
                                    border.color: jarvisBridge.muted ? "#FF5252" : "#27415C"
                                }
                            }

                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 30
                                text: jarvisBridge.visionEnabled ? "Vision: ON" : "Vision: OFF"
                                onClicked: jarvisBridge.toggleVision()
                                contentItem: Text {
                                    text: parent.text
                                    color: jarvisBridge.visionEnabled ? "#7EFFBE" : "#C5D8E6"
                                    font.pixelSize: 11
                                    font.bold: true
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 7
                                    color: jarvisBridge.visionEnabled ? "#11382A" : "#122132"
                                    border.width: 1
                                    border.color: jarvisBridge.visionEnabled ? "#00E676" : "#27415C"
                                }
                            }

                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 30
                                text: "Snap Screen"
                                onClicked: jarvisBridge.snapVision()
                                contentItem: Text {
                                    text: parent.text
                                    color: "#A8F0D1"
                                    font.pixelSize: 11
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 7
                                    color: parent.hovered ? "#193832" : "#122132"
                                    border.width: 1
                                    border.color: "#27415C"
                                }
                            }

                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 30
                                text: jarvisBridge.incognito ? "Incognito: ON" : "Memory: ON"
                                onClicked: jarvisBridge.toggleIncognito()
                                contentItem: Text {
                                    text: parent.text
                                    color: jarvisBridge.incognito ? "#D4BFFF" : "#C5D8E6"
                                    font.pixelSize: 11
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 7
                                    color: jarvisBridge.incognito ? "#2C1E4A" : "#122132"
                                    border.width: 1
                                    border.color: jarvisBridge.incognito ? "#B388FF" : "#27415C"
                                }
                            }

                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 30
                                text: "Lang: " + jarvisBridge.languageMode
                                onClicked: jarvisBridge.cycleLanguageMode()
                                contentItem: Text {
                                    text: parent.text
                                    color: "#DDF3FA"
                                    font.pixelSize: 11
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 7
                                    color: parent.hovered ? "#1B3046" : "#122132"
                                    border.width: 1
                                    border.color: "#27415C"
                                }
                            }
                        }
                    }

                    TranscriptPanel {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        TextField {
                            id: inputField
                            Layout.fillWidth: true
                            implicitHeight: 36
                            placeholderText: "Type English / தமிழ் / Tanglish or /memory, /audit, /plugins, /mcp..."
                            placeholderTextColor: "#637E96"
                            color: "#EAF6FC"
                            font.family: jarvisBridge.tamilFont
                            font.pixelSize: 13
                            selectByMouse: true
                            leftPadding: 10
                            rightPadding: 10
                            background: Rectangle {
                                radius: 9
                                color: "#C00D1522"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#24384E"
                            }
                            onAccepted: {
                                if (text.trim().length > 0) {
                                    jarvisBridge.sendText(text)
                                    text = ""
                                }
                            }
                        }

                        Button {
                            implicitWidth: 56
                            implicitHeight: 36
                            text: "Send"
                            onClicked: {
                                if (inputField.text.trim().length > 0) {
                                    jarvisBridge.sendText(inputField.text)
                                    inputField.text = ""
                                }
                            }
                            contentItem: Text {
                                text: parent.text
                                color: "#04161F"
                                font.pixelSize: 12
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 9
                                color: parent.hovered ? "#33EEFF" : "#00E5FF"
                            }
                        }

                        Button {
                            implicitWidth: 52
                            implicitHeight: 36
                            text: "Stop"
                            enabled: jarvisBridge.stateName === "thinking_speaking"
                            onClicked: jarvisBridge.stopSpeaking()
                            contentItem: Text {
                                text: parent.text
                                color: parent.enabled ? "#FFE58F" : "#4E6375"
                                font.pixelSize: 12
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 9
                                color: parent.enabled ? "#3D2A0D" : "#0E1622"
                                border.width: 1
                                border.color: parent.enabled ? "#FFB300" : "#1E2C3E"
                            }
                        }
                    }
                }

                // 1. Memory Inspector
                MemoryInspector {}

                // 2. Scheduled Routines & Event Workflows
                WorkflowsManager {}

                // 3. Audit Viewer
                AuditViewer {}

                // 4. Plugins & MCP Manager
                PluginMCPManager {}

                // 5. Settings Drawer
                SettingsDrawer {}
            }

            // ---- Footer Meta Strip ----
            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: "Voice: " + jarvisBridge.voiceName + " · Hotkey: " + jarvisBridge.hotkeyText
                    color: "#607B92"
                    font.pixelSize: 10
                }
                Item { Layout.fillWidth: true }
                Text {
                    text: jarvisBridge.halfDuplex ? "Half-Duplex" : "Full-Duplex"
                    color: "#7EA3BE"
                    font.pixelSize: 10
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: jarvisBridge.toggleHalfDuplex()
                    }
                }
            }
        }

        // First-Run Desktop Onboarding Wizard Overlay
        OnboardingWizard {
            anchors.fill: parent
        }

        // Tier-2 / Tier-3 Modal Confirmation Overlay
        ConfirmationModal {
            anchors.fill: parent
        }
    }
}
