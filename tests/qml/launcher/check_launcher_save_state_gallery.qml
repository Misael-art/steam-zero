// SPDX-License-Identifier: GPL-3.0-or-later
//
// Prova o foco, fallback e dispatch semântico da galeria; nenhum emulador é
// controlado pelo QML.
import QtQuick
import "../../../src/steamzero/ui/qml/launcher"

Item {
    id: harness
    width: 1280
    height: 800

    property int failures: 0
    property int checks: 0
    property var requested: []
    property var annotations: []
    property bool closed: false
    property var overlayActionRequests: []
    property var overlaySaveRequests: []
    property var nativeRestores: []

    function findNamed(root, name) {
        if (!root) return null
        if (root.objectName === name) return root
        const children = root.children || []
        for (let i = 0; i < children.length; ++i) {
            const found = findNamed(children[i], name)
            if (found) return found
        }
        return null
    }

    function check(condition, message) {
        checks += 1
        if (!condition) {
            failures += 1
            console.error("FAIL #" + checks + ": " + message)
        }
    }

    readonly property var readyModel: ({
        "schemaVersion": 1,
        "state": "ready",
        "available": true,
        "saveAvailable": true,
        "loadAvailable": true,
        "reason": "",
        "entries": [
            {"slot": 1, "timestamp": "2026-09-13T20:00:00Z",
             "playtimeSeconds": 600, "thumbnailUrl": "asset://save/1.png",
             "thumbnailFallback": false, "compatibility": "native",
             "available": true, "backupAvailable": true, "reason": ""},
            {"slot": 2, "timestamp": "2026-09-13T20:10:00Z",
             "playtimeSeconds": 900, "thumbnailUrl": "",
             "thumbnailFallback": true, "compatibility": "unknown",
             "available": true, "backupAvailable": false, "reason": ""}
        ]
    })

    // D-20: read model de uma sessão cujo adapter não oferece save-state (nenhum
    // save existente): a galeria não abre e não há slot escolhível na tela.
    readonly property var noSaveOverlayModel: ({
        "sessionId": "session-1",
        "gameId": "castlevania",
        "state": "running",
        "visible": true,
        "focusedAction": "saveState",
        "actions": [
            {"id": "saveState", "label": "Salvar estado", "enabled": true, "reason": ""},
            {"id": "loadState", "label": "Carregar estado", "enabled": true, "reason": ""}
        ],
        "saveStates": {"state": "unavailable", "available": false, "saveAvailable": false,
                       "loadAvailable": false, "reason": "O adapter não oferece save-state.",
                       "entries": []},
        "criticalError": null,
        "diagnostic": null
    })

    LauncherSaveStateGallery {
        id: gallery
        anchors.fill: parent
        onSlotRequested: function(actionId, slot, checkpointId) {
            harness.requested.push({"actionId": actionId, "slot": slot, "checkpointId": checkpointId})
        }
        onCloseRequested: harness.closed = true
        onAnnotationRequested: (identity, changes) => harness.annotations.push({identity, changes})
        onNativeRestoreRequested: (key, backup) => harness.nativeRestores.push({key, backup})
    }

    LauncherSessionOverlay {
        id: sessionOverlay
        anchors.fill: parent
        gameTitle: "Castlevania Legends"
        onActionRequested: function(actionId) {
            harness.overlayActionRequests.push(actionId)
        }
        onSaveStateRequested: function(actionId, slot) {
            harness.overlaySaveRequests.push({"actionId": actionId, "slot": slot})
        }
    }

    Timer {
        interval: 100
        running: true
        repeat: false
        onTriggered: {
            gallery.setModel({"checkpoints": true, "saveAvailable": false, "loadAvailable": true,
                "entries": [{"slot": 2, "checkpointId": "checkpoint-2", "available": true}]})
            gallery.openGallery("launchCheckpoint")
            harness.check(gallery.canLoad && !gallery.canWrite && !gallery.canAnnotate,
                "a galeria anterior ao lançamento deve permitir apenas restauração")
            harness.check(gallery.activateFocused() && harness.requested[0].actionId === "launchCheckpoint"
                && harness.requested[0].checkpointId === "checkpoint-2",
                "a restauração deve publicar a identidade selecionada")
            harness.requested = []
            gallery.setModel(harness.readyModel)
            gallery.openGallery("loadState")
            // O carimbo ISO não pode chegar cru ao jogador.
            const stamp = gallery.formatTimestamp("2026-09-17T23:31:11.913622+00:00")
            harness.check(/^\d{2}\/\d{2}\/2026 \d{2}:\d{2}$/.test(stamp),
                          "o carimbo precisa ser formatado como data e hora: " + stamp)
            harness.check(gallery.formatTimestamp("") === "Data indisponível"
                          && gallery.formatTimestamp("ontem") === "Data indisponível",
                          "carimbo ausente ou inválido precisa ser dito, não inventado")
            harness.check(gallery.formatPlaytime(25) === "Sessão · 25 s"
                          && gallery.formatPlaytime(125) === "Sessão · 2 min"
                          && gallery.formatPlaytime(undefined) === "",
                          "o tempo da sessão deve ser legível e omitir valores ausentes")
            harness.check(gallery.compatibilityLabel("native") === "formato nativo"
                          && gallery.compatibilityLabel("") === "compatibilidade desconhecida",
                          "a compatibilidade precisa de rótulo legível")
            harness.check(gallery.visible, "a galeria disponível precisa abrir")
            harness.check(gallery.entries.length === 2, "a galeria precisa renderizar os slots")
            harness.check(gallery.selectedEntry.slot === 1, "o primeiro slot precisa receber foco")
            harness.check(gallery.activateFocused(), "slot compatível precisa aceitar seleção")
            harness.check(harness.requested.length === 1
                          && harness.requested[0].actionId === "loadState"
                          && harness.requested[0].slot === 1,
                          "a seleção precisa publicar actionId e slot")
            harness.check(gallery.move("right"), "a navegação horizontal precisa mover o foco")
            harness.check(gallery.selectedEntry.slot === 2, "o segundo slot precisa receber foco")
            gallery.mode = "saveState"
            harness.check(gallery.activateFocused(), "save-state deve aceitar um slot vazio")
            harness.check(harness.requested[1].actionId === "saveState"
                          && harness.requested[1].slot === 2,
                          "salvar deve preservar o slot selecionado")
            gallery.setModel({"state": "unavailable", "available": false,
                              "saveAvailable": false, "loadAvailable": false,
                              "reason": "O adapter não oferece save-state.", "entries": []})
            harness.check(gallery.entries.length === 0, "fallback sem mídia não pode inventar slots")
            harness.check(gallery.closeGallery(), "fechar a galeria deve ser acionável")
            harness.check(harness.closed, "fechar deve avisar o overlay")

            const recent = Object.assign({}, harness.readyModel.entries[1], {checkpointId: "recent", favorite: false})
            const favorite = Object.assign({}, harness.readyModel.entries[0], {checkpointId: "favorite", favorite: true,
                marker: "boss", note: "Antes do chefe"})
            gallery.setModel(Object.assign({}, harness.readyModel, {nextSlot: 3, checkpoints: true,
                annotationsEditable: true, entries: [recent, favorite]}))
            gallery.openGallery("loadState")
            harness.check(gallery.selectedEntry.checkpointId === "favorite", "favorito abre primeiro")
            gallery.favorite()
            harness.check(harness.annotations[0].identity === "favorite"
                && harness.annotations[0].changes.favorite === false, "favorito usa a identidade publicada")
            gallery.createCheckpoint()
            harness.check(harness.requested[2].actionId === "newCheckpoint"
                && harness.requested[2].slot === -1, "a UI deixa o adapter escolher o novo slot")
            gallery.resumeCheckpoint()
            harness.check(harness.requested[3].actionId === "resumeCheckpoint"
                && harness.requested[3].slot === 1, "retomar solicita a cópia de segurança")
            gallery.setModel(Object.assign({}, gallery.model, {nextSlot: null}))
            harness.check(!gallery.canCreate && !gallery.canLoad, "lotado não sobrescreve saves")
            gallery.closeGallery()

            gallery.theme = {sceneSurfaces: {slots: {saveStates: {component: "saves"}},
                components: {saves: {maxItems: 2}}}}
            gallery.setModel({checkpoints: true, loadAvailable: true, entries: [
                {slot: 0, checkpointId: "0", timestamp: "5", available: true},
                {slot: 1, checkpointId: "1", timestamp: "4", available: true},
                {slot: 2, checkpointId: "2", timestamp: "3", available: true},
                {slot: 3, checkpointId: "3", timestamp: "2", available: true},
                {slot: 4, checkpointId: "4", timestamp: "1", available: true}]})
            gallery.openGallery("launchCheckpoint")
            harness.check(gallery.pageCount === 3 && gallery.visibleEntries.length === 2,
                "limite visual deve criar páginas")
            gallery.move("right")
            gallery.move("right")
            harness.check(gallery.selectedEntry.slot === 2 && gallery.pageStart === 2,
                "navegação deve atravessar a página sem perder a seleção")
            harness.check(gallery.movePage(1) && gallery.selectedEntry.slot === 4
                && gallery.visibleEntries.length === 1, "última página deve estar acessível")
            harness.check(gallery.move("right") && gallery.selectedEntry.slot === 0,
                "navegação deve usar a ordem completa após a última página")
            gallery.setModel(Object.assign({}, gallery.model, {entries: gallery.model.entries.slice().reverse()}))
            harness.check(gallery.selectedEntry.checkpointId === "0", "atualizar deve preservar o foco por identidade")
            gallery.closeGallery()
            gallery.theme = null

            // The game's own save is listed apart from checkpoints, before launch only.
            gallery.nativeSaves = {state: "ready", entries: [
                {key: "k".repeat(64), kind: "sram", folder: "Mesen", available: true,
                 timestamp: "2026-12-22T10:00:00Z", sizeBytes: 8192,
                 backups: [{backupId: "b".repeat(64), timestamp: "2026-12-22T10:01:00Z",
                            sourceTimestamp: "2026-12-22T09:00:00Z", sizeBytes: 8192,
                            reason: "before-launch"}]}]}
            gallery.openGallery("launchCheckpoint")
            const section = harness.findNamed(gallery, "nativeSaveSection")
            const restore = harness.findNamed(gallery, "nativeSaveRestore")
            harness.check(section && section.visible, "save do jogo deve aparecer antes de lançar")
            harness.check(restore && restore.visible && restore.enabled,
                "backup do save do jogo deve ser restaurável")
            restore.clicked()
            harness.check(harness.nativeRestores.length === 0,
                "restaurar exige confirmação antes do pedido")
            gallery.closeGallery()
            gallery.openGallery("loadState")
            harness.check(!section.visible, "a galeria da partida não oferece restaurar o save do jogo")
            gallery.closeGallery()
            gallery.nativeSaves = null

            // D-20: sem galeria, o toque em Salvar estado ainda precisa chegar ao
            // adapter com um slot inteiro — nunca pelo despacho sem slot, que o
            // adapter recusa e transforma o toque do jogador em uma recusa.
            sessionOverlay.openOverlay(harness.noSaveOverlayModel)
            harness.check(!sessionOverlay.saveGalleryOpen,
                          "sem save disponível a galeria não pode abrir")
            harness.check(sessionOverlay.focusAction("saveState"),
                          "saveState habilitado precisa receber foco mesmo sem galeria")
            harness.check(sessionOverlay.activateFocused() === true,
                          "saveState habilitado precisa despachar mesmo sem galeria")
            harness.check(harness.overlayActionRequests.length === 0,
                          "saveState sem galeria não pode usar o despacho sem slot (D-20)")
            harness.check(harness.overlaySaveRequests.length === 1
                          && harness.overlaySaveRequests[0].actionId === "saveState"
                          && harness.overlaySaveRequests[0].slot === 0
                          && Number.isInteger(harness.overlaySaveRequests[0].slot),
                          "saveState sem galeria deve despachar saveStateRequested com o slot livre padrão 0")

            // loadState sem save existente não tem o que carregar: comportamento
            // preservado, nenhum slot inventado (D-20 trata só o caminho de salvar).
            harness.check(sessionOverlay.focusAction("loadState"),
                          "loadState precisa continuar focável")
            harness.check(sessionOverlay.activateFocused() === true,
                          "loadState habilitado precisa despachar")
            harness.check(harness.overlayActionRequests.length === 1
                          && harness.overlayActionRequests[0] === "loadState"
                          && harness.overlaySaveRequests.length === 1,
                          "loadState mantém o despacho original; slot 0 é exclusivo do fallback de salvar")

            console.info("checks=" + harness.checks + " failures=" + harness.failures)
            Qt.exit(harness.failures === 0 ? 0 : 1)
        }
    }
}
