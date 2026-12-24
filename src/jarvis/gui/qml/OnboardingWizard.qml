import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: wizardRoot

    visible: jarvisBridge.onboardingOpen
    focus: visible
    z: 45

    property int stepIndex: 0
    readonly property var stepTitles: [
        "1 · Readiness Check",
        "2 · API Key & Persona",
        "3 · Docs RAG Workspace",
        "4 · Windows Launcher"
    ]

    Keys.onPressed: function(event) {
        if (!wizardRoot.visible) return
        if (event.key === Qt.Key_Escape) {
            jarvisBridge.skipOnboarding()
            event.accepted = true
        }
    }

    onVisibleChanged: {
        if (visible) {
            stepIndex = 0
            forceActiveFocus()
        }
    }

    // Backdrop dimming layer capturing stray clicks behind wizard
    Rectangle {
        anchors.fill: parent
        radius: 18
        color: "#D804070E"

        MouseArea {
            anchors.fill: parent
            hoverEnabled: true
        }
    }

    Rectangle {
        id: card
        anchors.centerIn: parent
        width: Math.min(parent.width - 28, 496)
        height: Math.min(parent.height - 32, 580)
        radius: 14
        color: "#F20B1322"
        border.width: 1.5
        border.color: "#00E5FF"
        clip: true

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 16
            spacing: 10

            // Header strip
            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Rectangle {
                    width: 10
                    height: 10
                    radius: 5
                    color: "#00E5FF"
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 1
                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: "JARVIS v1 — FIRST-RUN SETUP"
                        color: "#00E5FF"
                        font.pixelSize: 12
                        font.bold: true
                        font.letterSpacing: 1
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: wizardRoot.stepTitles[wizardRoot.stepIndex]
                        color: "#CFE8F5"
                        font.pixelSize: 11
                        elide: Text.ElideRight
                    }
                }

                Button {
                    implicitWidth: 52
                    implicitHeight: 24
                    text: "Skip"
                    onClicked: jarvisBridge.skipOnboarding()
                    contentItem: Text {
                        text: parent.text
                        color: "#8DB1C9"
                        font.pixelSize: 10
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 6
                        color: parent.hovered ? "#1A293B" : "#101A28"
                        border.width: 1
                        border.color: "#28405A"
                    }
                }
            }

            // Progress pills
            RowLayout {
                Layout.fillWidth: true
                spacing: 5
                Repeater {
                    model: 4
                    delegate: Rectangle {
                        required property int index
                        Layout.fillWidth: true
                        height: 4
                        radius: 2
                        color: index <= wizardRoot.stepIndex ? "#00E5FF" : "#1D2F44"
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: wizardRoot.stepIndex = index
                        }
                    }
                }
            }

            // Step content deck
            StackLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.fillHeight: true
                currentIndex: wizardRoot.stepIndex

                // Step 0: Environment & Audio Preflight Checks
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 8

                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: "Verifying Python runtime, encrypted API key storage, microphone/speaker endpoints, local Ollama fallback, and Windows shortcuts."
                        color: "#A9C8DF"
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }

                    ListView {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.fillHeight: true
                        clip: true
                        spacing: 6
                        model: jarvisBridge.onboardingChecks

                        delegate: Rectangle {
                            required property var modelData
                            width: ListView.view ? ListView.view.width : 0
                            implicitHeight: chkCol.implicitHeight + 12
                            radius: 8
                            color: "#C409111E"
                            border.width: 1
                            border.color: modelData.status === "ok"
                                          ? "#1E664C"
                                          : (modelData.status === "warn" ? "#6E551C" : "#782830")

                            ColumnLayout {
                                id: chkCol
                                anchors.fill: parent
                                anchors.margins: 8
                                spacing: 2

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    Text {
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        text: modelData.title
                                        color: "#EAF5FB"
                                        font.pixelSize: 12
                                        font.bold: true
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        text: String(modelData.status || "").toUpperCase()
                                        color: modelData.status === "ok"
                                               ? "#7CFFC4"
                                               : (modelData.status === "warn" ? "#FFD54F" : "#FF8A80")
                                        font.pixelSize: 10
                                        font.bold: true
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: modelData.detail
                                    color: "#9BB8CE"
                                    font.pixelSize: 10
                                    wrapMode: Text.Wrap
                                }
                                Text {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    visible: Boolean(modelData.actionHint)
                                    text: modelData.actionHint || ""
                                    color: "#FFD54F"
                                    font.pixelSize: 10
                                    wrapMode: Text.Wrap
                                }
                            }
                        }
                    }

                    Button {
                        Layout.alignment: Qt.AlignRight
                        implicitWidth: 152
                        implicitHeight: 28
                        text: "Re-Check Environment"
                        onClicked: jarvisBridge.refreshOnboardingChecks()
                        contentItem: Text {
                            text: parent.text
                            color: "#00E5FF"
                            font.pixelSize: 11
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        background: Rectangle {
                            radius: 7
                            color: "#111E2E"
                            border.width: 1
                            border.color: "#00B8D4"
                        }
                    }
                }

                // Step 1: DPAPI Gemini API Key & Language Persona
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 10

                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: "Gemini API Key (Encrypted via Windows DPAPI):"
                        color: "#DDF3FA"
                        font.pixelSize: 11
                        font.bold: true
                    }

                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: "Current source: " + jarvisBridge.geminiKeySource
                        color: "#8EC3D8"
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        TextField {
                            id: wizKeyField
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 32
                            echoMode: TextInput.Password
                            placeholderText: "AIza... (stored encrypted in data/secrets.dpapi)"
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
                        Button {
                            implicitWidth: 74
                            implicitHeight: 32
                            text: "Save Key"
                            onClicked: {
                                jarvisBridge.saveGeminiApiKey(wizKeyField.text)
                                wizKeyField.text = ""
                                jarvisBridge.refreshOnboardingChecks()
                            }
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

                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: "Voice & Transcript Language Mode:"
                        color: "#DDF3FA"
                        font.pixelSize: 11
                        font.bold: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: ["adaptive", "english", "tamil"]
                            delegate: Button {
                                required property string modelData
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                implicitHeight: 30
                                text: modelData === "adaptive"
                                      ? "Adaptive (EN + தமிழ்)"
                                      : (modelData === "tamil" ? "Tamil Only" : "English Only")
                                onClicked: jarvisBridge.setLanguageMode(modelData)
                                contentItem: Text {
                                    text: parent.text
                                    color: jarvisBridge.languageMode === modelData ? "#04161F" : "#C5DEEE"
                                    font.family: jarvisBridge.tamilFont
                                    font.pixelSize: 10
                                    font.bold: jarvisBridge.languageMode === modelData
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                    elide: Text.ElideRight
                                }
                                background: Rectangle {
                                    radius: 7
                                    color: jarvisBridge.languageMode === modelData ? "#00E5FF" : "#132132"
                                    border.width: 1
                                    border.color: "#27415C"
                                }
                            }
                        }
                    }

                    Item { Layout.fillHeight: true }
                }

                // Step 2: Local RAG Document Workspace Quick Index
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 8

                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: "Optional: index PDF, Word (.docx), Excel (.xlsx), Markdown, CSV, or code folders locally into JARVIS RAG (PathGuard-enforced, 100% offline ONNX embeddings)."
                        color: "#A9C8DF"
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        TextField {
                            id: wizRagPathField
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: 32
                            placeholderText: "Pick a folder or file (e.g. Documents)..."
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
                        Button {
                            implicitWidth: 64
                            implicitHeight: 32
                            text: "Browse"
                            onClicked: {
                                var chosen = jarvisBridge.pickRagFolder()
                                if (chosen) wizRagPathField.text = chosen
                            }
                            contentItem: Text {
                                text: parent.text
                                color: "#9CD6EA"
                                font.pixelSize: 11
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 7
                                color: "#132030"
                                border.width: 1
                                border.color: "#27415C"
                            }
                        }
                        Button {
                            implicitWidth: 56
                            implicitHeight: 32
                            text: "Index"
                            onClicked: jarvisBridge.indexRagPath(wizRagPathField.text, true)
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

                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: jarvisBridge.ragStatusText
                        color: "#7CFFC4"
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }

                    Item { Layout.fillHeight: true }
                }

                // Step 3: Windows Shortcuts & Autostart
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 10

                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: "Because Windows App Control (WinError 4551) blocks unsigned .exe wrappers on locked PCs, JARVIS creates native pythonw.exe Desktop & Start Menu shortcuts with a vector Arc-Reactor icon."
                        color: "#A9C8DF"
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }

                    Button {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        implicitHeight: 34
                        text: jarvisBridge.desktopShortcutExists
                              ? "Desktop & Start Menu Shortcuts Installed (Re-Create)"
                              : "Create Desktop & Start Menu Shortcuts"
                        onClicked: jarvisBridge.createDesktopShortcuts(true, true)
                        contentItem: Text {
                            text: parent.text
                            color: "#04161F"
                            font.pixelSize: 11
                            font.bold: true
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                        }
                        background: Rectangle {
                            radius: 8
                            color: parent.hovered ? "#33EEFF" : "#00E5FF"
                        }
                    }

                    Button {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        implicitHeight: 32
                        text: jarvisBridge.autostartEnabled
                              ? "Windows Sign-In Autostart (--start-sleeping): ON"
                              : "Windows Sign-In Autostart (--start-sleeping): OFF"
                        onClicked: jarvisBridge.setWindowsAutostart(!jarvisBridge.autostartEnabled)
                        contentItem: Text {
                            text: parent.text
                            color: jarvisBridge.autostartEnabled ? "#7CFFC4" : "#BFD8EC"
                            font.pixelSize: 11
                            font.bold: jarvisBridge.autostartEnabled
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                        }
                        background: Rectangle {
                            radius: 8
                            color: jarvisBridge.autostartEnabled ? "#113326" : "#122030"
                            border.width: 1
                            border.color: jarvisBridge.autostartEnabled ? "#00E676" : "#27415C"
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: jarvisBridge.onboardingStatusText
                        color: "#8EC3D8"
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }

                    Item { Layout.fillHeight: true }
                }
            }

            // Bottom Wizard Navigation Strip
            RowLayout {
                Layout.fillWidth: true
                spacing: 8

                Button {
                    visible: wizardRoot.stepIndex > 0
                    implicitWidth: 68
                    implicitHeight: 32
                    text: "Back"
                    onClicked: wizardRoot.stepIndex = Math.max(0, wizardRoot.stepIndex - 1)
                    contentItem: Text {
                        text: parent.text
                        color: "#BFD8EC"
                        font.pixelSize: 11
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 8
                        color: "#132132"
                        border.width: 1
                        border.color: "#27415C"
                    }
                }

                Item { Layout.fillWidth: true }

                Button {
                    visible: wizardRoot.stepIndex < 3
                    implicitWidth: 96
                    implicitHeight: 32
                    text: "Next"
                    onClicked: wizardRoot.stepIndex = Math.min(3, wizardRoot.stepIndex + 1)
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

                Button {
                    visible: wizardRoot.stepIndex === 3
                    implicitWidth: 120
                    implicitHeight: 32
                    text: "Finish Setup"
                    onClicked: jarvisBridge.completeOnboarding()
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
                        color: parent.hovered ? "#33F296" : "#00E676"
                    }
                }
            }
        }
    }
}
