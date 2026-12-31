import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Rectangle {
    id: bar
    implicitHeight: 58
    color: Tokens.bgSurface

    signal openCommandPalette()

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 1
        color: Tokens.border
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: Tokens.spaceLg
        anchors.rightMargin: Tokens.spaceLg
        spacing: Tokens.spaceMd

        // Studio Brand + Live Status Pill + Compact Audio Pulse
        RowLayout {
            spacing: Tokens.spaceSm

            Rectangle {
                width: 32
                height: 32
                radius: Tokens.radiusMd
                color: Tokens.accent

                Text {
                    anchors.centerIn: parent
                    text: "J"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontMd
                    font.weight: Font.Bold
                    color: Tokens.accentTextOnSolid
                }
            }

            ColumnLayout {
                spacing: 0
                Text {
                    text: "JARVIS"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontBase
                    font.weight: Font.Bold
                    color: Tokens.textPrimary
                }
                Text {
                    text: "Desktop Studio"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.font2Xs
                    color: Tokens.textMuted
                }
            }

            StudioBadge {
                Layout.leftMargin: 4
                showDot: true
                text: jarvisBridge ? jarvisBridge.stateLabel : "Ready"
                tone: {
                    if (!jarvisBridge) return "neutral"
                    if (jarvisBridge.isOffline) return "warning"
                    if (jarvisBridge.stateName === "THINKING_SPEAKING") return "info"
                    if (jarvisBridge.isListening) return "success"
                    return "neutral"
                }
            }

            VoiceWaveform {
                compact: true
                Layout.leftMargin: 2
            }

            StudioBadge {
                visible: jarvisBridge ? jarvisBridge.actionBusy : false
                text: "Working..."
                iconName: "refresh"
                tone: "accent"
            }
        }

        // Unified Quick Ask + Ctrl+K Command Palette Trigger
        RowLayout {
            Layout.fillWidth: true
            Layout.minimumWidth: 140
            Layout.maximumWidth: 300
            spacing: 6

            StudioField {
                id: askInput
                Layout.fillWidth: true
                leadingIcon: "sparkles"
                clearable: true
                placeholderText: "Ask JARVIS in English or Tanglish..."
                onAccepted: {
                    if (jarvisBridge && text.trim().length > 0 && !jarvisBridge.actionBusy) {
                        jarvisBridge.sendText(text)
                    }
                }
            }

            Connections {
                target: jarvisBridge ? jarvisBridge : null
                function onFormCleared(formId) {
                    if (formId === "chat_input") askInput.text = ""
                }
            }

            StudioButton {
                visible: askInput.text.trim().length > 0
                iconName: "send"
                text: "Send"
                variant: "primary"
                compact: true
                enabled: jarvisBridge ? !jarvisBridge.actionBusy : true
                onClicked: {
                    if (jarvisBridge && askInput.text.trim().length > 0) {
                        jarvisBridge.sendText(askInput.text)
                    }
                }
            }

            StudioButton {
                visible: jarvisBridge ? jarvisBridge.stateName === "THINKING_SPEAKING" : false
                iconName: "stop"
                text: "Stop"
                variant: "soft_danger"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.stopSpeaking() }
            }

            StudioButton {
                text: "Ctrl+K"
                iconName: "search"
                variant: "secondary"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Open Command Palette (Ctrl+K)"
                onClicked: bar.openCommandPalette()
            }
        }

        Item { Layout.fillWidth: true }

        // Crisp Quick Controls
        RowLayout {
            spacing: 6

            StudioButton {
                iconName: (jarvisBridge && jarvisBridge.isSleeping) ? "play" : "pause"
                text: (jarvisBridge && jarvisBridge.isSleeping) ? "Wake" : "Pause"
                variant: (jarvisBridge && jarvisBridge.isSleeping) ? "primary" : "secondary"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.toggleSleepWake() }
            }

            StudioButton {
                iconName: (jarvisBridge && jarvisBridge.muted) ? "mic_off" : "mic"
                text: (jarvisBridge && jarvisBridge.muted) ? "Muted" : "Mic"
                variant: (jarvisBridge && jarvisBridge.muted) ? "soft_danger" : "secondary"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Mute / Unmute Mic (Ctrl+M)"
                onClicked: { if (jarvisBridge) jarvisBridge.toggleMute() }
            }

            StudioButton {
                iconName: (jarvisBridge && jarvisBridge.privateMode) ? "eye_off" : "eye"
                text: (jarvisBridge && jarvisBridge.privateMode) ? "Private On" : "Private"
                variant: (jarvisBridge && jarvisBridge.privateMode) ? "primary" : "secondary"
                compact: true
                onClicked: {
                    if (jarvisBridge) jarvisBridge.togglePrivateMode(!jarvisBridge.privateMode)
                }
            }

            StudioButton {
                iconName: "globe"
                text: (jarvisBridge && jarvisBridge.isOffline) ? "Offline" : "Online"
                variant: (jarvisBridge && jarvisBridge.isOffline) ? "primary" : "secondary"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.toggleOfflineMode() }
            }

            StudioButton {
                visible: jarvisBridge ? jarvisBridge.pendingCount > 0 : false
                iconName: "alert"
                text: "Approvals"
                badgeText: jarvisBridge ? String(jarvisBridge.pendingCount) : "0"
                variant: "danger"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Open Activity & Approval Audit"
                onClicked: { if (jarvisBridge) jarvisBridge.openSecuritySubTab(3) }
            }

            StudioButton {
                iconName: "chat"
                text: (jarvisBridge && jarvisBridge.conversationOpen) ? "Hide Chat" : "Chat"
                variant: (jarvisBridge && jarvisBridge.conversationOpen) ? "primary" : "secondary"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Toggle Conversation Drawer (Ctrl+/)"
                onClicked: { if (jarvisBridge) jarvisBridge.toggleConversationPanel() }
            }

            StudioButton {
                iconName: "help"
                variant: (jarvisBridge && jarvisBridge.guideOpen) ? "primary" : "secondary"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Feature Guide — ask how to use anything (F1)"
                onClicked: { if (jarvisBridge) jarvisBridge.toggleGuidePanel() }
            }

            StudioButton {
                iconName: "sparkles"
                variant: (jarvisBridge && jarvisBridge.miniOrbVisible) ? "primary" : "secondary"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Toggle Floating Mini-Orb"
                onClicked: { if (jarvisBridge) jarvisBridge.toggleMiniOrb() }
            }

            StudioButton {
                iconName: Tokens.isDark ? "sun" : "moon"
                variant: "secondary"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: (Tokens.isDark ? "Switch to Light Porcelain" : "Switch to Dark Obsidian") + " (Ctrl+Shift+D)"
                onClicked: { if (jarvisBridge) jarvisBridge.toggleDarkMode() }
            }
        }
    }
}
