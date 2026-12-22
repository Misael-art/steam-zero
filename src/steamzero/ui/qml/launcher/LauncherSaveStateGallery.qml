// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."

Item {
    id: gallery

    property var model: null
    // The game's own saves (SRAM/RTC), separate from checkpoints.
    property var nativeSaves: null
    readonly property var nativeEntries: Array.from(nativeSaves?.entries || [])
    property var theme: null
    property var accessibility: ({})
    property string gameTitle: ""
    property string mode: "loadState"
    property string message: ""
    property bool busy: false
    property bool canClose: true
    property bool useAuthoredScene: true
    property bool authoringEnabled: false
    property int selectedIndex: 0
    readonly property var entries: Array.from(model?.entries || [])
    readonly property var surfaces: theme?.sceneSurfaces || ({})
    readonly property var component: surfaces.components?.[surfaces.slots?.saveStates?.component]
    readonly property var orderedEntries: {
        return model?.checkpoints || model?.annotationsEditable
            ? entries.slice().sort((a, b) => Number(!!b.favorite) - Number(!!a.favorite)
                || String(b.timestamp).localeCompare(String(a.timestamp)) || b.slot - a.slot) : entries
    }
    readonly property int pageSize: component?.maxItems > 0
        ? Math.max(1, Math.floor(Number(component.maxItems))) : Math.max(1, orderedEntries.length)
    readonly property int pageStart: Math.floor(selectedIndex / pageSize) * pageSize
    readonly property int pageCount: Math.max(1, Math.ceil(orderedEntries.length / pageSize))
    readonly property var visibleEntries: orderedEntries.slice(pageStart, pageStart + pageSize)
    readonly property var selectedEntry: orderedEntries[selectedIndex] || null
    readonly property var authoredScene: authoringEnabled ? theme?.compiledScene?.views?.[0] : null
    readonly property bool highContrast: accessibility?.highContrast === true || theme?.highContrast === true
    readonly property bool reducedMotion: accessibility?.reducedMotion === true || theme?.reducedMotion === true
    readonly property real visualScale: Math.min(2, Number(accessibility?.visualScale) || 1)
    readonly property var colors: theme?.resolved?.color || ({})
    readonly property color backgroundColor: highContrast ? "#000000" : colors.background || "#111418"
    readonly property color panelColor: highContrast ? "#000000" : colors.surface || "#1b2026"
    readonly property color textColor: highContrast ? "#ffffff" : colors.text || "#f5f1e9"
    readonly property color mutedColor: highContrast ? "#ffffff" : colors.textMuted || "#b6bec7"
    readonly property color accentColor: highContrast ? "#ffffff" : colors.accent || "#f1c276"
    readonly property color borderColor: highContrast ? "#ffffff" : colors.border || "#434950"
    readonly property bool launchMode: mode === "launchCheckpoint"
    readonly property bool canWrite: !launchMode && !busy && model?.saveAvailable === true
    readonly property bool canCreate: canWrite && Number.isInteger(model?.nextSlot)
    readonly property bool canLoad: !busy && selectedEntry?.available === true && model?.loadAvailable === true
        && (launchMode ? !!selectedEntry?.checkpointId : !model?.checkpoints || Number.isInteger(model?.nextSlot))
    readonly property bool canAnnotate: !launchMode && !busy && model?.annotationsEditable === true && !!selectedEntry?.checkpointId

    signal slotRequested(string actionId, int slot, string checkpointId)
    signal annotationRequested(string identity, var changes)
    signal backupRecoveryRequested(string identity, string revision)
    signal nativeRestoreRequested(string saveKey, string backupId)
    signal closeRequested()

    function setModel(value) {
        const previous = selectedEntry?.checkpointId ?? selectedEntry?.slot
        model = value
        const current = orderedEntries.findIndex(row => (row.checkpointId ?? row.slot) === previous)
        selectedIndex = current >= 0 ? current : 0
        if (list.count > 0) list.positionViewAtIndex(selectedIndex - pageStart, ListView.Contain)
    }

    function openGallery(actionId) {
        mode = String(actionId || "loadState")
        selectedIndex = 0
        visible = true
        forceActiveFocus()
    }

    function closeGallery() {
        if (!visible || !canClose) return false
        visible = false
        closeRequested()
        return true
    }

    function move(direction) {
        if (orderedEntries.length < 1) return false
        const step = direction === "left" || direction === "up" ? -1 : 1
        selectedIndex = (selectedIndex + step + orderedEntries.length) % orderedEntries.length
        list.positionViewAtIndex(selectedIndex - pageStart, ListView.Contain)
        return true
    }

    function movePage(step) {
        const page = Math.floor(selectedIndex / pageSize) + step
        if (page < 0 || page >= pageCount) return false
        selectedIndex = page * pageSize
        list.positionViewAtIndex(0, ListView.Beginning)
        return true
    }

    function activateFocused() {
        if (mode === "saveState") return createCheckpoint()
        return resumeCheckpoint()
    }

    function createCheckpoint() {
        if (canCreate) {
            slotRequested("newCheckpoint", -1, "")
            return true
        }
        if (!model?.checkpoints && canWrite && selectedEntry?.available === true) {
            slotRequested("saveState", Number(selectedEntry.slot), "")
            return true
        }
        return false
    }

    function resumeCheckpoint() {
        if (!canLoad) return false
        slotRequested(launchMode ? "launchCheckpoint" : model?.checkpoints ? "resumeCheckpoint" : "loadState", Number(selectedEntry.slot),
            String(selectedEntry.checkpointId || ""))
        return true
    }

    function favorite() {
        if (!canAnnotate) return
        annotationRequested(selectedEntry.checkpointId, {favorite: !selectedEntry.favorite})
    }

    function formatTimestamp(value) {
        const parsed = new Date(String(value || ""))
        return isNaN(parsed.getTime()) ? qsTr("Data indisponível") : Qt.formatDateTime(parsed, "dd/MM/yyyy HH:mm")
    }

    function formatPlaytime(seconds) {
        if (!Number.isInteger(seconds) || seconds <= 0) return ""
        return seconds < 60 ? qsTr("Sessão · %1 s").arg(seconds)
            : qsTr("Sessão · %1 min").arg(Math.floor(seconds / 60))
    }

    function compatibilityLabel(value) {
        const labels = {"native": qsTr("formato nativo"), "compatible": qsTr("compatível"),
            "incompatible": qsTr("incompatível")}
        return labels[String(value || "")] || qsTr("compatibilidade desconhecida")
    }

    function markerLabel(value) {
        const markers = {boss: qsTr("Chefe"), final: qsTr("Final"), challenge: qsTr("Hiperdesafio"),
            discovery: qsTr("Descoberta"), checkpoint: qsTr("Marco"), practice: qsTr("Treino")}
        return markers[value] || ""
    }

    function annotationDialog() {
        if (!canAnnotate) return
        editor.identity = selectedEntry.checkpointId
        note.text = String(selectedEntry.note || "")
        marker.currentIndex = Math.max(0, marker.values.indexOf(selectedEntry.marker))
        editor.open()
    }

    visible: false
    focus: visible
    z: 50

    Rectangle { anchors.fill: parent; color: gallery.backgroundColor }
    MouseArea { anchors.fill: parent }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Math.min(28, width / 24)
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                Label {
                    text: qsTr("Jornada de saves")
                    color: gallery.accentColor
                    font.pixelSize: 24 * gallery.visualScale
                    font.bold: true
                }
                Label {
                    Layout.fillWidth: true
                    text: gallery.gameTitle
                    visible: text !== ""
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                    color: gallery.textColor
                }
            }
            Button {
                objectName: "saveTogglePresentation"
                visible: !!gallery.authoredScene
                text: gallery.useAuthoredScene ? qsTr("Visão padrão") : qsTr("Visão do tema")
                onClicked: gallery.useAuthoredScene = !gallery.useAuthoredScene
            }
            Button { text: qsTr("Fechar"); onClicked: gallery.closeGallery() }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: !gallery.authoredScene || !gallery.useAuthoredScene
            spacing: 16
            ListView {
                id: list
                objectName: "saveCheckpointList"
                Layout.preferredWidth: Math.min(360, Math.round(gallery.width * 0.39))
                Layout.fillHeight: true
                clip: true
                spacing: 6
                model: gallery.visibleEntries
                ScrollBar.vertical: ScrollBar {}
                delegate: ItemDelegate {
                    id: row
                    required property var modelData
                    required property int index
                    width: ListView.view.width - 12
                    height: Math.max(54, (ListView.view.height - 4 * ListView.view.spacing) / 5)
                    highlighted: index + gallery.pageStart === gallery.selectedIndex
                    Accessible.name: qsTr("Checkpoint %1").arg(modelData.slot)
                    onClicked: {
                        gallery.selectedIndex = index + gallery.pageStart
                        gallery.forceActiveFocus()
                    }
                    onDoubleClicked: gallery.resumeCheckpoint()
                    background: Rectangle {
                        radius: 8
                        color: gallery.panelColor
                        border.color: row.highlighted ? gallery.accentColor : gallery.borderColor
                        border.width: row.highlighted ? 2 : 1
                    }
                    contentItem: RowLayout {
                        Image {
                            Layout.preferredWidth: 70
                            Layout.fillHeight: true
                            source: row.modelData.thumbnailUrl || ""
                            fillMode: Image.PreserveAspectFit
                            asynchronous: true
                            sourceSize.width: 140
                            sourceSize.height: 112
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 3
                            Label {
                                Layout.fillWidth: true
                                text: qsTr("%1Checkpoint %2").arg(row.modelData.favorite ? "♥ " : "").arg(row.modelData.slot)
                                color: gallery.textColor
                                elide: Text.ElideRight
                            }
                            Label {
                                Layout.fillWidth: true
                                text: gallery.formatTimestamp(row.modelData.timestamp)
                                color: gallery.mutedColor
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 12
                color: gallery.panelColor
                border.color: gallery.borderColor
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 16
                    Image {
                        id: preview
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        source: gallery.selectedEntry?.thumbnailUrl || ""
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        visible: status === Image.Ready
                        sourceSize.width: 960
                        sourceSize.height: 540
                    }
                    Label {
                        Layout.fillHeight: true
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        visible: !preview.visible
                        text: gallery.selectedEntry ? qsTr("Captura indisponível")
                            : gallery.model?.reason || qsTr("Sua primeira gravação aparece aqui.")
                        color: gallery.mutedColor
                        wrapMode: Text.WordWrap
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: !!gallery.selectedEntry
                        text: [gallery.markerLabel(gallery.selectedEntry?.marker),
                            gallery.compatibilityLabel(gallery.selectedEntry?.compatibility),
                            gallery.formatPlaytime(gallery.selectedEntry?.playtimeSeconds)]
                            .filter(Boolean).join(" · ")
                        color: gallery.textColor
                        wrapMode: Text.WordWrap
                    }
                    Label {
                        Layout.fillWidth: true
                        text: String(gallery.selectedEntry?.note || "")
                        visible: text !== ""
                        textFormat: Text.PlainText
                        color: gallery.mutedColor
                        wrapMode: Text.WordWrap
                        maximumLineCount: 3
                        elide: Text.ElideRight
                    }
                    Label {
                        Layout.fillWidth: true
                        text: String(gallery.selectedEntry?.reason || "")
                        visible: text !== ""
                        textFormat: Text.PlainText
                        color: gallery.mutedColor
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }

        Loader {
            Layout.fillWidth: true
            Layout.fillHeight: true
            active: !!gallery.authoredScene && gallery.useAuthoredScene
            visible: active
            sourceComponent: SceneEsdeView {
                objectName: "saveAuthoredScene"
                viewData: gallery.authoredScene
                runtimeModel: ({save: {
                    saveGame: gallery.gameTitle,
                    saveSlot: gallery.selectedEntry ? qsTr("Checkpoint %1").arg(gallery.selectedEntry.slot) : "",
                    saveDate: gallery.selectedEntry ? gallery.formatTimestamp(gallery.selectedEntry.timestamp) : "",
                    savePlaytime: gallery.formatPlaytime(gallery.selectedEntry?.playtimeSeconds),
                    saveMarker: gallery.markerLabel(gallery.selectedEntry?.marker),
                    saveNote: String(gallery.selectedEntry?.note || ""),
                    saveThumbnail: String(gallery.selectedEntry?.thumbnailUrl || "")
                }})
                interactive: true
                mediaPlaybackEnabled: gallery.visible
                highContrast: gallery.highContrast
                reducedMotion: gallery.reducedMotion
                authoredActionNavigation: true
                sceneActions: ({
                    "checkpoint-new": gallery.canCreate,
                    "checkpoint-resume": gallery.canLoad,
                    "checkpoint-previous": gallery.orderedEntries.length > 1,
                    "checkpoint-next": gallery.orderedEntries.length > 1,
                    "checkpoint-favorite": gallery.canAnnotate,
                    "back": !gallery.busy
                })
                onSceneActionRequested: event => {
                    if (event === "checkpoint-new") gallery.createCheckpoint()
                    else if (event === "checkpoint-resume") gallery.resumeCheckpoint()
                    else if (event === "checkpoint-previous") gallery.move("left")
                    else if (event === "checkpoint-next") gallery.move("right")
                    else if (event === "checkpoint-favorite") gallery.favorite()
                    else if (event === "back") gallery.closeGallery()
                }
            }
        }

        Label {
            Layout.fillWidth: true
            visible: text !== ""
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            color: gallery.accentColor
            text: gallery.message || (gallery.model?.checkpoints && !Number.isInteger(gallery.model?.nextSlot)
                ? gallery.model?.saveAvailable
                    ? qsTr("Limite de checkpoints atingido. Os slots existentes foram preservados.")
                    : String(gallery.model?.reason || "") : "")
        }
        RowLayout {
            Layout.fillWidth: true
            visible: gallery.pageCount > 1
            Button {
                text: qsTr("Página anterior")
                enabled: gallery.pageStart > 0 && !gallery.busy
                onClicked: gallery.movePage(-1)
            }
            Label {
                text: qsTr("Página %1 de %2").arg(Math.floor(gallery.pageStart / gallery.pageSize) + 1).arg(gallery.pageCount)
                color: gallery.mutedColor
            }
            Button {
                text: qsTr("Próxima página")
                enabled: gallery.pageStart + gallery.pageSize < gallery.orderedEntries.length && !gallery.busy
                onClicked: gallery.movePage(1)
            }
        }
        ColumnLayout {
            objectName: "nativeSaveSection"
            Layout.fillWidth: true
            visible: gallery.launchMode && gallery.nativeEntries.length > 0
            spacing: 6
            Label {
                text: qsTr("Save do jogo")
                color: gallery.accentColor
                font.bold: true
            }
            Repeater {
                model: gallery.nativeEntries
                delegate: RowLayout {
                    id: nativeRow
                    required property var modelData
                    readonly property var backups: Array.from(modelData.backups || [])
                    Layout.fillWidth: true
                    spacing: 10
                    Label {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        textFormat: Text.PlainText
                        color: nativeRow.modelData.available ? gallery.textColor : gallery.mutedColor
                        text: (nativeRow.modelData.kind === "rtc" ? qsTr("Relógio do cartucho") : qsTr("Progresso salvo pelo jogo"))
                            + (nativeRow.modelData.folder ? " · " + nativeRow.modelData.folder : "")
                            + " · " + (nativeRow.modelData.available
                                ? qsTr("atualizado %1").arg(gallery.formatTimestamp(nativeRow.modelData.timestamp))
                                : qsTr("ausente; há cópia de segurança"))
                    }
                    ComboBox {
                        id: nativeBackup
                        objectName: "nativeSaveBackup"
                        visible: nativeRow.backups.length > 0
                        Layout.preferredWidth: Math.min(260, gallery.width / 3)
                        model: nativeRow.backups.map(function(row) {
                            return qsTr("Cópia de %1").arg(gallery.formatTimestamp(row.sourceTimestamp || row.timestamp))
                        })
                    }
                    Button {
                        objectName: "nativeSaveRestore"
                        visible: nativeRow.backups.length > 0
                        text: qsTr("Restaurar")
                        enabled: !gallery.busy && nativeBackup.currentIndex >= 0
                        onClicked: {
                            nativeDialog.saveKey = nativeRow.modelData.key
                            nativeDialog.backupId = nativeRow.backups[nativeBackup.currentIndex].backupId
                            nativeDialog.open()
                        }
                    }
                }
            }
            Label {
                visible: gallery.nativeSaves?.state === "error"
                text: String(gallery.nativeSaves?.reason || "")
                color: gallery.mutedColor
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Button {
                objectName: "saveNewCheckpoint"
                visible: !gallery.launchMode
                text: qsTr("Gravar")
                enabled: gallery.canCreate || (!gallery.model?.checkpoints && gallery.canWrite && !!gallery.selectedEntry)
                onClicked: gallery.createCheckpoint()
            }
            Button {
                objectName: "saveResumeCheckpoint"
                text: gallery.launchMode ? qsTr("Abrir e solicitar restauração") : qsTr("Retomar")
                enabled: gallery.canLoad
                onClicked: gallery.resumeCheckpoint()
            }
            Button {
                objectName: "saveFavoriteCheckpoint"
                visible: !gallery.launchMode
                text: gallery.selectedEntry?.favorite ? qsTr("♥ Favorito") : qsTr("♡ Favoritar")
                enabled: gallery.canAnnotate
                onClicked: gallery.favorite()
            }
            Button {
                visible: !gallery.launchMode
                text: qsTr("Marcações")
                enabled: gallery.canAnnotate
                onClicked: gallery.annotationDialog()
            }
            Button {
                visible: gallery.launchMode && !!gallery.selectedEntry?.backupRevision
                text: qsTr("Recuperar backup")
                enabled: !gallery.busy && gallery.model?.backupRecoveryAvailable === true
                    && !!gallery.selectedEntry?.checkpointId
                onClicked: {
                    recoveryDialog.identity = gallery.selectedEntry.checkpointId
                    recoveryDialog.revision = gallery.selectedEntry.backupRevision
                    recoveryDialog.open()
                }
            }
            Item { Layout.fillWidth: true }
            Label { visible: gallery.width > 620; text: qsTr("↑↓ Navegar · Enter Confirmar · Esc Voltar"); color: gallery.mutedColor }
        }
    }

    Dialog {
        id: recoveryDialog
        parent: gallery
        anchors.centerIn: parent
        modal: true
        width: Math.min(gallery.width - 36, 460)
        title: qsTr("Recuperar backup")
        standardButtons: Dialog.Yes | Dialog.Cancel
        property string identity: ""
        property string revision: ""
        Label {
            text: qsTr("Copiar este backup para um slot livre? Os checkpoints existentes serão preservados.")
            wrapMode: Text.WordWrap
        }
        onAccepted: gallery.backupRecoveryRequested(identity, revision)
        onClosed: gallery.forceActiveFocus()
    }

    Dialog {
        id: nativeDialog
        parent: gallery
        anchors.centerIn: parent
        modal: true
        width: Math.min(gallery.width - 36, 460)
        title: qsTr("Restaurar save do jogo")
        standardButtons: Dialog.Yes | Dialog.Cancel
        property string saveKey: ""
        property string backupId: ""
        Label {
            text: qsTr("Substituir o save atual por esta cópia? O save atual é guardado antes e pode ser restaurado depois.")
            wrapMode: Text.WordWrap
        }
        onAccepted: gallery.nativeRestoreRequested(saveKey, backupId)
        onClosed: gallery.forceActiveFocus()
    }

    Dialog {
        id: editor
        property string identity: ""
        modal: true
        anchors.centerIn: parent
        width: Math.min(gallery.width - 36, 460)
        title: qsTr("Marcação e nota")
        standardButtons: Dialog.Save | Dialog.Cancel
        onAccepted: gallery.annotationRequested(identity, {marker: marker.values[marker.currentIndex], note: note.text})
        onClosed: gallery.forceActiveFocus()
        contentItem: ColumnLayout {
            ComboBox {
                id: marker
                readonly property var values: ["", "boss", "final", "challenge", "discovery", "checkpoint", "practice"]
                model: values.map(value => gallery.markerLabel(value) || qsTr("Sem marcação"))
                Layout.fillWidth: true
            }
            TextField {
                id: note
                Layout.fillWidth: true
                maximumLength: 500
                placeholderText: qsTr("Nota pessoal")
                Accessible.name: qsTr("Nota pessoal")
            }
        }
    }

    Keys.onEscapePressed: closeGallery()
    Keys.onLeftPressed: move("left")
    Keys.onRightPressed: move("right")
    Keys.onUpPressed: move("up")
    Keys.onDownPressed: move("down")
    Keys.onReturnPressed: activateFocused()
    Keys.onEnterPressed: activateFocused()
    Keys.onSpacePressed: activateFocused()
    Keys.onPressed: event => {
        if (event.key === Qt.Key_F2) event.accepted = createCheckpoint()
        else if (event.key === Qt.Key_F && canAnnotate) {
            favorite()
            event.accepted = true
        }
    }
}
