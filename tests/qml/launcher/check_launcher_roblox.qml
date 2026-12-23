// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import "../../../src/steamzero/ui/qml/launcher"

Window {
    id: root
    width: 800
    height: 600
    visible: true
    property var requested: null
    property bool installed: false
    property bool clientAccepted: false
    property bool opensDirectly: false
    property bool rejectConfirmation: false
    property var pendingOpening: null
    property bool openingReady: false
    property int phase: 0

    function favoritesView() {
        return {"canOpenPage": true, "pendingOpening": pendingOpening, "openingReady": openingReady, "favorites": [{
            "id": "port:roblox-place-4321", "label": "Experiência 4321",
            "canOpenClient": installed, "opensDirectly": opensDirectly
        }]}
    }

    LauncherRoblox {
        id: dialog
        anchors.centerIn: parent
        width: 700
        height: 500
        request: function(method, path, payload, callback) {
            if (method === "GET" && path === "/roblox") {
                callback(200, JSON.stringify(root.favoritesView()))
            } else {
                root.requested = payload
                if (payload.action === "record-opening") {
                    root.pendingOpening = null
                    if (root.rejectConfirmation) {
                        callback(409, '{"error":"A tentativa mudou."}')
                        return
                    }
                    root.opensDirectly = payload.opened
                    callback(200, JSON.stringify(root.favoritesView()))
                } else if (payload.action === "client" && root.clientAccepted) {
                    root.pendingOpening = {"id": payload.id, "attemptId": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}
                    callback(200, JSON.stringify({"status": "requested", "route": "client",
                        "attemptId": root.pendingOpening.attemptId, "openingReady": root.openingReady,
                        "opensDirectly": root.opensDirectly}))
                } else {
                    root.pendingOpening = null
                    const page = {"status": "requested", "route": "page"}
                    callback(200, JSON.stringify(payload.action === "client"
                        ? Object.assign(page, root.favoritesView()) : page))
                }
            }
        }
    }

    function findItem(item, name) {
        if (item.objectName === name)
            return item
        for (let i = 0; i < item.children.length; ++i) {
            const child = findItem(item.children[i], name)
            if (child)
                return child
        }
        return null
    }

    Component.onCompleted: dialog.open()
    Timer {
        interval: 160
        running: true
        repeat: true
        onTriggered: {
            if (root.phase === 1) {
                root.phase = 2
                dialog.open()
                return
            }
            if (!dialog.opened)
                return
            if (root.phase === 2) {
                const confirm = root.findItem(dialog.contentItem, "roblox-confirm-direct")
                if (!confirm?.visible || confirm.enabled || dialog.openingAttempt?.id !== "port:roblox-place-4321") {
                    Qt.exit(14)
                    return
                }
                root.openingReady = true
                root.phase = 3
                return
            }
            if (root.phase === 3) {
                if (!dialog.openingReady)
                    return
                root.confirmAfterReopening()
                return
            }
            const page = root.findItem(dialog.contentItem, "roblox-open-page")
            const client = root.findItem(dialog.contentItem, "roblox-open-client")
            if (!page || !page.visible || !page.enabled || !client || client.visible) {
                Qt.exit(1)
                return
            }
            page.clicked()
            if (root.requested?.action !== "page" || root.requested?.id !== "port:roblox-place-4321") {
                Qt.exit(2)
                return
            }
            root.installed = true
            dialog.send()
            const retryClient = root.findItem(dialog.contentItem, "roblox-open-client")
            if (!retryClient?.visible) {
                Qt.exit(3)
                return
            }
            root.installed = false
            retryClient.clicked()
            if (root.requested?.action !== "client"
                    || dialog.message !== "O cliente não abriu. Link enviado ao navegador."
                    || root.findItem(dialog.contentItem, "roblox-open-client")?.visible
                    || !root.findItem(dialog.contentItem, "roblox-open-page")?.enabled) {
                Qt.exit(4)
                return
            }
            root.installed = true
            root.clientAccepted = true
            dialog.send()
            root.findItem(dialog.contentItem, "roblox-open-client").clicked()
            if (root.findItem(dialog.contentItem, "roblox-opening-question")?.text
                    !== "Aguardando a sessão do cliente para confirmar a abertura de Experiência 4321.") {
                Qt.exit(5)
                return
            }
            const fallback = root.findItem(dialog.contentItem, "roblox-open-page")
            if (!fallback?.enabled
                    || root.findItem(dialog.contentItem, "roblox-open-client")?.text !== "Tentar no cliente") {
                Qt.exit(6)
                return
            }
            root.phase = 1
            dialog.close()
        }
    }

    function confirmAfterReopening() {
        const confirm = root.findItem(dialog.contentItem, "roblox-confirm-direct")
        if (!confirm?.visible || !confirm.enabled || root.requested?.action !== "client"
                || dialog.openingAttempt?.id !== "port:roblox-place-4321"
                || root.findItem(dialog.contentItem, "roblox-opening-question")?.text
                    !== "Experiência 4321 abriu sem passar pelo seletor?") {
            Qt.exit(7)
            return
        }
        root.openingReady = false
        dialog.refreshOpening()
        confirm.clicked()
        if (confirm.enabled || root.requested?.action !== "client") {
            Qt.exit(15)
            return
        }
        root.openingReady = true
        dialog.refreshOpening()
        confirm.clicked()
        if (root.requested?.action !== "record-opening" || root.requested?.opened !== true
                || root.requested?.attemptId !== "01ARZ3NDEKTSV4RRFFQ69G5FAV") {
            Qt.exit(8)
            return
        }
        const direct = root.findItem(dialog.contentItem, "roblox-open-client")
        if (direct?.text !== "Abre direto") {
            Qt.exit(9)
            return
        }
        root.opensDirectly = false
        direct.clicked()
        if (root.findItem(dialog.contentItem, "roblox-open-client")?.text !== "Tentar no cliente") {
            Qt.exit(12)
            return
        }
        root.findItem(dialog.contentItem, "roblox-confirm-direct").clicked()
        root.findItem(dialog.contentItem, "roblox-open-client").clicked()
        root.rejectConfirmation = true
        root.findItem(dialog.contentItem, "roblox-confirm-direct").clicked()
        if (dialog.openingAttempt || dialog.message !== "A tentativa mudou."
                || root.findItem(dialog.contentItem, "roblox-open-client")?.text !== "Tentar no cliente") {
            Qt.exit(13)
            return
        }
        root.rejectConfirmation = false
        root.findItem(dialog.contentItem, "roblox-open-client").clicked()
        root.findItem(dialog.contentItem, "roblox-deny-direct").clicked()
        if (root.findItem(dialog.contentItem, "roblox-open-client")?.text !== "Tentar no cliente") {
            Qt.exit(10)
            return
        }
        root.findItem(dialog.contentItem, "roblox-open-page").clicked()
        Qt.exit(root.requested?.action === "page" ? 0 : 11)
    }
}
