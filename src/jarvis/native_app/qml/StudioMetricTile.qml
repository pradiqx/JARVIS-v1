import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: root
    property string title: ""
    property string valueText: ""
    property string subtitle: ""
    property string iconName: "activity"
    property real progress: -1 // -1 hides progress bar; 0..1 renders bar
    property string tone: "accent" // "accent" | "success" | "warning" | "danger" | "info"

    readonly property color toneColor: {
        if (tone === "success") return Tokens.success
        if (tone === "warning") return Tokens.warning
        if (tone === "danger") return Tokens.danger
        if (tone === "info") return Tokens.info
        return Tokens.accent
    }
    readonly property color toneSoft: {
        if (tone === "success") return Tokens.successSoft
        if (tone === "warning") return Tokens.warningSoft
        if (tone === "danger") return Tokens.dangerSoft
        if (tone === "info") return Tokens.infoSoft
        return Tokens.accentSoft
    }

    color: Tokens.bgSubtle
    radius: Tokens.radiusMd
    border.width: 1
    border.color: Tokens.border
    implicitHeight: tileCol.implicitHeight + 22

    ColumnLayout {
        id: tileCol
        anchors.fill: parent
        anchors.margins: 11
        spacing: 6

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Rectangle {
                width: 24
                height: 24
                radius: Tokens.radiusSm
                color: root.toneSoft

                StudioIcon {
                    anchors.centerIn: parent
                    name: root.iconName
                    size: 13
                    color: root.toneColor
                }
            }

            Text {
                Layout.fillWidth: true
                text: root.title
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.fontXs
                font.weight: Font.Medium
                color: Tokens.textSecondary
                elide: Text.ElideRight
            }
        }

        Text {
            Layout.fillWidth: true
            text: root.valueText
            font.family: Tokens.monoFamily
            font.pixelSize: Tokens.fontMd
            font.weight: Font.DemiBold
            color: Tokens.textPrimary
            elide: Text.ElideRight
        }

        Rectangle {
            visible: root.progress >= 0
            Layout.fillWidth: true
            height: 5
            radius: 3
            color: Tokens.bgMuted

            Rectangle {
                width: Math.max(0, Math.min(1, root.progress)) * parent.width
                height: parent.height
                radius: 3
                color: root.toneColor
                Behavior on width { NumberAnimation { duration: Tokens.animNormal; easing.type: Easing.OutCubic } }
            }
        }

        Text {
            visible: root.subtitle.length > 0
            Layout.fillWidth: true
            text: root.subtitle
            font.family: Tokens.fontFamily
            font.pixelSize: Tokens.font2Xs
            color: Tokens.textMuted
            elide: Text.ElideRight
        }
    }
}
