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
