import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: memRoot

    property bool showEditor: false
    property bool showHistory: false
    property string selectedCategory: "general"

    readonly property var categoryOptions: ["general", "personal", "preference", "work", "routine"]

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        // Sub-view Segmented Bar: Facts | History | Docs
        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Repeater {
                model: [
                    {id: "facts", label: "Facts"},
                    {id: "history", label: "History (" + memoryHistoryModel.count + ")"},
                    {id: "docs", label: "Docs (" + jarvisBridge.ragDocCount + ")"}
                ]
                delegate: Button {
                    required property var modelData
                    readonly property bool selected: jarvisBridge.memorySubTab === modelData.id
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: 26
                    text: modelData.label
                    onClicked: {
                        jarvisBridge.setMemorySubTab(modelData.id)
                        memRoot.showHistory = (modelData.id === "history")
                    }
                    contentItem: Text {
                        text: parent.text
                        color: selected ? "#04161F" : "#A9C9DF"
                        font.pixelSize: 10
                        font.bold: selected
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 6
                        color: selected ? "#00E5FF" : "#111D2C"
                        border.width: 1
                        border.color: selected ? "#00E5FF" : "#27415C"
                    }
                }
            }
        }

        // Top toolbar: status, Consolidate, Incognito, + Fact (hidden in Docs view)
        RowLayout {
            Layout.fillWidth: true
            visible: jarvisBridge.memorySubTab !== "docs"
            spacing: 6

            Text {
                Layout.fillWidth: true
                text: jarvisBridge.memoryStatusText
                color: "#8EC3D8"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 11
                elide: Text.ElideRight
            }

            Button {
                implicitHeight: 26
                text: memRoot.showEditor ? "Close Editor" : "+ Fact"
                onClicked: memRoot.showEditor = !memRoot.showEditor
                contentItem: Text {
                    text: parent.text
                    color: "#00E5FF"
                    font.pixelSize: 11
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: parent.hovered ? "#193044" : "#111D2C"
                    border.width: 1
                    border.color: "#00B8D4"
                }
            }

            Button {
                implicitHeight: 26
                text: "Consolidate"
                onClicked: jarvisBridge.consolidateMemoryNow()
                contentItem: Text {
                    text: parent.text
                    color: "#DCEFF7"
                    font.pixelSize: 11
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: parent.hovered ? "#1E3046" : "#121E2D"
                    border.width: 1
                    border.color: "#2B435E"
                }
            }

            Button {
                implicitHeight: 26
                text: jarvisBridge.incognito ? "Incognito: ON" : "Incognito: OFF"
                onClicked: jarvisBridge.toggleIncognito()
                contentItem: Text {
                    text: parent.text
                    color: jarvisBridge.incognito ? "#E2D1FF" : "#A9C2D6"
                    font.pixelSize: 11
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: jarvisBridge.incognito ? "#2C1E4A" : "#121E2D"
                    border.width: 1
                    border.color: jarvisBridge.incognito ? "#B388FF" : "#2B435E"
                }
            }
        }

        // Hybrid recall search bar (Facts/History view)
        RowLayout {
            Layout.fillWidth: true
            visible: jarvisBridge.memorySubTab !== "docs"
            spacing: 6

            TextField {
                id: searchField
                Layout.fillWidth: true
                implicitHeight: 32
                placeholderText: "Search memory (English / தமிழ் / Tanglish)..."
                placeholderTextColor: "#637E96"
                color: "#EAF6FC"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 12
                selectByMouse: true
                leftPadding: 10
                rightPadding: 10
                background: Rectangle {
                    radius: 8
                    color: "#C00D1522"
                    border.width: 1
                    border.color: parent.activeFocus ? "#00E5FF" : "#24384E"
                }
                onAccepted: jarvisBridge.refreshMemory(text)
            }

            Button {
                implicitWidth: 64
                implicitHeight: 32
                text: "Search"
                onClicked: jarvisBridge.refreshMemory(searchField.text)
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
                implicitWidth: 52
                implicitHeight: 32
                text: "All"
                onClicked: {
                    searchField.text = ""
                    jarvisBridge.refreshMemory("")
                }
                contentItem: Text {
                    text: parent.text
                    color: "#B4D4E6"
                    font.pixelSize: 11
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 8
                    color: parent.hovered ? "#1D3044" : "#121E2D"
                    border.width: 1
                    border.color: "#27415C"
                }
            }
        }

        // History, Export & Import Backup toolbar
        RowLayout {
            Layout.fillWidth: true
            visible: jarvisBridge.memorySubTab !== "docs"
            spacing: 6

            Button {
                implicitHeight: 24
                text: memRoot.showHistory
                      ? "Hide History"
                      : ("History (" + memoryHistoryModel.count + ")")
                onClicked: {
                    memRoot.showHistory = !memRoot.showHistory
                    if (memRoot.showHistory) {
                        jarvisBridge.refreshMemoryHistory()
                    }
                }
                contentItem: Text {
                    text: parent.text
                    color: memRoot.showHistory ? "#04161F" : "#A9C9DF"
                    font.pixelSize: 10
                    font.bold: memRoot.showHistory
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: memRoot.showHistory ? "#00E5FF" : "#121E2D"
                    border.width: 1
                    border.color: "#27415C"
                }
            }

            Item { Layout.fillWidth: true }

            Button {
                implicitHeight: 24
                text: "Export JSON"
                onClicked: jarvisBridge.exportMemoryBackup("")
                contentItem: Text {
                    text: parent.text
                    color: "#7CFFC4"
                    font.pixelSize: 10
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: parent.hovered ? "#163B2C" : "#0F261D"
                    border.width: 1
                    border.color: "#28664E"
                }
            }

            Button {
                implicitHeight: 24
                text: "Import JSON"
                onClicked: jarvisBridge.importMemoryBackup("")
                contentItem: Text {
                    text: parent.text
                    color: "#9CD6EA"
                    font.pixelSize: 10
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
                background: Rectangle {
                    radius: 6
                    color: parent.hovered ? "#193044" : "#111D2C"
                    border.width: 1
                    border.color: "#27415C"
                }
            }
        }

        // Collapsible Profile Revision History Panel
        Rectangle {
            Layout.fillWidth: true
            visible: jarvisBridge.memorySubTab === "history" || memRoot.showHistory
            implicitHeight: historyCol.implicitHeight + 14
            radius: 10
            color: "#D00D1726"
            border.width: 1
            border.color: "#27415C"

            ColumnLayout {
                id: historyCol
                anchors.fill: parent
                anchors.margins: 7
                spacing: 5

                Text {
                    text: "PROFILE FACT REVISION HISTORY"
                    color: "#00E5FF"
                    font.pixelSize: 10
                    font.bold: true
                    font.letterSpacing: 0.6
                }

                Text {
                    visible: memoryHistoryModel.count === 0
                    text: "No overwritten facts recorded yet."
                    color: "#7B98B0"
                    font.pixelSize: 11
                }

                ListView {
                    Layout.fillWidth: true
                    visible: memoryHistoryModel.count > 0
                    implicitHeight: Math.min(150, Math.max(46, memoryHistoryModel.count * 48))
                    clip: true
                    spacing: 4
                    model: memoryHistoryModel

                    delegate: Rectangle {
                        id: histRow
                        required property int historyId
                        required property string category
                        required property string factKey
                        required property string oldValue
                        required property string newValue
                        required property string changedAtUtc

                        width: ListView.view.width
                        height: 44
                        radius: 7
                        color: "#B80B1320"
                        border.width: 1
                        border.color: "#203349"

                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 6
                            spacing: 6

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 1
                                Text {
                                    Layout.fillWidth: true
                                    text: histRow.factKey + " [" + histRow.category + "]"
                                    color: "#EAF5FB"
                                    font.family: jarvisBridge.tamilFont
                                    font.pixelSize: 11
                                    font.bold: true
                                    elide: Text.ElideRight
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: histRow.oldValue + " -> " + histRow.newValue
                                    color: "#9DBAD0"
                                    font.family: jarvisBridge.tamilFont
                                    font.pixelSize: 10
                                    elide: Text.ElideRight
                                }
                            }

                            Button {
                                implicitWidth: 50
                                implicitHeight: 24
                                text: "Revert"
                                onClicked: jarvisBridge.revertMemoryHistory(histRow.historyId)
                                contentItem: Text {
                                    text: parent.text
                                    color: "#FFE082"
                                    font.pixelSize: 10
                                    font.bold: true
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 5
                                    color: parent.hovered ? "#423010" : "#291E0B"
                                    border.width: 1
                                    border.color: "#806020"
                                }
                            }
                        }
                    }
                }
            }
        }

        // Collapsible Add / Update Fact card
        Rectangle {
            Layout.fillWidth: true
            visible: memRoot.showEditor && jarvisBridge.memorySubTab !== "docs"
            implicitHeight: editorCol.implicitHeight + 16
            radius: 10
            color: "#D00D1726"
            border.width: 1
            border.color: "#00B8D4"

            ColumnLayout {
                id: editorCol
                anchors.fill: parent
                anchors.margins: 8
                spacing: 6

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    Text {
                        text: "Category:"
                        color: "#8DB5CE"
                        font.pixelSize: 10
                    }
                    Repeater {
                        model: memRoot.categoryOptions
                        delegate: Button {
                            required property string modelData
                            implicitHeight: 22
                            text: modelData
                            onClicked: memRoot.selectedCategory = modelData
                            contentItem: Text {
                                text: parent.text
                                color: memRoot.selectedCategory === modelData ? "#04161F" : "#BDD6E8"
                                font.pixelSize: 10
                                font.bold: memRoot.selectedCategory === modelData
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                            }
                            background: Rectangle {
                                radius: 5
                                color: memRoot.selectedCategory === modelData ? "#00E5FF" : "#152334"
                                border.width: 1
                                border.color: "#29425D"
                            }
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6

                    TextField {
                        id: factKeyField
                        Layout.preferredWidth: 140
                        implicitHeight: 30
                        placeholderText: "Key (e.g. favorite_drink)"
                        placeholderTextColor: "#637E96"
                        color: "#EAF6FC"
                        font.family: jarvisBridge.tamilFont
                        font.pixelSize: 11
                        leftPadding: 8
                        background: Rectangle {
                            radius: 7
                            color: "#09101B"
                            border.width: 1
                            border.color: parent.activeFocus ? "#00E5FF" : "#253A52"
                        }
                    }

                    TextField {
                        id: factValField
                        Layout.fillWidth: true
                        implicitHeight: 30
                        placeholderText: "Value (e.g. Madras Filter Coffee)"
                        placeholderTextColor: "#637E96"
                        color: "#EAF6FC"
                        font.family: jarvisBridge.tamilFont
                        font.pixelSize: 11
                        leftPadding: 8
                        background: Rectangle {
                            radius: 7
                            color: "#09101B"
                            border.width: 1
                            border.color: parent.activeFocus ? "#00E5FF" : "#253A52"
                        }
                    }

                    Button {
                        implicitWidth: 58
                        implicitHeight: 30
                        text: "Save"
                        onClicked: {
                            jarvisBridge.saveMemoryFact(
                                memRoot.selectedCategory,
                                factKeyField.text,
                                factValField.text
                            )
                            factKeyField.text = ""
                            factValField.text = ""
                            memRoot.showEditor = false
                        }
                        contentItem: Text {
                            text: parent.text
                            color: "#041F14"
                            font.pixelSize: 11
                            font.bold: true
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                        background: Rectangle {
                            radius: 7
                            color: parent.hovered ? "#33F296" : "#00E676"
                        }
                    }
                }
            }
        }

        // ---- Local RAG Document Workspace Sub-View ----
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: jarvisBridge.memorySubTab === "docs"
            spacing: 7

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Text {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: jarvisBridge.ragStatusText
                    color: "#8EC3D8"
                    font.family: jarvisBridge.tamilFont
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
                Button {
                    implicitWidth: 74
                    implicitHeight: 24
                    text: "Re-Index"
                    onClicked: jarvisBridge.reindexAllDocuments()
                    contentItem: Text {
                        text: parent.text
                        color: "#7CFFC4"
                        font.pixelSize: 10
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 6
                        color: "#0F261D"
                        border.width: 1
                        border.color: "#28664E"
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 5
                TextField {
                    id: ragPathField
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: 30
                    placeholderText: "File or folder path inside PathGuard roots..."
                    placeholderTextColor: "#637E96"
                    color: "#EAF6FC"
                    font.pixelSize: 11
                    leftPadding: 8
                    rightPadding: 8
                    background: Rectangle {
                        radius: 7
                        color: "#C00D1522"
                        border.width: 1
                        border.color: parent.activeFocus ? "#00E5FF" : "#24384E"
                    }
                }
                Button {
                    implicitWidth: 42
                    implicitHeight: 30
                    text: "File"
                    onClicked: {
                        var p = jarvisBridge.pickRagFile()
                        if (p) ragPathField.text = p
                    }
                    contentItem: Text {
                        text: parent.text
                        color: "#A9C9DF"
                        font.pixelSize: 10
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 7
                        color: "#121E2D"
                        border.width: 1
                        border.color: "#27415C"
                    }
                }
                Button {
                    implicitWidth: 54
                    implicitHeight: 30
                    text: "Folder"
                    onClicked: {
                        var d = jarvisBridge.pickRagFolder()
                        if (d) ragPathField.text = d
                    }
                    contentItem: Text {
                        text: parent.text
                        color: "#A9C9DF"
                        font.pixelSize: 10
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                    }
                    background: Rectangle {
                        radius: 7
                        color: "#121E2D"
                        border.width: 1
                        border.color: "#27415C"
                    }
                }
                Button {
                    implicitWidth: 52
                    implicitHeight: 30
                    text: "Index"
                    onClicked: jarvisBridge.indexRagPath(ragPathField.text, true)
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

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                TextField {
                    id: ragQueryField
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: 30
                    placeholderText: "Test RAG search & citations (English / தமிழ் / Tanglish)..."
                    placeholderTextColor: "#637E96"
                    color: "#EAF6FC"
                    font.family: jarvisBridge.tamilFont
                    font.pixelSize: 11
                    leftPadding: 8
                    rightPadding: 8
                    onAccepted: jarvisBridge.searchRagDocuments(text)
                    background: Rectangle {
                        radius: 7
                        color: "#C00D1522"
                        border.width: 1
                        border.color: parent.activeFocus ? "#00E5FF" : "#24384E"
                    }
                }
                Button {
                    implicitWidth: 88
                    implicitHeight: 30
                    text: "Search Docs"
                    onClicked: jarvisBridge.searchRagDocuments(ragQueryField.text)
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

            // Indexed Files List
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: ragMatchModel.count === 0
                Layout.preferredHeight: ragMatchModel.count > 0 ? 180 : 240
                radius: 10
                color: "#800B111C"
                border.width: 1
                border.color: "#223247"

                Text {
                    anchors.centerIn: parent
                    visible: ragDocList.count === 0
                    text: "No documents indexed yet. Browse a PDF, Word, Excel, Markdown, or code folder."
                    color: "#6C88A0"
                    font.pixelSize: 11
                    wrapMode: Text.Wrap
                    width: parent.width - 28
                    horizontalAlignment: Text.AlignHCenter
                }

                ListView {
                    id: ragDocList
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true
                    spacing: 5
                    model: ragDocModel
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    delegate: Rectangle {
                        id: docRow
                        required property int docId
                        required property string filename
                        required property string path
                        required property string ext
                        required property int chunkCount
                        required property string status
                        required property string errorMessage

                        width: ragDocList.width
                        implicitHeight: docCol.implicitHeight + 10
                        radius: 7
                        color: "#C8101826"
                        border.width: 1
                        border.color: docRow.status === "indexed" ? "#1E4B64" : "#6E2832"

                        ColumnLayout {
                            id: docCol
                            anchors.fill: parent
                            anchors.margins: 6
                            spacing: 2

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Text {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: docRow.filename
                                    color: "#EAF5FB"
                                    font.family: jarvisBridge.tamilFont
                                    font.pixelSize: 11
                                    font.bold: true
                                    elide: Text.ElideRight
                                }
                                Text {
                                    text: docRow.chunkCount + " chunks"
                                    color: "#7CFFC4"
                                    font.pixelSize: 10
                                }
                                Text {
                                    text: docRow.status.toUpperCase()
                                    color: docRow.status === "indexed" ? "#00E5FF" : "#FF8A80"
                                    font.pixelSize: 9
                                    font.bold: true
                                }
                                Button {
                                    implicitWidth: 48
                                    implicitHeight: 20
                                    text: "Remove"
                                    onClicked: jarvisBridge.removeRagDocument(docRow.docId)
                                    contentItem: Text {
                                        text: parent.text
                                        color: "#FF9AA2"
                                        font.pixelSize: 9
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                    background: Rectangle {
                                        radius: 4
                                        color: "#28131A"
                                    }
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: docRow.status === "error" ? docRow.errorMessage : docRow.path
                                color: docRow.status === "error" ? "#FF8A80" : "#7D9AB2"
                                font.pixelSize: 9
                                elide: Text.ElideMiddle
                            }
                        }
                    }
                }
            }

            // Cited Search Results Panel
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: ragMatchModel.count > 0
                radius: 10
                color: "#800B111C"
                border.width: 1
                border.color: "#1F5068"

                ListView {
                    id: ragMatchList
                    anchors.fill: parent
                    anchors.margins: 6
                    clip: true
                    spacing: 5
                    model: ragMatchModel
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    delegate: Rectangle {
                        id: mRow
                        required property string citation
                        required property string snippet
                        required property real score

                        width: ragMatchList.width
                        implicitHeight: mCol.implicitHeight + 12
                        radius: 7
                        color: "#C80D1726"
                        border.width: 1
                        border.color: "#254962"

                        ColumnLayout {
                            id: mCol
                            anchors.fill: parent
                            anchors.margins: 6
                            spacing: 3

                            RowLayout {
                                Layout.fillWidth: true
                                Text {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: mRow.citation
                                    color: "#00E5FF"
                                    font.family: jarvisBridge.tamilFont
                                    font.pixelSize: 10
                                    font.bold: true
                                    elide: Text.ElideRight
                                }
                                Text {
                                    text: "RRF " + mRow.score.toFixed(4)
                                    color: "#7CFFC4"
                                    font.pixelSize: 9
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: mRow.snippet
                                color: "#CBE0EE"
                                font.family: jarvisBridge.tamilFont
                                font.pixelSize: 11
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
            }
        }

        // Scrollable memory items list
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: jarvisBridge.memorySubTab !== "docs"
            radius: 12
            color: "#800B111C"
            border.width: 1
            border.color: "#223247"

            Text {
                anchors.centerIn: parent
                visible: memList.count === 0
                text: "No stored memories found for this view."
                color: "#6C88A0"
                font.family: jarvisBridge.tamilFont
                font.pixelSize: 12
            }

            ListView {
                id: memList
                anchors.fill: parent
                anchors.margins: 8
                clip: true
                spacing: 7
                model: memoryModel

                ScrollBar.vertical: ScrollBar {
                    policy: ScrollBar.AsNeeded
                }

                delegate: Rectangle {
                    id: memRow
                    required property int recordId
                    required property string kind
                    required property string category
                    required property string title
                    required property string content
                    required property real score
                    required property real confidence
                    required property string source
                    required property string timestamp

                    width: memList.width - 6
                    implicitHeight: memCol.implicitHeight + 14
                    radius: 9
                    color: "#C8101826"
                    border.width: 1
                    border.color: memRow.kind === "profile" ? "#1E4B64" : "#2D3C56"

                    ColumnLayout {
                        id: memCol
                        anchors.fill: parent
                        anchors.margins: 8
                        spacing: 4

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6

                            Rectangle {
                                radius: 5
                                color: memRow.kind === "profile"
                                       ? "#103247"
                                       : (memRow.kind === "episode" ? "#292140" : "#1C2938")
                                implicitWidth: kindTxt.implicitWidth + 10
                                implicitHeight: 18

                                Text {
                                    id: kindTxt
                                    anchors.centerIn: parent
                                    text: memRow.kind.toUpperCase()
                                    color: memRow.kind === "profile" ? "#5CE1E6" : "#C6B2FF"
                                    font.pixelSize: 9
                                    font.bold: true
                                }
                            }

                            Text {
                                text: memRow.category
                                color: "#80A6C2"
                                font.pixelSize: 10
                            }

                            Rectangle {
                                visible: memRow.score > 0
                                radius: 4
                                color: "#133529"
                                implicitWidth: scoreTxt.implicitWidth + 8
                                implicitHeight: 16
                                Text {
                                    id: scoreTxt
                                    anchors.centerIn: parent
                                    text: "RRF " + memRow.score.toFixed(4)
                                    color: "#7CFFC4"
                                    font.pixelSize: 9
                                }
                            }

                            Item { Layout.fillWidth: true }

                            Button {
                                visible: memRow.kind === "profile"
                                implicitWidth: 40
                                implicitHeight: 20
                                text: "Edit"
                                onClicked: {
                                    if (memRoot.categoryOptions.indexOf(memRow.category) >= 0) {
                                        memRoot.selectedCategory = memRow.category
                                    } else {
                                        memRoot.selectedCategory = "general"
                                    }
                                    factKeyField.text = memRow.title
                                    factValField.text = memRow.content
                                    memRoot.showEditor = true
                                }
                                contentItem: Text {
                                    text: parent.text
                                    color: "#8ADAF0"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 5
                                    color: parent.hovered ? "#1E334A" : "#132030"
                                }
                            }

                            Button {
                                implicitWidth: 46
                                implicitHeight: 20
                                text: "Delete"
                                onClicked: jarvisBridge.deleteMemoryItem(memRow.kind, memRow.recordId)
                                contentItem: Text {
                                    text: parent.text
                                    color: "#FF9AA2"
                                    font.pixelSize: 10
                                    horizontalAlignment: Text.AlignHCenter
                                    verticalAlignment: Text.AlignVCenter
                                }
                                background: Rectangle {
                                    radius: 5
                                    color: parent.hovered ? "#481C24" : "#28131A"
                                }
                            }
                        }

                        Text {
                            Layout.fillWidth: true
                            text: memRow.title
                            color: "#EAF5FB"
                            font.family: jarvisBridge.tamilFont
                            font.pixelSize: 12
                            font.bold: true
                            elide: Text.ElideRight
                        }

                        Text {
                            Layout.fillWidth: true
                            text: memRow.content
                            color: "#B9CEDF"
                            font.family: jarvisBridge.tamilFont
                            font.pixelSize: 12
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }
        }
    }
}
