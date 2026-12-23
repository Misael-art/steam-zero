// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: root
    required property var request
    property var favorites: []
    // Public lists ready for browsing: played now, top rated, popular, with friends.
    property var discovery: ({"state": "unavailable", "shelves": []})
    readonly property var shelves: Array.from(discovery?.shelves || [])
    property int shelfIndex: 0
    property bool canOpenPage: false
    property bool pending: false
    property string message: ""
    property var openingAttempt: null
    property bool openingReady: false
    property int openingPollSerial: -1
    readonly property string openingLabel: favorites.find(row => row.id === openingAttempt?.id)?.label
        || shelves.flatMap(shelf => shelf.items || []).find(row => row.id === openingAttempt?.id)?.label || ""
    property int serial: 0

    title: qsTr("Roblox")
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
    // The lists load in the background the first time; ask again until they arrive.
    Timer {
        interval: 3000
        repeat: true
        running: root.opened && !root.pending && !root.openingAttempt
            && (root.discovery?.state === "loading" || root.discovery?.refreshing === true)
        onTriggered: root.send()
    }

    function favoriteSelected() { shelfList.currentItem?.favorite() }
    function playSelected() { shelfList.currentItem?.play() }

    function formatPlayers(count) {
        const value = Number(count || 0)
        return value >= 1000000 ? qsTr("%1 mi jogando").arg((value / 1000000).toFixed(1))
            : value >= 1000 ? qsTr("%1 mil jogando").arg(Math.round(value / 1000))
            : qsTr("%1 jogando").arg(value)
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
            if (result.discovery)
                discovery = result.discovery
            openingAttempt = result.pendingOpening || null
            openingReady = !!openingAttempt && result.openingReady === true
            if (payload?.action === "record-opening")
                message = payload.opened ? qsTr("Abertura direta confirmada para este favorito.")
                    : qsTr("Use Abrir página para este favorito.")
            if (payload?.action === "save")
                link.text = ""
            if (!payload && !shelfList.activeFocus)
                (root.shelves.length > 0 ? shelfList : link).forceActiveFocus(Qt.OtherFocusReason)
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
        Label {
            objectName: "robloxDiscoveryState"
            visible: text !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: root.discovery?.state === "loading" ? qsTr("Buscando os jogos mais jogados e mais bem avaliados…")
                : String(root.discovery?.reason || "")
        }
        ListView {
            id: shelfList
            objectName: "robloxShelves"
            visible: root.shelves.length > 0
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(root.height * 0.55, 380)
            clip: true
            focus: visible
            model: root.shelves
            currentIndex: root.shelfIndex
            spacing: 10
            keyNavigationEnabled: false
            Keys.onUpPressed: if (root.shelfIndex > 0) { --root.shelfIndex; positionViewAtIndex(root.shelfIndex, ListView.Contain) }
            Keys.onDownPressed: {
                if (root.shelfIndex < root.shelves.length - 1) { ++root.shelfIndex; positionViewAtIndex(root.shelfIndex, ListView.Contain) }
                else favoritesView.forceActiveFocus(Qt.TabFocusReason)
            }
            Keys.onLeftPressed: currentItem?.move(-1)
            Keys.onRightPressed: currentItem?.move(1)
            Keys.onReturnPressed: root.playSelected()
            Keys.onEnterPressed: root.playSelected()
            Keys.onPressed: function(event) {
                // The top face button maps to F: save the selected experience.
                if (event.key === Qt.Key_F) { root.favoriteSelected(); event.accepted = true }
            }
            delegate: Column {
                id: shelf
                required property var modelData
                required property int index
                width: ListView.view.width
                spacing: 4
                property int itemIndex: 0
                readonly property var items: Array.from(modelData.items || [])
                readonly property var selected: items[itemIndex] || null
                function move(delta) {
                    itemIndex = Math.max(0, Math.min(items.length - 1, itemIndex + delta))
                    row.positionViewAtIndex(itemIndex, ListView.Contain)
                }
                function play() {
                    if (!selected || root.pending) return
                    root.send({"action": selected.canOpenClient ? "client" : "page", "id": selected.id})
                }
                function favorite() {
                    if (selected && !selected.favorite && !root.pending)
                        root.send({"action": "favorite", "id": selected.id})
                }
                Label {
                    text: shelf.modelData.title
                    font.bold: true
                    color: shelf.index === root.shelfIndex && shelfList.activeFocus ? "#55d8ff" : palette.windowText
                }
                ListView {
                    id: row
                    width: parent.width
                    height: 150
                    orientation: ListView.Horizontal
                    spacing: 8
                    clip: true
                    interactive: true
                    model: shelf.items
                    delegate: Rectangle {
                        id: card
                        required property var modelData
                        required property int index
                        readonly property bool current: shelf.index === root.shelfIndex && index === shelf.itemIndex
                        width: 128
                        height: 146
                        radius: 8
                        color: current && shelfList.activeFocus ? "#173148" : "#10202e"
                        border.color: current ? "#55d8ff" : "#2c3e50"
                        border.width: current ? 3 : 1
                        Accessible.role: Accessible.Button
                        Accessible.name: qsTr("%1, %2%3").arg(modelData.label).arg(root.formatPlayers(modelData.players))
                            .arg(modelData.rating !== null && modelData.rating !== undefined ? qsTr(", %1% de aprovação").arg(modelData.rating) : "")
                        Image {
                            id: icon
                            x: 24; y: 6
                            width: 80; height: 80
                            source: card.modelData.iconUrl || ""
                            asynchronous: true
                            fillMode: Image.PreserveAspectCrop
                        }
                        Label {
                            anchors.top: icon.bottom
                            anchors.topMargin: 4
                            width: parent.width - 8
                            x: 4
                            text: (card.modelData.favorite ? "♥ " : "") + card.modelData.label
                            elide: Text.ElideRight
                            horizontalAlignment: Text.AlignHCenter
                            font.pixelSize: 12
                        }
                        Label {
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: 6
                            width: parent.width
                            horizontalAlignment: Text.AlignHCenter
                            font.pixelSize: 11
                            opacity: 0.8
                            text: card.modelData.rating !== null && card.modelData.rating !== undefined
                                ? qsTr("👍 %1% · %2").arg(card.modelData.rating).arg(root.formatPlayers(card.modelData.players))
                                : root.formatPlayers(card.modelData.players)
                        }
                        TapHandler {
                            onTapped: {
                                root.shelfIndex = shelf.index
                                shelf.itemIndex = card.index
                                shelfList.forceActiveFocus(Qt.MouseFocusReason)
                            }
                            onDoubleTapped: shelf.play()
                        }
                    }
                }
            }
        }
        Label {
            visible: shelfList.visible
            Layout.fillWidth: true
            opacity: 0.8
            text: qsTr("↑↓ Lista · ←→ Jogo · Enter Jogar · F Favoritar · Esc Fechar")
        }
        Label {
            text: root.favorites.length > 0 ? qsTr("Seus favoritos") : qsTr("Seus favoritos aparecem aqui. Use F numa lista ou cole um link.")
            font.bold: root.favorites.length > 0
            Layout.fillWidth: true
            wrapMode: Text.Wrap
        }
        ScrollView {
            id: favoritesView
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
