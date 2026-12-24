import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: settingsRoot

    component DarkCombo: ComboBox {
        id: combo
        implicitHeight: 30
        contentItem: Text {
            leftPadding: 8
            rightPadding: 24
            text: combo.displayText
            color: "#EAF6FC"
            font.pixelSize: 11
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: 7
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
                font.pixelSize: 11
                elide: Text.ElideRight
            }
            background: Rectangle {
                color: highlighted ? "#1A3248" : "#0B1320"
            }
        }
        popup: Popup {
            y: combo.height + 2
            width: combo.width
            implicitHeight: Math.min(220, contentItem.implicitHeight + 2)
            padding: 1
            contentItem: ListView {
                clip: true
                implicitHeight: contentHeight
                model: combo.popup.visible ? combo.delegateModel : null
                currentIndex: combo.highlightedIndex
                ScrollIndicator.vertical: ScrollIndicator {}
            }
            background: Rectangle {
                radius: 7
                color: "#0B1320"
                border.width: 1
                border.color: "#27415C"
            }
        }
    }

    property string echoSelection: jarvisBridge.echoGuardMode
    property string langSelection: jarvisBridge.languageMode
    property string thinkSelection: jarvisBridge.thinkingLevel
    property string regSelection: jarvisBridge.personaRegister
    property bool searchSelection: jarvisBridge.googleSearchEnabled
    property string targetSelection: jarvisBridge.visionDefaultTarget
    property string resSelection: jarvisBridge.visionResolution
    property real fpsSelection: jarvisBridge.visionMaxFps
    property bool onTopSelection: jarvisBridge.orbAlwaysOnTop

    function syncCombos() {
        var inIdx = 0
        for (var i = 0; i < jarvisBridge.inputDevices.length; i++) {
            if (jarvisBridge.inputDevices[i].spec === jarvisBridge.selectedInputDevice) {
                inIdx = i
                break
            }
        }
        micCombo.currentIndex = inIdx

        var outIdx = 0
        for (var j = 0; j < jarvisBridge.outputDevices.length; j++) {
            if (jarvisBridge.outputDevices[j].spec === jarvisBridge.selectedOutputDevice) {
                outIdx = j
                break
            }
        }
        spkCombo.currentIndex = outIdx

        var vIdx = 0
        for (var k = 0; k < jarvisBridge.voiceOptions.length; k++) {
            if (jarvisBridge.voiceOptions[k].id === jarvisBridge.voiceName) {
                vIdx = k
                break
            }
        }
        voiceCombo.currentIndex = vIdx
    }

    Connections {
        target: jarvisBridge
        function onSettingsChanged() {
            settingsRoot.echoSelection = jarvisBridge.echoGuardMode
            settingsRoot.langSelection = jarvisBridge.languageMode
            settingsRoot.thinkSelection = jarvisBridge.thinkingLevel
            settingsRoot.regSelection = jarvisBridge.personaRegister
            settingsRoot.searchSelection = jarvisBridge.googleSearchEnabled
            settingsRoot.targetSelection = jarvisBridge.visionDefaultTarget
            settingsRoot.resSelection = jarvisBridge.visionResolution
            settingsRoot.fpsSelection = jarvisBridge.visionMaxFps
            settingsRoot.onTopSelection = jarvisBridge.orbAlwaysOnTop
            settingsRoot.syncCombos()
        }
    }

    Component.onCompleted: syncCombos()

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        Flickable {
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: width
            contentHeight: formCol.implicitHeight + 8
            clip: true

            ScrollBar.vertical: ScrollBar {
                policy: ScrollBar.AsNeeded
            }

            ColumnLayout {
                id: formCol
                width: parent.width - 8
                spacing: 10

                // ---- Audio & EchoGuard ----
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: audioCol.implicitHeight + 18
                    radius: 10
                    color: "#B80D1524"
                    border.width: 1
                    border.color: "#213349"

                    ColumnLayout {
                        id: audioCol
                        anchors.fill: parent
                        anchors.margins: 9
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                text: "AUDIO DEVICES & ECHOGUARD"
                                color: "#00E5FF"
                                font.pixelSize: 10
                                font.bold: true
                                font.letterSpacing: 0.7
                            }
                            Item { Layout.fillWidth: true }
                            Button {
                                implicitHeight: 20
                                text: "Refresh"
                                onClicked: jarvisBridge.refreshAudioDevices()
                                contentItem: Text {
                                    text: parent.text
                                    color: "#9CD6EA"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 5
                                    color: "#132030"
                                    border.width: 1
                                    border.color: "#28405C"
                                }
                            }
                        }

                        Text { text: "Input Microphone:"; color: "#9AB6CC"; font.pixelSize: 10 }
                        DarkCombo {
                            id: micCombo
                            Layout.fillWidth: true
                            model: jarvisBridge.inputDevices
                            textRole: "label"
                            valueRole: "spec"
                        }

                        Text { text: "Output Speaker:"; color: "#9AB6CC"; font.pixelSize: 10 }
                        DarkCombo {
                            id: spkCombo
                            Layout.fillWidth: true
                            model: jarvisBridge.outputDevices
                            textRole: "label"
                            valueRole: "spec"
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Echo:"; color: "#9AB6CC"; font.pixelSize: 10 }
                            Repeater {
                                model: ["half_duplex", "adaptive_vad", "full_duplex"]
                                delegate: Button {
                                    required property string modelData
                                    implicitHeight: 24
                                    text: modelData
                                    onClicked: settingsRoot.echoSelection = modelData
                                    contentItem: Text {
                                        text: parent.text
                                        color: settingsRoot.echoSelection === modelData ? "#04161F" : "#BDD6E8"
                                        font.pixelSize: 10
                                        font.bold: settingsRoot.echoSelection === modelData
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 5
                                        color: settingsRoot.echoSelection === modelData ? "#00E5FF" : "#152334"
                                    }
                                }
                            }
                        }

                        Button {
                            Layout.fillWidth: true
                            implicitHeight: 28
                            text: "Apply Audio Settings"
                            onClicked: jarvisBridge.applyAudioSettings(
                                String(micCombo.currentValue || ""),
                                String(spkCombo.currentValue || ""),
                                settingsRoot.echoSelection
                            )
                            contentItem: Text {
                                text: parent.text
                                color: "#DDF3FA"
                                font.pixelSize: 11
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 7
                                color: parent.hovered ? "#1D384F" : "#122436"
                                border.width: 1
                                border.color: "#00B8D4"
                            }
                        }
                    }
                }

                // ---- Brain & Voice ----
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: brainCol.implicitHeight + 18
                    radius: 10
                    color: "#B80D1524"
                    border.width: 1
                    border.color: "#213349"

                    ColumnLayout {
                        id: brainCol
                        anchors.fill: parent
                        anchors.margins: 9
                        spacing: 6

                        Text {
                            text: "BRAIN, VOICE & PERSONA"
                            color: "#FFB300"
                            font.pixelSize: 10
                            font.bold: true
                            font.letterSpacing: 0.7
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            DarkCombo {
                                id: voiceCombo
                                Layout.fillWidth: true
                                model: jarvisBridge.voiceOptions
                                textRole: "label"
                                valueRole: "id"
                            }
                            Button {
                                implicitHeight: 30
                                enabled: !jarvisBridge.loadingVoices
                                text: jarvisBridge.loadingVoices ? "Loading..." : "Load Voices"
                                onClicked: jarvisBridge.loadRemoteVoices("", "")
                                contentItem: Text {
                                    text: parent.text
                                    color: "#FFE08A"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 7
                                    color: "#211C12"
                                    border.width: 1
                                    border.color: "#6B5220"
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Lang:"; color: "#9AB6CC"; font.pixelSize: 10 }
                            Repeater {
                                model: ["adaptive", "english", "tamil"]
                                delegate: Button {
                                    required property string modelData
                                    implicitHeight: 22
                                    text: modelData
                                    onClicked: settingsRoot.langSelection = modelData
                                    contentItem: Text {
                                        text: parent.text
                                        color: settingsRoot.langSelection === modelData ? "#04161F" : "#BDD6E8"
                                        font.pixelSize: 10
                                        font.bold: settingsRoot.langSelection === modelData
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 5
                                        color: settingsRoot.langSelection === modelData ? "#00E5FF" : "#152334"
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Think:"; color: "#9AB6CC"; font.pixelSize: 10 }
                            Repeater {
                                model: ["minimal", "low", "medium", "high"]
                                delegate: Button {
                                    required property string modelData
                                    implicitHeight: 22
                                    text: modelData
                                    onClicked: settingsRoot.thinkSelection = modelData
                                    contentItem: Text {
                                        text: parent.text
                                        color: settingsRoot.thinkSelection === modelData ? "#04161F" : "#BDD6E8"
                                        font.pixelSize: 10
                                        font.bold: settingsRoot.thinkSelection === modelData
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 5
                                        color: settingsRoot.thinkSelection === modelData ? "#FFB300" : "#152334"
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Tone:"; color: "#9AB6CC"; font.pixelSize: 10 }
                            Repeater {
                                model: ["respectful_tanglish", "casual_buddy", "formal_butler"]
                                delegate: Button {
                                    required property string modelData
                                    implicitHeight: 22
                                    text: modelData === "respectful_tanglish" ? "tanglish" : (modelData === "casual_buddy" ? "buddy" : "butler")
                                    onClicked: settingsRoot.regSelection = modelData
                                    contentItem: Text {
                                        text: parent.text
                                        color: settingsRoot.regSelection === modelData ? "#04161F" : "#BDD6E8"
                                        font.pixelSize: 10
                                        font.bold: settingsRoot.regSelection === modelData
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 5
                                        color: settingsRoot.regSelection === modelData ? "#00E5FF" : "#152334"
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Button {
                                implicitHeight: 24
                                text: settingsRoot.searchSelection ? "GoogleSearch: ON" : "GoogleSearch: OFF (free safe)"
                                onClicked: settingsRoot.searchSelection = !settingsRoot.searchSelection
                                contentItem: Text {
                                    text: parent.text
                                    color: settingsRoot.searchSelection ? "#7EFFBE" : "#A3BFD4"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 5
                                    color: settingsRoot.searchSelection ? "#113627" : "#142030"
                                    border.width: 1
                                    border.color: settingsRoot.searchSelection ? "#00E676" : "#273E56"
                                }
                            }
                        }

                        Button {
                            Layout.fillWidth: true
                            implicitHeight: 28
                            text: "Apply Brain & Voice"
                            onClicked: jarvisBridge.applyBrainSettings(
                                String(voiceCombo.currentValue || jarvisBridge.voiceName),
                                settingsRoot.langSelection,
                                settingsRoot.thinkSelection,
                                settingsRoot.regSelection,
                                settingsRoot.searchSelection
                            )
                            contentItem: Text {
                                text: parent.text
                                color: "#FFE8AC"
                                font.pixelSize: 11
                                font.bold: true
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 7
                                color: parent.hovered ? "#38290E" : "#221B0D"
                                border.width: 1
                                border.color: "#FFB300"
                            }
                        }
                    }
                }

                // ---- Vision & HUD ----
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: visCol.implicitHeight + 18
                    radius: 10
                    color: "#B80D1524"
                    border.width: 1
                    border.color: "#213349"

                    ColumnLayout {
                        id: visCol
                        anchors.fill: parent
                        anchors.margins: 9
                        spacing: 6

                        Text {
                            text: "VISION & HUD BEHAVIOR"
                            color: "#00E676"
                            font.pixelSize: 10
                            font.bold: true
                            font.letterSpacing: 0.7
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Target:"; color: "#9AB6CC"; font.pixelSize: 10 }
                            Repeater {
                                model: ["primary", "active_window"]
                                delegate: Button {
                                    required property string modelData
                                    implicitHeight: 22
                                    text: modelData
                                    onClicked: settingsRoot.targetSelection = modelData
                                    contentItem: Text {
                                        text: parent.text
                                        color: settingsRoot.targetSelection === modelData ? "#04161F" : "#BDD6E8"
                                        font.pixelSize: 10
                                        font.bold: settingsRoot.targetSelection === modelData
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 5
                                        color: settingsRoot.targetSelection === modelData ? "#00E676" : "#152334"
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Res:"; color: "#9AB6CC"; font.pixelSize: 10 }
                            Repeater {
                                model: ["low", "medium", "high"]
                                delegate: Button {
                                    required property string modelData
                                    implicitHeight: 22
                                    text: modelData
                                    onClicked: settingsRoot.resSelection = modelData
                                    contentItem: Text {
                                        text: parent.text
                                        color: settingsRoot.resSelection === modelData ? "#04161F" : "#BDD6E8"
                                        font.pixelSize: 10
                                        font.bold: settingsRoot.resSelection === modelData
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 5
                                        color: settingsRoot.resSelection === modelData ? "#00E676" : "#152334"
                                    }
                                }
                            }
                            Item { Layout.fillWidth: true }
                            Text { text: "FPS:"; color: "#9AB6CC"; font.pixelSize: 10 }
                            Repeater {
                                model: [0.5, 1.0, 2.0]
                                delegate: Button {
                                    required property real modelData
                                    implicitHeight: 22
                                    text: modelData.toFixed(1)
                                    onClicked: settingsRoot.fpsSelection = modelData
                                    contentItem: Text {
                                        text: parent.text
                                        color: Math.abs(settingsRoot.fpsSelection - modelData) < 0.05 ? "#04161F" : "#BDD6E8"
                                        font.pixelSize: 10
                                        font.bold: Math.abs(settingsRoot.fpsSelection - modelData) < 0.05
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 5
                                        color: Math.abs(settingsRoot.fpsSelection - modelData) < 0.05 ? "#00E676" : "#152334"
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            Button {
                                implicitHeight: 24
                                text: settingsRoot.onTopSelection ? "Always On Top: ON" : "Always On Top: OFF"
                                onClicked: settingsRoot.onTopSelection = !settingsRoot.onTopSelection
                                contentItem: Text {
                                    text: parent.text
                                    color: "#C4DCEB"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 5
                                    color: "#152334"
                                    border.width: 1
                                    border.color: "#27415C"
                                }
                            }
                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 26
                                text: "Apply Vision & HUD"
                                onClicked: jarvisBridge.applyVisionSettings(
                                    settingsRoot.targetSelection,
                                    settingsRoot.resSelection,
                                    settingsRoot.fpsSelection,
                                    settingsRoot.onTopSelection
                                )
                                contentItem: Text {
                                    text: parent.text
                                    color: "#A8F7D1"
                                    font.pixelSize: 11
                                    font.bold: true
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 7
                                    color: parent.hovered ? "#174232" : "#102E23"
                                    border.width: 1
                                    border.color: "#00E676"
                                }
                            }
                        }
                    }
                }

                // ---- API Key Security (Windows DPAPI) ----
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: dpapiCol.implicitHeight + 18
                    radius: 10
                    color: "#B80D1524"
                    border.width: 1
                    border.color: "#213349"

                    ColumnLayout {
                        id: dpapiCol
                        anchors.fill: parent
                        anchors.margins: 9
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                text: "API KEY SECURITY (WINDOWS DPAPI)"
                                color: "#00E5FF"
                                font.pixelSize: 10
                                font.bold: true
                                font.letterSpacing: 0.7
                            }
                            Item { Layout.fillWidth: true }
                            Text {
                                text: jarvisBridge.geminiKeySource
                                color: jarvisBridge.hasGeminiApiKey ? "#7CFFC4" : "#FF9AA2"
                                font.pixelSize: 10
                                font.bold: true
                            }
                        }

                        TextField {
                            id: apiKeyField
                            Layout.fillWidth: true
                            implicitHeight: 30
                            echoMode: TextInput.Password
                            placeholderText: "Paste GEMINI_API_KEY to encrypt locally..."
                            placeholderTextColor: "#637E96"
                            color: "#EAF6FC"
                            font.pixelSize: 11
                            leftPadding: 8
                            rightPadding: 8
                            background: Rectangle {
                                radius: 7
                                color: "#09101B"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#27415C"
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 26
                                text: "Save Encrypted Key"
                                onClicked: {
                                    jarvisBridge.saveGeminiApiKey(apiKeyField.text)
                                    apiKeyField.text = ""
                                }
                                contentItem: Text {
                                    text: parent.text
                                    color: "#A8F7D1"
                                    font.pixelSize: 10
                                    font.bold: true
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 6
                                    color: parent.hovered ? "#174232" : "#102E23"
                                    border.width: 1
                                    border.color: "#00E676"
                                }
                            }
                            Button {
                                implicitHeight: 26
                                text: "Clear DPAPI"
                                onClicked: jarvisBridge.clearStoredApiKey()
                                contentItem: Text {
                                    text: parent.text
                                    color: "#FF9AA2"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 6
                                    color: parent.hovered ? "#42151C" : "#28131A"
                                    border.width: 1
                                    border.color: "#6E2632"
                                }
                            }
                        }
                    }
                }

                // ---- Local RAG & Desktop Onboarding ----
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: ragSetupCol.implicitHeight + 18
                    radius: 10
                    color: "#B80D1524"
                    border.width: 1
                    border.color: "#213349"

                    ColumnLayout {
                        id: ragSetupCol
                        anchors.fill: parent
                        anchors.margins: 9
                        spacing: 6

                        Text {
                            text: "LOCAL DOCS RAG & DESKTOP ONBOARDING"
                            color: "#00E5FF"
                            font.pixelSize: 10
                            font.bold: true
                            font.letterSpacing: 0.7
                        }

                        Button {
                            Layout.fillWidth: true
                            implicitHeight: 28
                            text: jarvisBridge.ragAutoInject
                                  ? "Auto-Inject Doc Snippets Into Live Turns: ON"
                                  : "Auto-Inject Doc Snippets Into Live Turns: OFF"
                            onClicked: jarvisBridge.setRagAutoInject(!jarvisBridge.ragAutoInject)
                            contentItem: Text {
                                text: parent.text
                                color: jarvisBridge.ragAutoInject ? "#7CFFC4" : "#B8D2E6"
                                font.pixelSize: 10
                                font.bold: jarvisBridge.ragAutoInject
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 6
                                color: jarvisBridge.ragAutoInject ? "#103224" : "#121E2D"
                                border.width: 1
                                border.color: jarvisBridge.ragAutoInject ? "#00E676" : "#27415C"
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 28
                                text: jarvisBridge.desktopShortcutExists
                                      ? "Re-Create Shortcuts"
                                      : "Create Desktop Shortcuts"
                                onClicked: jarvisBridge.createDesktopShortcuts(true, true)
                                contentItem: Text {
                                    text: parent.text
                                    color: "#DDF3FA"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 6
                                    color: "#122436"
                                    border.width: 1
                                    border.color: "#00B8D4"
                                }
                            }

                            Button {
                                Layout.fillWidth: true
                                implicitHeight: 28
                                text: jarvisBridge.autostartEnabled ? "Autostart: ON" : "Autostart: OFF"
                                onClicked: jarvisBridge.setWindowsAutostart(!jarvisBridge.autostartEnabled)
                                contentItem: Text {
                                    text: parent.text
                                    color: jarvisBridge.autostartEnabled ? "#7CFFC4" : "#B8D2E6"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 6
                                    color: jarvisBridge.autostartEnabled ? "#103224" : "#121E2D"
                                    border.width: 1
                                    border.color: jarvisBridge.autostartEnabled ? "#00E676" : "#27415C"
                                }
                            }
                        }

                        Button {
                            Layout.fillWidth: true
                            implicitHeight: 28
                            text: "Open First-Run Onboarding Wizard"
                            onClicked: jarvisBridge.openOnboardingWizard(false)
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
                }

                // ---- Custom PC Control Tool Risk Ranking ----
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: riskCol.implicitHeight + 18
                    radius: 10
                    color: "#B80D1524"
                    border.width: 1
                    border.color: "#213349"

                    ColumnLayout {
                        id: riskCol
                        anchors.fill: parent
                        anchors.margins: 9
                        spacing: 6

                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                text: "PC CONTROL RISK RANKING (" + toolRiskModel.count + ")"
                                color: "#00E5FF"
                                font.pixelSize: 10
                                font.bold: true
                                font.letterSpacing: 0.7
                            }
                            Item { Layout.fillWidth: true }
                            Button {
                                implicitHeight: 20
                                text: "Reset All"
                                onClicked: jarvisBridge.resetToolRiskTiers()
                                contentItem: Text {
                                    text: parent.text
                                    color: "#FFE082"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 5
                                    color: "#241C0C"
                                    border.width: 1
                                    border.color: "#7A5B1E"
                                }
                            }
                        }

                        TextField {
                            id: toolFilterField
                            Layout.fillWidth: true
                            implicitHeight: 28
                            placeholderText: "Filter PC tools (e.g. power, file, volume, shell)..."
                            placeholderTextColor: "#637E96"
                            color: "#EAF6FC"
                            font.pixelSize: 11
                            leftPadding: 8
                            rightPadding: 8
                            onTextChanged: jarvisBridge.refreshToolRisks(text)
                            background: Rectangle {
                                radius: 7
                                color: "#09101B"
                                border.width: 1
                                border.color: parent.activeFocus ? "#00E5FF" : "#27415C"
                            }
                        }

                        Text {
                            text: "T1 = Always Allow · T2 = Ask 1x · T3 = Ask 2x + Warn · Off = Disabled"
                            color: "#7FA1BA"
                            font.pixelSize: 10
                            wrapMode: Text.Wrap
                        }

                        ListView {
                            Layout.fillWidth: true
                            implicitHeight: Math.min(250, Math.max(64, toolRiskModel.count * 54))
                            clip: true
                            spacing: 4
                            model: toolRiskModel

                            delegate: Rectangle {
                                id: toolRow
                                required property string toolName
                                required property string category
                                required property string overrideTier
                                required property string effectiveTier

                                width: ListView.view.width
                                height: 50
                                radius: 7
                                color: "#C809101C"
                                border.width: 1
                                border.color: "#203349"

                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 6
                                    spacing: 3

                                    RowLayout {
                                        Layout.fillWidth: true
                                        Text {
                                            Layout.fillWidth: true
                                            text: toolRow.toolName + "  (" + toolRow.category + ")"
                                            color: "#EAF5FB"
                                            font.pixelSize: 11
                                            font.bold: true
                                            elide: Text.ElideRight
                                        }
                                        Text {
                                            text: toolRow.effectiveTier.toUpperCase()
                                            color: toolRow.effectiveTier === "safe"
                                                   ? "#7CFFC4"
                                                   : (toolRow.effectiveTier === "confirm"
                                                      ? "#FFD54F"
                                                      : "#FF8A80")
                                            font.pixelSize: 10
                                            font.bold: true
                                        }
                                    }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 4
                                        Repeater {
                                            model: [
                                                {tier: "safe", label: "T1 Allow"},
                                                {tier: "confirm", label: "T2 Ask 1x"},
                                                {tier: "restricted", label: "T3 Ask 2x"},
                                                {tier: "disabled", label: "Off"},
                                                {tier: "default", label: "Default"}
                                            ]
                                            delegate: Button {
                                                required property var modelData
                                                readonly property bool activeTier: toolRow.overrideTier === modelData.tier
                                                implicitHeight: 18
                                                Layout.fillWidth: true
                                                text: modelData.label
                                                onClicked: jarvisBridge.setToolRiskTier(toolRow.toolName, modelData.tier)
                                                contentItem: Text {
                                                    text: parent.text
                                                    color: activeTier ? "#04161F" : "#A9C4D8"
                                                    font.pixelSize: 9
                                                    font.bold: activeTier
                                                    horizontalAlignment: Text.AlignHCenter
                                                    verticalAlignment: Text.AlignVCenter
                                                }
                                                background: Rectangle {
                                                    radius: 4
                                                    color: activeTier ? "#00E5FF" : "#132030"
                                                    border.width: 1
                                                    border.color: activeTier ? "#00E5FF" : "#263B52"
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
        }

        // Bottom defaults persistence bar
        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Text {
                Layout.fillWidth: true
                text: jarvisBridge.settingsStatusText
                color: "#8EC3D8"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 11
                elide: Text.ElideLeft
            }

            Button {
                implicitHeight: 32
                text: "Save Defaults"
                onClicked: jarvisBridge.saveDefaults()
                contentItem: Text {
                    text: parent.text
                    color: "#04161F"
                    font.pixelSize: 11
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 8
                    color: parent.hovered ? "#33EEFF" : "#00E5FF"
                }
            }
        }
    }
}
