// SPDX-License-Identifier: GPL-3.0-or-later
//
// O harness prova a superfície, não a autoridade da sessão: o modelo chega
// pronto e a cena só pode selecionar uma ação e devolvê-la ao host.
import QtQuick
import QtQuick.Controls
import "../../../src/steamzero/ui/qml/launcher"

Item {
    id: harness
    width: 1280
    height: 800

    property int failures: 0
    property int checks: 0
    property var dispatched: []
    property bool closed: false
    property var hdPackRequests: []

    function check(condition, message) {
        checks += 1
        if (!condition) {
            failures += 1
            console.error("FAIL #" + checks + ": " + message)
        }
    }

    function walk(node, visit, depth, seen) {
        if (!node || depth > 16 || seen.indexOf(node) >= 0)
            return
        seen.push(node)
        visit(node)
        var kids = node.childItems !== undefined ? node.childItems : (node.children || [])
        for (var index = 0; index < kids.length; ++index)
            walk(kids[index], visit, depth + 1, seen)
        if (node.contentItem)
            walk(node.contentItem, visit, depth + 1, seen)
    }

    function findNamed(name) {
        var match = null
        walk(Overlay.overlay, function(node) {
            if (match === null && node.objectName === name)
                match = node
        }, 0, [])
        return match
    }

    function visibleTexts(root) {
        var texts = []
        walk(root, function(node) {
            if (typeof node.text === "string" && node.visible)
                texts.push(node.text)
        }, 0, [])
        return texts
    }

    function imageSources(root) {
        var sources = []
        walk(root, function(node) {
            if (node.fillMode === Image.PreserveAspectFit && node.source)
                sources.push(String(node.source))
        }, 0, [])
        return sources
    }

    readonly property var baseModel: ({
        "sessionId": "session-1",
        "gameId": "celeste",
        "state": "running",
        "visible": true,
        "focusedAction": "pause",
        "actions": [
            {"id": "volume", "label": "Volume", "enabled": false,
             "reason": "Esta ação ainda não possui adapter de sessão."},
            {"id": "mute", "label": "Silenciar", "enabled": false,
             "reason": "Esta ação ainda não possui adapter de sessão."},
            {"id": "pause", "label": "Pausar", "enabled": true, "reason": ""},
            {"id": "screenshot", "label": "Captura", "enabled": false,
             "reason": "Esta ação ainda não possui adapter de sessão."}
        ],
        "criticalError": null,
        "diagnostic": null
    })

    readonly property var criticalModel: ({
        "sessionId": "session-1",
        "gameId": "celeste",
        "state": "running",
        "visible": true,
        "focusedAction": "pause",
        "actions": [
            {"id": "pause", "label": "Pausar", "enabled": false,
             "reason": "Erro crítico visível; confirme a recuperação na sessão."}
        ],
        "criticalError": {"code": "AURA-SESSION-FAIL-001",
                          "message": "O emulador perdeu a janela.",
                          "impact": "O jogo está pausado.",
                          "nextAction": "Verifique a sessão e tente novamente."},
        "diagnostic": "AURA-OSD-ERROR-004"
    })

    // D-23: com a árvore da sessão parada o canal não responde — ele adia. O
    // read model publicado (adapters/session_overlay.py) entrega exatamente
    // este modelo: Galeria de saves desabilitada com o motivo da recusa.
    readonly property var suspendedModel: ({
        "sessionId": "session-1",
        "gameId": "celeste",
        "state": "suspended",
        "visible": true,
        "focusedAction": "pause",
        "actions": [
            {"id": "pause", "label": "Retomar", "enabled": true, "reason": "",
             "operation": "resume"},
            {"id": "saveState", "label": "Galeria de saves", "enabled": false,
             "reason": "A sessão está suspensa; retome antes de salvar."},
            {"id": "exit", "label": "Sair do jogo", "enabled": true, "reason": ""}
        ],
        "criticalError": null,
        "diagnostic": null
    })

    // D-28 (7b): tema que declara items filtra a fileira ( LauncherSessionOverlay
    // ::_visibleActions ). O vocabulário re-sincronizado precisa admitir os ids
    // recém-publicados — swapDisc tem porta real no backend e não pode mais
    // sumir da renderização; exit, não declarado pelo tema, deve ser filtrado.
    readonly property var themedModel: ({
        "sessionId": "session-1",
        "gameId": "celeste",
        "state": "running",
        "visible": true,
        "focusedAction": "swapDisc",
        "actions": [
            {"id": "mute", "label": "Silenciar", "enabled": true, "reason": ""},
            {"id": "swapDisc", "label": "Trocar disco", "enabled": true, "reason": ""},
            {"id": "exit", "label": "Sair do jogo", "enabled": true, "reason": ""}
        ],
        "journeyAppearance": {
            "stageId": "osd",
            "theme": {
                "sceneSurfaces": {
                    "schemaVersion": 1,
                    "slots": { "osd": { "component": "themedOsd" } },
                    "components": {
                        "themedOsd": { "kind": "osd", "items": ["mute", "swapDisc"] }
                    }
                }
            }
        },
        "criticalError": null,
        "diagnostic": null
    })

    LauncherSessionOverlay {
        id: overlay
        anchors.fill: parent
        gameTitle: "Celeste"
        onActionRequested: function(actionId) { harness.dispatched.push(actionId) }
        onHdPackRequested: function(mode) { harness.hdPackRequests.push(mode) }
        onCloseRequested: { overlay.overlayOpen = false; harness.closed = true }
    }

    Timer {
        interval: 100
        running: true
        repeat: false
        onTriggered: {
            overlay.openOverlay(harness.baseModel)
            harness.check(overlay.visible, "o OSD precisa abrir como superfície visível")
            harness.check(overlay.z === 100 && overlay.clip,
                          "o OSD precisa ocupar a camada superior e ser recortado")
            var backdrop = null
            var panel = null
            for (var childIndex = 0; childIndex < overlay.children.length; ++childIndex) {
                var child = overlay.children[childIndex]
                if (child.objectName === "sessionOverlayBackdrop")
                    backdrop = child
                if (child.objectName === "sessionOverlayPanel")
                    panel = child
            }
            harness.check(backdrop !== null && backdrop.color.a >= 0.99,
                          "o backdrop precisa ser opaco para impedir vazamento da página")
            harness.check(panel !== null && panel.opacity >= 0.99 && panel.z === 1,
                          "o painel precisa ser uma camada opaca acima do backdrop")
            harness.check(overlay.currentActionId === "pause",
                          "o foco publicado pelo bridge precisa chegar à cena")
            harness.check(overlay.actions.length === 4,
                          "a cena precisa renderizar todas as ações declaradas")
            harness.check(overlay.focusAction("volume"),
                          "uma ação desabilitada precisa poder receber foco")
            harness.check(overlay.activateFocused() === false,
                          "ação desabilitada não pode ser encaminhada")
            harness.check(harness.dispatched.length === 0,
                          "ação desabilitada não pode produzir dispatch")
            harness.check(overlay.localError.indexOf("não possui adapter") >= 0,
                          "a causa da indisponibilidade precisa ser visível")
            harness.check(overlay.focusAction("pause"), "a ação pause precisa ser focável")
            harness.check(overlay.activateFocused() === true,
                          "ação habilitada precisa voltar ao host")
            harness.check(harness.dispatched.length === 1
                          && harness.dispatched[0] === "pause",
                          "o dispatch precisa preservar o id semântico")

            overlay.setModel(harness.criticalModel)
            harness.check(overlay.criticalError.code === "AURA-SESSION-FAIL-001",
                          "erro crítico da sessão precisa chegar ao QML")
            harness.check(overlay.activateFocused() === false,
                          "erro crítico precisa bloquear uma ação aparentemente habilitada")
            harness.check(overlay.localError.indexOf("confirme a recuperação") >= 0,
                          "erro crítico precisa manter a orientação de recuperação")

            overlay.setModel(harness.suspendedModel)
            harness.check(overlay.currentActionId === "pause",
                          "o foco em Retomar precisa sobreviver à republicação do estado")
            var saveAction = null
            for (var saveIndex = 0; saveIndex < overlay.actions.length; ++saveIndex) {
                if (String(overlay.actions[saveIndex].id) === "saveState")
                    saveAction = overlay.actions[saveIndex]
            }
            harness.check(saveAction !== null && saveAction.enabled === false,
                          "\"Galeria de saves\" precisa chegar desabilitada à sessão suspensa (D-23)")
            harness.check(saveAction !== null
                          && String(saveAction.reason)
                              === "A sessão está suspensa; retome antes de salvar.",
                          "o motivo publicado precisa ser exatamente a recusa do canal suspenso")
            harness.check(overlay.focusAction("saveState"),
                          "a ação suspensa desabilitada ainda precisa poder receber foco")
            harness.check(overlay.activateFocused() === false,
                          "saveState suspenso não pode ser encaminhado ao canal parado")
            harness.check(harness.dispatched.length === 1,
                          "nenhum dispatch extra pode sair do OSD com a sessão suspensa")
            harness.check(overlay.localError.indexOf("retome antes de salvar") >= 0,
                          "a cena precisa mostrar o motivo da recusa antes de qualquer efeito")

            overlay.setModel(harness.themedModel)
            var themedIds = []
            for (var themedIndex = 0; themedIndex < overlay.actions.length; ++themedIndex) {
                themedIds.push(String(overlay.actions[themedIndex].id))
            }
            harness.check(overlay.actions.length === 2
                          && themedIds.indexOf("mute") >= 0
                          && themedIds.indexOf("swapDisc") >= 0,
                          "fileira filtrada pelo tema deve mostrar as ações com porta, incluindo a recém-publicada swapDisc (D-28)")
            harness.check(themedIds.indexOf("exit") < 0,
                          "id de ação não declarado pelo tema precisa ser filtrado da fileira")
            harness.check(overlay.focusAction("swapDisc"),
                          "swapDisc declarado pelo tema precisa ser focável na fileira filtrada")
            harness.check(overlay.activateFocused() === true
                          && harness.dispatched[harness.dispatched.length - 1] === "swapDisc",
                          "swapDisc precisa voltar ao host com o id semântico preservado")

            overlay.setModel(Object.assign({}, harness.suspendedModel, {sessionMenuCatalog: true}))
            harness.check(!overlay.focusAction("open-hd-pack"),
                          "uma sessão sem o recurso não deve oferecer HD Pack")
            overlay.setModel(Object.assign({}, harness.suspendedModel, {
                sessionMenuCatalog: true, hdPackNextLaunch: true,
                journeyAppearance: {sessionMenu: {layout: "list", actions: ["open-hd-pack", "pause"]}}
            }))
            harness.check(overlay.focusAction("open-hd-pack") && overlay.activateFocused(),
                          "o menu de pausa autorado precisa abrir o HD Pack")
            harness.check(overlay.hdPackOpen && harness.hdPackRequests.length === 1
                          && harness.hdPackRequests[0] === "",
                          "abrir só consulta o perfil, sem salvar nem retomar")
            overlay.finishHdPackRequest({state: "ready", selected: "original", choices: [
                {id: "original", label: "Original"}, {id: "enhanced", label: "HD Pack"}
            ], comparison: {frames: "unavailable", liveReload: false,
                reason: "O jogo em execução não é recarregado."}}, "")
            harness.check(overlay.hdPackComparisonText.indexOf("não é recarregado") >= 0,
                          "o menu de pausa deve explicar que a comparação não recarrega o jogo")
            var originalPane = harness.findNamed("launcherSessionHdPackFrame-original")
            var enhancedPane = harness.findNamed("launcherSessionHdPackFrame-enhanced")
            harness.check(originalPane !== null && originalPane.height === 96
                          && enhancedPane !== null && enhancedPane.height === 96,
                          "a pausa mostra os dois painéis de quadro sem captura")
            harness.check(harness.visibleTexts(originalPane).indexOf("Sem captura observada") >= 0
                          && harness.visibleTexts(enhancedPane).indexOf("Sem captura observada") >= 0
                          && harness.imageSources(originalPane).length === 0
                          && harness.imageSources(enhancedPane).length === 0,
                          "sem par observado, cada painel avisa e não abre uma imagem vazia")
            var originalUrl = String(Qt.resolvedUrl("../../../src/steamzero/ui/assets/steamzero-mark.png"))
            var enhancedUrl = String(Qt.resolvedUrl("../../../src/steamzero/ui/assets/cemu.png"))
            overlay.finishHdPackRequest({state: "ready", selected: "original", choices: [
                {id: "original", label: "Original"}, {id: "enhanced", label: "HD Pack"}
            ], comparison: {liveReload: false,
                reason: "Quadros observados em lançamentos anteriores. O jogo em execução não é recarregado.",
                frames: [
                    {id: "original", width: 256, height: 240, imageUrl: originalUrl,
                     source: "observed-launch"},
                    {id: "enhanced", width: 512, height: 480, imageUrl: enhancedUrl,
                     source: "observed-launch"}
                ]}}, "")
            var originalImage = harness.findNamed("launcherSessionHdPackImage-original")
            var enhancedImage = harness.findNamed("launcherSessionHdPackImage-enhanced")
            harness.check(overlay.hdPackComparisonText.indexOf("lançamentos anteriores") >= 0
                          && originalPane !== null && enhancedPane !== null
                          && originalImage !== null
                          && String(originalImage.source).indexOf("steamzero-mark.png") >= 0
                          && enhancedImage !== null
                          && String(enhancedImage.source).indexOf("cemu.png") >= 0
                          && harness.visibleTexts(originalPane.parent).indexOf("256×240") >= 0
                          && harness.visibleTexts(enhancedPane.parent).indexOf("512×480") >= 0,
                          "cada painel da pausa mostra a captura e as dimensões do próprio modo")
            overlay.closeHdPack()

            harness.check(overlay.closeOverlay(), "fechar o OSD precisa ser acionável")
            harness.check(!overlay.visible && harness.closed,
                          "fechar precisa ocultar a superfície e notificar o host")
            console.info("checks=" + harness.checks + " failures=" + harness.failures)
            Qt.exit(harness.failures === 0 ? 0 : 1)
        }
    }
}
