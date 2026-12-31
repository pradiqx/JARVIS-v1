import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Item {
    id: modal
    anchors.fill: parent
    visible: opened
    z: 95

    property bool opened: false
    property int step: 0
    property string selectedPreset: "balanced"

    function openWizard() {
        step = 0
        selectedPreset = jarvisBridge ? jarvisBridge.safetyPreset : "balanced"
        opened = true
        wizardBackdrop.forceActiveFocus()
        if (jarvisBridge) {
            jarvisBridge.refreshOnboardingChecks()
            jarvisBridge.refreshAudioDevices()
            jarvisBridge.refreshOllamaModels()
        }
    }

    function closeWizard() {
        opened = false
    }

    Keys.onEscapePressed: modal.closeWizard()

    Rectangle {
        id: wizardBackdrop
        anchors.fill: parent
        color: Tokens.bgScrim
        focus: modal.opened

        MouseArea {
            anchors.fill: parent
            onClicked: modal.closeWizard()
        }
    }

    Rectangle {
        width: Math.min(760, parent.width - 48)
        height: Math.min(540, parent.height - 48)
        anchors.centerIn: parent
        radius: Tokens.radiusXl
        color: Tokens.bgSurface
        border.width: 1
        border.color: Tokens.borderStrong
        clip: true

        MouseArea {
            anchors.fill: parent
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Tokens.spaceXl
            spacing: Tokens.spaceMd

            // Header + Step Indicator
            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm

                StudioIcon { name: "sparkles"; size: 20; color: Tokens.accent }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 2
                    Text {
                        Layout.fillWidth: true
                        text: "JARVIS Setup Wizard (Step " + (modal.step + 1) + " of 4)"
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.fontLg
                        font.weight: Font.Bold
                        color: Tokens.textPrimary
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        text: "Configure cloud or local AI, audio devices, safety rails, and Windows launch."
                        font.family: Tokens.fontFamily
                        font.pixelSize: Tokens.fontXs
                        color: Tokens.textSecondary
                        elide: Text.ElideRight
                    }
                }
                StudioButton {
                    iconName: "close"
                    variant: "ghost"
                    ToolTip.visible: hovered
                    ToolTip.text: "Close Setup Wizard (Esc)"
                    compact: true
                    onClicked: modal.closeWizard()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Repeater {
                    model: ["1. AI Key", "2. Audio & Ollama", "3. Safety", "4. Shortcuts"]
                    delegate: Rectangle {
                        required property int index
                        required property string modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        height: 28
                        radius: Tokens.radiusSm
                        clip: true
                        color: index === modal.step ? Tokens.accentSoft : (index < modal.step ? Tokens.successSoft : Tokens.bgSubtle)
                        border.width: 1
                        border.color: index === modal.step ? Tokens.accent : Tokens.border
                        Text {
                            anchors.fill: parent
                            anchors.leftMargin: 6
                            anchors.rightMargin: 6
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            text: modelData
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.font2Xs
                            font.weight: index === modal.step ? Font.DemiBold : Font.Normal
                            color: index === modal.step ? Tokens.accent : Tokens.textPrimary
                            elide: Text.ElideRight
                        }
                    }
                }
            }

            Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

            // STEP 0: Welcome & Gemini API Key
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: modal.step === 0
                spacing: Tokens.spaceMd

                Text {
                    Layout.fillWidth: true
                    text: "Gemini API Key (Free Tier Live Voice)"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontMd
                    font.weight: Font.DemiBold
                    color: Tokens.textPrimary
                }
                Text {
                    Layout.fillWidth: true
                    text: "Status: " + (jarvisBridge ? jarvisBridge.geminiKeyStatus : "Checking...") + "\nYour key is encrypted locally via Windows DPAPI and never leaves your PC except to authenticate Gemini Live."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXs
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm
                    StudioField {
                        id: wizKeyField
                        Layout.fillWidth: true
                        echoMode: TextInput.Password
                        placeholderText: "Paste free Gemini API key (optional for Offline Ollama mode)..."
                    }
                    StudioButton {
                        iconName: "key"
                        text: "Save Key"
                        variant: "secondary"
                        onClicked: {
                            if (jarvisBridge && wizKeyField.text.trim().length > 0) {
                                jarvisBridge.saveDpapiSecret("GEMINI_API_KEY", wizKeyField.text)
                                wizKeyField.text = ""
                            }
                        }
                    }
                }
                Item { Layout.fillHeight: true }
            }

            // STEP 1: Audio Devices & Local Ollama Voice
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: modal.step === 1
                spacing: Tokens.spaceMd

                Text {
                    Layout.fillWidth: true
                    text: "Microphone, Speaker & Local Ollama Verification"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontMd
                    font.weight: Font.DemiBold
                    color: Tokens.textPrimary
                }
                Text {
                    Layout.fillWidth: true
                    text: jarvisBridge
                          ? ("Mic: " + jarvisBridge.inputDeviceName + "\nSpeaker: " + jarvisBridge.outputDeviceName + "\nLocal Ollama: " + (jarvisBridge.ollamaReachable ? jarvisBridge.ollamaModel : "Not running locally (optional fallback)"))
                          : ""
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXs
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm
                    StudioButton {
                        iconName: "speaker"
                        text: "Play Test Chime"
                        variant: "secondary"
                        onClicked: { if (jarvisBridge) jarvisBridge.playTestChime() }
                    }
                    StudioButton {
                        iconName: "refresh"
                        text: "Check Audio & Ollama"
                        onClicked: {
                            if (jarvisBridge) {
                                jarvisBridge.refreshAudioDevices()
                                jarvisBridge.refreshOllamaModels()
                            }
                        }
                    }
                }
                Item { Layout.fillHeight: true }
            }

            // STEP 2: Safety Preset
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: modal.step === 2
                spacing: Tokens.spaceMd

                Text {
                    Layout.fillWidth: true
                    text: "Choose Default Approval Guardrail Level"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontMd
                    font.weight: Font.DemiBold
                    color: Tokens.textPrimary
                }

                Repeater {
                    model: [
                        { id: "strict", title: "Cautious", desc: "Ask confirmation before opening apps, browsing URLs, sending messages, or changing files." },
                        { id: "balanced", title: "Balanced (Recommended)", desc: "Allow harmless lookups immediately; confirm emails, commands, and file writes." },
                        { id: "autonomous", title: "Streamlined", desc: "Fast workflow execution while still 2x-confirming critical system or delete actions." }
                    ]
                    delegate: Rectangle {
                        required property var modelData
                        readonly property bool picked: modal.selectedPreset === modelData.id
                        Layout.fillWidth: true
                        implicitHeight: 58
                        radius: Tokens.radiusMd
                        color: picked ? Tokens.accentSoft : Tokens.bgSubtle
                        border.width: 1
                        border.color: picked ? Tokens.accent : Tokens.border
                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 8
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text { text: modelData.title; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: picked ? Tokens.accent : Tokens.textPrimary }
                                Text { Layout.fillWidth: true; text: modelData.desc; font.family: Tokens.fontFamily; font.pixelSize: Tokens.font2Xs; color: Tokens.textSecondary; elide: Text.ElideRight }
                            }
                            StudioBadge { visible: picked; text: "Selected"; tone: "accent" }
                        }
                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                modal.selectedPreset = modelData.id
                                if (jarvisBridge) jarvisBridge.applySafetyPreset(modelData.id)
                            }
                        }
                    }
                }
                Item { Layout.fillHeight: true }
            }

            // STEP 3: Windows Shortcuts & Launch Mode
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: modal.step === 3
                spacing: Tokens.spaceMd

                Text {
                    Layout.fillWidth: true
                    text: "Windows Launchers & Auto-Start"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontMd
                    font.weight: Font.DemiBold
                    color: Tokens.textPrimary
                }
                Text {
                    Layout.fillWidth: true
                    text: "Shortcuts launch Desktop Studio (`pythonw.exe -m jarvis.main --app`) safely under Windows Application Control without console popups."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXs
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                }
                StudioSwitch {
                    label: "Start JARVIS automatically on Windows sign-in (quiet warm standby)"
                    checked: jarvisBridge ? jarvisBridge.autostartEnabled : false
                    onToggled: function(v) { if (jarvisBridge) jarvisBridge.toggleWindowsAutostart(v) }
                }
                StudioButton {
                    iconName: "plus"
                    text: "Create Desktop & Start Menu Shortcuts (--app)"
                    variant: "secondary"
                    onClicked: { if (jarvisBridge) jarvisBridge.installWindowsShortcuts() }
                }
                Item { Layout.fillHeight: true }
            }

            Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

            // Wizard Footer Controls
            RowLayout {
                Layout.fillWidth: true
                spacing: Tokens.spaceSm

                StudioButton {
                    text: "Back"
                    variant: "secondary"
                    enabled: modal.step > 0
                    onClicked: modal.step = Math.max(0, modal.step - 1)
                }
                Item { Layout.fillWidth: true }
                StudioButton {
                    visible: modal.step < 3
                    text: "Next Step"
                    variant: "primary"
                    iconName: "chevron_right"
                    onClicked: modal.step = Math.min(3, modal.step + 1)
                }
                StudioButton {
                    visible: modal.step === 3
                    text: "Finish Setup"
                    variant: "primary"
                    iconName: "check"
                    onClicked: {
                        if (jarvisBridge) jarvisBridge.markOnboardingComplete(true)
                        modal.closeWizard()
                    }
                }
            }
        }
    }
}
