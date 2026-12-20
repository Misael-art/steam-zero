// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: root
    required property var request
    property var favorites: []
    property bool canOpenPage: false
    property bool pending: false
    property string message: ""
    property var openingAttempt: null
    property bool openingReady: false
    property int openingPollSerial: -1
    readonly property string openingLabel: favorites.find(row => row.id === openingAttempt?.id)?.label || ""
    property int serial: 0

    title: qsTr("Favoritos do Roblox")
    modal: true
    standardButtons: Dialog.Close
    onOpened: send()
    onClosed: {
        ++serial
        pending = false
        message = ""
        openingAttempt = null
        openingReady = false
        link.text = ""
    }

    Timer {
        interval: 2000
        repeat: true
        running: root.opened && !!root.openingAttempt
        onTriggered: root.refreshOpening()
    }

    function setDirectOpening(id, confirmed) {
        if (favorites.some(row => row.id === id && row.opensDirectly !== confirmed))
            favorites = favorites.map(row => row.id === id
                ? Object.assign({}, row, {"opensDirectly": confirmed}) : row)
    }

    function send(payload) {
        if (pending)
            return
        const current = ++serial
        pending = true
        message = ""
        request(payload ? "POST" : "GET", "/roblox", payload || null, function(status, text) {
            if (current !== serial || !opened)
                return
            pending = false
            let result
            try { result = JSON.parse(text) } catch (error) { result = null }
            if (status !== 200 || !result) {
                message = result?.error || qsTr("A ponte local não confirmou o pedido.")
                if (status === 409 && (payload?.action === "record-opening" || payload?.action === "client")) {
                    openingAttempt = null
                    openingReady = false
                    setDirectOpening(payload.id, false)
                }
                return
            }
            if (result.status === "requested") {
                const delivered = result.route === "client"
                if (Array.isArray(result.favorites)) {
                    favorites = result.favorites
                    canOpenPage = result.canOpenPage === true
                }
                openingAttempt = delivered && result.attemptId
                    ? {"id": payload.id, "attemptId": result.attemptId} : null
                openingReady = !!openingAttempt && result.openingReady === true
                if (payload?.action === "client")
                    setDirectOpening(payload.id, delivered && result.opensDirectly === true)
                message = openingAttempt ? ""
                    : delivered ? qsTr("Link enviado ao cliente. Confira se a experiência abriu.")
                    : payload?.action === "client" ? qsTr("O cliente não abriu. Link enviado ao navegador.")
                    : qsTr("Link enviado ao navegador.")
                return
            }
            favorites = result.favorites || []
            canOpenPage = result.canOpenPage === true
            openingAttempt = result.pendingOpening || null
            openingReady = !!openingAttempt && result.openingReady === true
            if (payload?.action === "record-opening")
                message = payload.opened ? qsTr("Abertura direta confirmada para este favorito.")
                    : qsTr("Use Abrir página para este favorito.")
            if (payload?.action === "save")
                link.text = ""
            if (!payload)
                link.forceActiveFocus(Qt.OtherFocusReason)
        })
    }

    function refreshOpening() {
        if (!opened || !openingAttempt || pending || openingPollSerial === serial)
            return
        const current = serial
        const attemptId = openingAttempt.attemptId
        openingPollSerial = current
        request("GET", "/roblox", null, function(status, text) {
            if (openingPollSerial === current)
                openingPollSerial = -1
            if (current !== serial || !opened || openingAttempt?.attemptId !== attemptId || status !== 200)
                return
            let result
            try { result = JSON.parse(text) } catch (error) { return }
            if (result?.pendingOpening?.attemptId === attemptId) {
                openingReady = result.openingReady === true
                return
            }
            openingAttempt = null
            openingReady = false
            favorites = result?.favorites || favorites
            canOpenPage = result?.canOpenPage === true
            message = qsTr("A tentativa mudou. Abra o favorito e confira novamente.")
        })
    }

    function recordOpening(opened) {
        if (openingAttempt && (!opened || openingReady))
            send(Object.assign({"action": "record-opening", "opened": opened}, openingAttempt))
    }

    contentItem: ColumnLayout {
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            TextField {
                id: link
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                Accessible.name: qsTr("Link público da experiência")
                placeholderText: qsTr("Link público da experiência")
                maximumLength: 1024
                onAccepted: if (save.enabled) save.clicked()
            }
            Button {
                id: save
                text: qsTr("Salvar favorito")
                enabled: link.text.trim() !== "" && !root.pending
                Layout.minimumHeight: 48
                onClicked: root.send({"action": "save", "url": link.text.trim()})
            }
        }
        Label {
            visible: text !== ""
            text: root.pending ? qsTr("Consultando favoritos…") : root.message
            wrapMode: Text.Wrap
            Layout.fillWidth: true
        }
        ColumnLayout {
            visible: Boolean(root.openingLabel)
            Layout.fillWidth: true
            Label {
                objectName: "roblox-opening-question"
                text: root.openingReady ? qsTr("%1 abriu sem passar pelo seletor?").arg(root.openingLabel)
                    : qsTr("Aguardando a sessão do cliente para confirmar a abertura de %1.").arg(root.openingLabel)
                wrapMode: Text.Wrap
                Layout.fillWidth: true
            }
            RowLayout {
                Button {
                    objectName: "roblox-confirm-direct"
                    text: qsTr("Abriu direto")
                    enabled: !root.pending && root.openingReady
                    onClicked: root.recordOpening(true)
                }
                Button {
                    objectName: "roblox-deny-direct"
                    text: qsTr("Não abriu direto")
                    enabled: !root.pending
                    onClicked: root.recordOpening(false)
                }
            }
        }
        ScrollView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            clip: true
            ColumnLayout {
                width: parent.width
                Repeater {
                    model: root.favorites
                    delegate: RowLayout {
                        id: favorite
                        required property var modelData
                        Layout.fillWidth: true
                        Label {
                            text: favorite.modelData.label
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                        }
                        Button {
                            objectName: "roblox-open-page"
                            text: qsTr("Abrir página")
                            Layout.minimumHeight: 48
                            enabled: root.canOpenPage && !root.pending
                            onClicked: root.send({"action": "page", "id": favorite.modelData.id})
                        }
                        Button {
                            objectName: "roblox-open-client"
                            text: favorite.modelData.opensDirectly ? qsTr("Abre direto") : qsTr("Tentar no cliente")
                            visible: favorite.modelData.canOpenClient
                            enabled: !root.pending
                            Layout.minimumHeight: 48
                            onClicked: root.send({"action": "client", "id": favorite.modelData.id})
                        }
                        Button {
                            text: qsTr("Remover")
                            Accessible.name: qsTr("Remover %1").arg(favorite.modelData.label)
                            enabled: !root.pending
                            Layout.minimumHeight: 48
                            onClicked: root.send({"action": "remove", "id": favorite.modelData.id})
                        }
                    }
                }
            }
        }
    }
}
