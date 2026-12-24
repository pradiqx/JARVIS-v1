import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: restRoot
    clip: true

    property bool editorOpen: false
    property string formId: ""
    property string formName: ""
    property string formBaseUrl: "https://api.example.com"
    property string formDescription: ""
    property bool formAllowLocal: false
    property string formTier: "auto"
    property string formHeadersJson: "{}"
    property string formSecretsJson: "{}"
    property string formActionsJson: JSON.stringify([
        {
            "id": "get_status",
            "name": "Get Status",
            "description": "Read JSON endpoint status",
            "method": "GET",
            "path": "/status",
            "params": []
        }
    ], null, 2)

    function openBlank() {
        formId = "custom_api"
        formName = "Custom API"
        formBaseUrl = "https://httpbin.org"
        formDescription = "Custom REST API integration"
        formAllowLocal = false
        formTier = "auto"
        formHeadersJson = '{"Authorization": "Bearer ${CUSTOM_API_TOKEN}"}'
        formSecretsJson = '{"CUSTOM_API_TOKEN": ""}'
        formActionsJson = JSON.stringify([
            {
                "id": "get_info",
                "name": "Get Info",
                "description": "Fetch JSON info",
                "method": "GET",
                "path": "/get",
                "params": []
            }
        ], null, 2)
        editorOpen = true
    }

    function openWebhookTemplate() {
        formId = "my_webhook"
        formName = "Custom Webhook"
        formBaseUrl = "https://hooks.example.com/trigger"
        formDescription = "Send JSON payload to custom webhook endpoint"
        formAllowLocal = false
        formTier = "confirm"
        formHeadersJson = '{"Content-Type": "application/json"}'
        formSecretsJson = "{}"
        formActionsJson = JSON.stringify([
            {
                "id": "send",
                "name": "Send Webhook",
                "description": "POST message payload to webhook",
                "method": "POST",
                "path": "",
                "body_template": {"message": "{message}"},
                "params": [
                    {
                        "name": "message",
                        "location": "body",
                        "param_type": "string",
                        "required": true,
                        "description": "Message text to post"
                    }
                ]
            }
        ], null, 2)
        editorOpen = true
    }

    function loadForEdit(configJson) {
        try {
            var cfg = JSON.parse(configJson || "{}")
            formId = cfg.id || ""
            formName = cfg.name || ""
            formBaseUrl = cfg.base_url || ""
            formDescription = cfg.description || ""
            formAllowLocal = Boolean(cfg.allow_local)
            formTier = cfg.risk_tier || "auto"
            formHeadersJson = JSON.stringify(cfg.default_headers || {}, null, 2)
            formSecretsJson = "{}"
            formActionsJson = JSON.stringify(cfg.actions || [], null, 2)
            editorOpen = true
        } catch (e) {
            editorOpen = true
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Text {
                text: jarvisBridge.restStatusText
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
                text: "Webhook"
                onClicked: restRoot.openWebhookTemplate()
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
                implicitHeight: 26
                leftPadding: 10
                rightPadding: 10
                text: restRoot.editorOpen ? "Close" : "+ New REST"
                onClicked: {
                    if (restRoot.editorOpen) {
                        restRoot.editorOpen = false
                    } else {
                        restRoot.openBlank()
                    }
                }
                contentItem: Text {
                    text: parent.text
                    color: restRoot.editorOpen ? "#FFB4BE" : "#04161F"
                    font.pixelSize: 10
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: restRoot.editorOpen ? "#2D141C" : (parent.hovered ? "#33EEFF" : "#00E5FF")
                    border.width: 1
                    border.color: restRoot.editorOpen ? "#7C3646" : "#00B8D4"
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            visible: restRoot.editorOpen
            radius: 10
            color: "#D80E1724"
            border.width: 1
            border.color: "#284866"
            implicitHeight: Math.min(340, editorScroll.implicitHeight + 16)

            ScrollView {
                id: editorScroll
                anchors.fill: parent
                anchors.margins: 8
                clip: true

                ColumnLayout {
                    width: editorScroll.availableWidth
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        TextField {
                            Layout.preferredWidth: 130
                            implicitHeight: 28
                            text: restRoot.formId
                            placeholderText: "id (e.g. my_api)"
                            placeholderTextColor: "#637E96"
                            color: "#EAF5FB"
                            font.pixelSize: 11
                            onTextChanged: restRoot.formId = text
                            background: Rectangle {
                                radius: 5
                                color: "#09101A"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                            }
                        }

                        TextField {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 28
                            text: restRoot.formName
                            placeholderText: "Display Name"
                            placeholderTextColor: "#637E96"
                            color: "#EAF5FB"
                            font.pixelSize: 11
                            onTextChanged: restRoot.formName = text
                            background: Rectangle {
                                radius: 5
                                color: "#09101A"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                            }
                        }
                    }

                    TextField {
                        Layout.fillWidth: true
                        implicitHeight: 28
                        text: restRoot.formBaseUrl
                        placeholderText: "Base URL (https://... or http://127.0.0.1:8080)"
                        placeholderTextColor: "#637E96"
                        color: "#EAF5FB"
                        font.pixelSize: 11
                        onTextChanged: restRoot.formBaseUrl = text
                        background: Rectangle {
                            radius: 5
                            color: "#09101A"
                            border.width: 1
                            border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Button {
                            implicitHeight: 26
                            leftPadding: 10
                            rightPadding: 10
                            text: restRoot.formAllowLocal ? "Localhost/LAN: ON" : "Localhost/LAN: OFF"
                            onClicked: restRoot.formAllowLocal = !restRoot.formAllowLocal
                            contentItem: Text {
                                text: parent.text
                                color: restRoot.formAllowLocal ? "#7CFFC4" : "#9CBAD0"
                                font.pixelSize: 10
                                font.bold: restRoot.formAllowLocal
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 5
                                color: restRoot.formAllowLocal ? "#11362D" : "#0D1623"
                                border.width: 1
                                border.color: restRoot.formAllowLocal ? "#2B7D60" : "#243950"
                            }
                        }

                        ComboBox {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 26
                            textRole: "label"
                            valueRole: "val"
                            model: [
                                {"val": "auto", "label": "Risk: Auto (GET=Safe, Write=Confirm)"},
                                {"val": "safe", "label": "Risk: Tier 1 Safe"},
                                {"val": "confirm", "label": "Risk: Tier 2 Confirm"},
                                {"val": "restricted", "label": "Risk: Tier 3 Restricted"}
                            ]
                            currentIndex: {
                                if (restRoot.formTier === "safe") return 1
                                if (restRoot.formTier === "confirm") return 2
                                if (restRoot.formTier === "restricted") return 3
                                return 0
                            }
                            onActivated: function(idx) {
                                var item = model[idx]
                                if (item) restRoot.formTier = item.val
                            }
                        }
                    }

                    Text {
                        text: "Default Headers JSON (use ${SECRET_NAME} placeholders — never plaintext!):"
                        color: "#88A8C0"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    TextArea {
                        Layout.fillWidth: true
                        implicitHeight: 46
                        text: restRoot.formHeadersJson
                        color: "#DCEEF9"
                        font.pixelSize: 10
                        wrapMode: TextArea.WrapAnywhere
                        onTextChanged: restRoot.formHeadersJson = text
                        background: Rectangle {
                            radius: 5
                            color: "#09101A"
                            border.width: 1
                            border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                        }
                    }

                    Text {
                        text: "DPAPI Secrets JSON (encrypted into secrets.dpapi, omitted from connectors.json):"
                        color: "#88A8C0"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    TextArea {
                        Layout.fillWidth: true
                        implicitHeight: 40
                        text: restRoot.formSecretsJson
                        color: "#DCEEF9"
                        font.pixelSize: 10
                        wrapMode: TextArea.WrapAnywhere
                        onTextChanged: restRoot.formSecretsJson = text
                        background: Rectangle {
                            radius: 5
                            color: "#09101A"
                            border.width: 1
                            border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                        }
                    }

                    Text {
                        text: "Actions JSON Array:"
                        color: "#88A8C0"
                        font.pixelSize: 10
                    }

                    TextArea {
                        Layout.fillWidth: true
                        implicitHeight: 92
                        text: restRoot.formActionsJson
                        color: "#DCEEF9"
                        font.pixelSize: 10
                        wrapMode: TextArea.WrapAnywhere
                        onTextChanged: restRoot.formActionsJson = text
                        background: Rectangle {
                            radius: 5
                            color: "#09101A"
                            border.width: 1
                            border.color: parent.activeFocus ? "#00E5FF" : "#22384F"
                        }
                    }

                    Button {
                        Layout.alignment: Qt.AlignRight
                        implicitHeight: 28
                        leftPadding: 14
                        rightPadding: 14
                        text: "Save & Hot-Reload"
                        onClicked: {
                            var cfgObj = {
                                "id": restRoot.formId.trim(),
                                "name": restRoot.formName.trim() || restRoot.formId.trim(),
                                "description": restRoot.formDescription.trim(),
                                "base_url": restRoot.formBaseUrl.trim(),
                                "enabled": true,
                                "allow_local": restRoot.formAllowLocal,
                                "risk_tier": restRoot.formTier === "auto" ? null : restRoot.formTier,
                                "default_headers": JSON.parse(restRoot.formHeadersJson || "{}"),
                                "actions": JSON.parse(restRoot.formActionsJson || "[]")
                            }
                            jarvisBridge.saveRestConnector(
                                JSON.stringify(cfgObj),
                                restRoot.formSecretsJson || "{}"
                            )
                            restRoot.editorOpen = false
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

        ListView {
            id: restList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            model: restConnectorModel

            delegate: Rectangle {
                id: rCard
                required property string connectorId
                required property string name
                required property string description
                required property string baseUrl
                required property bool enabled
                required property bool allowLocal
                required property string riskTier
                required property string secretKeysSummary
                required property string missingSummary
                required property int actionsCount
                required property string toolsSummary
                required property int toolCount
                required property string errorMessage
                required property string configJson

                width: Math.max(200, restList.width - 4)
                implicitHeight: rCol.implicitHeight + 18
                radius: 10
                color: "#C8101826"
                border.width: 1
                border.color: rCard.errorMessage.length > 0
                              ? "#782936"
                              : (rCard.enabled ? "#1E5F48" : "#273A50")

                ColumnLayout {
                    id: rCol
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 5

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6

                        Text {
                            text: rCard.name
                            color: "#EAF5FB"
                            font.family: jarvisBridge.tamilFont
                            font.pixelSize: 13
                            font.bold: true
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }

                        Rectangle {
                            visible: rCard.allowLocal
                            radius: 4
                            color: "#1B2E42"
                            implicitWidth: locTxt.implicitWidth + 10
                            implicitHeight: 18
                            Text {
                                id: locTxt
                                anchors.centerIn: parent
                                text: "LOCAL OK"
                                color: "#8ED8EE"
                                font.pixelSize: 9
                                font.bold: true
                            }
                        }

                        Rectangle {
                            radius: 4
                            color: rCard.enabled ? "#123A2B" : "#192636"
                            implicitWidth: stTxt.implicitWidth + 10
                            implicitHeight: 18
                            Text {
                                id: stTxt
                                anchors.centerIn: parent
                                text: rCard.enabled ? "ENABLED" : "DISABLED"
                                color: rCard.enabled ? "#7CFFC4" : "#9CB6CA"
                                font.pixelSize: 9
                                font.bold: true
                            }
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: rCard.connectorId + " -> " + rCard.baseUrl
                        color: "#9CBAD0"
                        font.pixelSize: 10
                        elide: Text.ElideRight
                    }

                    Text {
                        Layout.fillWidth: true
                        text: "Tools (" + rCard.toolCount + "): " + rCard.toolsSummary
                        color: "#7FA5BF"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Text {
                        Layout.fillWidth: true
                        visible: rCard.missingSummary.length > 0
                        text: "Missing Secrets: " + rCard.missingSummary
                        color: "#FFD166"
                        font.pixelSize: 10
                    }

                    Flow {
                        Layout.fillWidth: true
                        spacing: 6

                        Button {
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: rCard.enabled ? "Disable" : "Enable"
                            onClicked: jarvisBridge.toggleRestConnector(rCard.connectorId, !rCard.enabled)
                            contentItem: Text {
                                text: parent.text
                                color: rCard.enabled ? "#FFB4BE" : "#04161F"
                                font.pixelSize: 10
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: rCard.enabled ? "#2D141C" : "#00E5FF"
                                border.width: 1
                                border.color: rCard.enabled ? "#7C3646" : "#00B8D4"
                            }
                        }

                        Button {
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: "Edit"
                            onClicked: restRoot.loadForEdit(rCard.configJson)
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
                            implicitHeight: 26
                            leftPadding: 12
                            rightPadding: 12
                            text: "Remove"
                            onClicked: jarvisBridge.removeRestConnector(rCard.connectorId)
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
                    }
                }
            }
        }
    }
}
