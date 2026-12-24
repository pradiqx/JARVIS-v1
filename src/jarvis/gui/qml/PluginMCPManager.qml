import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: pluginsRoot

    property bool showAddForm: false
    property string formTransport: "stdio"
    property string formTier: "confirm"
    property bool formEnabled: true

    component TierCombo: ComboBox {
        id: combo
        implicitHeight: 26
        contentItem: Text {
            leftPadding: 8
            rightPadding: 22
            text: combo.displayText
            color: "#EAF6FC"
            font.pixelSize: 10
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: 6
            color: "#09101B"
            border.width: 1
            border.color: "#27415C"
        }
        delegate: ItemDelegate {
            width: combo.width
            required property var modelData
            required property int index
            contentItem: Text {
                text: modelData[combo.textRole]
                color: "#DCEFF7"
                font.pixelSize: 10
                elide: Text.ElideRight
            }
            background: Rectangle {
                color: highlighted ? "#1A3248" : "#0B1320"
            }
        }
        popup: Popup {
            y: combo.height + 2
            width: combo.width
            implicitHeight: Math.min(180, contentItem.implicitHeight + 2)
            padding: 1
            contentItem: ListView {
                clip: true
                implicitHeight: contentHeight
                model: combo.popup.visible ? combo.delegateModel : null
                currentIndex: combo.highlightedIndex
                ScrollIndicator.vertical: ScrollIndicator {}
            }
            background: Rectangle {
                radius: 6
                color: "#0B1320"
                border.width: 1
                border.color: "#27415C"
            }
        }
    }

    function openEditMcp(item) {
        mcpIdField.text = item.serverId
        mcpNameField.text = item.name
        pluginsRoot.formTransport = item.transport
        mcpCommandField.text = item.commandText
        mcpArgsField.text = item.argsText
        mcpUrlField.text = item.urlText
        mcpEnvField.text = item.envJson
        mcpHeadersField.text = item.headersJson
        pluginsRoot.formTier = item.riskTier
        pluginsRoot.formEnabled = item.enabled
        pluginsRoot.showAddForm = true
    }

    function resetMcpForm() {
        mcpIdField.text = ""
        mcpNameField.text = ""
        pluginsRoot.formTransport = "stdio"
        mcpCommandField.text = ""
        mcpArgsField.text = ""
        mcpUrlField.text = ""
        mcpEnvField.text = "{}"
        mcpHeadersField.text = "{}"
        pluginsRoot.formTier = "confirm"
        pluginsRoot.formEnabled = true
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        // Sub-view switcher (Local Python Plugins + MCP Servers)
        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Button {
                implicitHeight: 28
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: "Plugins"
                onClicked: jarvisBridge.setPluginsSubTab("plugins")
                contentItem: Text {
                    text: parent.text
                    color: jarvisBridge.pluginsSubTab === "plugins" ? "#04161F" : "#C4DCEB"
                    font.pixelSize: 10
                    font.bold: jarvisBridge.pluginsSubTab === "plugins"
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }
                background: Rectangle {
                    radius: 7
                    color: jarvisBridge.pluginsSubTab === "plugins" ? "#00E5FF" : "#121E2E"
                    border.width: 1
                    border.color: jarvisBridge.pluginsSubTab === "plugins" ? "#00E5FF" : "#273E56"
                }
            }

            Button {
                implicitHeight: 28
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: "MCP"
                onClicked: jarvisBridge.setPluginsSubTab("mcp")
                contentItem: Text {
                    text: parent.text
                    color: jarvisBridge.pluginsSubTab === "mcp" ? "#04161F" : "#C4DCEB"
                    font.pixelSize: 10
                    font.bold: jarvisBridge.pluginsSubTab === "mcp"
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }
                background: Rectangle {
                    radius: 7
                    color: jarvisBridge.pluginsSubTab === "mcp" ? "#00E5FF" : "#121E2E"
                    border.width: 1
                    border.color: jarvisBridge.pluginsSubTab === "mcp" ? "#00E5FF" : "#273E56"
                }
            }

            Button {
                implicitHeight: 28
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: "Gallery"
                onClicked: jarvisBridge.setPluginsSubTab("gallery")
                contentItem: Text {
                    text: parent.text
                    color: jarvisBridge.pluginsSubTab === "gallery" ? "#04161F" : "#C4DCEB"
                    font.pixelSize: 10
                    font.bold: jarvisBridge.pluginsSubTab === "gallery"
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }
                background: Rectangle {
                    radius: 7
                    color: jarvisBridge.pluginsSubTab === "gallery" ? "#00E5FF" : "#121E2E"
                    border.width: 1
                    border.color: jarvisBridge.pluginsSubTab === "gallery" ? "#00E5FF" : "#273E56"
                }
            }

            Button {
                implicitHeight: 28
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: "REST APIs"
                onClicked: jarvisBridge.setPluginsSubTab("rest")
                contentItem: Text {
                    text: parent.text
                    color: jarvisBridge.pluginsSubTab === "rest" ? "#04161F" : "#C4DCEB"
                    font.pixelSize: 10
                    font.bold: jarvisBridge.pluginsSubTab === "rest"
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                }
                background: Rectangle {
                    radius: 7
                    color: jarvisBridge.pluginsSubTab === "rest" ? "#00E5FF" : "#121E2E"
                    border.width: 1
                    border.color: jarvisBridge.pluginsSubTab === "rest" ? "#00E5FF" : "#273E56"
                }
            }
        }

        // ---- 1. Local Plugins View ----
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: jarvisBridge.pluginsSubTab === "plugins"
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                spacing: 6

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Text {
                        Layout.fillWidth: true
                        text: jarvisBridge.pluginStatusText
                        color: "#8EC3D8"
                        font.pixelSize: 11
                        font.bold: true
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "Folder: " + jarvisBridge.pluginsDirText
                        color: "#6B87A0"
                        font.pixelSize: 10
                        elide: Text.ElideMiddle
                    }
                }

                Button {
                    implicitWidth: 68
                    implicitHeight: 28
                    text: "Scan"
                    onClicked: jarvisBridge.refreshPlugins()
                    contentItem: Text {
                        text: parent.text
                        color: "#C8E6F5"
                        font.pixelSize: 11
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 7
                        color: parent.hovered ? "#1B2E44" : "#121E2E"
                        border.width: 1
                        border.color: "#27415C"
                    }
                }

                Button {
                    implicitWidth: 92
                    implicitHeight: 28
                    text: "Reload All"
                    onClicked: jarvisBridge.reloadPlugins("")
                    contentItem: Text {
                        text: parent.text
                        color: "#04161F"
                        font.pixelSize: 11
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 7
                        color: parent.hovered ? "#33EEFF" : "#00E5FF"
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 12
                color: "#800B111C"
                border.width: 1
                border.color: "#223247"

                Text {
                    anchors.centerIn: parent
                    width: parent.width - 40
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    visible: pluginList.count === 0
                    text: "No plugins found in plugins/.\nDrop a folder with plugin.json + plugin.py and click Scan."
                    color: "#6C88A0"
                    font.pixelSize: 12
                }

                ListView {
                    id: pluginList
                    anchors.fill: parent
                    anchors.margins: 8
                    clip: true
                    spacing: 8
                    model: pluginModel

                    ScrollBar.vertical: ScrollBar {
                        policy: ScrollBar.AsNeeded
                    }

                    delegate: Rectangle {
                        id: pluginCard
                        required property string pluginId
                        required property string name
                        required property string version
                        required property string description
                        required property string author
                        required property bool enabled
                        required property string status
                        required property string requestedTier
                        required property string tierOverride
                        required property string effectiveTier
                        required property string permissionsText
                        required property string toolsSummary
                        required property int toolCount
                        required property string errorMessage
                        required property string pluginDir

                        width: pluginList.width - 6
                        implicitHeight: cardCol.implicitHeight + 18
                        radius: 10
                        color: "#C8101826"
                        border.width: 1
                        border.color: pluginCard.status === "error" || pluginCard.status === "invalid"
                                      ? "#782936"
                                      : (pluginCard.status === "loaded" ? "#1E5F48" : "#273A50")

                        ColumnLayout {
                            id: cardCol
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6

                                Text {
                                    text: pluginCard.name + " (v" + pluginCard.version + ")"
                                    color: "#EAF5FB"
                                    font.family: jarvisBridge.tamilFont
                                    font.pixelSize: 13
                                    font.bold: true
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Rectangle {
                                    radius: 4
                                    color: pluginCard.status === "loaded"
                                           ? "#123A2B"
                                           : (pluginCard.status === "disabled" ? "#192636" : "#421822")
                                    implicitWidth: stLabel.implicitWidth + 10
                                    implicitHeight: 18
                                    Text {
                                        id: stLabel
                                        anchors.centerIn: parent
                                        text: pluginCard.status.toUpperCase()
                                        color: pluginCard.status === "loaded"
                                               ? "#7CFFC4"
                                               : (pluginCard.status === "disabled" ? "#9CB6CA" : "#FF9AA2")
                                        font.pixelSize: 9
                                        font.bold: true
                                    }
                                }

                                Rectangle {
                                    radius: 4
                                    color: pluginCard.effectiveTier === "restricted"
                                           ? "#3D1820"
                                           : (pluginCard.effectiveTier === "confirm" ? "#38280D" : "#11362D")
                                    implicitWidth: tierLabel.implicitWidth + 10
                                    implicitHeight: 18
                                    Text {
                                        id: tierLabel
                                        anchors.centerIn: parent
                                        text: pluginCard.effectiveTier.toUpperCase()
                                        color: pluginCard.effectiveTier === "restricted"
                                               ? "#FF8A80"
                                               : (pluginCard.effectiveTier === "confirm" ? "#FFD166" : "#7CFFC4")
                                        font.pixelSize: 9
                                        font.bold: true
                                    }
                                }
                            }

                            Text {
                                Layout.fillWidth: true
                                visible: pluginCard.description.length > 0
                                text: pluginCard.description
                                color: "#B8D0E2"
                                font.family: jarvisBridge.tamilFont
                                font.pixelSize: 11
                                wrapMode: Text.WordWrap
                            }

                            Text {
                                Layout.fillWidth: true
                                text: "ID: " + pluginCard.pluginId
                                      + " · Tools (" + pluginCard.toolCount + "): " + pluginCard.toolsSummary
                                color: "#7FA5BF"
                                font.pixelSize: 10
                                wrapMode: Text.WordWrap
                            }

                            Text {
                                Layout.fillWidth: true
                                text: "Requested: " + pluginCard.requestedTier
                                      + " · Permissions: " + pluginCard.permissionsText
                                color: "#6889A3"
                                font.pixelSize: 10
                                elide: Text.ElideRight
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                visible: pluginCard.errorMessage.length > 0
                                radius: 6
                                color: "#36161E"
                                border.width: 1
                                border.color: "#732C3B"
                                implicitHeight: errText.implicitHeight + 10

                                Text {
                                    id: errText
                                    anchors.fill: parent
                                    anchors.margins: 5
                                    text: pluginCard.errorMessage
                                    color: "#FFAEBA"
                                    font.pixelSize: 10
                                    wrapMode: Text.WordWrap
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6

                                Button {
                                    implicitWidth: 82
                                    implicitHeight: 26
                                    enabled: pluginCard.status !== "invalid"
                                    text: pluginCard.enabled ? "Disable" : "Enable"
                                    onClicked: jarvisBridge.togglePluginEnabled(
                                        pluginCard.pluginId,
                                        !pluginCard.enabled
                                    )
                                    contentItem: Text {
                                        text: parent.text
                                        color: parent.enabled
                                               ? (pluginCard.enabled ? "#FFB4BE" : "#04161F")
                                               : "#54697B"
                                        font.pixelSize: 10
                                        font.bold: true
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 6
                                        color: !parent.enabled
                                               ? "#111A26"
                                               : (pluginCard.enabled
                                                  ? (parent.hovered ? "#481E28" : "#2D141C")
                                                  : (parent.hovered ? "#33EEFF" : "#00E5FF"))
                                        border.width: 1
                                        border.color: pluginCard.enabled ? "#7C3646" : "#00B8D4"
                                    }
                                }

                                Button {
                                    implicitWidth: 68
                                    implicitHeight: 26
                                    text: "Reload"
                                    onClicked: jarvisBridge.reloadPlugins(pluginCard.pluginId)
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

                                Item { Layout.fillWidth: true }

                                Text {
                                    text: "Trust:"
                                    color: "#7FA0BA"
                                    font.pixelSize: 10
                                }

                                TierCombo {
                                    implicitWidth: 172
                                    textRole: "label"
                                    valueRole: "val"
                                    model: [
                                        {"val": "default", "label": "Default (Confirm)"},
                                        {"val": "safe", "label": "Trust (Allow Safe)"},
                                        {"val": "confirm", "label": "Force Confirm"},
                                        {"val": "restricted", "label": "Force Restricted"}
                                    ]
                                    currentIndex: {
                                        var ov = pluginCard.tierOverride
                                        if (ov === "safe") return 1
                                        if (ov === "confirm") return 2
                                        if (ov === "restricted") return 3
                                        return 0
                                    }
                                    onActivated: function(idx) {
                                        var item = model[idx]
                                        if (item) {
                                            jarvisBridge.setPluginTier(pluginCard.pluginId, item.val)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // ---- 2. MCP Servers View ----
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: jarvisBridge.pluginsSubTab === "mcp"
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                spacing: 6

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Text {
                        Layout.fillWidth: true
                        text: jarvisBridge.mcpStatusText
                        color: "#8EC3D8"
                        font.pixelSize: 11
                        font.bold: true
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "Config: " + jarvisBridge.mcpConfigPathText
                        color: "#6B87A0"
                        font.pixelSize: 10
                        elide: Text.ElideMiddle
                    }
                }

                Button {
                    implicitWidth: 92
                    implicitHeight: 28
                    text: pluginsRoot.showAddForm ? "Close Form" : "+ Add Server"
                    onClicked: {
                        if (!pluginsRoot.showAddForm) {
                            pluginsRoot.resetMcpForm()
                        }
                        pluginsRoot.showAddForm = !pluginsRoot.showAddForm
                    }
                    contentItem: Text {
                        text: parent.text
                        color: "#DDF3FA"
                        font.pixelSize: 11
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 7
                        color: parent.hovered ? "#1B2E44" : "#121E2E"
                        border.width: 1
                        border.color: "#27415C"
                    }
                }

                Button {
                    implicitWidth: 92
                    implicitHeight: 28
                    text: "Reload All"
                    onClicked: jarvisBridge.reconnectMcpServer("")
                    contentItem: Text {
                        text: parent.text
                        color: "#04161F"
                        font.pixelSize: 11
                        font.bold: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 7
                        color: parent.hovered ? "#33EEFF" : "#00E5FF"
                    }
                }
            }

            // Collapsible Add / Edit MCP Server Card
            Rectangle {
                Layout.fillWidth: true
                visible: pluginsRoot.showAddForm
                implicitHeight: mcpFormCol.implicitHeight + 16
                radius: 10
                color: "#CC0F1826"
                border.width: 1
                border.color: "#00B8D4"

                ColumnLayout {
                    id: mcpFormCol
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        TextField {
                            id: mcpIdField
                            Layout.preferredWidth: 145
                            implicitHeight: 28
                            placeholderText: "Server ID (e.g. fs)"
                            placeholderTextColor: "#637E96"
                            color: "#EAF6FC"
                            font.pixelSize: 11
                            leftPadding: 8
                            background: Rectangle {
                                radius: 6
                                color: "#080F19"
                                border.width: 1
                                border.color: "#253D56"
                            }
                        }

                        TextField {
                            id: mcpNameField
                            Layout.fillWidth: true
                            implicitHeight: 28
                            placeholderText: "Display Name (optional)"
                            placeholderTextColor: "#637E96"
                            color: "#EAF6FC"
                            font.pixelSize: 11
                            leftPadding: 8
                            background: Rectangle {
                                radius: 6
                                color: "#080F19"
                                border.width: 1
                                border.color: "#253D56"
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        Text { text: "Transport:"; color: "#8DB0C9"; font.pixelSize: 10 }

                        Repeater {
                            model: ["stdio", "streamable-http"]
                            delegate: Button {
                                required property string modelData
                                implicitHeight: 24
                                text: modelData
                                onClicked: pluginsRoot.formTransport = modelData
                                contentItem: Text {
                                    text: parent.text
                                    color: pluginsRoot.formTransport === modelData ? "#04161F" : "#C4DCEB"
                                    font.pixelSize: 10
                                    font.bold: pluginsRoot.formTransport === modelData
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 5
                                    color: pluginsRoot.formTransport === modelData ? "#00E5FF" : "#152334"
                                }
                            }
                        }

                        Item { Layout.fillWidth: true }

                        Text { text: "Tier:"; color: "#8DB0C9"; font.pixelSize: 10 }
                        TierCombo {
                            implicitWidth: 112
                            textRole: "label"
                            valueRole: "val"
                            model: [
                                {"val": "confirm", "label": "Confirm"},
                                {"val": "safe", "label": "Safe"},
                                {"val": "restricted", "label": "Restricted"}
                            ]
                            currentIndex: {
                                if (pluginsRoot.formTier === "safe") return 1
                                if (pluginsRoot.formTier === "restricted") return 2
                                return 0
                            }
                            onActivated: function(idx) {
                                var item = model[idx]
                                if (item) pluginsRoot.formTier = item.val
                            }
                        }
                    }

                    // stdio fields
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: pluginsRoot.formTransport === "stdio"
                        spacing: 5

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            TextField {
                                id: mcpCommandField
                                Layout.preferredWidth: 140
                                implicitHeight: 28
                                placeholderText: "Command (npx / uvx / python)"
                                placeholderTextColor: "#637E96"
                                color: "#EAF6FC"
                                font.pixelSize: 11
                                leftPadding: 8
                                background: Rectangle {
                                    radius: 6
                                    color: "#080F19"
                                    border.width: 1
                                    border.color: "#253D56"
                                }
                            }
                            TextField {
                                id: mcpArgsField
                                Layout.fillWidth: true
                                implicitHeight: 28
                                placeholderText: "Args (e.g. -y @modelcontextprotocol/server-filesystem D:/docs)"
                                placeholderTextColor: "#637E96"
                                color: "#EAF6FC"
                                font.pixelSize: 11
                                leftPadding: 8
                                background: Rectangle {
                                    radius: 6
                                    color: "#080F19"
                                    border.width: 1
                                    border.color: "#253D56"
                                }
                            }
                        }

                        TextField {
                            id: mcpEnvField
                            Layout.fillWidth: true
                            implicitHeight: 28
                            text: "{}"
                            placeholderText: "Env JSON (supports ${VAR}, e.g. {\"TOKEN\": \"${MY_TOKEN}\"})"
                            placeholderTextColor: "#637E96"
                            color: "#EAF6FC"
                            font.pixelSize: 10
                            leftPadding: 8
                            background: Rectangle {
                                radius: 6
                                color: "#080F19"
                                border.width: 1
                                border.color: "#253D56"
                            }
                        }
                    }

                    // streamable-http fields
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: pluginsRoot.formTransport === "streamable-http"
                        spacing: 5

                        TextField {
                            id: mcpUrlField
                            Layout.fillWidth: true
                            implicitHeight: 28
                            placeholderText: "HTTP Endpoint URL (https://.../mcp)"
                            placeholderTextColor: "#637E96"
                            color: "#EAF6FC"
                            font.pixelSize: 11
                            leftPadding: 8
                            background: Rectangle {
                                radius: 6
                                color: "#080F19"
                                border.width: 1
                                border.color: "#253D56"
                            }
                        }

                        TextField {
                            id: mcpHeadersField
                            Layout.fillWidth: true
                            implicitHeight: 28
                            text: "{}"
                            placeholderText: "Headers JSON (e.g. {\"Authorization\": \"Bearer ${MCP_TOKEN}\"})"
                            placeholderTextColor: "#637E96"
                            color: "#EAF6FC"
                            font.pixelSize: 10
                            leftPadding: 8
                            background: Rectangle {
                                radius: 6
                                color: "#080F19"
                                border.width: 1
                                border.color: "#253D56"
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        Button {
                            implicitHeight: 26
                            text: pluginsRoot.formEnabled ? "Connect on Save: ON" : "Connect on Save: OFF"
                            onClicked: pluginsRoot.formEnabled = !pluginsRoot.formEnabled
                            contentItem: Text {
                                text: parent.text
                                color: pluginsRoot.formEnabled ? "#7CFFC4" : "#9CB6CA"
                                font.pixelSize: 10
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: pluginsRoot.formEnabled ? "#11362A" : "#131F2E"
                                border.width: 1
                                border.color: pluginsRoot.formEnabled ? "#00E676" : "#27415C"
                            }
                        }

                        Item { Layout.fillWidth: true }

                        Button {
                            implicitWidth: 64
                            implicitHeight: 26
                            text: "Cancel"
                            onClicked: pluginsRoot.showAddForm = false
                            contentItem: Text {
                                text: parent.text
                                color: "#B8D0E2"
                                font.pixelSize: 10
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: "#152334"
                                border.width: 1
                                border.color: "#27415C"
                            }
                        }

                        Button {
                            implicitWidth: 96
                            implicitHeight: 26
                            text: "Save Server"
                            onClicked: {
                                jarvisBridge.saveMcpServer(
                                    mcpIdField.text,
                                    mcpNameField.text,
                                    pluginsRoot.formTransport,
                                    mcpCommandField.text,
                                    mcpArgsField.text,
                                    mcpUrlField.text,
                                    mcpEnvField.text,
                                    mcpHeadersField.text,
                                    pluginsRoot.formTier,
                                    pluginsRoot.formEnabled
                                )
                                pluginsRoot.showAddForm = false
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
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 12
                color: "#800B111C"
                border.width: 1
                border.color: "#223247"

                Text {
                    anchors.centerIn: parent
                    width: parent.width - 40
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    visible: mcpList.count === 0
                    text: "No MCP servers configured yet.\nClick '+ Add Server' or use /mcp add <id> stdio|http ... to connect tools."
                    color: "#6C88A0"
                    font.pixelSize: 12
                }

                ListView {
                    id: mcpList
                    anchors.fill: parent
                    anchors.margins: 8
                    clip: true
                    spacing: 8
                    model: mcpModel

                    ScrollBar.vertical: ScrollBar {
                        policy: ScrollBar.AsNeeded
                    }

                    delegate: Rectangle {
                        id: mcpCard
                        required property string serverId
                        required property string name
                        required property string transport
                        required property bool enabled
                        required property string status
                        required property string riskTier
                        required property string endpointSummary
                        required property string toolsSummary
                        required property int toolCount
                        required property string errorMessage
                        required property string commandText
                        required property string argsText
                        required property string urlText
                        required property string envJson
                        required property string headersJson
                        required property real timeoutSeconds

                        width: mcpList.width - 6
                        implicitHeight: mcpCol.implicitHeight + 18
                        radius: 10
                        color: "#C8101826"
                        border.width: 1
                        border.color: mcpCard.status === "error"
                                      ? "#782936"
                                      : (mcpCard.status === "connected" ? "#1E5F48" : "#273A50")

                        ColumnLayout {
                            id: mcpCol
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 6

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6

                                Text {
                                    text: mcpCard.name
                                    color: "#EAF5FB"
                                    font.family: jarvisBridge.tamilFont
                                    font.pixelSize: 13
                                    font.bold: true
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }

                                Rectangle {
                                    radius: 4
                                    color: "#152538"
                                    implicitWidth: trLabel.implicitWidth + 8
                                    implicitHeight: 18
                                    Text {
                                        id: trLabel
                                        anchors.centerIn: parent
                                        text: mcpCard.transport === "stdio" ? "STDIO" : "HTTP"
                                        color: "#8ED8EE"
                                        font.pixelSize: 9
                                        font.bold: true
                                    }
                                }

                                Rectangle {
                                    radius: 4
                                    color: mcpCard.status === "connected"
                                           ? "#123A2B"
                                           : (mcpCard.status === "disabled" ? "#192636" : "#421822")
                                    implicitWidth: mcpStLabel.implicitWidth + 10
                                    implicitHeight: 18
                                    Text {
                                        id: mcpStLabel
                                        anchors.centerIn: parent
                                        text: mcpCard.status.toUpperCase()
                                        color: mcpCard.status === "connected"
                                               ? "#7CFFC4"
                                               : (mcpCard.status === "disabled" ? "#9CB6CA" : "#FF9AA2")
                                        font.pixelSize: 9
                                        font.bold: true
                                    }
                                }

                                Rectangle {
                                    radius: 4
                                    color: mcpCard.riskTier === "restricted"
                                           ? "#3D1820"
                                           : (mcpCard.riskTier === "confirm" ? "#38280D" : "#11362D")
                                    implicitWidth: mcpTierLabel.implicitWidth + 10
                                    implicitHeight: 18
                                    Text {
                                        id: mcpTierLabel
                                        anchors.centerIn: parent
                                        text: mcpCard.riskTier.toUpperCase()
                                        color: mcpCard.riskTier === "restricted"
                                               ? "#FF8A80"
                                               : (mcpCard.riskTier === "confirm" ? "#FFD166" : "#7CFFC4")
                                        font.pixelSize: 9
                                        font.bold: true
                                    }
                                }
                            }

                            Text {
                                Layout.fillWidth: true
                                text: "ID: " + mcpCard.serverId + " · " + mcpCard.endpointSummary
                                color: "#9CBAD0"
                                font.pixelSize: 10
                                elide: Text.ElideRight
                            }

                            Text {
                                Layout.fillWidth: true
                                text: "Tools (" + mcpCard.toolCount + "): " + mcpCard.toolsSummary
                                color: "#7FA5BF"
                                font.pixelSize: 10
                                wrapMode: Text.WordWrap
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                visible: mcpCard.errorMessage.length > 0
                                radius: 6
                                color: "#36161E"
                                border.width: 1
                                border.color: "#732C3B"
                                implicitHeight: mcpErrTxt.implicitHeight + 10

                                Text {
                                    id: mcpErrTxt
                                    anchors.fill: parent
                                    anchors.margins: 5
                                    text: mcpCard.errorMessage
                                    color: "#FFAEBA"
                                    font.pixelSize: 10
                                    wrapMode: Text.WordWrap
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 5

                                Button {
                                    implicitWidth: 68
                                    implicitHeight: 26
                                    text: mcpCard.enabled ? "Disable" : "Enable"
                                    onClicked: jarvisBridge.toggleMcpEnabled(
                                        mcpCard.serverId,
                                        !mcpCard.enabled
                                    )
                                    contentItem: Text {
                                        text: parent.text
                                        color: mcpCard.enabled ? "#FFB4BE" : "#04161F"
                                        font.pixelSize: 10
                                        font.bold: true
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 6
                                        color: mcpCard.enabled
                                               ? (parent.hovered ? "#481E28" : "#2D141C")
                                               : (parent.hovered ? "#33EEFF" : "#00E5FF")
                                        border.width: 1
                                        border.color: mcpCard.enabled ? "#7C3646" : "#00B8D4"
                                    }
                                }

                                Button {
                                    implicitWidth: 74
                                    implicitHeight: 26
                                    text: "Reconnect"
                                    onClicked: jarvisBridge.reconnectMcpServer(mcpCard.serverId)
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
                                    implicitWidth: 48
                                    implicitHeight: 26
                                    text: "Edit"
                                    onClicked: pluginsRoot.openEditMcp(mcpCard)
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
                                    implicitWidth: 56
                                    implicitHeight: 26
                                    text: "Remove"
                                    onClicked: jarvisBridge.removeMcpServer(mcpCard.serverId)
                                    contentItem: Text {
                                        text: parent.text
                                        color: "#FF9AA2"
                                        font.pixelSize: 10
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

                                Item { Layout.fillWidth: true }

                                TierCombo {
                                    implicitWidth: 112
                                    textRole: "label"
                                    valueRole: "val"
                                    model: [
                                        {"val": "confirm", "label": "Confirm"},
                                        {"val": "safe", "label": "Safe (Trust)"},
                                        {"val": "restricted", "label": "Restricted"}
                                    ]
                                    currentIndex: {
                                        if (mcpCard.riskTier === "safe") return 1
                                        if (mcpCard.riskTier === "restricted") return 2
                                        return 0
                                    }
                                    onActivated: function(idx) {
                                        var item = model[idx]
                                        if (item) {
                                            jarvisBridge.setMcpServerTier(mcpCard.serverId, item.val)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // ---- Sub-view 3: Curated App Connector Gallery ----
        ConnectorGalleryView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: jarvisBridge.pluginsSubTab === "gallery"
        }

        // ---- Sub-view 4: Declarative Custom REST / Webhook Builder ----
        RestBuilderView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: jarvisBridge.pluginsSubTab === "rest"
        }
    }
}
