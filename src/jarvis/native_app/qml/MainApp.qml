import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

ApplicationWindow {
    id: root
    width: 1240
    height: 800
    minimumWidth: 960
    minimumHeight: 660
    visible: true
    title: "JARVIS Control Panel"
    color: Tokens.bgCanvas

    property bool trayActive: false
    property bool navCollapsed: false

    function showWindow() {
        showNormal()
        raise()
        requestActivate()
    }

    onClosing: function(closeEvent) {
        if (root.trayActive) {
            closeEvent.accepted = false
            root.visible = false
            if (jarvisBridge) jarvisBridge.notifyWindowVisible(false)
        } else {
            closeEvent.accepted = true
        }
    }

    // Global Pro Keyboard Shortcuts
    Shortcut {
        sequences: ["Ctrl+K"]
        onActivated: commandPalette.visible ? commandPalette.closePalette() : commandPalette.openPalette()
    }
    Shortcut {
        sequence: "F1"
        onActivated: { if (jarvisBridge) jarvisBridge.toggleGuidePanel() }
    }
    Shortcut {
        sequence: "Ctrl+F"
        onActivated: {
            if (jarvisBridge) jarvisBridge.setGuideOpen(true)
        }
    }
    Shortcut { sequence: "Ctrl+1"; onActivated: { if (jarvisBridge) jarvisBridge.setActiveTab(0) } }
    Shortcut { sequence: "Ctrl+2"; onActivated: { if (jarvisBridge) jarvisBridge.setActiveTab(1) } }
    Shortcut { sequence: "Ctrl+3"; onActivated: { if (jarvisBridge) jarvisBridge.setActiveTab(2) } }
    Shortcut { sequence: "Ctrl+4"; onActivated: { if (jarvisBridge) jarvisBridge.setActiveTab(3) } }
    Shortcut { sequence: "Ctrl+5"; onActivated: { if (jarvisBridge) jarvisBridge.setActiveTab(4) } }
    Shortcut { sequence: "Ctrl+6"; onActivated: { if (jarvisBridge) jarvisBridge.setActiveTab(5) } }
    Shortcut { sequence: "Ctrl+7"; onActivated: { if (jarvisBridge) jarvisBridge.setActiveTab(6) } }
    Shortcut { sequence: "Ctrl+/"; onActivated: { if (jarvisBridge) jarvisBridge.toggleConversationPanel() } }
    Shortcut { sequence: "Ctrl+M"; onActivated: { if (jarvisBridge) jarvisBridge.toggleMute() } }
    Shortcut { sequence: "Ctrl+Shift+D"; onActivated: { if (jarvisBridge) jarvisBridge.toggleDarkMode() } }

    function confirmUiAction(title, body, label, isDanger, callback) {
        uiConfirm.ask(title, body, label, isDanger, callback)
    }

    Connections {
        target: jarvisBridge ? jarvisBridge : null
        function onToolJumpRequested(toolName) {
            extensionsTab.selectToolByName(toolName)
        }
        function onOnboardingWizardRequested() {
            onboardingWizard.openWizard()
        }
        function onSecuritySubTabRequested(subIdx) {
            securityTab.subTab = subIdx
        }
        function onFeatureJumpRequested(tabIdx, subIdx, target) {
            if (target === "palette") {
                commandPalette.openPalette()
                return
            }
            if (tabIdx === 1) audioTab.subTab = subIdx
            else if (tabIdx === 2) pcTab.subTab = subIdx
            else if (tabIdx === 3) workspaceTab.subTab = subIdx
            else if (tabIdx === 4) extensionsTab.subTab = subIdx
            else if (tabIdx === 5) securityTab.subTab = subIdx
            else if (tabIdx === 6) schedulesTab.subTab = subIdx
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // Streamlined Top Studio Bar
        AssistantBar {
            Layout.fillWidth: true
            onOpenCommandPalette: commandPalette.openPalette()
        }

        // Main Workspace: Collapsible Studio Sidebar + Active Tab Stage + Optional Chat Drawer
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            Rectangle {
                id: navRail
                Layout.preferredWidth: root.navCollapsed ? 68 : 228
                Layout.fillHeight: true
                color: Tokens.bgSurface

                Behavior on Layout.preferredWidth { NumberAnimation { duration: Tokens.animNormal; easing.type: Easing.OutCubic } }

                Rectangle {
                    anchors.top: parent.top
                    anchors.bottom: parent.bottom
                    anchors.right: parent.right
                    width: 1
                    color: Tokens.border
                }

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Tokens.spaceSm
                    spacing: 4

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: root.navCollapsed ? 0 : 8
                        Layout.rightMargin: root.navCollapsed ? 0 : 2
                        Layout.topMargin: 4
                        Layout.bottomMargin: 4

                        Text {
                            visible: !root.navCollapsed
                            Layout.fillWidth: true
                            text: "WORKSPACE"
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.font2Xs
                            font.weight: Font.Bold
                            font.letterSpacing: 0.8
                            color: Tokens.textMuted
                        }

                        StudioButton {
                            Layout.alignment: root.navCollapsed ? Qt.AlignHCenter : Qt.AlignRight
                            iconName: root.navCollapsed ? "chevron_right" : "chevron_left"
                            variant: "ghost"
                            compact: true
                            ToolTip.visible: hovered
                            ToolTip.text: root.navCollapsed ? "Expand sidebar" : "Collapse sidebar"
                            onClicked: root.navCollapsed = !root.navCollapsed
                        }
                    }

                    Repeater {
                        model: [
                            { title: "Home & Command", sub: "Voice, chat & pulse", icon: "home", sc: "Ctrl+1" },
                            { title: "Audio & Voice", sub: "Devices, voices & tuning", icon: "mic", sc: "Ctrl+2" },
                            { title: "PC & Browser", sub: "Sound, screen, apps & files", icon: "monitor", sc: "Ctrl+3" },
                            { title: "Workspace", sub: "Mail, Calendar, Drive & Notes", icon: "mail", sc: "Ctrl+4" },
                            { title: "Tools & Extensions", sub: "Gallery, plugins & actions", icon: "plug", sc: "Ctrl+5" },
                            { title: "Security & Memory", sub: "Safety, keys & audit log", icon: "shield", sc: "Ctrl+6" },
                            { title: "Schedules & Health", sub: "Routines, docs & telemetry", icon: "activity", sc: "Ctrl+7" }
                        ]

                        delegate: Rectangle {
                            required property int index
                            required property var modelData
                            readonly property bool selected: jarvisBridge
                                ? jarvisBridge.activeTab === index
                                : index === 0
                            readonly property int badgeCount: (index === 5 && jarvisBridge) ? jarvisBridge.pendingCount : 0

                            Layout.fillWidth: true
                            implicitHeight: root.navCollapsed ? 44 : 50
                            radius: Tokens.radiusMd
                            color: selected ? Tokens.accentSoft : (navArea.containsMouse ? Tokens.bgMuted : "transparent")
                            border.width: activeFocus ? 2 : (selected ? 1 : 0)
                            border.color: activeFocus ? Tokens.borderFocus : (selected ? Tokens.accentBorder : "transparent")
                            activeFocusOnTab: true
                            Accessible.role: Accessible.PageTab
                            Accessible.name: modelData.title

                            Keys.onSpacePressed: { if (jarvisBridge) jarvisBridge.setActiveTab(index) }
                            Keys.onReturnPressed: { if (jarvisBridge) jarvisBridge.setActiveTab(index) }

                            Behavior on color { ColorAnimation { duration: Tokens.animFast } }

                            Rectangle {
                                visible: selected
                                width: 3
                                height: 24
                                radius: 2
                                anchors.left: parent.left
                                anchors.leftMargin: 4
                                anchors.verticalCenter: parent.verticalCenter
                                color: Tokens.accent
                            }

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: root.navCollapsed ? 0 : 12
                                anchors.rightMargin: root.navCollapsed ? 0 : 10
                                spacing: 10

                                Item {
                                    Layout.alignment: Qt.AlignVCenter | (root.navCollapsed ? Qt.AlignHCenter : Qt.AlignLeft)
                                    Layout.fillWidth: root.navCollapsed
                                    implicitWidth: 20
                                    implicitHeight: 20

                                    StudioIcon {
                                        anchors.centerIn: parent
                                        name: modelData.icon
                                        size: 16
                                        color: selected ? Tokens.accent : (navArea.containsMouse ? Tokens.textPrimary : Tokens.textSecondary)
                                    }
                                }

                                ColumnLayout {
                                    visible: !root.navCollapsed
                                    Layout.fillWidth: true
                                    spacing: 1

                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.title
                                        font.family: Tokens.fontFamily
                                        font.pixelSize: Tokens.fontSm
                                        font.weight: selected ? Font.DemiBold : Font.Medium
                                        color: selected ? Tokens.accent : Tokens.textPrimary
                                        elide: Text.ElideRight
                                    }

                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.sub
                                        font.family: Tokens.fontFamily
                                        font.pixelSize: Tokens.font2Xs
                                        color: Tokens.textMuted
                                        elide: Text.ElideRight
                                    }
                                }

                                Rectangle {
                                    visible: !root.navCollapsed && badgeCount > 0
                                    radius: Tokens.radiusFull
                                    color: Tokens.danger
                                    implicitWidth: Math.max(18, bNum.implicitWidth + 8)
                                    implicitHeight: 18

                                    Text {
                                        id: bNum
                                        anchors.centerIn: parent
                                        text: String(badgeCount)
                                        font.family: Tokens.monoFamily
                                        font.pixelSize: Tokens.font2Xs
                                        font.weight: Font.Bold
                                        color: "#FFFFFF"
                                    }
                                }
                            }

                            MouseArea {
                                id: navArea
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    if (jarvisBridge) jarvisBridge.setActiveTab(index)
                                }
                            }

                            ToolTip.visible: root.navCollapsed && navArea.containsMouse
                            ToolTip.text: modelData.title + " (" + modelData.sc + ")"
                        }
                    }

                    Item { Layout.fillHeight: true }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: Tokens.border
                    }

                    Rectangle {
                        visible: !root.navCollapsed
                        Layout.fillWidth: true
                        implicitHeight: footerCol.implicitHeight + 16
                        radius: Tokens.radiusMd
                        color: Tokens.bgSubtle
                        border.width: 1
                        border.color: Tokens.border

                        ColumnLayout {
                            id: footerCol
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 4

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Rectangle {
                                    width: 7
                                    height: 7
                                    radius: 4
                                    color: (jarvisBridge && jarvisBridge.ollamaReachable) ? Tokens.success : Tokens.warning
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: (jarvisBridge && jarvisBridge.isOffline)
                                        ? ("Offline: " + jarvisBridge.ollamaModel)
                                        : "In-Process Engine Ready"
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.font2Xs
                                    font.weight: Font.Medium
                                    color: Tokens.textSecondary
                                    elide: Text.ElideRight
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                Text {
                                    Layout.fillWidth: true
                                    text: "Palette: Ctrl+K"
                                    font.family: Tokens.monoFamily
                                    font.pixelSize: Tokens.font2Xs
                                    color: Tokens.textMuted
                                }
                                Text {
                                    text: jarvisBridge ? jarvisBridge.hotkeyText : "Ctrl+Shift+J"
                                    font.family: Tokens.monoFamily
                                    font.pixelSize: Tokens.font2Xs
                                    color: Tokens.textMuted
                                }
                            }
                        }
                    }
                }
            }

            // Center Domain Stage
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: Tokens.bgCanvas

                StackLayout {
                    anchors.fill: parent
                    anchors.margins: Tokens.spaceXl
                    currentIndex: jarvisBridge ? jarvisBridge.activeTab : 0

                    HomeCommandTab { Layout.fillWidth: true; Layout.fillHeight: true }
                    AudioVoiceTab { id: audioTab; Layout.fillWidth: true; Layout.fillHeight: true }
                    PcBrowserTab { id: pcTab; Layout.fillWidth: true; Layout.fillHeight: true }
                    WorkspaceTab { id: workspaceTab; Layout.fillWidth: true; Layout.fillHeight: true }
                    ExtensionsToolsTab { id: extensionsTab; Layout.fillWidth: true; Layout.fillHeight: true }
                    SecurityMemoryTab { id: securityTab; Layout.fillWidth: true; Layout.fillHeight: true }
                    SchedulesHealthTab { id: schedulesTab; Layout.fillWidth: true; Layout.fillHeight: true }
                }
            }

            // Optional Slide-Over Conversation Drawer (most useful when working inside sub-tabs)
            ConversationPanel {
                Layout.fillHeight: true
                visible: jarvisBridge ? jarvisBridge.conversationOpen : false
            }

            // Context-Aware Hybrid AI Feature Guide Drawer (F1 / '?')
            FeatureGuideDrawer {
                Layout.fillHeight: true
                visible: jarvisBridge ? jarvisBridge.guideOpen : false
            }
        }
    }

    // Floating Non-Blocking Toast Stack (sticky errors + Undo actions)
    StudioToastStack {}

    // Global Ctrl+K Command Palette
    CommandPaletteModal {
        id: commandPalette
    }

    // Reusable UI confirmation modal for irreversible/bulk UI clicks
    UiConfirmDialog {
        id: uiConfirm
    }

    // Norman Error-Prevention Confirmation Overlay
    ConfirmationDialog {}

    // Floating Always-On-Top Mini-Orb Pill (hidden until toggled)
    MiniOrbWindow {}

    // Guided 4-Step Setup Wizard Modal
    OnboardingWizardModal {
        id: onboardingWizard
    }
}
