import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Item {
    id: root
    readonly property bool wideLayout: width >= 820

    GridLayout {
        anchors.fill: parent
        columns: root.wideLayout ? 2 : 1
        columnSpacing: Tokens.spaceLg
        rowSpacing: Tokens.spaceLg

        // LEFT COLUMN (~58%): Hero Voice Engine + Inline Conversation Feed
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredWidth: root.wideLayout ? 58 : 100
            spacing: Tokens.spaceLg

            // Hero Voice & Status Card
            StudioCard {
                Layout.fillWidth: true
                compact: true

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceLg

                    Rectangle {
                        width: 188
                        height: 54
                        radius: Tokens.radiusLg
                        color: Tokens.bgSubtle
                        border.width: 1
                        border.color: (jarvisBridge && jarvisBridge.isListening && !jarvisBridge.muted)
                            ? Tokens.accentBorder
                            : Tokens.border

                        VoiceWaveform {
                            anchors.centerIn: parent
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 3

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8

                            Text {
                                text: jarvisBridge ? jarvisBridge.stateLabel : "Ready"
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontLg
                                font.weight: Font.Bold
                                color: Tokens.textPrimary
                            }

                            StudioBadge {
                                text: (jarvisBridge && jarvisBridge.isOffline) ? "Local Ollama" : "Gemini Live"
                                iconName: (jarvisBridge && jarvisBridge.isOffline) ? "cpu" : "sparkles"
                                tone: (jarvisBridge && jarvisBridge.isOffline) ? "warning" : "accent"
                            }

                            StudioBadge {
                                visible: jarvisBridge ? jarvisBridge.visionEnabled : false
                                text: "Screen Shared"
                                iconName: "monitor"
                                tone: "success"
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: jarvisBridge ? jarvisBridge.stateExplanation : ""
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontSm
                            color: Tokens.textSecondary
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    StudioButton {
                        iconName: (jarvisBridge && jarvisBridge.isSleeping) ? "play" : "pause"
                        text: (jarvisBridge && jarvisBridge.isSleeping) ? "Wake JARVIS" : "Put to Sleep"
                        variant: (jarvisBridge && jarvisBridge.isSleeping) ? "primary" : "secondary"
                        compact: true
                        onClicked: { if (jarvisBridge) jarvisBridge.toggleSleepWake() }
                    }

                    StudioButton {
                        iconName: (jarvisBridge && jarvisBridge.muted) ? "mic_off" : "mic"
                        text: (jarvisBridge && jarvisBridge.muted) ? "Unmute Mic" : "Mute Mic"
                        variant: (jarvisBridge && jarvisBridge.muted) ? "soft_danger" : "secondary"
                        compact: true
                        onClicked: { if (jarvisBridge) jarvisBridge.toggleMute() }
                    }

                    StudioButton {
                        iconName: "monitor"
                        text: (jarvisBridge && jarvisBridge.visionEnabled) ? "Stop Screen Share" : "Share Screen"
                        variant: (jarvisBridge && jarvisBridge.visionEnabled) ? "primary" : "secondary"
                        compact: true
                        onClicked: { if (jarvisBridge) jarvisBridge.toggleVision() }
                    }

                    StudioButton {
                        iconName: "sliders"
                        text: "Audio & Voice"
                        variant: "ghost"
                        compact: true
                        onClicked: { if (jarvisBridge) jarvisBridge.setActiveTab(1) }
                    }
                }
            }

            // Live Inline Conversation Card
            StudioCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                title: "Live Conversation"
                subtitle: "English and Tanglish — speak aloud or type below."
                iconName: "chat"

                headerActions: [
                    StudioButton {
                        iconName: "trash"
                        text: "Clear"
                        variant: "ghost"
                        compact: true
                        onClicked: { if (jarvisBridge) jarvisBridge.clearTranscript() }
                    }
                ]

                // Quick prompt starter chips when transcript is empty
                Flow {
                    Layout.fillWidth: true
                    visible: homeTranscriptList.count === 0
                    spacing: Tokens.spaceSm

                    Repeater {
                        model: [
                            "What's my system status right now?",
                            "Check my active reminders and notes",
                            "Show running apps and browser tabs",
                            "What can you help me with today?"
                        ]
                        delegate: StudioButton {
                            required property string modelData
                            text: modelData
                            iconName: "sparkles"
                            variant: "secondary"
                            compact: true
                            onClicked: { if (jarvisBridge) jarvisBridge.sendText(modelData) }
                        }
                    }
                }

                EmptyStateCard {
                    Layout.fillWidth: true
                    visible: homeTranscriptList.count === 0
                    iconName: "mic"
                    heading: "Ready when you are"
                    explanation: "Say \"Hey Jarvis\", click a quick prompt above, or ask anything below."
                }

                Item {
                    Layout.fillHeight: true
                    visible: homeTranscriptList.count === 0
                }

                ListView {
                    id: homeTranscriptList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: count > 0
                    clip: true
                    spacing: Tokens.spaceSm
                    model: jarvisBridge ? jarvisBridge.transcriptModel : null

                    onCountChanged: {
                        if (count > 0) positionViewAtEnd()
                    }

                    ScrollBar.vertical: ScrollBar {
                        policy: ScrollBar.AsNeeded
                        width: 6
                    }

                    delegate: Rectangle {
                        id: hMsgDelegate
                        required property string speaker
                        required property string messageText
                        required property string language
                        required property string timestamp
                        required property bool isFinal
                        required property string cardType
                        required property string cardJson
                        required property string meta
                        required property string verification

                        width: homeTranscriptList.width
                        radius: Tokens.radiusLg
                        color: speaker === "user"
                            ? Tokens.accentSoft
                            : (speaker === "system" ? Tokens.warningSoft : Tokens.bgSubtle)
                        border.width: 1
                        border.color: speaker === "user" ? Tokens.accentBorder : Tokens.border
                        implicitHeight: hMsgCol.implicitHeight + 20

                        ColumnLayout {
                            id: hMsgCol
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 4

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Text {
                                    text: speaker === "user" ? "You" : (speaker === "jarvis" ? "JARVIS" : "Notice")
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fontXs
                                    font.weight: Font.DemiBold
                                    color: speaker === "user" ? Tokens.accent : Tokens.textSecondary
                                }
                                StudioBadge {
                                    visible: language.length > 0 && speaker !== "system"
                                    text: language.toUpperCase()
                                    tone: "neutral"
                                }
                                StudioBadge {
                                    visible: isFinal && speaker === "jarvis" && verification.length > 0
                                    text: verification === "verified" ? "Verified" : (verification === "action_failed" ? "Action Failed" : "Unverified")
                                    tone: verification === "verified" ? "success" : (verification === "action_failed" ? "danger" : "warning")
                                }
                                Item { Layout.fillWidth: true }
                                Text {
                                    text: timestamp + (isFinal ? "" : " ...")
                                    font.family: Tokens.monoFamily
                                    font.pixelSize: Tokens.font2Xs
                                    color: Tokens.textMuted
                                }
                                StudioButton {
                                    iconName: "copy"
                                    variant: "ghost"
                                    compact: true
                                    ToolTip.visible: hovered
                                    ToolTip.text: "Copy message"
                                    onClicked: { if (jarvisBridge) jarvisBridge.writeClipboard(messageText) }
                                }
                            }

                            Text {
                                Layout.fillWidth: true
                                text: messageText
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontSm
                                color: Tokens.textPrimary
                                wrapMode: Text.WordWrap
                            }

                            RichResultCard {
                                visible: hMsgDelegate.cardType.length > 0
                                Layout.fillWidth: true
                                cardType: hMsgDelegate.cardType
                                cardJson: hMsgDelegate.cardJson
                                toolName: hMsgDelegate.meta
                            }
                        }
                    }
                }

                // Bottom Inline Composer
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    StudioField {
                        id: homeAskField
                        Layout.fillWidth: true
                        leadingIcon: "chat"
                        clearable: true
                        placeholderText: "Message JARVIS..."
                        onAccepted: {
                            if (jarvisBridge && text.trim().length > 0 && !jarvisBridge.actionBusy) {
                                jarvisBridge.sendText(text)
                            }
                        }
                    }

                    Connections {
                        target: jarvisBridge ? jarvisBridge : null
                        function onFormCleared(formId) {
                            if (formId === "chat_input") homeAskField.text = ""
                        }
                    }

                    StudioButton {
                        iconName: "send"
                        text: "Send"
                        variant: "primary"
                        enabled: (jarvisBridge ? !jarvisBridge.actionBusy : true) && homeAskField.text.trim().length > 0
                        onClicked: {
                            if (jarvisBridge && homeAskField.text.trim().length > 0) {
                                jarvisBridge.sendText(homeAskField.text)
                            }
                        }
                    }

                    StudioButton {
                        visible: jarvisBridge ? jarvisBridge.stateName === "THINKING_SPEAKING" : false
                        iconName: "stop"
                        text: "Stop"
                        variant: "soft_danger"
                        onClicked: { if (jarvisBridge) jarvisBridge.stopSpeaking() }
                    }
                }
            }
        }

        // RIGHT COLUMN (~42%): System Pulse + Approvals & Alerts + Live Activity Feed
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredWidth: root.wideLayout ? 42 : 100
            spacing: Tokens.spaceLg

            // 0. Optional Compact First-Run Setup Hint
            StudioCard {
                Layout.fillWidth: true
                visible: jarvisBridge ? !jarvisBridge.onboardingCompleted : false
                compact: true

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    StudioBadge { iconName: "sparkles"; text: "Setup"; tone: "accent" }
                    Text {
                        Layout.fillWidth: true
                        text: "Finish desktop shortcuts or readiness checks"
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.fontXs
                        color: Tokens.textSecondary
                        elide: Text.ElideRight
                    }
                    StudioButton {
                        text: "Open"
                        variant: "primary"
                        compact: true
                        onClicked: { if (jarvisBridge) jarvisBridge.openOnboardingWizard() }
                    }
                    StudioButton {
                        iconName: "close"
                        variant: "ghost"
                        compact: true
                        ToolTip.visible: hovered
                        ToolTip.text: "Dismiss setup banner"
                        onClicked: { if (jarvisBridge) jarvisBridge.markOnboardingComplete(true) }
                    }
                }
            }

            // 1. Live System Pulse
            StudioCard {
                Layout.fillWidth: true
                title: "System Pulse"
                subtitle: jarvisBridge ? (jarvisBridge.osSummary + " · Up " + jarvisBridge.uptimeText) : ""
                iconName: "cpu"
                compact: true

                headerActions: [
                    StudioButton {
                        iconName: "refresh"
                        variant: "ghost"
                        compact: true
                        ToolTip.visible: hovered
                        ToolTip.text: "Refresh telemetry"
                        onClicked: { if (jarvisBridge) jarvisBridge.refreshTelemetryOnly() }
                    }
                ]

                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: Tokens.spaceSm
                    rowSpacing: Tokens.spaceSm

                    StudioMetricTile {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                        title: "Processor"
                        iconName: "cpu"
                        valueText: (jarvisBridge ? jarvisBridge.cpuPercent.toFixed(0) : "0") + "%"
                        progress: jarvisBridge ? (jarvisBridge.cpuPercent / 100.0) : 0
                        tone: (jarvisBridge && jarvisBridge.cpuPercent > 85) ? "danger" : "accent"
                    }

                    StudioMetricTile {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                        title: "Memory"
                        iconName: "database"
                        valueText: jarvisBridge ? (jarvisBridge.ramUsedGb.toFixed(1) + " / " + jarvisBridge.ramTotalGb.toFixed(1) + " GB") : "0 GB"
                        subtitle: (jarvisBridge ? jarvisBridge.ramPercent.toFixed(0) : "0") + "% used"
                        progress: jarvisBridge ? (jarvisBridge.ramPercent / 100.0) : 0
                        tone: (jarvisBridge && jarvisBridge.ramPercent > 85) ? "warning" : "info"
                    }

                    StudioMetricTile {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                        title: "Power & Battery"
                        iconName: "power"
                        valueText: (jarvisBridge && jarvisBridge.batteryPercent >= 0)
                            ? (jarvisBridge.batteryPercent + "%")
                            : "AC Power"
                        subtitle: (jarvisBridge && jarvisBridge.batteryPercent >= 0)
                            ? (jarvisBridge.batteryPlugged ? "Charging" : "On battery")
                            : "Desktop / Mains"
                        progress: (jarvisBridge && jarvisBridge.batteryPercent >= 0) ? (jarvisBridge.batteryPercent / 100.0) : -1
                        tone: (jarvisBridge && jarvisBridge.batteryPercent >= 0 && jarvisBridge.batteryPercent < 20) ? "warning" : "success"
                    }

                    StudioMetricTile {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                        title: "Voice Latency"
                        iconName: "activity"
                        valueText: (jarvisBridge && jarvisBridge.ttfaMs > 0) ? (jarvisBridge.ttfaMs + " ms") : "Standby"
                        subtitle: (jarvisBridge && jarvisBridge.ollamaReachable)
                            ? ("Ollama: " + jarvisBridge.ollamaModel)
                            : "Ollama offline"
                        tone: "accent"
                    }
                }

                Flow {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    StudioBadge {
                        iconName: "key"
                        text: jarvisBridge ? jarvisBridge.geminiKeyStatus : "Key unknown"
                        tone: (jarvisBridge && jarvisBridge.geminiKeyStatus.toLowerCase().indexOf("missing") === -1) ? "success" : "warning"
                    }

                    StudioBadge {
                        iconName: "book"
                        text: jarvisBridge ? jarvisBridge.ragStatsText : "0 docs"
                        tone: "neutral"
                    }
                }
            }

            // 2. Approvals & Active Alerts
            StudioCard {
                Layout.fillWidth: true
                title: (jarvisBridge && jarvisBridge.pendingCount > 0) ? "Pending Approvals" : "Timers & Reminders"
                iconName: (jarvisBridge && jarvisBridge.pendingCount > 0) ? "alert" : "clock"
                compact: true

                headerActions: [
                    StudioButton {
                        text: "Workspace"
                        variant: "ghost"
                        compact: true
                        onClicked: { if (jarvisBridge) jarvisBridge.setActiveTab(3) }
                    }
                ]

                Rectangle {
                    Layout.fillWidth: true
                    visible: jarvisBridge ? jarvisBridge.pendingCount > 0 : false
                    implicitHeight: apprCol.implicitHeight + 18
                    radius: Tokens.radiusMd
                    color: Tokens.dangerSoft
                    border.width: 1
                    border.color: Tokens.danger

                    ColumnLayout {
                        id: apprCol
                        anchors.fill: parent
                        anchors.margins: 9
                        spacing: 4
                        Text {
                            Layout.fillWidth: true
                            text: jarvisBridge ? (jarvisBridge.pendingCount + " action(s) awaiting confirmation") : ""
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontSm
                            font.weight: Font.DemiBold
                            color: Tokens.danger
                        }
                        Text {
                            Layout.fillWidth: true
                            text: jarvisBridge ? jarvisBridge.pendingSummary : ""
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontXs
                            color: Tokens.textPrimary
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                EmptyStateCard {
                    Layout.fillWidth: true
                    visible: homeAlertList.count === 0 && (!jarvisBridge || jarvisBridge.pendingCount === 0)
                    iconName: "clock"
                    heading: "No active timers or alarms"
                    explanation: "Ask JARVIS to set a timer, reminder, or create one in Workspace."
                }

                ListView {
                    id: homeAlertList
                    Layout.fillWidth: true
                    implicitHeight: Math.min(130, count * 40)
                    visible: count > 0
                    clip: true
                    spacing: 4
                    model: jarvisBridge ? jarvisBridge.alertsModel : null

                    delegate: Rectangle {
                        required property int itemId
                        required property string kind
                        required property string label
                        required property string status
                        required property string triggerDisplay

                        width: homeAlertList.width
                        height: 36
                        radius: Tokens.radiusSm
                        color: Tokens.bgSubtle
                        border.width: 1
                        border.color: Tokens.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 6
                            spacing: 6
                            StudioBadge { text: kind.toUpperCase(); tone: "accent" }
                            Text {
                                Layout.fillWidth: true
                                text: label + " · " + triggerDisplay
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontXs
                                color: Tokens.textPrimary
                                elide: Text.ElideRight
                            }
                            StudioButton {
                                iconName: "close"
                                variant: "ghost"
                                compact: true
                                ToolTip.visible: hovered
                                ToolTip.text: "Dismiss alert (with Undo)"
                                onClicked: { if (jarvisBridge) jarvisBridge.dismissAlert(itemId) }
                            }
                        }
                    }
                }
            }

            // 3. Real-Time Tool Activity Feed
            StudioCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                title: "Live Activity"
                iconName: "activity"
                compact: true

                headerActions: [
                    StudioButton {
                        text: "Full Audit"
                        variant: "ghost"
                        compact: true
                        onClicked: { if (jarvisBridge) jarvisBridge.setActiveTab(5) }
                    }
                ]

                EmptyStateCard {
                    Layout.fillWidth: true
                    visible: activityList.count === 0
                    iconName: "activity"
                    heading: "No actions run yet this session"
                    explanation: "Tool executions, file lookups, and workspace calls appear here live."
                }

                ListView {
                    id: activityList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: count > 0
                    clip: true
                    spacing: 4
                    model: jarvisBridge ? jarvisBridge.activityModel : null

                    ScrollBar.vertical: ScrollBar {
                        policy: ScrollBar.AsNeeded
                        width: 6
                    }

                    delegate: Rectangle {
                        required property string timestamp
                        required property string tool
                        required property string status
                        required property string summary

                        width: activityList.width
                        implicitHeight: actCol.implicitHeight + 14
                        radius: Tokens.radiusSm
                        color: Tokens.bgSubtle
                        border.width: 1
                        border.color: Tokens.border

                        ColumnLayout {
                            id: actCol
                            anchors.fill: parent
                            anchors.margins: 7
                            spacing: 2

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Text {
                                    text: timestamp
                                    font.family: Tokens.monoFamily
                                    font.pixelSize: Tokens.font2Xs
                                    color: Tokens.textMuted
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: tool
                                    font.family: Tokens.monoFamily
                                    font.pixelSize: Tokens.fontXs
                                    font.weight: Font.DemiBold
                                    color: Tokens.textPrimary
                                    elide: Text.ElideRight
                                }
                                StudioBadge {
                                    text: status
                                    tone: status === "OK" ? "success" : "danger"
                                }
                            }

                            Text {
                                visible: summary.length > 0
                                Layout.fillWidth: true
                                text: summary
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.font2Xs
                                color: Tokens.textSecondary
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
        }
    }
}
