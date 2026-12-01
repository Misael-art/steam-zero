// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."

ThemedDialog {
    id: board
    objectName: "launcherControllerBoard"
    title: qsTr("Controles")
    modal: true
    closePolicy: Popup.CloseOnEscape
    padding: 18
    property var dataModel: null
    property var authoredView: null
    property bool updating: false
    property bool sessionActive: false
    property string message: ""
    property string selectedDeviceId: ""
    readonly property var devices: dataModel?.devices || []
    readonly property var selectedDevice: devices.find(device => device.id === selectedDeviceId)
    readonly property int capacity: Number(dataModel?.capacity || 0)
    signal playerRequested(string identity, int player)
    signal refreshRequested()
    signal stageRequested(string stage)

    onOpened: refreshRequested()
    onClosed: selectedDeviceId = ""
    Timer {
        running: board.opened && !board.updating
        interval: 1500
        repeat: true
        onTriggered: board.refreshRequested()
    }

    contentItem: ColumnLayout {
        spacing: 10
        TabBar {
            visible: board.sessionActive
            Layout.fillWidth: true
            onCurrentIndexChanged: if (board.sessionActive && board.opened)
                board.stageRequested(currentIndex === 1 ? "bezel" : "osd")
            TabButton { text: qsTr("Tela da sessão") }
            TabButton { text: qsTr("Bezel") }
        }
        Label {
            Layout.fillWidth: true
            color: board.mutedColor
            wrapMode: Text.Wrap
            text: board.dataModel?.available === false ? qsTr("Inventário de controles indisponível.")
                : board.dataModel === null ? qsTr("Detectando controles…")
                : board.devices.length === 0 ? qsTr("Nenhum controle detectado. Conecte um para começar.")
                : board.selectedDevice ? qsTr("Escolha a porta de %1.").arg(board.selectedDevice.name)
                : qsTr("%1 controles detectados. Selecione um controle para escolher sua porta.").arg(board.devices.length)
        }

        Loader {
            active: !!board.authoredView
            visible: active
            Layout.fillWidth: true
            Layout.preferredHeight: board.height / 4
            sourceComponent: SceneEsdeView {
                viewData: board.authoredView
                runtimeModel: ({controllers: board.devices})
                interactive: false
                mediaPlaybackEnabled: false
            }
        }

        GridLayout {
            Layout.fillWidth: true
            columns: width >= 540 ? 4 : 2
            rowSpacing: 6
            columnSpacing: 6
            Repeater {
                objectName: "launcherControllerPorts"
                model: board.capacity
                delegate: Button {
                    id: slot
                    required property int index
                    readonly property var device: board.devices.find(item => item.player === index + 1)
                    objectName: "launcherControllerPort-" + (index + 1)
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    implicitHeight: 44
                    enabled: !!board.selectedDevice && !board.updating
                    text: qsTr("P%1 · %2").arg(index + 1).arg(device?.name || qsTr("Livre"))
                    background: Rectangle {
                        radius: 6
                        color: slot.down || slot.activeFocus ? board.mutedColor : slot.device ? board.raisedColor : board.surfaceColor
                        border.color: slot.enabled || slot.device ? board.accentColor : board.borderColor
                    }
                    contentItem: Label {
                        color: slot.down || slot.activeFocus ? board.surfaceColor : slot.device ? board.textColor : board.mutedColor
                        text: slot.text
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        verticalAlignment: Text.AlignVCenter
                    }
                    onClicked: {
                        const identity = board.selectedDeviceId
                        board.selectedDeviceId = ""
                        board.playerRequested(identity, index + 1)
                    }
                }
            }
        }

        ListView {
            objectName: "launcherControllerDevices"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 5
            model: board.devices
            ScrollBar.vertical: ScrollBar {}
            delegate: Item {
                id: row
                required property var modelData
                width: ListView.view?.width || 0
                height: 60
                RowLayout {
                    anchors.fill: parent
                    anchors.rightMargin: 10
                    spacing: 12
                    Item {
                        Layout.preferredWidth: 76
                        Layout.fillHeight: true
                        Label {
                            anchors.centerIn: parent
                            text: "🎮"
                            font.pixelSize: 27
                            visible: icon.status !== Image.Ready
                            Accessible.ignored: true
                        }
                        Image {
                            id: icon
                            anchors.fill: parent
                            anchors.margins: 4
                            source: row.modelData.iconUrl || ""
                            sourceClipRect: {
                                const region = row.modelData.clip
                                return region ? Qt.rect(region[0], region[1], region[2], region[3]) : Qt.rect(0, 0, 0, 0)
                            }
                            asynchronous: true
                            fillMode: Image.PreserveAspectFit
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: row.modelData.name
                        textFormat: Text.PlainText
                        color: board.textColor
                        elide: Text.ElideRight
                    }
                    Button {
                        objectName: "launcherAssignPlayer-" + row.modelData.id
                        Layout.minimumHeight: 44
                        Layout.preferredWidth: 130
                        text: row.modelData.player ? qsTr("Jogador %1").arg(row.modelData.player) : qsTr("Sem porta")
                        enabled: !board.updating
                        highlighted: board.selectedDeviceId === row.modelData.id
                        Accessible.name: qsTr("%1 · %2").arg(row.modelData.name).arg(text)
                        onClicked: board.selectedDeviceId = highlighted ? "" : row.modelData.id
                    }
                }
            }
        }

        Label {
            Layout.fillWidth: true
            color: board.mutedColor
            wrapMode: Text.Wrap
            text: board.message || qsTr("O RetroArch usa as preferências no próximo lançamento quando consegue distinguir os controles. Em outros emuladores, a ordem efetiva depende do adaptador.")
        }
        Button {
            Layout.alignment: Qt.AlignRight
            Layout.minimumHeight: 44
            text: qsTr("Fechar")
            onClicked: board.close()
        }
    }
}
