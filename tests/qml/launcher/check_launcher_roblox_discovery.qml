// SPDX-License-Identifier: GPL-3.0-or-later
//
// The Roblox dialog opens on public lists and is operated by keys only: the
// arrows move between lists and experiences, Enter plays, F saves.
import QtQuick
import "../../../src/steamzero/ui/qml/launcher"

Window {
    id: root
    width: 800
    height: 600
    visible: true
    property var requests: []
    property bool saved: false

    function item(place, name, favorite) {
        return {"id": "port:roblox-place-" + place, "label": name, "players": 12000,
            "rating": 91, "iconUrl": "", "favorite": favorite, "canOpenClient": true}
    }
    function view() {
        return {"canOpenPage": true, "favorites": root.saved
                ? [{"id": "port:roblox-place-2", "label": "Rated", "canOpenClient": true}] : [],
            "discovery": {"state": "ready", "shelves": [
                {"id": "top-playing-now", "title": "Mais jogados agora",
                 "items": [root.item(1, "Played", false), root.item(2, "Rated", root.saved)]},
                {"id": "top-rated", "title": "Mais bem avaliados", "items": [root.item(3, "Best", false)]}
            ]}}
    }

    LauncherRoblox {
        id: dialog
        anchors.centerIn: parent
        width: 700
        height: 560
        request: function(method, path, payload, callback) {
            if (method === "POST") {
                root.requests.push(payload)
                if (payload.action === "favorite") {
                    root.saved = true
                    callback(200, JSON.stringify(root.view()))
                } else {
                    callback(200, JSON.stringify({"status": "requested", "route": "page"}))
                }
                return
            }
            callback(200, JSON.stringify(root.view()))
        }
    }

    function find(item, name) {
        if (item.objectName === name)
            return item
        for (let i = 0; i < item.children.length; ++i) {
            const child = find(item.children[i], name)
            if (child)
                return child
        }
        return null
    }

    function fail(code, message) {
        console.error("FAIL " + code + ": " + message)
        Qt.exit(code)
    }

    Component.onCompleted: dialog.open()
    Timer {
        interval: 300
        running: true
        onTriggered: {
            const shelves = root.find(dialog.contentItem, "robloxShelves")
            if (!shelves || !shelves.visible || shelves.count !== 2)
                return root.fail(2, "as listas precisam aparecer ao abrir")
            if (!shelves.activeFocus)
                return root.fail(3, "a primeira lista precisa receber o foco")
            shelves.Keys.rightPressed({"accepted": false})
            const first = shelves.currentItem
            if (first.selected.id !== "port:roblox-place-2")
                return root.fail(4, "→ precisa escolher o próximo jogo da lista")
            dialog.favoriteSelected()
            if (root.requests.length !== 1 || root.requests[0].action !== "favorite"
                    || root.requests[0].id !== "port:roblox-place-2")
                return root.fail(5, "F precisa favoritar o jogo selecionado")
            if (dialog.favorites.length !== 1 || dialog.favorites[0].label !== "Rated")
                return root.fail(6, "o favorito precisa aparecer com o nome público")
            shelves.Keys.downPressed({"accepted": false})
            if (dialog.shelfIndex !== 1)
                return root.fail(7, "↓ precisa ir para a próxima lista")
            shelves.Keys.returnPressed(null)
            const play = root.requests[root.requests.length - 1]
            if (play.action !== "client" || play.id !== "port:roblox-place-3")
                return root.fail(8, "Enter precisa abrir o jogo no cliente")
            Qt.exit(0)
        }
    }
}
