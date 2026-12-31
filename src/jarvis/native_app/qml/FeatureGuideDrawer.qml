import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Rectangle {
    id: drawer
    implicitWidth: 360
    color: Tokens.bgSurface

    property int currentSubTab: 0

    onVisibleChanged: {
        if (visible) {
            guideInput.forceActiveFocus()
        }
    }

    Keys.onEscapePressed: {
        if (jarvisBridge) jarvisBridge.setGuideOpen(false)
    }

    Connections {
        target: jarvisBridge ? jarvisBridge : null
        function onFormCleared(formId) {
            if (formId === "feature_guide") {
                guideInput.text = ""
            }
        }
        function onGuideChanged() {
            if (guideList.count > 0) {
                guideList.positionViewAtEnd()
            }
        }
    }

    Rectangle {
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.left: parent.left
        width: 1
        color: Tokens.border
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: 1
        spacing: 0

        // Drawer Header
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 58
            color: Tokens.bgSubtle

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 1
                color: Tokens.border
            }

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 14
                anchors.rightMargin: 10
                spacing: 8

                Rectangle {
                    width: 28
                    height: 28
                    radius: Tokens.radiusMd
                    color: Tokens.accentSoft
                    border.width: 1
                    border.color: Tokens.accentBorder

                    StudioIcon {
                        anchors.centerIn: parent
                        name: "help"
                        size: 15
                        color: Tokens.accent
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 0

                    Text {
                        text: "Feature Guide"
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.fontSm
                        font.weight: Font.DemiBold
                        color: Tokens.textPrimary
                    }

                    Text {
                        Layout.fillWidth: true
                        text: jarvisBridge ? ("On: " + jarvisBridge.guideContextLabel) : "Ask where anything lives"
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.font2Xs
                        color: Tokens.textMuted
                        elide: Text.ElideRight
                    }
                }

                StudioButton {
                    text: "Clear"
                    variant: "ghost"
                    compact: true
                    visible: jarvisBridge ? jarvisBridge.guideMessagesModel.count > 0 : false
                    onClicked: { if (jarvisBridge) jarvisBridge.clearFeatureGuide() }
                }

                StudioButton {
                    iconName: "close"
                    variant: "ghost"
                    compact: true
                    ToolTip.visible: hovered
                    ToolTip.text: "Close Feature Guide (Esc)"
                    onClicked: { if (jarvisBridge) jarvisBridge.setGuideOpen(false) }
                }
            }
        }

        // Messages + Empty Starter Prompts
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 14
                spacing: Tokens.spaceMd
                visible: guideList.count === 0

                StudioIcon {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: 28
                    name: "sparkles"
                    size: 26
                    color: Tokens.accent
                }

                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: "Ask how to use any JARVIS feature"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    font.weight: Font.DemiBold
                    color: Tokens.textPrimary
                    wrapMode: Text.WordWrap
                }

                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: "I locate the exact tab, sub-tab, and button — and give you a 1-click button to jump straight there. Works online or completely offline."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXs
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 6
                    spacing: 6

                    Text {
                        text: "Suggested for this screen"
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.font2Xs
                        font.weight: Font.DemiBold
                        color: Tokens.textMuted
                    }

                    Repeater {
                        model: jarvisBridge ? jarvisBridge.guideStarters : []
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: starterLbl.implicitHeight + 16
                            radius: Tokens.radiusMd
                            color: starterMouse.containsMouse ? Tokens.accentSoft : Tokens.bgSubtle
                            border.width: 1
                            border.color: starterMouse.containsMouse ? Tokens.accentBorder : Tokens.border
                            activeFocusOnTab: true
                            Accessible.role: Accessible.Button
                            Accessible.name: String(modelData)

                            Text {
                                id: starterLbl
                                anchors.fill: parent
                                anchors.margins: 8
                                text: String(modelData)
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontXs
                                color: Tokens.textPrimary
                                wrapMode: Text.WordWrap
                            }

                            Keys.onSpacePressed: {
                                if (jarvisBridge) jarvisBridge.askFeatureGuide(String(modelData))
                            }
                            Keys.onReturnPressed: {
                                if (jarvisBridge) jarvisBridge.askFeatureGuide(String(modelData))
                            }

                            MouseArea {
                                id: starterMouse
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: {
                                    if (jarvisBridge) jarvisBridge.askFeatureGuide(String(modelData))
                                }
                            }
                        }
                    }
                }

                Item { Layout.fillHeight: true }
            }

            ListView {
                id: guideList
                anchors.fill: parent
                anchors.margins: 12
                visible: count > 0
                clip: true
                spacing: Tokens.spaceSm
                model: jarvisBridge ? jarvisBridge.guideMessagesModel : null
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                delegate: ColumnLayout {
                    id: msgCol
                    required property string role
                    required property string text
                    required property string sourceLabel
                    required property string actionsJson

                    readonly property var parsedActions: {
                        if (!actionsJson || actionsJson.length === 0) return []
                        try { return JSON.parse(actionsJson) } catch (e) { return [] }
                    }

                    width: guideList.width
                    spacing: 4

                    Rectangle {
                        Layout.alignment: msgCol.role === "user" ? Qt.AlignRight : Qt.AlignLeft
                        Layout.maximumWidth: guideList.width - 20
                        implicitWidth: Math.min(guideList.width - 20, bubbleCol.implicitWidth + 20)
                        implicitHeight: bubbleCol.implicitHeight + 16
                        radius: Tokens.radiusLg
                        color: msgCol.role === "user" ? Tokens.accentSoft : Tokens.bgSubtle
                        border.width: 1
                        border.color: msgCol.role === "user" ? Tokens.accentBorder : Tokens.border

                        ColumnLayout {
                            id: bubbleCol
                            anchors.fill: parent
                            anchors.margins: 9
                            spacing: 6

                            Text {
                                Layout.fillWidth: true
                                text: msgCol.text
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontXs
                                color: Tokens.textPrimary
                                wrapMode: Text.WordWrap
                            }

                            StudioBadge {
                                visible: msgCol.role !== "user" && msgCol.sourceLabel.length > 0
                                text: msgCol.sourceLabel
                                tone: msgCol.sourceLabel === "Built-in Guide" ? "neutral" : "info"
                            }

                            Flow {
                                Layout.fillWidth: true
                                visible: msgCol.parsedActions.length > 0
                                spacing: 6

                                Repeater {
                                    model: msgCol.parsedActions
                                    delegate: StudioButton {
                                        required property var modelData
                                        text: String(modelData.label || "Take me there")
                                        iconName: "chevron_right"
                                        variant: "primary"
                                        compact: true
                                        onClicked: {
                                            if (jarvisBridge) {
                                                jarvisBridge.navigateToFeature(
                                                    Number(modelData.tabIndex || 0),
                                                    Number(modelData.subTabIndex || 0),
                                                    String(modelData.target || "")
                                                )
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

        // Busy indicator row
        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 14
            Layout.rightMargin: 14
            Layout.bottomMargin: 6
            visible: jarvisBridge ? jarvisBridge.guideBusy : false
            spacing: 6

            StudioIcon { name: "refresh"; size: 13; color: Tokens.accent }
            Text {
                text: "Finding feature..."
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.font2Xs
                color: Tokens.textSecondary
            }
        }

        // Input Composer
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: composerRow.implicitHeight + 20
            color: Tokens.bgSubtle

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                height: 1
                color: Tokens.border
            }

            RowLayout {
                id: composerRow
                anchors.fill: parent
                anchors.margins: 10
                spacing: 6

                StudioField {
                    id: guideInput
                    Layout.fillWidth: true
                    leadingIcon: "search"
                    clearable: true
                    placeholderText: "Where is...? How do I...?"
                    enabled: jarvisBridge ? !jarvisBridge.guideBusy : true
                    onAccepted: {
                        if (jarvisBridge && text.trim().length > 0 && !jarvisBridge.guideBusy) {
                            jarvisBridge.askFeatureGuide(text)
                        }
                    }
                }

                StudioButton {
                    iconName: "send"
                    variant: "primary"
                    compact: true
                    ToolTip.visible: hovered
                    ToolTip.text: "Ask Feature Guide"
                    enabled: jarvisBridge ? (!jarvisBridge.guideBusy && guideInput.text.trim().length > 0) : false
                    onClicked: {
                        if (jarvisBridge && guideInput.text.trim().length > 0) {
                            jarvisBridge.askFeatureGuide(guideInput.text)
                        }
                    }
                }
            }
        }
    }
}
