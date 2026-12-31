import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Item {
    id: root
    property int subTab: 0
    readonly property bool wideLayout: width >= 760
    property string selectedToolName: ""
    property string selectedToolDesc: ""
    property string selectedToolTier: "safe"
    property string selectedToolSchema: "{}"
    property bool showTechnicalSchema: false

    // Inline key configuration state for Gallery items
    property string setupPresetId: ""
    property string setupPresetName: ""
    property var setupFields: []
    property var setupValues: ({})

    function openSetup(itemId, itemName, fieldsJson) {
        root.setupPresetId = itemId
        root.setupPresetName = itemName
        var parsed = []
        try { parsed = JSON.parse(fieldsJson || "[]") } catch (e) { parsed = [] }
        var vals = {}
        for (var i = 0; i < parsed.length; i++) {
            vals[parsed[i].key] = ""
        }
        root.setupValues = vals
        root.setupFields = parsed
    }

    function selectToolByName(toolName) {
        root.subTab = 3
        if (!jarvisBridge || !jarvisBridge.toolsModel) return
        var model = jarvisBridge.toolsModel
        for (var i = 0; i < model.count; i++) {
            var row = model.getRow(i)
            if (row && row.name === toolName) {
                root.selectedToolName = row.name || ""
                root.selectedToolDesc = row.description || ""
                root.selectedToolTier = row.effectiveTier || "safe"
                root.selectedToolSchema = row.schemaJson || "{}"
                return
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Tokens.spaceLg

        RowLayout {
            Layout.fillWidth: true
            spacing: Tokens.spaceMd

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    text: "Tools & Extensions"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXl
                    font.weight: Font.Bold
                    color: Tokens.textPrimary
                }
                Text {
                    text: "Connect app integrations, manage plugins and MCP servers, or run any JARVIS tool directly."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            StudioButton {
                iconName: "refresh"
                text: "Refresh All"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.refreshExtensions() }
            }
        }

        StudioSegmentedBar {
            Layout.alignment: Qt.AlignLeft
            currentIndex: root.subTab
            items: [
                { label: "App Gallery", icon: "sparkles", badge: jarvisBridge ? jarvisBridge.galleryModel.count : 0 },
                { label: "Plugins & MCP", icon: "plug", badge: jarvisBridge ? (jarvisBridge.pluginsModel.count + jarvisBridge.mcpServersModel.count) : 0 },
                { label: "REST Connectors", icon: "globe", badge: jarvisBridge ? jarvisBridge.restConnectorsModel.count : 0 },
                { label: "Tool Studio", icon: "wrench", badge: jarvisBridge ? jarvisBridge.toolsModel.count : 0 }
            ]
            onActivated: function(idx) { root.subTab = idx }
        }

        // SUB-TAB 0: App Gallery + Inline Encrypted Key Setup
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 0
            spacing: Tokens.spaceMd

            StudioCard {
                Layout.fillWidth: true
                visible: root.setupPresetId.length > 0
                title: "Configure " + root.setupPresetName
                subtitle: "Credentials are stored encrypted with Windows DPAPI on your computer."
                iconName: "key"
                compact: true

                Repeater {
                    model: root.setupFields
                    delegate: ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        spacing: 4
                        Text {
                            text: (modelData.label || modelData.key) + (modelData.required ? " *" : "")
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fontSm
                            font.weight: Font.Medium
                            color: Tokens.textPrimary
                        }
                        StudioField {
                            Layout.fillWidth: true
                            echoMode: modelData.secret ? TextInput.Password : TextInput.Normal
                            placeholderText: modelData.placeholder || modelData.key
                            onTextChanged: {
                                var cp = Object.assign({}, root.setupValues)
                                cp[modelData.key] = text
                                root.setupValues = cp
                            }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    Item { Layout.fillWidth: true }
                    StudioButton { text: "Cancel"; onClicked: root.setupPresetId = "" }
                    StudioButton {
                        iconName: "check"
                        text: "Save & Connect"
                        variant: "primary"
                        enabled: jarvisBridge ? !jarvisBridge.actionBusy : true
                        onClicked: {
                            if (jarvisBridge) {
                                jarvisBridge.configureGallerySecrets(root.setupPresetId, JSON.stringify(root.setupValues), true)
                            }
                        }
                    }
                }

                Connections {
                    target: jarvisBridge ? jarvisBridge : null
                    function onFormCleared(formId) {
                        if (formId === "gallery_setup") root.setupPresetId = ""
                    }
                }
            }

            EmptyStateCard {
                Layout.fillWidth: true
                visible: galleryList.count === 0
                iconName: "sparkles"
                heading: "App Connector Gallery"
                explanation: "Ready-to-connect presets (GitHub, Telegram, Notion, Discord, Slack, and curated MCP presets) load automatically when the session starts."
            }

            ListView {
                id: galleryList
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: count > 0
                clip: true
                spacing: Tokens.spaceSm
                model: jarvisBridge ? jarvisBridge.galleryModel : null
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                delegate: Rectangle {
                    required property string itemId
                    required property string name
                    required property string category
                    required property string description
                    required property string kind
                    required property bool configured
                    required property bool isEnabled
                    required property string fieldsJson
                    required property string toolsSummary

                    width: galleryList.width
                    height: 102
                    radius: Tokens.radiusLg
                    color: Tokens.bgSurface
                    border.width: 1
                    border.color: isEnabled ? Tokens.accentBorder : Tokens.border

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 12

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            RowLayout {
                                spacing: 8
                                Text { text: name; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontMd; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                                StudioBadge { text: category; tone: "neutral" }
                                StudioBadge {
                                    text: configured ? (isEnabled ? "Active" : "Ready") : "Needs Keys"
                                    tone: configured ? (isEnabled ? "success" : "accent") : "warning"
                                    showDot: true
                                }
                            }
                            Text { Layout.fillWidth: true; text: description; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; color: Tokens.textSecondary; elide: Text.ElideRight }
                            Text { visible: toolsSummary.length > 0; Layout.fillWidth: true; text: "Actions: " + toolsSummary; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textMuted; elide: Text.ElideRight }
                        }

                        StudioButton { iconName: "key"; text: "Setup Keys"; compact: true; onClicked: root.openSetup(itemId, name, fieldsJson) }
                        StudioButton { visible: kind === "mcp"; iconName: "plus"; text: "Install MCP"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.installMcpPreset(itemId) } }
                        StudioSwitch { checked: isEnabled; enabled: configured; onToggled: function(v) { if (jarvisBridge) jarvisBridge.toggleGalleryPreset(itemId, v) } }
                    }
                }
            }
        }

        // SUB-TAB 1: Plugins & MCP Servers
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 1
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            ColumnLayout {
                width: Math.max(200, parent.width - 4)
                spacing: Tokens.spaceLg

                StudioCard {
                    Layout.fillWidth: true
                    title: "Local Python Plugins"
                    iconName: "plug"

                    EmptyStateCard {
                        Layout.fillWidth: true
                        visible: pluginList.count === 0
                        iconName: "plug"
                        heading: "No plugins found"
                        explanation: "Place plugin folders with plugin.json inside the project's plugins directory."
                    }

                    ListView {
                        id: pluginList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(240, count * 68)
                        visible: count > 0
                        clip: true
                        spacing: 6
                        model: jarvisBridge ? jarvisBridge.pluginsModel : null

                        delegate: Rectangle {
                            required property string itemId
                            required property string name
                            required property string version
                            required property string description
                            required property bool isEnabled
                            required property string status
                            required property string effectiveTier
                            required property string error

                            width: pluginList.width
                            implicitHeight: error.length > 0 ? 78 : 62
                            radius: Tokens.radiusMd
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: error.length > 0 ? Tokens.danger : (isEnabled ? Tokens.accentBorder : Tokens.border)

                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    RowLayout {
                                        spacing: 6
                                        Text { text: name + " v" + version; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                                        StudioBadge { text: status; tone: error.length > 0 ? "danger" : (isEnabled ? "success" : "neutral"); showDot: true }
                                    }
                                    Text { Layout.fillWidth: true; text: description; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary; elide: Text.ElideRight }
                                    Text { visible: error.length > 0; Layout.fillWidth: true; text: error; font.family: Tokens.fontFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.danger; elide: Text.ElideRight }
                                }
                                StudioCombo {
                                    implicitWidth: 115
                                    model: ["safe", "confirm", "restricted"]
                                    currentIndex: Math.max(0, ["safe", "confirm", "restricted"].indexOf(effectiveTier))
                                    onActivated: function(idx) {
                                        if (jarvisBridge) jarvisBridge.setPluginTier(itemId, ["safe", "confirm", "restricted"][idx])
                                    }
                                }
                                StudioButton { iconName: "refresh"; text: "Reload"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.reloadPlugin(itemId) } }
                                StudioSwitch { checked: isEnabled; onToggled: function(v) { if (jarvisBridge) jarvisBridge.togglePlugin(itemId, v) } }
                            }
                        }
                    }
                }

                StudioCard {
                    Layout.fillWidth: true
                    title: "External MCP Servers"
                    iconName: "globe"

                    EmptyStateCard {
                        Layout.fillWidth: true
                        visible: mcpList.count === 0
                        iconName: "plug"
                        heading: "No MCP servers added yet"
                        explanation: "Install one from the App Gallery or add a local stdio or streamable-http MCP server below."
                    }

                    ListView {
                        id: mcpList
                        Layout.fillWidth: true
                        implicitHeight: Math.min(240, count * 64)
                        visible: count > 0
                        clip: true
                        spacing: 6
                        model: jarvisBridge ? jarvisBridge.mcpServersModel : null

                        delegate: Rectangle {
                            required property string itemId
                            required property string name
                            required property string transport
                            required property bool isEnabled
                            required property string status
                            required property int toolCount
                            required property string endpointSummary
                            required property string error

                            width: mcpList.width
                            implicitHeight: error.length > 0 ? 78 : 58
                            radius: Tokens.radiusMd
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: error.length > 0 ? Tokens.danger : (status === "connected" ? Tokens.accentBorder : Tokens.border)

                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 8
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    RowLayout {
                                        spacing: 6
                                        Text { text: name + " (" + transport + ")"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.Medium; color: Tokens.textPrimary }
                                        StudioBadge { text: status + " · " + toolCount + " tools"; tone: error.length > 0 ? "danger" : (status === "connected" ? "success" : "neutral"); showDot: true }
                                    }
                                    Text { Layout.fillWidth: true; text: endpointSummary; font.family: Tokens.monoFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textMuted; elide: Text.ElideRight }
                                    Text { visible: error.length > 0; Layout.fillWidth: true; text: error; font.family: Tokens.fontFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.danger; elide: Text.ElideRight }
                                }
                                StudioButton { iconName: "refresh"; text: "Reconnect"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.reconnectMcpServer(itemId) } }
                                StudioSwitch { checked: isEnabled; onToggled: function(v) { if (jarvisBridge) jarvisBridge.toggleMcpServer(itemId, v) } }
                                StudioButton { iconName: "trash"; text: "Remove"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.removeMcpServer(itemId) } }
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 3
                        columnSpacing: Tokens.spaceSm
                        rowSpacing: Tokens.spaceSm
                        StudioField { id: mcpId; Layout.fillWidth: true; placeholderText: "ID (e.g. filesystem)" }
                        StudioField { id: mcpName; Layout.fillWidth: true; placeholderText: "Display Name" }
                        StudioCombo { id: mcpTr; Layout.fillWidth: true; model: ["stdio", "streamable-http"] }
                        StudioField { id: mcpCmdUrl; Layout.fillWidth: true; placeholderText: "Command (npx) or https:// URL" }
                        StudioField { id: mcpArgs; Layout.fillWidth: true; placeholderText: "Args (space separated)" }
                        StudioButton {
                            iconName: "plus"
                            text: "Add Server"
                            variant: "primary"
                            onClicked: {
                                if (jarvisBridge) {
                                    jarvisBridge.addOrUpdateMcpServer(mcpId.text, mcpName.text, mcpTr.currentText, mcpCmdUrl.text, mcpArgs.text, "", "confirm")
                                }
                            }
                        }
                    }
                }
            }
        }

        // SUB-TAB 2: Custom REST Connectors
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 2
            title: "Custom REST & Webhook Connectors"
            subtitle: "Create your own safe HTTP actions without writing Python code."
            iconName: "globe"

            EmptyStateCard {
                Layout.fillWidth: true
                visible: restList.count === 0
                iconName: "globe"
                heading: "No custom webhooks configured"
                explanation: "Add any personal API or smart-home webhook endpoint below."
            }

            ListView {
                id: restList
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: count > 0
                clip: true
                spacing: 6
                model: jarvisBridge ? jarvisBridge.restConnectorsModel : null
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                delegate: Rectangle {
                    required property string itemId
                    required property string name
                    required property string baseUrl
                    required property bool isEnabled
                    required property int actionsCount
                    width: restList.width
                    height: 54
                    radius: Tokens.radiusMd
                    color: Tokens.bgSubtle
                    border.width: 1
                    border.color: Tokens.border

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        ColumnLayout {
                            Layout.fillWidth: true
                            Text { text: name + " (" + actionsCount + " action(s))"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.Medium; color: Tokens.textPrimary }
                            Text { text: baseUrl; font.family: Tokens.monoFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textMuted; elide: Text.ElideRight; Layout.fillWidth: true }
                        }
                        StudioSwitch { checked: isEnabled; onToggled: function(v) { if (jarvisBridge) jarvisBridge.toggleRestConnector(itemId, v) } }
                        StudioButton { iconName: "trash"; text: "Remove"; variant: "soft_danger"; compact: true; onClicked: { if (jarvisBridge) jarvisBridge.removeRestConnector(itemId) } }
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

            GridLayout {
                Layout.fillWidth: true
                columns: 3
                columnSpacing: Tokens.spaceSm
                rowSpacing: Tokens.spaceSm
                StudioField { id: restName; Layout.fillWidth: true; placeholderText: "Connector Name (e.g. Home Webhook)" }
                StudioField { id: restBase; Layout.fillWidth: true; placeholderText: "Base URL (https://...)" }
                StudioCombo { id: restMethod; Layout.fillWidth: true; model: ["GET", "POST", "PUT", "DELETE"] }
                StudioField { id: restAction; Layout.fillWidth: true; placeholderText: "Action Name (e.g. trigger_lights)" }
                StudioField { id: restPath; Layout.fillWidth: true; placeholderText: "Path (e.g. /api/lights)" }
                StudioButton {
                    iconName: "plus"
                    text: "Create Connector"
                    variant: "primary"
                    onClicked: {
                        if (jarvisBridge) {
                            jarvisBridge.addSimpleRestConnector("", restName.text, restBase.text, restAction.text, restMethod.currentText, restPath.text, restName.text, true)
                        }
                    }
                }
            }
        }

        // SUB-TAB 3: Interactive Tool Studio
        StudioCard {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 3
            title: "Tool Studio"
            subtitle: "Search any built-in, plugin, or MCP capability and execute it with structured inputs."
            iconName: "wrench"

            StudioField {
                Layout.fillWidth: true
                leadingIcon: "search"
                clearable: true
                placeholderText: "Search tools (e.g. weather, battery, file, gmail)..."
                onTextChanged: { if (jarvisBridge) jarvisBridge.searchTools(text) }
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Tokens.spaceLg

                ListView {
                    id: toolList
                    Layout.preferredWidth: 330
                    Layout.fillHeight: true
                    clip: true
                    spacing: 6
                    model: jarvisBridge ? jarvisBridge.toolsModel : null
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                    delegate: Rectangle {
                        required property string name
                        required property string description
                        required property string effectiveTier
                        required property string schemaJson
                        readonly property bool sel: root.selectedToolName === name

                        width: toolList.width
                        height: 58
                        radius: Tokens.radiusMd
                        color: sel ? Tokens.accentSoft : Tokens.bgSubtle
                        border.width: 1
                        border.color: sel ? Tokens.accentBorder : Tokens.border

                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 2
                            RowLayout {
                                Layout.fillWidth: true
                                Text {
                                    Layout.fillWidth: true
                                    text: name
                                    font.family: Tokens.monoFamily
                                    font.pixelSize: Tokens.fontXs
                                    font.weight: Font.DemiBold
                                    color: sel ? Tokens.accent : Tokens.textPrimary
                                    elide: Text.ElideRight
                                }
                                StudioBadge {
                                    text: effectiveTier === "safe" ? "Safe" : (effectiveTier === "restricted" ? "High Impact" : "Ask First")
                                    tone: effectiveTier === "safe" ? "success" : (effectiveTier === "restricted" ? "danger" : "warning")
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: description
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.font2Xs
                                color: Tokens.textMuted
                                elide: Text.ElideRight
                            }
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                root.selectedToolName = name
                                root.selectedToolDesc = description
                                root.selectedToolTier = effectiveTier
                                root.selectedToolSchema = schemaJson
                            }
                        }
                    }
                }

                ScrollView {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentWidth: availableWidth
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                    ColumnLayout {
                        width: Math.max(200, parent.width - 4)
                        spacing: Tokens.spaceMd

                        EmptyStateCard {
                            Layout.fillWidth: true
                            visible: root.selectedToolName.length === 0
                            iconName: "wrench"
                            heading: "Choose an action on the left"
                            explanation: "Every tool renders plain labeled inputs and runs through JARVIS 3-tier safety checks."
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: root.selectedToolName.length > 0
                            spacing: Tokens.spaceSm

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text {
                                    Layout.fillWidth: true
                                    text: root.selectedToolName
                                    font.family: Tokens.monoFamily
                                    font.pixelSize: Tokens.fontMd
                                    font.weight: Font.Bold
                                    color: Tokens.textPrimary
                                }
                                StudioBadge {
                                    text: root.selectedToolTier.toUpperCase()
                                    tone: root.selectedToolTier === "safe" ? "success" : (root.selectedToolTier === "restricted" ? "danger" : "warning")
                                }
                            }

                            Text {
                                Layout.fillWidth: true
                                text: root.selectedToolDesc
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontSm
                                color: Tokens.textSecondary
                                wrapMode: Text.WordWrap
                            }

                            JsonSchemaForm {
                                id: schemaForm
                                Layout.fillWidth: true
                                schemaJson: root.selectedToolSchema
                                submitLabel: "Run Action"
                                onSubmitted: function(argsJson) {
                                    if (jarvisBridge) jarvisBridge.runToolFromForm(root.selectedToolName, argsJson)
                                }
                            }

                            StudioButton {
                                text: root.showTechnicalSchema ? "Hide Technical Schema" : "Show Technical Schema"
                                variant: "ghost"
                                compact: true
                                onClicked: root.showTechnicalSchema = !root.showTechnicalSchema
                            }

                            StudioTextArea {
                                Layout.fillWidth: true
                                visible: root.showTechnicalSchema
                                minHeight: 110
                                readOnly: true
                                monospace: true
                                text: root.selectedToolSchema
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                visible: jarvisBridge ? jarvisBridge.lastToolResultTitle.length > 0 : false
                                spacing: 4
                                Text {
                                    text: jarvisBridge ? jarvisBridge.lastToolResultTitle : ""
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fontSm
                                    font.weight: Font.DemiBold
                                    color: Tokens.textPrimary
                                }
                                StudioTextArea {
                                    Layout.fillWidth: true
                                    minHeight: 150
                                    readOnly: true
                                    monospace: true
                                    text: jarvisBridge ? jarvisBridge.lastToolResultJson : ""
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
