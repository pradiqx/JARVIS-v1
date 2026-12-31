import QtQuick
import QtQuick.Controls
import QtQuick.Effects
import QtQuick.Layouts
import "."

Rectangle {
    id: overlay
    anchors.fill: parent
    color: Tokens.bgScrim
    visible: jarvisBridge ? jarvisBridge.hasPendingConfirmation : false
    z: 100

    readonly property bool requiresExplicitPhrase: jarvisBridge
        ? (jarvisBridge.pendingRiskTier === "restricted" || jarvisBridge.pendingStep >= 2)
        : false

    onVisibleChanged: {
        if (visible) {
            confirmPhraseField.text = ""
            denyBtn.forceActiveFocus()
        }
    }

    Keys.onEscapePressed: {
        if (jarvisBridge) jarvisBridge.resolveConfirmation(jarvisBridge.pendingCallId, false)
    }

    MouseArea {
        anchors.fill: parent
        onClicked: {}
    }

    Rectangle {
        id: dlgShadowBase
        anchors.fill: dlgCard
        radius: Tokens.radiusXl
        color: Tokens.bgElevated
        visible: false
    }

    MultiEffect {
        source: dlgShadowBase
        anchors.fill: dlgCard
        shadowEnabled: true
        shadowColor: Tokens.shadowColor
        shadowBlur: 0.7
        shadowVerticalOffset: 10
    }

    Rectangle {
        id: dlgCard
        width: Math.min(parent.width - 48, 560)
        implicitHeight: dialogCol.implicitHeight + 44
        anchors.centerIn: parent
        color: Tokens.bgElevated
        radius: Tokens.radiusXl
        border.width: 1
        border.color: overlay.requiresExplicitPhrase ? Tokens.danger : Tokens.borderStrong

        ColumnLayout {
            id: dialogCol
            anchors.fill: parent
            anchors.margins: 22
            spacing: Tokens.spaceMd

            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm

                Rectangle {
                    width: 30
                    height: 30
                    radius: Tokens.radiusMd
                    color: overlay.requiresExplicitPhrase ? Tokens.dangerSoft : Tokens.warningSoft

                    StudioIcon {
                        anchors.centerIn: parent
                        name: overlay.requiresExplicitPhrase ? "alert" : "shield"
                        size: 16
                        color: overlay.requiresExplicitPhrase ? Tokens.danger : Tokens.warning
                    }
                }

                StudioBadge {
                    text: jarvisBridge ? jarvisBridge.pendingRiskLabel : "Confirmation"
                    tone: overlay.requiresExplicitPhrase ? "danger" : "warning"
                    showDot: true
                }

                StudioBadge {
                    visible: jarvisBridge ? jarvisBridge.pendingTotalSteps > 1 : false
                    text: jarvisBridge
                        ? ("Step " + jarvisBridge.pendingStep + " of " + jarvisBridge.pendingTotalSteps)
                        : ""
                    tone: "neutral"
                }

                Item { Layout.fillWidth: true }

                Text {
                    text: jarvisBridge ? jarvisBridge.pendingToolName : ""
                    font.family: Tokens.monoFamily
                    font.pixelSize: Tokens.fontXs
                    color: Tokens.textMuted
                }
            }

            Text {
                Layout.fillWidth: true
                text: "Please confirm before JARVIS continues"
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.fontLg
                font.weight: Font.DemiBold
                color: Tokens.textPrimary
                wrapMode: Text.WordWrap
            }

            Text {
                Layout.fillWidth: true
                text: jarvisBridge ? jarvisBridge.pendingSummary : ""
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.fontBase
                color: Tokens.textPrimary
                wrapMode: Text.WordWrap
            }

            Rectangle {
                Layout.fillWidth: true
                visible: jarvisBridge ? jarvisBridge.pendingWarning.length > 0 : false
                color: Tokens.dangerSoft
                radius: Tokens.radiusMd
                border.width: 1
                border.color: Tokens.danger
                implicitHeight: warnLabel.implicitHeight + 16

                Text {
                    id: warnLabel
                    anchors.fill: parent
                    anchors.margins: 8
                    text: jarvisBridge ? jarvisBridge.pendingWarning : ""
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    color: Tokens.danger
                    wrapMode: Text.WordWrap
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: jarvisBridge ? jarvisBridge.pendingArgsText.length > 2 : false
                color: Tokens.bgMuted
                radius: Tokens.radiusMd
                border.width: 1
                border.color: Tokens.border
                implicitHeight: Math.min(130, argsLabel.implicitHeight + 16)

                ScrollView {
                    anchors.fill: parent
                    anchors.margins: 8
                    clip: true
                    Text {
                        id: argsLabel
                        width: parent.width
                        text: jarvisBridge ? jarvisBridge.pendingArgsText : ""
                        font.family: Tokens.monoFamily
                        font.pixelSize: Tokens.fontXs
                        color: Tokens.textSecondary
                        wrapMode: Text.WrapAnywhere
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: overlay.requiresExplicitPhrase
                spacing: 4

                Text {
                    text: "This action can change files, settings, or send external data. Type CONFIRM to allow:"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXs
                    font.weight: Font.Medium
                    color: Tokens.danger
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                StudioField {
                    id: confirmPhraseField
                    Layout.fillWidth: true
                    placeholderText: "Type CONFIRM"
                    onAccepted: {
                        if (jarvisBridge && allowBtn.enabled) {
                            jarvisBridge.resolveConfirmation(jarvisBridge.pendingCallId, true)
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 4
                spacing: Tokens.spaceSm

                Item { Layout.fillWidth: true }

                StudioButton {
                    id: denyBtn
                    text: "Cancel"
                    iconName: "close"
                    variant: "secondary"
                    onClicked: {
                        if (jarvisBridge) {
                            jarvisBridge.resolveConfirmation(jarvisBridge.pendingCallId, false)
                        }
                    }
                }

                StudioButton {
                    id: allowBtn
                    text: overlay.requiresExplicitPhrase ? "Allow High-Impact Action" : "Allow"
                    iconName: "check"
                    variant: overlay.requiresExplicitPhrase ? "danger" : "primary"
                    enabled: !overlay.requiresExplicitPhrase
                        || confirmPhraseField.text.trim().toUpperCase() === "CONFIRM"
                    onClicked: {
                        if (jarvisBridge) {
                            jarvisBridge.resolveConfirmation(jarvisBridge.pendingCallId, true)
                        }
                    }
                }
            }
        }
    }
}
