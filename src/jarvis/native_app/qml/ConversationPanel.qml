import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Rectangle {
    id: panel
    color: Tokens.bgSurface
    width: 392

    Keys.onEscapePressed: {
        if (jarvisBridge) jarvisBridge.setConversationOpen(false)
    }

    Rectangle {
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: 1
        color: Tokens.border
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Tokens.spaceLg
        spacing: Tokens.spaceMd

        RowLayout {
            Layout.fillWidth: true
            spacing: Tokens.spaceSm

            Rectangle {
                width: 30
                height: 30
                radius: Tokens.radiusMd
                color: Tokens.accentSoft
                border.width: 1
                border.color: Tokens.accentBorder

                StudioIcon {
                    anchors.centerIn: parent
                    name: "chat"
                    size: 15
                    color: Tokens.accent
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 1
                Text {
                    text: "Conversation"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontMd
                    font.weight: Font.DemiBold
                    color: Tokens.textPrimary
                }
                Text {
                    Layout.fillWidth: true
                    text: jarvisBridge ? jarvisBridge.stateExplanation : ""
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.font2Xs
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                }
            }

            StudioButton {
                iconName: "trash"
                variant: "ghost"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Clear conversation"
                onClicked: { if (jarvisBridge) jarvisBridge.clearTranscript() }
            }

            StudioButton {
                iconName: "close"
                variant: "ghost"
                compact: true
                ToolTip.visible: hovered
                ToolTip.text: "Close drawer (Ctrl+/)"
                onClicked: { if (jarvisBridge) jarvisBridge.setConversationOpen(false) }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            height: 1
            color: Tokens.border
        }

        EmptyStateCard {
            Layout.fillWidth: true
            visible: transcriptView.count === 0
            iconName: "chat"
            heading: "No messages in this session yet"
            explanation: "Speak normally or type below in English or Tanglish whenever you want JARVIS to help."
        }

        ListView {
            id: transcriptView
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
                id: msgDelegate
                required property string speaker
                required property string messageText
                required property string language
                required property string timestamp
                required property bool isFinal
                required property string cardType
                required property string cardJson
                required property string meta
                required property string verification

                width: transcriptView.width
                radius: Tokens.radiusLg
                color: speaker === "user"
                    ? Tokens.accentSoft
                    : (speaker === "system" ? Tokens.warningSoft : Tokens.bgSubtle)
                border.width: 1
                border.color: speaker === "user" ? Tokens.accentBorder : Tokens.border
                implicitHeight: msgCol.implicitHeight + 20

                ColumnLayout {
                    id: msgCol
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
                        visible: msgDelegate.cardType.length > 0
                        Layout.fillWidth: true
                        cardType: msgDelegate.cardType
                        cardJson: msgDelegate.cardJson
                        toolName: msgDelegate.meta
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Tokens.spaceSm

            StudioField {
                id: drawerInput
                Layout.fillWidth: true
                clearable: true
                placeholderText: "Type to JARVIS..."
                onAccepted: {
                    if (jarvisBridge && text.trim().length > 0) {
                        jarvisBridge.sendText(text)
                        text = ""
                    }
                }
            }

            StudioButton {
                iconName: "send"
                text: "Send"
                variant: "primary"
                compact: true
                enabled: drawerInput.text.trim().length > 0
                onClicked: {
                    if (jarvisBridge && drawerInput.text.trim().length > 0) {
                        jarvisBridge.sendText(drawerInput.text)
                        drawerInput.text = ""
                    }
                }
            }
        }
    }
}
