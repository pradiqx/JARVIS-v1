import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: galleryRoot
    clip: true

    function parseFields(jsonStr) {
        try {
            var arr = JSON.parse(jsonStr || "[]")
            return Array.isArray(arr) ? arr : []
        } catch (e) {
            return []
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Text {
                text: jarvisBridge.galleryStatusText
                color: "#9EC2D8"
                font.pixelSize: 11
                elide: Text.ElideRight
                Layout.fillWidth: true
                Layout.minimumWidth: 0
            }

            Button {
                implicitHeight: 26
                leftPadding: 10
                rightPadding: 10
                text: "Refresh"
                onClicked: jarvisBridge.refreshGallery()
                contentItem: Text {
                    text: parent.text
                    color: "#00E5FF"
                    font.pixelSize: 10
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: parent.hovered ? "#1E3046" : "#121E2E"
                    border.width: 1
                    border.color: "#27415C"
                }
            }
        }

        ListView {
            id: galleryList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            model: galleryModel

            delegate: Rectangle {
                id: card
                required property string presetId
                required property string name
                required property string kind
                required property string category
                required property string description
                required property string docsHint
                required property bool enabled
                required property bool configured
                required property string missingSummary
                required property string secretFieldsJson
                required property bool supportsOAuth
                required property bool oauthConnected
                required property string toolsSummary
                required property int toolCount
                required property string mcpServerId
                required property bool mcpInstalled
                required property string mcpStatus
                required property string errorMessage

                property bool formOpen: false
                property var parsedFields: galleryRoot.parseFields(card.secretFieldsJson)
                property var draftValues: ({})

                width: Math.max(200, galleryList.width - 4)
                implicitHeight: cardCol.implicitHeight + 18
                radius: 10
                color: "#C8101826"
                border.width: 1
                border.color: card.errorMessage.length > 0
                              ? "#782936"
                              : (card.enabled ? "#1E5F48" : "#273A50")

                ColumnLayout {
                    id: cardCol
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        Text {
                            text: card.name
                            color: "#EAF5FB"
                            font.family: jarvisBridge.tamilFont
                            font.pixelSize: 13
                            font.bold: true
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }

                        Rectangle {
                            radius: 4
                            color: "#152538"
                            implicitWidth: catLabel.implicitWidth + 10
                            implicitHeight: 18
                            Text {
                                id: catLabel
                                anchors.centerIn: parent
                                text: card.category.toUpperCase()
                                color: "#8ED8EE"
                                font.pixelSize: 9
                                font.bold: true
                            }
                        }

                        Rectangle {
                            radius: 4
                            color: card.enabled ? "#123A2B" : (card.configured ? "#1A2C40" : "#332612")
                            implicitWidth: stLabel.implicitWidth + 10
                            implicitHeight: 18
                            Text {
                                id: stLabel
                                anchors.centerIn: parent
                                text: {
                                    if (card.kind === "mcp") {
                                        return card.mcpInstalled ? card.mcpStatus.toUpperCase() : "INSTALLABLE"
                                    }
                                    if (card.enabled) return "ACTIVE"
                                    if (card.oauthConnected || card.configured) return "READY"
                                    return "NEEDS KEY"
                                }
                                color: card.enabled ? "#7CFFC4" : (card.configured ? "#9ADBF5" : "#FFD166")
                                font.pixelSize: 9
                                font.bold: true
                            }
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: card.description
                        color: "#B4CCE0"
                        font.pixelSize: 11
                        wrapMode: Text.WordWrap
                    }

                    Text {
                        Layout.fillWidth: true
                        visible: card.docsHint.length > 0
                        text: card.docsHint
                        color: "#6E8FA8"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Text {
                        Layout.fillWidth: true
                        visible: card.toolsSummary.length > 0
                        text: "Tools (" + card.toolCount + "): " + card.toolsSummary
                        color: "#7FA5BF"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Text {
                        Layout.fillWidth: true
                        visible: card.missingSummary.length > 0
                        text: "Missing: " + card.missingSummary
                        color: "#FFD166"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        visible: card.errorMessage.length > 0
                        radius: 6
                        color: "#36161E"
                        border.width: 1
                        border.color: "#732C3B"
                        implicitHeight: errTxt.implicitHeight + 10

                        Text {
                            id: errTxt
                            anchors.fill: parent
                            anchors.margins: 5
                            text: card.errorMessage
                            color: "#FFAEBA"
                            font.pixelSize: 10
                            wrapMode: Text.WordWrap
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        visible: card.formOpen && card.parsedFields.length > 0
                        radius: 8
                        color: "#A80B131E"
                        border.width: 1
                        border.color: "#22384F"
                        implicitHeight: fieldsCol.implicitHeight + 16

                        ColumnLayout {
                            id: fieldsCol
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 6

                            Repeater {
                                model: card.parsedFields
                                delegate: ColumnLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    spacing: 2

                                    RowLayout {
                                        Layout.fillWidth: true
                                        Text {
                                            text: modelData.label + " (" + modelData.key + ")"
                                            color: "#C4DCEB"
                                            font.pixelSize: 10
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                            Layout.minimumWidth: 0
                                        }
                                        Text {
                                            text: modelData.has_value ? "[saved]" : (modelData.required ? "[required]" : "[optional]")
                                            color: modelData.has_value ? "#7CFFC4" : "#8AA6BD"
                                            font.pixelSize: 9
                                            font.bold: true
                                        }
                                    }

                                    TextField {
                                        Layout.fillWidth: true
                                        implicitHeight: 28
                                        text: modelData.is_secret ? "" : (modelData.value || "")
                                        placeholderText: modelData.has_value && modelData.is_secret
                                                         ? "Encrypted in DPAPI (enter new value to overwrite)"
                                                         : (modelData.placeholder || modelData.key)
                                        placeholderTextColor: "#5F7A92"
                                        echoMode: modelData.is_secret ? TextInput.Password : TextInput.Normal
                                        color: "#EAF5FB"
                                        font.pixelSize: 11
                                        leftPadding: 8
                                        rightPadding: 8
                                        onTextChanged: {
                                            var copy = Object.assign({}, card.draftValues)
                                            copy[modelData.key] = text
                                            card.draftValues = copy
                                        }
                                        Component.onCompleted: {
                                            if (!modelData.is_secret && text.length > 0) {
                                                var copy = Object.assign({}, card.draftValues)
                                                copy[modelData.key] = text
                                                card.draftValues = copy
                                            }
                                        }
                                        background: Rectangle {
                                            radius: 5
                                            color: "#09101A"
                                            border.width: 1
                                            border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                                        }
                                    }
                                }
                            }

                            Flow {
                                Layout.fillWidth: true
                                spacing: 6

                                Button {
                                    implicitHeight: 26
                                    leftPadding: 12
                                    rightPadding: 12
                                    text: card.kind === "mcp" ? "Save & Install MCP" : "Save & Enable"
                                    onClicked: {
                                        var jsonPayload = JSON.stringify(card.draftValues)
                                        if (card.kind === "mcp") {
                                            jarvisBridge.installMcpPreset(card.presetId, jsonPayload)
                                        } else {
                                            jarvisBridge.configureGallerySecret(card.presetId, jsonPayload, true)
                                        }
                                        card.formOpen = false
                                    }
                                    contentItem: Text {
                                        text: parent.text
                                        color: "#04161F"
                                        font.pixelSize: 10
                                        font.bold: true
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 6
                                        color: parent.hovered ? "#33EEFF" : "#00E5FF"
                                    }
                                }

                                Button {
                                    implicitHeight: 26
                                    leftPadding: 10
                                    rightPadding: 10
                                    text: "Cancel"
                                    onClicked: card.formOpen = false
                                    contentItem: Text {
                                        text: parent.text
                                        color: "#B4CCE0"
                                        font.pixelSize: 10
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 6
                                        color: "#121E2E"
                                        border.width: 1
                                        border.color: "#27415C"
                                    }
                                }
                            }
                        }
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6

                        Button {
                            visible: card.kind === "native"
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: card.enabled ? "Disable" : "Enable"
                            onClicked: jarvisBridge.toggleGalleryPreset(card.presetId, !card.enabled)
                            contentItem: Text {
                                text: parent.text
                                color: card.enabled ? "#FFB4BE" : "#04161F"
                                font.pixelSize: 10
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: card.enabled
                                       ? (parent.hovered ? "#481E28" : "#2D141C")
                                       : (parent.hovered ? "#33EEFF" : "#00E5FF")
                                border.width: 1
                                border.color: card.enabled ? "#7C3646" : "#00B8D4"
                            }
                        }

                        Button {
                            visible: card.kind === "mcp" && !card.mcpInstalled
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: "Install 1-Click"
                            onClicked: jarvisBridge.installMcpPreset(card.presetId, JSON.stringify(card.draftValues))
                            contentItem: Text {
                                text: parent.text
                                color: "#04161F"
                                font.pixelSize: 10
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: parent.hovered ? "#33EEFF" : "#00E5FF"
                            }
                        }

                        Button {
                            visible: card.kind === "mcp" && card.mcpInstalled
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: card.enabled ? "Disable" : "Enable"
                            onClicked: jarvisBridge.toggleGalleryPreset(card.presetId, !card.enabled)
                            contentItem: Text {
                                text: parent.text
                                color: card.enabled ? "#FFB4BE" : "#04161F"
                                font.pixelSize: 10
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: card.enabled ? "#2D141C" : "#00E5FF"
                                border.width: 1
                                border.color: card.enabled ? "#7C3646" : "#00B8D4"
                            }
                        }

                        Button {
                            visible: card.parsedFields.length > 0
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: card.formOpen ? "Hide Keys" : "Configure"
                            onClicked: card.formOpen = !card.formOpen
                            contentItem: Text {
                                text: parent.text
                                color: "#C4DCEB"
                                font.pixelSize: 10
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: parent.hovered ? "#1E3046" : "#121E2E"
                                border.width: 1
                                border.color: "#27415C"
                            }
                        }

                        Button {
                            visible: card.supportsOAuth
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: card.oauthConnected ? "Reconnect Google" : "Connect Google"
                            onClicked: jarvisBridge.connectGoogleOAuth(
                                card.draftValues["GOOGLE_OAUTH_CLIENT_ID"] || "",
                                card.draftValues["GOOGLE_OAUTH_CLIENT_SECRET"] || ""
                            )
                            contentItem: Text {
                                text: parent.text
                                color: "#7CFFC4"
                                font.pixelSize: 10
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: parent.hovered ? "#194836" : "#103225"
                                border.width: 1
                                border.color: "#287458"
                            }
                        }
                    }
                }
            }
        }
    }
}
