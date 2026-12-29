import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Item {
    id: root
    property int subTab: 0
    readonly property bool wideLayout: width >= 760

    ColumnLayout {
        anchors.fill: parent
        spacing: Tokens.spaceLg

        // Header + Sub-Navigation
        RowLayout {
            Layout.fillWidth: true
            spacing: Tokens.spaceMd

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    text: "Audio & Voice"
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXl
                    font.weight: Font.Bold
                    color: Tokens.textPrimary
                }
                Text {
                    text: "Manage input/output devices, echo protection, conversation language, and voice tuning."
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontSm
                    color: Tokens.textSecondary
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            StudioButton {
                iconName: "refresh"
                text: "Refresh Devices"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.refreshAudioDevices() }
            }

            StudioButton {
                iconName: "speaker"
                text: "Test Chime"
                variant: "primary"
                compact: true
                onClicked: { if (jarvisBridge) jarvisBridge.playTestChime() }
            }
        }

        StudioSegmentedBar {
            Layout.alignment: Qt.AlignLeft
            currentIndex: root.subTab
            items: [
                { label: "Devices & Listening", icon: "mic" },
                { label: "Language & Voices", icon: "sparkles" },
                { label: "Advanced Tuning", icon: "sliders" }
            ]
            onActivated: function(idx) { root.subTab = idx }
        }

        // SUB-TAB 0: Devices & Listening Environment
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 0
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            ColumnLayout {
                width: Math.max(200, parent.width - 4)
                spacing: Tokens.spaceLg

                // Active Audio Meter & Summary Strip
                StudioCard {
                    Layout.fillWidth: true
                    compact: true

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Tokens.spaceLg

                        Rectangle {
                            width: 184
                            height: 48
                            radius: Tokens.radiusMd
                            color: Tokens.bgSubtle
                            border.width: 1
                            border.color: Tokens.border

                            VoiceWaveform {
                                anchors.centerIn: parent
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text {
                                text: "Active Microphone"
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.font2Xs
                                font.weight: Font.DemiBold
                                color: Tokens.textMuted
                            }
                            Text {
                                Layout.fillWidth: true
                                text: jarvisBridge ? jarvisBridge.inputDeviceName : "System Default"
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontSm
                                font.weight: Font.Medium
                                color: Tokens.textPrimary
                                elide: Text.ElideRight
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                height: 5
                                radius: 3
                                color: Tokens.bgMuted
                                Rectangle {
                                    width: Math.max(0, Math.min(1, jarvisBridge ? jarvisBridge.micLevel : 0)) * parent.width
                                    height: parent.height
                                    radius: 3
                                    color: Tokens.accent
                                }
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text {
                                text: "Active Speaker"
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.font2Xs
                                font.weight: Font.DemiBold
                                color: Tokens.textMuted
                            }
                            Text {
                                Layout.fillWidth: true
                                text: jarvisBridge ? jarvisBridge.outputDeviceName : "System Default"
                                font.family: Tokens.fontFamily
                                font.pixelSize: Tokens.fontSm
                                font.weight: Font.Medium
                                color: Tokens.textPrimary
                                elide: Text.ElideRight
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                height: 5
                                radius: 3
                                color: Tokens.bgMuted
                                Rectangle {
                                    width: Math.max(0, Math.min(1, jarvisBridge ? jarvisBridge.speakerLevel : 0)) * parent.width
                                    height: parent.height
                                    radius: 3
                                    color: Tokens.info
                                }
                            }
                            StudioBadge {
                                text: (jarvisBridge && jarvisBridge.muted) ? "Mic Muted" : "Live Audio Ready"
                                tone: (jarvisBridge && jarvisBridge.muted) ? "danger" : "success"
                                showDot: true
                            }
                        }
                    }
                }

                // Side-by-side Device Pickers
                GridLayout {
                    Layout.fillWidth: true
                    columns: root.wideLayout ? 2 : 1
                    columnSpacing: Tokens.spaceLg
                    rowSpacing: Tokens.spaceLg

                    StudioCard {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                        title: "Microphones"
                        iconName: "mic"
                        compact: true

                        EmptyStateCard {
                            Layout.fillWidth: true
                            visible: micList.count === 0
                            iconName: "mic_off"
                            heading: "No microphones detected"
                            explanation: "Connect a microphone or click Refresh Devices above."
                        }

                        ListView {
                            id: micList
                            Layout.fillWidth: true
                            implicitHeight: Math.min(220, Math.max(0, count * 48))
                            visible: count > 0
                            clip: true
                            spacing: 6
                            model: jarvisBridge ? jarvisBridge.audioInputsModel : null
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                            delegate: Rectangle {
                                required property int deviceId
                                required property string name
                                required property string hostapi
                                required property int rate
                                required property bool selected
                                width: micList.width
                                height: 42
                                radius: Tokens.radiusMd
                                color: selected ? Tokens.accentSoft : Tokens.bgSubtle
                                border.width: 1
                                border.color: selected ? Tokens.accentBorder : Tokens.border

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    spacing: 8
                                    Text {
                                        Layout.fillWidth: true
                                        text: name
                                        font.family: Tokens.fontFamily
                                        font.pixelSize: Tokens.fontSm
                                        font.weight: selected ? Font.DemiBold : Font.Normal
                                        color: Tokens.textPrimary
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        text: hostapi + " · " + Math.round(rate / 1000) + "kHz"
                                        font.family: Tokens.monoFamily
                                        font.pixelSize: Tokens.font2Xs
                                        color: Tokens.textMuted
                                    }
                                    StudioBadge { visible: selected; text: "Active"; tone: "accent" }
                                    StudioButton {
                                        visible: !selected
                                        text: "Use"
                                        compact: true
                                        onClicked: { if (jarvisBridge) jarvisBridge.selectAudioDevice("input", String(deviceId)) }
                                    }
                                }
                            }
                        }
                    }

                    StudioCard {
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.fillHeight: true
                        title: "Speakers & Headphones"
                        iconName: "speaker"
                        compact: true

                        EmptyStateCard {
                            Layout.fillWidth: true
                            visible: spkList.count === 0
                            iconName: "speaker"
                            heading: "No speakers detected"
                            explanation: "Connect headphones or speakers and click Refresh Devices."
                        }

                        ListView {
                            id: spkList
                            Layout.fillWidth: true
                            implicitHeight: Math.min(220, Math.max(0, count * 48))
                            visible: count > 0
                            clip: true
                            spacing: 6
                            model: jarvisBridge ? jarvisBridge.audioOutputsModel : null
                            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                            delegate: Rectangle {
                                required property int deviceId
                                required property string name
                                required property string hostapi
                                required property int rate
                                required property bool selected
                                width: spkList.width
                                height: 42
                                radius: Tokens.radiusMd
                                color: selected ? Tokens.accentSoft : Tokens.bgSubtle
                                border.width: 1
                                border.color: selected ? Tokens.accentBorder : Tokens.border

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    spacing: 8
                                    Text {
                                        Layout.fillWidth: true
                                        text: name
                                        font.family: Tokens.fontFamily
                                        font.pixelSize: Tokens.fontSm
                                        font.weight: selected ? Font.DemiBold : Font.Normal
                                        color: Tokens.textPrimary
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        text: hostapi + " · " + Math.round(rate / 1000) + "kHz"
                                        font.family: Tokens.monoFamily
                                        font.pixelSize: Tokens.font2Xs
                                        color: Tokens.textMuted
                                    }
                                    StudioBadge { visible: selected; text: "Active"; tone: "accent" }
                                    StudioButton {
                                        visible: !selected
                                        text: "Use"
                                        compact: true
                                        onClicked: { if (jarvisBridge) jarvisBridge.selectAudioDevice("output", String(deviceId)) }
                                    }
                                }
                            }
                        }
                    }
                }

                // Listening Environment (EchoGuard)
                StudioCard {
                    Layout.fillWidth: true
                    title: "Listening Environment (EchoGuard)"
                    subtitle: "Tell JARVIS whether you are wearing headphones or using room speakers to avoid self-interruption."
                    iconName: "shield"

                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.wideLayout ? 3 : 1
                        columnSpacing: Tokens.spaceMd
                        rowSpacing: Tokens.spaceMd

                        Repeater {
                            model: [
                                { key: "headphones", mode: "full_duplex", title: "Using Headphones", desc: "Speak over JARVIS anytime with full-duplex barge-in." },
                                { key: "balanced", mode: "adaptive_vad", title: "Balanced Room", desc: "Accepts clear speech while filtering soft room playback." },
                                { key: "speaker", mode: "half_duplex", title: "Laptop Speakers", desc: "Recommended on speakers — pauses mic capture during speech." }
                            ]
                            delegate: Rectangle {
                                required property var modelData
                                readonly property bool active: jarvisBridge ? jarvisBridge.echoGuardMode === modelData.mode : false
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.fillHeight: true
                                implicitHeight: envCol.implicitHeight + 24
                                radius: Tokens.radiusMd
                                color: active ? Tokens.accentSoft : Tokens.bgSubtle
                                border.width: active ? 2 : 1
                                border.color: active ? Tokens.accent : Tokens.border

                                ColumnLayout {
                                    id: envCol
                                    anchors.fill: parent
                                    anchors.margins: 12
                                    spacing: 4
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Text {
                                            Layout.fillWidth: true
                                            text: modelData.title
                                            font.family: Tokens.fontFamily
                                            font.pixelSize: Tokens.fontBase
                                            font.weight: Font.DemiBold
                                            color: active ? Tokens.accent : Tokens.textPrimary
                                        }
                                        StudioBadge { visible: active; text: "Active"; tone: "accent" }
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.desc
                                        font.family: Tokens.fontFamily
                                        font.pixelSize: Tokens.fontXs
                                        color: Tokens.textSecondary
                                        wrapMode: Text.WordWrap
                                    }
                                }

                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: { if (jarvisBridge) jarvisBridge.setListeningEnvironment(modelData.key) }
                                }
                            }
                        }
                    }
                }
            }
        }

        // SUB-TAB 1: Language, Persona & Studio Voice Gallery
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 1
            spacing: Tokens.spaceLg

            StudioCard {
                Layout.fillWidth: true
                title: "Language & Conversation Style"
                subtitle: "Switch smoothly between English, Tamil, or natural everyday mixed conversation."
                iconName: "globe"
                compact: true

                GridLayout {
                    Layout.fillWidth: true
                    columns: root.wideLayout ? 2 : 1
                    columnSpacing: Tokens.spaceLg
                    rowSpacing: Tokens.spaceMd

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Language"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                        Flow {
                            Layout.fillWidth: true
                            spacing: Tokens.spaceSm
                            StudioButton {
                                text: "Adaptive (EN + Tamil)"
                                variant: (jarvisBridge && jarvisBridge.languageMode === "adaptive") ? "primary" : "secondary"
                                compact: true
                                onClicked: { if (jarvisBridge) jarvisBridge.setLanguageMode("adaptive") }
                            }
                            StudioButton {
                                text: "English Only"
                                variant: (jarvisBridge && jarvisBridge.languageMode === "english") ? "primary" : "secondary"
                                compact: true
                                onClicked: { if (jarvisBridge) jarvisBridge.setLanguageMode("english") }
                            }
                            StudioButton {
                                text: "Tamil"
                                variant: (jarvisBridge && jarvisBridge.languageMode === "tamil") ? "primary" : "secondary"
                                compact: true
                                onClicked: { if (jarvisBridge) jarvisBridge.setLanguageMode("tamil") }
                            }
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Text { text: "Persona Tone"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.DemiBold; color: Tokens.textPrimary }
                        Flow {
                            Layout.fillWidth: true
                            spacing: Tokens.spaceSm
                            StudioButton {
                                text: "Warm & Polite"
                                variant: (jarvisBridge && jarvisBridge.personaRegister === "respectful_tanglish") ? "primary" : "secondary"
                                compact: true
                                onClicked: { if (jarvisBridge) jarvisBridge.setPersonaRegister("respectful_tanglish") }
                            }
                            StudioButton {
                                text: "Casual Buddy"
                                variant: (jarvisBridge && jarvisBridge.personaRegister === "casual_buddy") ? "primary" : "secondary"
                                compact: true
                                onClicked: { if (jarvisBridge) jarvisBridge.setPersonaRegister("casual_buddy") }
                            }
                            StudioButton {
                                text: "Formal Butler"
                                variant: (jarvisBridge && jarvisBridge.personaRegister === "formal_butler") ? "primary" : "secondary"
                                compact: true
                                onClicked: { if (jarvisBridge) jarvisBridge.setPersonaRegister("formal_butler") }
                            }
                        }
                    }
                }
            }

            StudioCard {
                Layout.fillWidth: true
                Layout.fillHeight: true
                title: "Assistant Voice Library"
                subtitle: "Active voice: " + (jarvisBridge ? jarvisBridge.voiceName : "")
                iconName: "sparkles"

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Tokens.spaceSm

                    StudioField {
                        id: voiceQuery
                        Layout.fillWidth: true
                        leadingIcon: "search"
                        clearable: true
                        placeholderText: "Filter voices by name, accent, or mood (e.g. calm, tamil, warm)..."
                        onAccepted: {
                            if (jarvisBridge) jarvisBridge.searchVoices(text, voiceLangCombo.currentText === "All Languages" ? "" : voiceLangCombo.currentText)
                        }
                    }

                    StudioCombo {
                        id: voiceLangCombo
                        implicitWidth: 160
                        model: ["All Languages", "ta-IN", "en-IN", "en-US", "en-GB"]
                    }

                    StudioButton {
                        iconName: "refresh"
                        text: "Load Voices"
                        variant: "primary"
                        onClicked: {
                            if (jarvisBridge) {
                                var lf = voiceLangCombo.currentText === "All Languages" ? "" : voiceLangCombo.currentText
                                jarvisBridge.searchVoices(voiceQuery.text, lf)
                            }
                        }
                    }
                }

                Text {
                    visible: jarvisBridge ? jarvisBridge.voiceFetchStatus.length > 0 : false
                    text: jarvisBridge ? jarvisBridge.voiceFetchStatus : ""
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fontXs
                    color: Tokens.textSecondary
                }

                EmptyStateCard {
                    Layout.fillWidth: true
                    visible: voiceList.count === 0
                    iconName: "speaker"
                    heading: "Browse Gemini Live Voices"
                    explanation: "Click Load Voices above to fetch real studio voices using your Gemini API key."
                }

                ListView {
                    id: voiceList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: count > 0
                    clip: true
                    spacing: 6
                    model: jarvisBridge ? jarvisBridge.voicesModel : null
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 6 }

                    delegate: Rectangle {
                        required property string voiceId
                        required property string displayName
                        required property string languageCode
                        required property string gender
                        required property string persona
                        required property bool selected

                        width: voiceList.width
                        height: 54
                        radius: Tokens.radiusMd
                        color: selected ? Tokens.accentSoft : Tokens.bgSubtle
                        border.width: 1
                        border.color: selected ? Tokens.accentBorder : Tokens.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 10
                            spacing: 10

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text {
                                    text: displayName + " (" + voiceId + ")"
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fontSm
                                    font.weight: Font.DemiBold
                                    color: Tokens.textPrimary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Text {
                                    text: languageCode + " · " + gender + (persona.length > 0 ? " · " + persona : "")
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fontXs
                                    color: Tokens.textSecondary
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }

                            StudioBadge { visible: selected; text: "Selected"; tone: "accent" }
                            StudioButton {
                                visible: !selected
                                text: "Use Voice"
                                compact: true
                                onClicked: { if (jarvisBridge) jarvisBridge.selectVoice(voiceId) }
                            }
                        }
                    }
                }
            }
        }

        // SUB-TAB 2: Advanced Voice & Startup Tuning
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.subTab === 2
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            ColumnLayout {
                width: Math.max(200, parent.width - 4)
                spacing: Tokens.spaceLg

                StudioCard {
                    Layout.fillWidth: true
                    title: "Detection & Sensitivity"
                    subtitle: "Fine-tune speech detection thresholds, pause timings, and startup defaults."
                    iconName: "sliders"

                    GridLayout {
                        Layout.fillWidth: true
                        columns: root.wideLayout ? 2 : 1
                        columnSpacing: Tokens.spaceXl
                        rowSpacing: Tokens.spaceMd

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                Text { Layout.fillWidth: true; text: "Speech Detection Threshold"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.Medium; color: Tokens.textPrimary }
                                Text { text: Number(vadSlider.value).toFixed(2); font.family: Tokens.monoFamily; font.pixelSize: Tokens.fontSm; color: Tokens.accent }
                            }
                            StudioSlider {
                                id: vadSlider
                                Layout.fillWidth: true
                                from: 0.1
                                to: 0.9
                                stepSize: 0.05
                                value: jarvisBridge ? jarvisBridge.vadThreshold : 0.5
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            RowLayout {
                                Layout.fillWidth: true
                                Text { Layout.fillWidth: true; text: "Wake Word Sensitivity"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontSm; font.weight: Font.Medium; color: Tokens.textPrimary }
                                Text { text: Number(wakeSlider.value).toFixed(2); font.family: Tokens.monoFamily; font.pixelSize: Tokens.fontSm; color: Tokens.accent }
                            }
                            StudioSlider {
                                id: wakeSlider
                                Layout.fillWidth: true
                                from: 0.1
                                to: 0.95
                                stepSize: 0.05
                                value: jarvisBridge ? jarvisBridge.wakeThreshold : 0.5
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Pause Before Replying (ms)"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                            StudioField { id: silenceMsField; Layout.fillWidth: true; text: jarvisBridge ? String(jarvisBridge.vadSilenceMs) : "650" }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Standby Sleep Delay (seconds)"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                            StudioField { id: standbySecField; Layout.fillWidth: true; text: jarvisBridge ? String(jarvisBridge.warmStandbySeconds) : "90" }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Reasoning Effort"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                            StudioCombo {
                                id: thinkingCombo
                                Layout.fillWidth: true
                                model: ["minimal", "low", "medium", "high"]
                                currentIndex: jarvisBridge ? Math.max(0, ["minimal", "low", "medium", "high"].indexOf(jarvisBridge.thinkingLevel)) : 0
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Default Weather City"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                            StudioField { id: cityField; Layout.fillWidth: true; text: jarvisBridge ? jarvisBridge.defaultLocation : ""; placeholderText: "e.g. Chennai" }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            Text { text: "Global Show/Hide Shortcut"; font.family: Tokens.fontFamily; font.pixelSize: Tokens.fontXs; color: Tokens.textSecondary }
                            StudioField { id: hotkeyField; Layout.fillWidth: true; text: jarvisBridge ? jarvisBridge.hotkeyText : "Ctrl+Shift+J" }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.border }

                    StudioSwitch {
                        id: sleepStartSwitch
                        label: "Start sleeping until woken up"
                        checked: jarvisBridge ? jarvisBridge.startSleeping : false
                        onToggled: function(v) { checked = v }
                    }

                    StudioSwitch {
                        id: toastSwitch
                        label: "Show native Windows reminder notifications"
                        checked: jarvisBridge ? jarvisBridge.windowsToastsEnabled : true
                        onToggled: function(v) { checked = v }
                    }

                    StudioSwitch {
                        id: googleSearchSwitch
                        label: "Enable built-in Google Search grounding (uses extra Gemini quota)"
                        checked: jarvisBridge ? jarvisBridge.googleSearchEnabled : false
                        onToggled: function(v) { checked = v }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Item { Layout.fillWidth: true }
                        StudioButton {
                            iconName: "check"
                            text: "Save Tuning"
                            variant: "primary"
                            onClicked: {
                                if (jarvisBridge) {
                                    jarvisBridge.saveAudioVoiceSettings(
                                        vadSlider.value,
                                        parseInt(silenceMsField.text, 10) || 650,
                                        wakeSlider.value,
                                        parseInt(standbySecField.text, 10) || 90,
                                        thinkingCombo.currentText,
                                        sleepStartSwitch.checked,
                                        googleSearchSwitch.checked,
                                        toastSwitch.checked,
                                        cityField.text,
                                        hotkeyField.text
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
