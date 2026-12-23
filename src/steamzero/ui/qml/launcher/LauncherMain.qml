// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
//
// Cena raiz do AURA Launcher. Busca o modelo já resolvido na ponte local e
// entrega ao shell; o pedido de lançamento volta pelo mesmo canal.
//
// Enquanto o modelo não chega, a tela diz que está carregando. Mostrar uma home
// vazia nesse intervalo faria o usuário concluir que não tem jogos.

import QtQuick
import QtQuick.Controls
import QtQuick.Window
import ".."

Window {
    id: root
    visible: true
    visibility: Window.FullScreen
    title: "SteamZero"
    color: "#071019"

    readonly property string desktopReturn: _argument("--steamzero-desktop-return")
    readonly property bool canReturnToCentral: desktopReturn !== ""
        && !searching && !sessionOverlayOpen && !controllerBoard.opened
        && !checkpointBrowser.visible
        && !minecraftDialog.opened && !robloxDialog.opened
        && !journeyLaunchActive
        && !["preparing", "launching", "emulator-visible", "returning"].includes(launchStageShell?.launchState)
    readonly property bool canOpenPlatforms: !searching && !sessionOverlayOpen && !controllerBoard.opened
        && !checkpointBrowser.visible
        && !minecraftDialog.opened && !robloxDialog.opened
        && !journeyLaunchActive && !journeyLoader.item?.saveGallery
        && !["preparing", "launching", "emulator-visible", "returning"].includes(launchStageShell?.launchState)
    readonly property bool canOpenMinecraft: canOpenPlatforms && model?.minecraftAvailable === true
    property var minecraftWorld: null
    property int minecraftWorldRead: 0
    property bool minecraftWorldPending: false

    property string api: ""
    property string token: ""
    property var model: null
    property string failure: ""
    property string libraryOpenError: ""
    property bool libraryOpenPending: false
    property bool libraryRefreshPending: false
    property bool libraryRefreshOnReturn: false
    property var cinemaScene: null
    property int cinemaRequest: 0
    property bool journeyOverlayVisible: true
    property bool journeyLaunchActive: false
    property int launchStagesSerial: 0
    property var launchStages: ({})
    property string launchStageName: "entryFade"
    property bool showingJourneyExit: false
    property string launchStageGameTitle: ""
    readonly property var launchStageShell: _activeLauncherShell()
    readonly property var launchStageView: launchStages[launchStageName]?.theme?.compiledScene?.views?.[0]
    readonly property bool authoredLaunchStageVisible: journeyLaunchActive && !!launchStageView
        && (launchStageName === "exitFade" ? showingJourneyExit || lastPolledSessionState === "closing"
            || sessionOverlayModel?.state === "closing"
            : ["preparing", "launching"].includes(launchStageShell?.launchState))

    // A ponte é local; três segundos distinguem indisponibilidade de uma
    // operação normal sem deixar a cena presa se o processo for suspenso.
    readonly property int requestTimeoutMs: 3000
    property string perfReportUrl: ""
    property bool perfReported: false
    property bool perfWarm: false
    property real perfStartedAt: Date.now()
    property real perfFirstFrameAt: 0
    property var perfSamples: []

    function reportPerformance() {
        if (root.perfReportUrl === "" || root.perfReported)
            return
        root.perfReported = true
        const request = new XMLHttpRequest()
        request.open("POST", root.perfReportUrl)
        request.setRequestHeader("Content-Type", "application/json")
        request.send(JSON.stringify({
            "samples": root.perfSamples,
            "startupMs": root.perfFirstFrameAt > 0
                ? root.perfFirstFrameAt - root.perfStartedAt : null,
            "surface": root.width + "x" + root.height
        }))
    }

    FrameAnimation {
        id: perfFrames
        running: root.perfReportUrl !== "" && !root.perfReported
        onTriggered: {
            if (root.perfFirstFrameAt === 0)
                root.perfFirstFrameAt = Date.now()
            if (root.perfWarm)
                root.perfSamples.push(frameTime * 1000.0)
        }
    }

    Timer {
        id: perfWarmup
        interval: 2000
        running: root.perfReportUrl !== ""
        repeat: false
        onTriggered: root.perfWarm = true
    }

    Timer {
        id: perfReport
        interval: 8000
        running: root.perfReportUrl !== ""
        repeat: false
        onTriggered: root.reportPerformance()
    }

    function refreshCinema() {
        const shell = root._activeLauncherShell()
        if (!shell || root.api === "" || root.token === "")
            return
        const focusId = shell.homeFocus
        const requestId = ++root.cinemaRequest
        root._request("GET", "/cinema?focus=" + encodeURIComponent(focusId)
                      + "&width=" + root.width + "&height=" + root.height,
                      null, function(status, text) {
            if (requestId !== root.cinemaRequest || shell.homeFocus !== focusId)
                return
            if (status !== 200) {
                root.cinemaScene = null
                return
            }
            try {
                const scene = JSON.parse(text)
                const layoutId = String(scene.layoutId || "covers")
                const layout = scene.layouts
                    ? (scene.layouts[layoutId] || scene.layouts.covers) : null
                root.cinemaScene = scene.focusId === focusId
                    && layout && Array.isArray(layout.entries) ? scene : null
            } catch (error) {
                root.cinemaScene = null
            }
        })
    }
    onWidthChanged: cinemaRefresh.restart()
    onHeightChanged: cinemaRefresh.restart()
    Timer {
        id: cinemaRefresh
        interval: 16
        onTriggered: root.refreshCinema()
    }
    property var accessibility: ({"highContrast": false, "visualScale": 1.0, "reducedMotion": false})

    // Busca full-text: ativa no foco do campo, mostra os resultados da ponte.
    property bool searching: false
    property string searchQuery: ""
    property var searchResults: []

    function _activeLauncherShell() {
        return launcherLoader && launcherLoader.item ? launcherLoader.item : null
    }

    property bool sessionPollPending: false
    property int launchGeneration: 0
    // Último estado de sessão observado pelo polling: a transição dele é o que
    // republica as capacidades do rodapé (D-12), sem depender do "Atualizar".
    property string lastPolledSessionState: ""
    // requestId do POST atual: é ele que autoriza o shell a aceitar uma falha
    // sem sessionId — resposta de tentativa antiga não altera pedido novo.
    property string launchRequestId: ""
    property string launchClientRequestId: ""
    property string checkpointBrowserGameId: ""
    property int checkpointBrowserGeneration: 0
    property bool checkpointRecoveryPending: false
    property var selectedLaunchCheckpoint: null

    function launchCheckpoint(gameId, checkpointId) {
        const shell = root._activeLauncherShell()
        if (!shell || shell.gamePage?.gameId !== gameId || !checkpointId) return false
        checkpointBrowser.closeGallery()
        root.selectedLaunchCheckpoint = {gameId: gameId, checkpointId: checkpointId}
        if (!shell.launchFocused()) {
            root.selectedLaunchCheckpoint = null
            return false
        }
        return true
    }

    function openCheckpointBrowser(gameId, continueLatest, notice) {
        const page = root._resolveGamePage(gameId)
        if (!page || page.metadata?.checkpointBrowser !== true) return false
        const generation = ++root.checkpointBrowserGeneration
        root.checkpointBrowserGameId = gameId
        checkpointBrowser.gameTitle = page.title
        checkpointBrowser.message = qsTr("Consultando checkpoints…")
        checkpointBrowser.busy = true
        checkpointBrowser.setModel(null)
        checkpointBrowser.nativeSaves = null
        checkpointBrowser.openGallery("launchCheckpoint")
        root._request("GET", "/checkpoints?gameId=" + encodeURIComponent(gameId), null, function(status, text) {
            if (generation !== root.checkpointBrowserGeneration || !checkpointBrowser.visible) return
            checkpointBrowser.busy = false
            try {
                const result = JSON.parse(text)
                if (status !== 200 || result.gameId !== gameId || !result.saveStates) throw new Error()
                // The bridge says when this core cannot be queried at startup;
                // the gallery then stays readable but offers no startup load.
                const startupRestore = result.startupRestoreAvailable !== false
                const states = startupRestore ? result.saveStates : Object.assign({}, result.saveStates, {
                    "loadAvailable": false,
                    "reason": String(result.startupRestoreReason || qsTr("A restauração ao abrir o jogo não está disponível."))
                })
                checkpointBrowser.setModel(states)
                checkpointBrowser.nativeSaves = result.nativeSaves || null
                checkpointBrowser.message = states.loadAvailable
                    ? qsTr("A restauração será solicitada após abrir o jogo. Confira o progresso no jogo.")
                    : String(states.reason || qsTr("Nenhum checkpoint disponível."))
                if (notice) checkpointBrowser.message = notice
                if (continueLatest === true && !startupRestore) {
                    checkpointBrowser.message = states.reason
                } else if (continueLatest === true) {
                    const candidates = Array.from(result.saveStates.entries || []).filter(function(row) {
                        return row.available === true && row.compatibility === "native" && !!row.checkpointId
                    }).sort(function(a, b) { return String(b.timestamp).localeCompare(String(a.timestamp)) })
                    if (candidates.length > 0) {
                        root.launchCheckpoint(gameId, candidates[0].checkpointId)
                    } else {
                        checkpointBrowser.message = qsTr("Nenhum checkpoint com o mesmo núcleo foi identificado. Escolha um save para conferir seus detalhes.")
                    }
                }
            } catch (error) {
                checkpointBrowser.message = qsTr("Não foi possível consultar os checkpoints deste jogo.")
            }
        })
        return true
    }

    // O overlay é uma superfície de leitura/ação sobre a sessão canônica. O
    // QML não decide capabilities nem executa o emulador: apenas pede o
    // read model e envia a tripla autenticada ao bridge.
    property bool sessionOverlayOpen: false
    property int lastSessionMenuRequest: 0
    property bool sessionMenuRaisedForGame: false
    property string lastMinecraftMenuSession: ""
    property int lastMinecraftMenuSequence: 0
    property bool minecraftMenuPollPending: false
    property bool minecraftMenuFocusPending: false
    property var minecraftMenuFocusRequest: null
    property int minecraftMenuLeaseSerial: 0
    property bool minecraftMenuInputPending: false
    property bool sessionOverlayPending: false
    property int sessionOverlayGeneration: 0
    property int sessionActionSequence: 0
    property string sessionOverlayGameId: ""
    property string sessionAppearanceStage: "osd"
    property bool openCheckpointsOnRead: false
    property var sessionOverlayModel: null
    property string sessionOverlayError: ""
    property var controllerModel: null
    property bool controllerPending: false
    // Any gamepad navigates while this window is in front; the bridge answers
    // with the controller in use so prompts match its buttons.
    property var inputState: null
    property bool inputFocusPending: false
    readonly property var activeController: inputState?.navigation?.state === "active"
        ? inputState?.controller || null : null

    function reportInputFocus(active) {
        if (inputFocusPending && active) return
        inputFocusPending = true
        root._request("POST", "/input/focus", {"active": active}, function(status, text) {
            inputFocusPending = false
            if (status !== 200) return
            try {
                const state = JSON.parse(text)
                if (JSON.stringify(state) !== JSON.stringify(root.inputState)) root.inputState = state
            } catch (error) {}
        })
    }

    function buttonLabel(role) {
        const family = root.activeController?.buttons || "xbox"
        const labels = {
            "xbox": {"confirm": "A", "back": "B", "search": "Y"},
            "playstation": {"confirm": "✕", "back": "○", "search": "△"},
            // Nintendo prints B at the bottom and A on the right.
            "nintendo": {"confirm": "B", "back": "A", "search": "X"}
        }
        return (labels[family] || labels.xbox)[role]
    }

    Timer {
        interval: 700
        repeat: true
        triggeredOnStart: true
        running: root.active && root.token !== ""
        onTriggered: root.reportInputFocus(true)
    }

    function updateControllers(method, payload) {
        if (controllerPending) return
        controllerPending = true
        root._request(method, "/controllers", payload, function(status, text) {
            controllerPending = false
            try {
                const model = JSON.parse(text)
                if (Array.isArray(model.devices) && JSON.stringify(root.controllerModel) !== JSON.stringify(model))
                    root.controllerModel = model
            } catch (error) {}
            if (method === "POST") {
                controllerBoard.message = status === 200 ? ""
                    : status === 409 ? qsTr("Os controles mudaram. Confira a ordem e tente novamente.")
                    : qsTr("Não foi possível salvar a ordem dos jogadores.")
            } else if (status !== 200 && !root.controllerModel) {
                root.controllerModel = {available: false, devices: []}
            }
        })
    }

    function controllerScene(theme) {
        const views = theme?.compiledScene?.views || []
        return views.find(view => view.elements?.some(element =>
            element.binding?.source === "controllers" || element.contextualImage?.source === "controllers")) || null
    }

    function _overlayErrorText(status, text) {
        if (status === 0)
            return qsTr("AURA-OSD-BRIDGE-OFFLINE-001\nA ponte local não respondeu. Tente novamente.")
        try {
            const payload = JSON.parse(text)
            const error = payload && payload.error
            if (error && typeof error === "object" && error.code) {
                return [error.code, error.detail || error.message || error.what,
                        error.impact, error.nextAction || error.action]
                    .filter(function(value) { return typeof value === "string" && value.length > 0 })
                    .join("\n")
            }
        } catch (error) {}
        return qsTr("AURA-OSD-BRIDGE-ERROR-002\nA sessão não pôde ser consultada (%1).").arg(status)
    }

    function refreshSessionOverlay(stageId) {
        if (typeof stageId === "string" && stageId !== "")
            root.sessionAppearanceStage = stageId
        if (!root.sessionOverlayOpen || root.sessionOverlayPending
                || root.sessionOverlayGameId === "")
            return false
        const generation = ++root.sessionOverlayGeneration
        root.sessionOverlayPending = true
        root._request("GET", "/session?gameId="
                      + encodeURIComponent(root.sessionOverlayGameId) + "&overlay=1&stage="
                      + encodeURIComponent(root.sessionAppearanceStage),
                      null, function(status, text) {
            if (generation !== root.sessionOverlayGeneration)
                return
            root.sessionOverlayPending = false
            if (status !== 200) {
                root.sessionOverlayError = root._overlayErrorText(status, text)
                root.sessionOverlayModel = null
                return
            }
            try {
                const payload = JSON.parse(text)
                root.sessionOverlayModel = payload && payload.overlay
                    ? payload.overlay : null
                root.sessionOverlayError = root.sessionOverlayModel === null
                    ? qsTr("AURA-OSD-RESPONSE-003\nA ponte não publicou o modelo do overlay.") : ""
                sessionOverlay.setModel(root.sessionOverlayModel)
                if (root.openCheckpointsOnRead && root.sessionOverlayModel) {
                    root.openCheckpointsOnRead = false
                    sessionOverlay.openSaveGallery("loadState")
                }
            } catch (error) {
                root.sessionOverlayModel = null
                root.sessionOverlayError = qsTr("AURA-OSD-RESPONSE-004\nA resposta do overlay está ilegível.")
            }
        })
        return true
    }

    function openSessionOverlay(gameId) {
        const shell = root._activeLauncherShell()
        const requested = String(gameId || (shell ? shell.sessionGameId : ""))
        root.sessionOverlayGameId = requested
        root.sessionOverlayError = requested === ""
            ? qsTr("AURA-OSD-SESSION-001\nNenhuma sessão ativa foi identificada.") : ""
        root.sessionOverlayModel = null
        root.sessionOverlayOpen = true
        sessionOverlay.forceActiveFocus()
        if (requested !== "")
            root.refreshSessionOverlay("osd")
        return requested !== ""
    }

    function closeSessionOverlay() {
        ++root.sessionOverlayGeneration
        root.sessionOverlayPending = false
        root.openCheckpointsOnRead = false
        root.sessionOverlayOpen = false
        root.sessionOverlayError = ""
        root.sessionOverlayModel = null
        // Terminal recovery may arrive while a modal child surface is open.
        // Close those children before dropping the model so no stale gallery
        // or peripheral surface can survive over the restored home.
        sessionOverlay.closeSaveGallery()
        sessionOverlay.closePeripheralSurface()
        const shell = root._activeLauncherShell()
        if (root.model && root.model.journey && root.model.journey.active === true
                && root.journeyOverlayVisible && journeyLoader.item)
            journeyLoader.item.forceActiveFocus()
        else if (shell)
            shell.restoreSurfaceFocus()
        if (root.sessionMenuRaisedForGame) {
            root.sessionMenuRaisedForGame = false
            if (shell?.launchState === "emulator-visible") root.lower()
        }
    }

    function requestReturnToGame(observedState) {
        if (!root.sessionOverlayOpen || root.sessionOverlayPending)
            return false
        const state = observedState || root.sessionOverlayModel?.state || root.lastPolledSessionState
        if (state === "suspended")
            return root.dispatchSessionOverlayAction(
                "resume", undefined, undefined, undefined, undefined, true)
        if (["suspending", "resuming", "closing"].includes(state))
            return false
        root.closeSessionOverlay()
        return true
    }

    function toggleSessionOverlay() {
        if (sessionOverlay.hdPackOpen) {
            sessionOverlay.closeHdPack()
            return true
        }
        if (root.sessionOverlayOpen)
            return root.requestReturnToGame()

        const shell = root._activeLauncherShell()
        if (!shell || root.model === null || shell.sessionGameId === ""
                || (shell.launchState !== "launching"
                    && shell.launchState !== "emulator-visible"))
            return false
        return root.openSessionOverlay(shell.sessionGameId)
    }

    function toggleSessionMenuShortcut() {
        if (minecraftDialog.participantSessionId) {
            minecraftDialog.close()
            return
        }
        if (minecraftDialog.opened || robloxDialog.opened || controllerBoard.opened)
            return
        if (!root.toggleSessionOverlay() && root.model?.minecraftAvailable)
            root._request("POST", "/session/menu", {}, function() {})
    }

    function queueMinecraftFocus(path, payload, done) {
        minecraftMenuFocusRequest = {"path": path, "payload": payload, "done": done}
        root.sendMinecraftFocus()
    }

    function sendMinecraftFocus() {
        if (minecraftMenuFocusPending || !minecraftMenuFocusRequest)
            return
        const focus = minecraftMenuFocusRequest
        minecraftMenuFocusRequest = null
        minecraftMenuFocusPending = true
        root._request("POST", focus.path, focus.payload, function(status) {
            minecraftMenuFocusPending = false
            if (focus.done)
                focus.done(status)
            root.sendMinecraftFocus()
        })
    }

    function captureMinecraftMenu(done) {
        const payload = {
            "action": "local-menu", "componentId": root.minecraftWorld?.componentId || "minecraft-java",
            "sessionId": minecraftDialog.participantSessionId, "menuToken": minecraftDialog.participantMenuToken
        }
        if (minecraftDialog.participantOpener)
            payload.profileId = minecraftDialog.participantOpener
        root.queueMinecraftFocus("/minecraft", payload, done)
    }

    function pollMinecraftInput() {
        if (minecraftMenuInputPending || !minecraftDialog.opened || !minecraftDialog.gamepadNavigable)
            return
        const token = minecraftDialog.participantMenuToken
        const sessionId = minecraftDialog.participantSessionId
        minecraftMenuInputPending = true
        root._request("POST", "/minecraft", {
            "action": "local-menu-input", "componentId": root.minecraftWorld?.componentId || "minecraft-java",
            "sessionId": sessionId, "menuToken": token
        }, function(status, text) {
            minecraftMenuInputPending = false
            if (status !== 200 || !minecraftDialog.opened || minecraftDialog.participantMenuToken !== token)
                return
            let result
            try { result = JSON.parse(text) } catch (error) { return }
            if (result.sessionId !== sessionId || !Array.isArray(result.commands))
                return
            for (const command of result.commands) {
                if (!minecraftDialog.opened || minecraftDialog.participantMenuToken !== token)
                    break
                minecraftDialog.navigateParticipants(command)
                if (command === "back")
                    break
            }
        })
    }

    function showMinecraftParticipants(world, opener, sequence) {
        const menuToken = "menu-" + Date.now().toString(36) + "-" + (++minecraftMenuLeaseSerial).toString(36)
        if (!minecraftDialog.openParticipants(world, opener, menuToken))
            return
        root.captureMinecraftMenu(function() {
            if (minecraftDialog.participantMenuToken !== menuToken)
                return
            root.raise()
            root.requestActivate()
            if (sequence > 0)
                root.queueMinecraftFocus("/session/menu/focus", {"sessionId": world.sessionId, "sequence": sequence})
        })
    }

    function readMinecraftWorld(done) {
        const sequence = ++minecraftWorldRead
        minecraftWorldPending = true
        root._request("GET", "/minecraft/local", null, function(status, text) {
            if (sequence !== minecraftWorldRead) {
                done(null)
                return
            }
            minecraftWorldPending = false
            let world = null
            if (status === 200)
                try { world = JSON.parse(text) } catch (error) {}
            minecraftWorld = world
            done(world)
        })
    }

    function openMinecraftSelector(participants) {
        if (!root.canOpenMinecraft)
            return
        if (!participants) {
            minecraftDialog.open()
            return
        }
        const expected = minecraftWorld?.sessionId
        if (!expected)
            return
        root.readMinecraftWorld(function(world) {
            if (world?.sessionId === expected && root.canOpenMinecraft)
                root.showMinecraftParticipants(world, "", 0)
        })
    }

    function pollMinecraftMenu() {
        if (minecraftMenuPollPending)
            return
        minecraftMenuPollPending = true
        root._request("GET", "/session/menu", null, function(status, text) {
            minecraftMenuPollPending = false
            if (status !== 200)
                return
            let intent
            try { intent = JSON.parse(text) } catch (error) { return }
            const id = intent?.sessionId
            const sequence = intent?.sequence
            if (!id || !Number.isInteger(sequence))
                return
            const previous = id === lastMinecraftMenuSession ? lastMinecraftMenuSequence : 0
            if (sequence <= previous)
                return
            const toggles = (sequence - previous) % 2 !== 0
            const closes = minecraftDialog.participantSessionId === id && minecraftDialog.opened
            if (!toggles || closes || !root.canOpenMinecraft) {
                lastMinecraftMenuSession = id
                lastMinecraftMenuSequence = sequence
                if (toggles && closes)
                    minecraftDialog.close()
                return
            }
            minecraftMenuPollPending = true
            root.readMinecraftWorld(function(world) {
                minecraftMenuPollPending = false
                if (!world)
                    return
                lastMinecraftMenuSession = id
                lastMinecraftMenuSequence = sequence
                if (world.sessionId === id && root.canOpenMinecraft)
                    root.showMinecraftParticipants(world, intent.profileId, sequence)
            })
        })
    }

    function dispatchSessionOverlayAction(actionId, slot, discId, confirmed, checkpointId, returnToGame) {
        if (root.sessionOverlayPending || !root.sessionOverlayModel)
            return false
        const model = root.sessionOverlayModel
        if (!model.sessionId || !model.gameId)
            return false
        root.sessionOverlayPending = true
        root.sessionOverlayError = ""
        const request = {
            "gameId": String(model.gameId),
            "sessionId": String(model.sessionId),
            "actionId": String(actionId),
            "requestId": "session-" + Date.now().toString(36) + "-"
                + (++root.sessionActionSequence).toString(36)
        }
        if (slot !== undefined && Number(slot) >= 0)
            request.slot = Number(slot)
        if (checkpointId) request.checkpointId = checkpointId
        if (discId !== undefined && String(discId) !== "")
            request.discId = String(discId)
        if (["exit", "saveAndExit"].includes(actionId) && confirmed === true)
            request.confirmed = true
        const generation = root.sessionOverlayGeneration
        root._request("POST", "/session/action", request, function(status, text) {
            if (generation !== root.sessionOverlayGeneration)
                return
            root.sessionOverlayPending = false
            if (status !== 200) {
                if (status === 0 && ["saveState", "newCheckpoint", "resumeCheckpoint", "loadState", "saveAndExit"].includes(actionId)) {
                    root.sessionOverlayError = qsTr("O resultado ainda é desconhecido. Confira a sessão e os checkpoints antes de repetir.")
                    return
                }
                root.sessionOverlayError = root._overlayErrorText(status, text)
                return
            }
            let response
            try {
                response = JSON.parse(text)
            } catch (error) {
                root.sessionOverlayError = qsTr("AURA-OSD-RESPONSE-007\nA sessão não devolveu uma confirmação legível.")
                return
            }
            if (String(response.requestId || "") !== request.requestId) {
                root.sessionOverlayError = qsTr("AURA-OSD-RESPONSE-008\nA confirmação pertence a outro pedido; confira o estado antes de tentar novamente.")
                return
            }
            if (response.accepted !== true) {
                root.sessionOverlayError = root._overlayErrorText(409, text)
                return
            }
            if (String(response.gameId || "") !== String(model.gameId)
                    || String(response.sessionId || "") !== String(model.sessionId)) {
                root.sessionOverlayError = qsTr("AURA-OSD-SESSION-011\nA confirmação pertence a outra sessão; confira o estado antes de tentar novamente.")
                return
            }
            if (actionId === "record-video") {
                root.sessionOverlayError = String(response.detail || "")
                return
            }
            if (["exit", "saveAndExit"].includes(actionId)) {
                if (response.operation !== "exit") {
                    root.sessionOverlayError = qsTr("AURA-OSD-EXIT-RESPONSE-013\nO adapter não confirmou a identidade da operação de saída.")
                } else if (response.state === "closed" && response.confirmed === true) {
                    root.sessionOverlayError = ""
                    root.pollSession()
                } else if (response.state === "closing" && response.confirmed === false) {
                    root.sessionOverlayError = qsTr("AURA-OSD-EXIT-PENDING-014\nPedido enviado; aguardando a confirmação real de closed.")
                    root.launchStageName = "exitFade"
                    root.refreshSessionOverlay("exitFade")
                } else {
                    root.sessionOverlayError = qsTr("AURA-OSD-EXIT-STATE-015\nO processo ainda não confirmou o encerramento. Atualize o estado antes de tentar novamente.")
                }
                return
            }
            if (actionId === "resume") {
                if (response.operation !== "resume" || response.state !== "running"
                        || response.confirmed !== true) {
                    root.sessionOverlayError = qsTr("A sessão ainda não confirmou a retomada.")
                    return
                }
                if (returnToGame === true) {
                    root.closeSessionOverlay()
                    return
                }
            }
            if (actionId === "pause"
                    && !((response.operation === "pause" && response.state === "suspended")
                        || (response.operation === "resume" && response.state === "running"))) {
                root.sessionOverlayError = qsTr("AURA-OSD-STATE-009\nA sessão não confirmou a pausa ou retomada pedida.")
                return
            }
            const expectedOperation = actionId === "newCheckpoint" ? "saveState"
                : actionId === "resumeCheckpoint" ? "loadState" : actionId
            if (actionId === "newCheckpoint") {
                if (response.operation !== expectedOperation || !Number.isInteger(response.slot)) {
                    root.sessionOverlayError = qsTr("A gravação não foi confirmada.")
                    return
                }
                root.refreshSessionOverlay("saves")
                return
            }
            const expectedState = ["saveState", "loadState", "resumeCheckpoint"].includes(actionId)
                ? String(model.state || "unknown")
                : response.state
            if (["saveState", "loadState", "resumeCheckpoint"].includes(actionId)
                    && (response.operation !== expectedOperation
                        || response.state !== expectedState
                        || Number(response.slot) !== Number(slot))) {
                root.sessionOverlayError = qsTr("AURA-OSD-STATE-012\nO adapter não confirmou operação, slot e estado da sessão.")
                return
            }
            if (["loadState", "resumeCheckpoint"].includes(actionId) && response.confirmed !== true) {
                root.sessionOverlayError = String(response.detail || qsTr("Carregamento solicitado. Confira o progresso no jogo."))
                return
            }
            if (actionId === "resumeCheckpoint") {
                root.closeSessionOverlay()
                return
            }
            sessionOverlay.closeSaveGallery()
            sessionOverlay.closePeripheralSurface()
            root.refreshSessionOverlay(response.state === "suspended" ? "pause" : "osd")
        })
        return true
    }

    function annotateSessionCheckpoint(identity, changes) {
        const model = root.sessionOverlayModel
        if (!model?.sessionId || root.sessionOverlayPending) return
        root.sessionOverlayError = ""
        root.sessionOverlayPending = true
        root._request("POST", "/session/checkpoint", {
            gameId: model.gameId, sessionId: model.sessionId, checkpointId: identity, changes: changes
        }, function(status, text) {
            root.sessionOverlayPending = false
            if (root.sessionOverlayModel?.sessionId !== model.sessionId) return
            if (status !== 200) {
                root.sessionOverlayError = qsTr("Não foi possível gravar a anotação.")
                return
            }
            root.refreshSessionOverlay("saves")
        })
    }

    Timer {
        interval: 1000
        repeat: true
        running: root.sessionOverlayOpen && !root.sessionOverlayPending
        onTriggered: root.refreshSessionOverlay()
    }

    Shortcut {
        sequence: "F1"
        enabled: root.model !== null && !root.searching && !robloxDialog.opened && !checkpointBrowser.visible
        onActivated: root.toggleSessionMenuShortcut()
    }

    Shortcut {
        sequence: "Ctrl+Shift+J"
        enabled: !root.searching && !controllerBoard.opened && !minecraftDialog.opened && !robloxDialog.opened
            && !checkpointBrowser.visible
        onActivated: {
            if (root.sessionOverlayOpen) sessionOverlay.openSaveGallery("loadState")
            else {
                const shell = root._activeLauncherShell()
                if (!shell?.sessionGameId) return
                root.openCheckpointsOnRead = true
                if (!root.openSessionOverlay(shell.sessionGameId)) root.openCheckpointsOnRead = false
            }
        }
    }

    Shortcut {
        sequence: "F2"
        enabled: root.model !== null && !root.searching && !controllerBoard.opened
            && !minecraftDialog.opened && !robloxDialog.opened
            && !checkpointBrowser.visible
            && !sessionOverlay.saveGalleryOpen && !journeyLoader.item?.saveGallery
        onActivated: controllerBoard.open()
    }

    Shortcut {
        sequence: "F3"
        enabled: root.canReturnToCentral
        onActivated: returnToCentral.clicked()
    }

    Shortcut {
        sequence: "F4"
        enabled: root.canOpenMinecraft
        onActivated: minecraftButton.clicked()
    }

    Button {
        id: minecraftButton
        objectName: "launcherMinecraft"
        anchors.top: parent.top
        anchors.right: returnToCentral.visible ? returnToCentral.left : parent.right
        anchors.margins: 16
        z: 90
        visible: root.canOpenMinecraft
        implicitHeight: 48
        text: qsTr("Minecraft")
        Accessible.description: qsTr("Abre perfis, mundos e favoritos do Minecraft (F4)")
        onClicked: root.openMinecraftSelector(false)
    }

    Button {
        id: robloxButton
        objectName: "launcherRoblox"
        anchors.top: parent.top
        anchors.right: minecraftButton.visible ? minecraftButton.left
            : returnToCentral.visible ? returnToCentral.left : parent.right
        anchors.margins: 16
        z: 90
        visible: root.canOpenPlatforms && root.model?.robloxFavoritesAvailable === true
        implicitHeight: 48
        text: qsTr("Roblox")
        Accessible.description: qsTr("Abre os favoritos do Roblox")
        onClicked: robloxDialog.open()
    }

    Button {
        id: returnToCentral
        objectName: "launcherReturnToCentral"
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.margins: 16
        z: 90
        visible: root.canReturnToCentral
        implicitHeight: 48
        leftPadding: 14
        rightPadding: 14
        text: qsTr("Voltar à Central")
        Accessible.description: qsTr("Retorna à Central de jogos (F3)")
        contentItem: Text {
            text: returnToCentral.text
            color: "#f2f6fb"
            font.pixelSize: 14 * (root.accessibility.visualScale || 1)
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            color: returnToCentral.down ? "#10202c" : "#e619232b"
            border.color: returnToCentral.visualFocus || returnToCentral.hovered ? "#61d8ed" : "#8095a7"
            radius: 4
        }
        onClicked: Qt.exit(root.desktopReturn === "open" ? 42 : 0)
    }

    Label {
        objectName: "launcherMissingEmulationIndex"
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 24
        width: Math.min(parent.width - 32, 580)
        visible: root.model?.catalogSummary?.emulationIndexAvailable === false
            && !root.searching && !root.sessionOverlayOpen && !controllerBoard.opened
            && !root.journeyLaunchActive
        z: 89
        padding: 12
        color: "#f2f6fb"
        wrapMode: Text.Wrap
        text: qsTr("A biblioteca de emulação ainda não foi indexada. Na Central, vá a Emulação e selecione Varrer. Em seguida, abra o Launcher de novo.")
        Accessible.role: Accessible.StaticText
        background: Rectangle {
            color: "#f219232b"
            border.color: "#8095a7"
            radius: 6
        }
    }

    Timer {
        interval: 2000
        repeat: true
        running: !controllerBoard.opened && !!root.controllerScene(journeyLoader.item?.view?.theme)
        onRunningChanged: if (running) root.updateControllers("GET", null)
        onTriggered: root.updateControllers("GET", null)
    }

    Shortcut {
        sequence: "Menu"
        enabled: root.model !== null && !root.searching && !checkpointBrowser.visible
        onActivated: root.toggleSessionMenuShortcut()
    }

    Timer {
        interval: 600
        repeat: true
        running: root.model?.minecraftAvailable === true
        onTriggered: root.pollMinecraftMenu()
    }

    Timer {
        interval: 1500
        repeat: true
        running: root.active && minecraftDialog.opened && !!minecraftDialog.participantMenuToken
        onTriggered: if (!root.minecraftMenuFocusPending) root.captureMinecraftMenu()
    }

    Timer {
        interval: 110
        repeat: true
        running: root.active && minecraftDialog.opened && minecraftDialog.gamepadNavigable
        onTriggered: root.pollMinecraftInput()
    }

    Timer {
        interval: 1800
        repeat: true
        triggeredOnStart: true
        running: root.canOpenMinecraft && journeyLoader.visible
            && journeyLoader.item?.minecraftContextRequired === true
        onTriggered: {
            if (!root.minecraftWorldPending && !root.minecraftMenuPollPending)
                root.readMinecraftWorld(function() {})
        }
    }

    function pollSession() {
        const shell = root._activeLauncherShell()
        if (!shell || root.sessionPollPending || !shell.sessionGameId)
            return
        const generation = root.launchGeneration
        const clientId = root.launchClientRequestId
        root.sessionPollPending = true
        root._request("GET", "/session?gameId=" + encodeURIComponent(shell.sessionGameId)
                      + (clientId ? "&clientRequestId=" + encodeURIComponent(clientId) : ""),
                      null, function(status, text) {
            root.sessionPollPending = false
            if (generation !== root.launchGeneration || status !== 200
                    || clientId !== root.launchClientRequestId)
                return
            try {
                const observation = JSON.parse(text)
                if (clientId && observation.clientRequestId !== clientId)
                    return
                const accepted = shell.observeSession(observation)
                const menuRequest = Number(observation.sessionMenuRequest || 0)
                const terminalSession = ["closed", "failed"].includes(observation.state)
                if (terminalSession)
                    root.lastSessionMenuRequest = menuRequest
                if (menuRequest > root.lastSessionMenuRequest && !root.sessionOverlayPending
                        && ["running", "suspended"].includes(observation.state)) {
                    const toggle = (menuRequest - root.lastSessionMenuRequest) % 2 === 1
                    root.lastSessionMenuRequest = menuRequest
                    if (toggle) {
                        if (root.sessionOverlayOpen) root.requestReturnToGame(observation.state)
                        else if (root.toggleSessionOverlay()) {
                            root.sessionMenuRaisedForGame = true
                            root.raise()
                            root.requestActivate()
                        }
                    }
                }
                root.reportJourneyOutcome(shell, observation)
                if (!accepted && (observation.state === "closed" || observation.state === "failed"))
                    return
                // D-12: o rodapé consome o snapshot de /model tirado antes do
                // lançamento; sem isto, Pausar/Salvar/Sair nascem desabilitados
                // e só o botão "Atualizar" os habilitaria. A transição de
                // estado observada pelo polling é o evento que republica as
                // capacidades da sessão observada.
                const observedState = String(observation.state || "")
                if (observedState !== root.lastPolledSessionState) {
                    root.lastPolledSessionState = observedState
                    if (!root.journeyLaunchActive && journeyLoader.item
                            && root.model && root.model.journey
                            && root.model.journey.active === true)
                        journeyLoader.item.refresh()
                }
                // A terminal session owns the return transition. The OSD is a
                // child surface of the old session and must not remain over
                // the restored home after the emulator has closed.
                if (observation.state === "closed" || observation.state === "failed")
                    root.closeSessionOverlay()
                if (root.journeyLaunchActive && observation.state === "closed")
                    root.presentJourneyExit()
                else if (root.journeyLaunchActive && observation.state === "failed")
                    root.restoreJourneyAfterLaunch()
            } catch (error) {}
        })
    }

    // v3 Journeys: the destination after "play" depends on what the session
    // service observed. Visible emulator = success; failed = failure; the
    // timer below reports a timeout. The runtime ignores stale tokens.
    function reportJourneyOutcome(shell, observation) {
        const journey = journeyLoader.item
        if (!journey || journey.pendingOperationToken === "")
            return
        if (shell.launchState === "emulator-visible")
            journey.reportOutcome("operation-success")
        else if (observation && observation.state === "failed")
            journey.reportOutcome("operation-failure")
    }

    Timer {
        id: journeyOutcomeTimeout
        objectName: "journeyOutcomeTimeout"
        repeat: false
        interval: Math.max(1, journeyLoader.item ? journeyLoader.item.pendingOperationTimeoutSeconds : 60) * 1000
        running: journeyLoader.item !== null && journeyLoader.item.pendingOperationToken !== ""
        onTriggered: {
            if (journeyLoader.item && journeyLoader.item.reportOutcome("timeout"))
                root.restoreJourneyAfterLaunch()
        }
    }

    function stagePresentationDuration(view) {
        const duration = Math.max(0, ...Array.from(view?.elements || []).map(element =>
            Array.from(element.on?.enter || []).reduce((total, block) => total + Number(block.duration || 0), 0)))
        return accessibility?.reducedMotion ? 1 : Math.max(250, Math.min(10000, Math.ceil(duration * 1000)))
    }

    function presentJourneyExit() {
        if (showingJourneyExit)
            return
        const view = launchStages.exitFade?.theme?.compiledScene?.views?.[0]
        if (!view) {
            restoreJourneyAfterLaunch()
            return
        }
        launchPresentationClock.stop()
        launchStageName = "exitFade"
        showingJourneyExit = true
        journeyExitClock.interval = stagePresentationDuration(view)
        journeyExitClock.restart()
    }

    Timer {
        id: journeyExitClock
        repeat: false
        onTriggered: root.restoreJourneyAfterLaunch()
    }

    function restoreJourneyAfterLaunch(launchError) {
        ++root.launchStagesSerial
        launchPresentationClock.stop()
        journeyExitClock.stop()
        showingJourneyExit = false
        launchStages = ({})
        root.journeyLaunchActive = false
        if (root.model && root.model.journey && root.model.journey.active === true) {
            root.journeyOverlayVisible = true
            if (journeyLoader.item) {
                // D-08: a recusa estruturada do lançamento (code, motivo,
                // impacto e a única ação que resolve) tem de sobreviver à
                // restauração da sobreposição — o refresh seguinte a publica.
                if (launchError !== undefined && String(launchError) !== "")
                    journeyLoader.item.showLaunchError(String(launchError))
                journeyLoader.item.refresh()
                journeyLoader.item.forceActiveFocus()
            }
        }
    }

    function launchJourneyGame(gameId, focusId) {
        const shell = root._activeLauncherShell()
        if (!shell || !gameId || !focusId) {
            if (journeyLoader.item) {
                journeyLoader.item.message = qsTr("JOURNEY-LAUNCH-UNAVAILABLE-005\nO jogo não possui uma rota de retorno válida.")
                journeyLoader.item.messageIsError = true
            }
            return false
        }
        shell.homeFocus = String(focusId)
        if (!shell.openGame(String(gameId))) {
            if (journeyLoader.item) {
                journeyLoader.item.message = qsTr("JOURNEY-LAUNCH-LOCKED-006\nA sessão anterior ainda não foi confirmada como encerrada.")
                journeyLoader.item.messageIsError = true
            }
            return false
        }
        root.journeyLaunchActive = true
        root.journeyOverlayVisible = false
        prepareJourneyLaunchStages(gameId)
        if (!shell.launchFocused()) {
            root.restoreJourneyAfterLaunch()
            return false
        }
        return true
    }

    function prepareJourneyLaunchStages(gameId) {
        const serial = ++launchStagesSerial
        launchPresentationClock.stop()
        launchStages = ({})
        launchStageGameTitle = String(_resolveGamePage(gameId)?.title || "")
        launchStageName = "entryFade"
        _request("GET", "/journey/launch-stages", null, (status, text) => {
            if (serial !== launchStagesSerial || !journeyLaunchActive || status !== 200)
                return
            try { launchStages = JSON.parse(text) } catch (error) { return }
            const entrance = launchStages.entryFade?.theme?.compiledScene?.views?.[0]
            if (!entrance) {
                launchStageName = "loading"
                return
            }
            launchPresentationClock.interval = stagePresentationDuration(entrance)
            if (launchStages.loading) launchPresentationClock.restart()
        })
    }

    Timer {
        id: launchPresentationClock
        repeat: false
        onTriggered: if (root.launchStageName === "entryFade") root.launchStageName = "loading"
    }

    Timer {
        interval: 400
        repeat: true
        running: {
            const shell = root._activeLauncherShell()
            return shell !== null && (shell.launchState === "launching"
                                      || shell.launchState === "emulator-visible")
        }
        onTriggered: root.pollSession()
    }

    // Alt+Tab can activate the Launcher while the game is still running.
    // Only a terminal record from the lifecycle owner triggers the return.
    onActiveChanged: {
        // Gamepads are released as soon as another window takes the front.
        if (!active)
            root.reportInputFocus(false)
        if (active)
            root.pollSession()
        if (active && root.sessionOverlayOpen)
            root.refreshSessionOverlay()
        if (active && root.libraryRefreshOnReturn)
            root.refreshLibrary()
    }

    function _argument(name) {
        const args = Qt.application.arguments
        for (let i = 0; i < args.length - 1; ++i)
            if (args[i] === name)
                return args[i + 1]
        return ""
    }

    // Qt's XMLHttpRequest.timeout is not reliable while a loopback peer has
    // accepted the connection but is suspended. Keep the deadline in the
    // scene graph as well: a frozen bridge must return control to the user.
    Component {
        id: requestWatchdogComponent
        Timer { repeat: false }
    }

    function requestDeadline(path, body) {
        if (path.startsWith("/checkpoints?")) return 25000
        // O checkpoint pode atravessar 31 slots com até cinco segundos por passo.
        if (path === "/checkpoints/native/restore") return 130000
        // The product validates the game before the first window opens.
        if (path === "/split/start") return 40000
        if (body && (path === "/checkpoints/recover" || (path === "/session/action"
                && ["saveState", "newCheckpoint", "resumeCheckpoint", "loadState", "saveAndExit"]
                    .includes(body.actionId))
                || (path === "/journey/event" && (["save", "load"].includes(body.event)
                    || (body.event === "exit" && body.saveBeforeExit === true)))))
            return 190000
        return root.requestTimeoutMs
    }

    function _request(method, path, body, onDone) {
        if (root.api === "" || root.token === "") {
            // Sem canal não há requisição válida; chamar `open` com URL vazia
            // travaria o XMLHttpRequest. O estado já foi marcado como offline
            // em `_start`; aqui apenas sinalizamos para o callback.
            onDone(0, "")
            return
        }
        const request = new XMLHttpRequest()
        const deadline = root.requestDeadline(path, body)
        const watchdog = requestWatchdogComponent.createObject(root, {"interval": deadline})
        let completed = false
        function finish(status, text) {
            if (completed)
                return
            completed = true
            if (watchdog !== null) {
                watchdog.stop()
                watchdog.destroy()
            }
            request.onreadystatechange = null
            request.onerror = null
            request.ontimeout = null
            if (status === 0 && request.readyState !== XMLHttpRequest.UNSENT) {
                try { request.abort() } catch (error) {}
            }
            onDone(status, text)
        }
        if (watchdog !== null) {
            watchdog.triggered.connect(function() { finish(0, "") })
            watchdog.start()
        }
        try {
            request.open(method, root.api + path)
            request.timeout = deadline
            request.setRequestHeader("X-SteamZero-Token", root.token)
            if (body !== null)
                request.setRequestHeader("Content-Type", "application/json")
            request.onreadystatechange = function() {
                if (request.readyState === XMLHttpRequest.DONE)
                    finish(request.status, request.responseText)
                else if (request.readyState === XMLHttpRequest.UNSENT)
                    finish(0, "")
            }
            request.onerror = function() { finish(0, "") }
            request.ontimeout = function() { finish(0, "") }
            request.send(body === null ? undefined : JSON.stringify(body))
        } catch (error) { finish(0, "") }
        return request
    }

    function _search() {
        const q = root.searchQuery.trim()
        if (q === "") {
            root.searchResults = []
            return
        }
        root._request("GET", "/search?q=" + encodeURIComponent(q), null, function(status, text) {
            if (status !== 200)
                return
            try {
                const payload = JSON.parse(text)
                root.searchResults = payload.games || []
            } catch (error) {
                root.searchResults = []
            }
        })
    }

    function _launchSearch(gameId, focusId) {
        const shell = root._activeLauncherShell()
        if (!shell || !root.model || !root.model.sections)
            return false
        // Search is another entry to the same launch state machine. Save a
        // real focus node, not a synthetic search id absent from the home map.
        for (let s = 0; s < root.model.sections.length; ++s) {
            const section = root.model.sections[s]
            const nodeId = section.id + ":" + gameId
            if (!root.model.focusMap.nodes[nodeId])
                continue
            shell.homeFocus = nodeId
            if (!shell.openGame(gameId))
                return false
            root.searching = false
            return shell.launchFocused()
        }
        return false
    }

    function launchErrorText(status, text) {
        if (status === 0)
            return qsTr("LAUNCHER-BRIDGE-OFFLINE-001\nA ponte local do SteamZero não respondeu. O início do jogo não foi confirmado.\nConfira a sessão na central antes de tentar novamente.")
        try {
            const payload = JSON.parse(text)
            const error = payload.error
            if (error && typeof error === "object" && error.code) {
                const explanation = error.detail || error.what
                    || error.probableCause || error.cause
                const recovery = error.manualAction || error.action || error.nextAction
                return [error.code, explanation, error.impact, recovery]
                    .filter(function(value) { return typeof value === "string" && value.length > 0 })
                    .join("\n")
            }
        } catch (error) {}
        return qsTr("LAUNCHER-LAUNCH-FAILED-001\nO início do jogo não foi confirmado (%1). Verifique a conexão local e tente novamente.").arg(status)
    }

    function _resolveGamePage(gameId) {
        if (!root.model || !root.model.sections)
            return null
        for (let s = 0; s < root.model.sections.length; ++s) {
            const section = root.model.sections[s]
            if (!section || !section.items)
                continue
            for (let i = 0; i < section.items.length; ++i) {
                const item = section.items[i]
                if (String(item.id) !== String(gameId))
                    continue
                return {
                    "gameId": String(item.id),
                    "title": String(item.title || item.id),
                    "platform": String(section.title || section.id),
                    "coverUrl": String(item.coverUrl || ""),
                    "description": String(item.description || ""),
                    "releaseDate": String(item.releaseDate || ""),
                    "developer": String(item.developer || ""),
                    "publisher": String(item.publisher || ""),
                    "ageRating": String(item.ageRating || ""),
                    "genres": Array.isArray(item.genres) ? item.genres.slice(0, 16) : [],
                    "players": item.players !== undefined ? Number(item.players) : undefined,
                    "rating": item.rating !== undefined ? Number(item.rating) : undefined,
                    "playtime": item.playtime !== undefined ? Number(item.playtime) : undefined,
                    "fanartUrl": String(item.fanartUrl || ""),
                    "logoUrl": String(item.logoUrl || ""),
                    "iconUrl": String(item.iconUrl || ""),
                    "screenshotUrl": String(item.screenshotUrl || ""),
                    "screenshotUrls": Array.isArray(item.screenshotUrls)
                        ? item.screenshotUrls.slice(0, 8) : [],
                    "requirements": Array.isArray(item.requirements)
                        ? item.requirements.slice(0, 16) : [],
                    "controls": Array.isArray(item.controls)
                        ? item.controls.slice(0, 16) : [],
                    "metadata": item,
                    "lastPlayed": null,
                    "initialFocus": "action:play",
                    "actions": [
                        // D-19: o rótulo da ação de lançar carrega o título do
                        // jogo. A página de ação do LauncherGamePage publica
                        // `Accessible.name: modelData.label`, então "Jogar
                        // <título>" vale para a árvore AT-SPI e para a tela —
                        // e não colide mais com o controle da jornada.
                        {"id": "play", "focusId": "action:play",
                         "label": qsTr("Jogar %1").arg(String(item.title || item.id)),
                         "enabled": true, "reason": ""}
                    ].concat(item.groupPlay === true ? [
                        // Each player brings a controller; Start on another one joins.
                        {"id": "groupPlay", "focusId": "action:groupPlay",
                         "label": qsTr("Jogar em grupo (até 4)"), "enabled": true, "reason": ""}
                    ] : []).concat(item.checkpointBrowser === true ? [
                        {"id": "continueCheckpoint", "focusId": "action:continueCheckpoint",
                         "label": qsTr("Continuar último checkpoint"), "enabled": true, "reason": ""},
                        {"id": "checkpoints", "focusId": "action:checkpoints",
                         "label": qsTr("Checkpoints"), "enabled": true, "reason": ""}
                    ] : [])
                }
            }
        }
        return null
    }

    // Estados acionáveis do fluxo: loading, error, offline, ready.
    property string loadState: "loading"
    property int modelGeneration: 0
    property var modelRequest: null

    function _start() {
        const generation = ++root.modelGeneration
        if (root.modelRequest) {
            root.modelRequest.abort()
            root.modelRequest = null
        }
        const channelApi = root.api
        const channelToken = root.token
        if (root.api === "" || root.token === "") {
            // Sem canal não há como buscar a biblioteca nem lançar nada; dizer
            // isso é melhor do que abrir uma home permanentemente vazia.
            root.failure = "canal local ausente"
            root.loadState = "offline"
            return
        }
        root.loadState = "loading"
        root.failure = ""
        root.modelRequest = _request("GET", "/model", null, function(status, text) {
            if (generation !== root.modelGeneration
                    || channelApi !== root.api || channelToken !== root.token)
                return
            root.modelRequest = null
            if (status !== 200) {
                root.failure = "modelo indisponível (" + status + ")"
                root.loadState = "error"
                return
            }
            try {
                const nextModel = JSON.parse(text)
                if (!nextModel || !nextModel.focusMap || !nextModel.focusMap.nodes
                        || typeof nextModel.focusMap.initial !== "string"
                        || !nextModel.focusMap.nodes[nextModel.focusMap.initial]
                        || !Array.isArray(nextModel.sections))
                    throw new Error("invalid catalog")
                root.model = nextModel
                const shell = root._activeLauncherShell()
                if (shell && !nextModel.focusMap.nodes[shell.homeFocus])
                    shell.homeFocus = nextModel.focusMap.initial || ""
                if (root.model && root.model.accessibility)
                    root.accessibility = root.model.accessibility
                root.loadState = "ready"
            } catch (error) {
                root.failure = "modelo ilegível"
                root.loadState = "error"
            }
        })
    }

    function _retry() {
        root._start()
    }

    property bool groupPlayPending: false
    function startGroupPlay(gameId) {
        if (root.groupPlayPending) return
        root.groupPlayPending = true
        root.libraryOpenError = ""
        root._request("POST", "/split/start", {"gameId": gameId}, function(status, text) {
            root.groupPlayPending = false
            if (status === 200) return
            let message = qsTr("Não foi possível abrir o jogo em grupo.")
            try {
                const result = JSON.parse(text)
                if (typeof result.error === "string") message = result.error
            } catch (error) {}
            root.libraryOpenError = message
        })
    }

    function openLibrary() {
        if (root.libraryOpenPending) return
        root.libraryOpenPending = true
        root.libraryOpenError = ""
        root._request("POST", "/library/open", {}, function(status, text) {
            root.libraryOpenPending = false
            if (status === 200) {
                root.libraryRefreshOnReturn = true
                return
            }
            let message = qsTr("Não foi possível abrir a Central da biblioteca. Tente novamente.")
            try {
                const result = JSON.parse(text)
                if (typeof result.error === "string") message = result.error
            } catch (error) {}
            root.libraryOpenError = message
        })
    }

    function refreshLibrary() {
        if (root.libraryRefreshPending) return
        root.libraryRefreshPending = true
        root._request("POST", "/library/refresh", {}, function(status, text) {
            root.libraryRefreshPending = false
            if (status !== 200) {
                root.libraryOpenError = qsTr("Não foi possível atualizar a biblioteca. Tente novamente.")
                return
            }
            try {
                root.libraryRefreshOnReturn = JSON.parse(text).windowOpen === true
            } catch (error) {}
            root._start()
        })
    }

    Rectangle {
        id: libraryErrorBanner
        z: 40
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.topMargin: 24
        width: Math.min(parent.width - 48, 640)
        height: errorLabel.implicitHeight + 32
        radius: 8
        color: "#341820"
        border.color: "#ff8a90"
        visible: root.libraryOpenError !== ""
        Text {
            id: errorLabel
            anchors.centerIn: parent
            width: parent.width - 32
            text: root.libraryOpenError
            color: "#ffffff"
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            Accessible.name: text
        }
        TapHandler { onTapped: root.libraryOpenError = "" }
        Timer {
            interval: 8000
            running: libraryErrorBanner.visible
            onTriggered: root.libraryOpenError = ""
        }
    }

    Component.onCompleted: {
        root.api = _argument("--steamzero-api")
        root.token = _argument("--steamzero-token")
        root.perfReportUrl = _argument("--steamzero-perf-url")
        root._start()
    }

    Rectangle {
        anchors.fill: parent
        z: 29
        visible: root.model !== null && (root.loadState === "error" || root.loadState === "offline")
        color: "#ee071019"
        MouseArea { anchors.fill: parent }
    }

    Text {
        objectName: "launcherLoadMessage"
        anchors.centerIn: parent
        anchors.verticalCenterOffset: root.loadState === "loading" ? 0 : -70
        z: 31
        width: Math.min(parent.width - 48, 680)
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        visible: root.model === null || root.loadState === "error" || root.loadState === "offline"
        color: root.loadState === "offline" || root.loadState === "error" ? "#ff8a90" : "#8b93a8"
        font.pixelSize: 16
        text: root.loadState === "loading"
            ? qsTr("Carregando biblioteca…")
            : (root.loadState === "offline"
                ? qsTr("Canal local ausente — o daemon do SteamZero não está acessível.")
                : root.failure)
    }

    Rectangle {
        anchors.centerIn: parent
        visible: root.loadState === "offline" || root.loadState === "error"
        id: retryControl
        objectName: "launcherRetry"
        z: 30
        width: 200
        height: 48
        radius: 8
        color: "#0b1622"
        border.width: activeFocus ? 3 : 1
        border.color: activeFocus ? "#55d8ff" : "#68839b"
        Accessible.name: qsTr("Tentar novamente")
        Accessible.role: Accessible.Button
        Accessible.description: qsTr("Recarregar a biblioteca do SteamZero")
        Keys.onEscapePressed: {
            if (root.model !== null) {
                root.loadState = "ready"
                root.failure = ""
                const shell = root._activeLauncherShell()
                if (shell) shell.restoreSurfaceFocus()
            } else {
                root.close()
            }
        }
        // Estado acionável: o usuário não fica preso numa tela de erro sem
        // saída — pode pedir de novo (retry) e voltar ao fluxo.
        Text {
            anchors.centerIn: parent
            text: qsTr("Tentar novamente")
            color: "#f2f6fb"
            font.pixelSize: 14
        }
        TapHandler { onTapped: root._retry() }
        Keys.onReturnPressed: root._retry()
        Keys.onEnterPressed: root._retry()
        Keys.onSpacePressed: root._retry()
        focus: root.loadState === "offline" || root.loadState === "error"
        activeFocusOnTab: true
    }

    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: retryControl.bottom
        anchors.topMargin: 16
        z: 31
        visible: retryControl.visible
        width: Math.min(parent.width - 48, 680)
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        color: "#ffffff"
        font.pixelSize: 14
        text: root.model !== null ? qsTr("Enter: tentar novamente · Esc: voltar")
                                 : qsTr("Enter: tentar novamente · Esc: sair")
    }

    // Painel de busca full-text. Aparece quando a busca está ativa; usa a
    // rota /search da ponte (que não duplica o acervo) e mostra resultados em
    // grade. Não interfere na navegação por foco da home (outra superfície).
    Rectangle {
        id: searchPanel
        anchors.fill: parent
        // The shell Loader is declared later; search must remain above it.
        z: 20
        visible: root.searching
        color: "#0b1020ee"
        focus: root.searching

        Column {
            anchors.fill: parent
            anchors.margins: 40
            spacing: 16

            Text {
                text: qsTr("Buscar na biblioteca")
                color: "#cbd5e1"
                font.pixelSize: 24
            }

            TextField {
                id: searchField
                objectName: "launcherSearchField"
                width: parent.width
                height: 48
                placeholderText: qsTr("Digite o nome do jogo…")
                color: "#f2f6fb"
                placeholderTextColor: "#8b93a8"
                text: root.searchQuery
                onTextChanged: {
                    root.searchQuery = text
                    root._search()
                }
                Keys.onEscapePressed: { root.searching = false; root.searchQuery = ""; root.searchResults = [] }
                Keys.onReturnPressed: {
                    if (root.searchResults.length > 0)
                        root._launchSearch(root.searchResults[0].id, "search:" + root.searchResults[0].id)
                }
            }

            Text {
                visible: root.searchQuery.trim() !== "" && root.searchResults.length === 0
                text: qsTr("Nenhum jogo encontrado para \"%1\"").arg(root.searchQuery)
                textFormat: Text.PlainText
                color: "#8b93a8"
                font.pixelSize: 14
            }

            Grid {
                width: parent.width
                columns: Math.max(3, Math.floor(searchPanel.width / 260))
                spacing: 12
                Repeater {
                    model: root.searchResults
                    delegate: Rectangle {
                        required property var modelData
                        objectName: "launcherSearchItem"
                        width: Math.min((searchPanel.width - 40) / Math.max(3, Math.floor(searchPanel.width / 260)) - 12, 280)
                        height: 132
                        radius: 10
                        color: "#0b1622"
                        clip: true
                        MouseArea {
                            anchors.fill: parent
                            onClicked: root._launchSearch(modelData.id, "search:" + modelData.id)
                        }
                        Image {
                            anchors.fill: parent
                            visible: !!modelData.coverUrl
                            source: modelData.coverUrl || ""
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            sourceSize.width: width * 2
                            sourceSize.height: height * 2
                        }
                        Text {
                            anchors.fill: parent
                            anchors.bottomMargin: 6
                            anchors.leftMargin: 8
                            anchors.rightMargin: 8
                            verticalAlignment: Text.AlignBottom
                            text: modelData.title
                            textFormat: Text.PlainText
                            color: "#f2f6fb"
                            font.pixelSize: 13
                            wrapMode: Text.Wrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                        }
                    }
                }
            }
        }
    }

    Loader {
        id: launcherLoader
        anchors.fill: parent
        active: root.model !== null
        // Um `Loader` só repassa foco ao item carregado se ele próprio o tiver.
        // Sem isto o shell nascia sem foco de teclado e nenhuma tecla chegava
        // aos handlers — só um clique de mouse destravava. No Game Mode do Deck
        // não existe mouse, então o Launcher abria inoperável.
        // A condição espelha os outros dois pretendentes a foco desta cena (o
        // botão de retry e o painel de busca) para que nenhum roube o do outro.
        focus: root.model !== null && !root.searching
               && root.loadState !== "offline" && root.loadState !== "error"
               && !(root.model.journey && root.model.journey.active === true
                    && root.journeyOverlayVisible)
        sourceComponent: Component {
            LauncherShell {
                id: launcherShell
                focusMap: root.model.focusMap
                sections: root.model.sections
                catalogSummary: root.model.catalogSummary || ({})
                cinemaScene: root.cinemaScene
                onHomeFocusChanged: cinemaRefresh.restart()
                Component.onCompleted: cinemaRefresh.restart()
                accessibility: root.accessibility
                resolveGamePage: function(gameId) { return root._resolveGamePage(gameId) }
                readinessRequest: function(method, path, body, done) {
                    root._request(method, path, body, done)
                }
                returnContext: root.model.returnContext || null
                returnFocus: root.model.returnFocus || ""
                recoveryContext: root.model.launchRecovery || null
                onSessionRestored: {
                    root.launchClientRequestId = ""
                    root.launchRequestId = launcherShell.expectedRequestId
                    if (root.model.journey && root.model.journey.active === true) {
                        root.journeyLaunchActive = true
                        root.journeyOverlayVisible = false
                    }
                }
                onSessionRecoveryRequested: function(gameId, sessionId) {
                    const generation = root.launchGeneration
                    root._request("POST", "/session/recover", {gameId: gameId, sessionId: sessionId}, function(status, text) {
                        if (generation !== root.launchGeneration || launcherShell.sessionGameId !== gameId
                                || launcherShell.observedSessionId !== sessionId)
                            return
                        launcherShell.sessionRecoveryPending = false
                        // Only canonical GET drives the terminal UI transition,
                        // including when this mutation's HTTP reply was lost.
                        root.pollSession()
                    })
                }
                onExitRequested: Qt.quit()
                onCheckpointsRequested: function(gameId) { root.openCheckpointBrowser(gameId) }
                onContinueCheckpointRequested: function(gameId) { root.openCheckpointBrowser(gameId, true) }
                onGroupPlayRequested: function(gameId) { root.startGroupPlay(gameId) }
                onLaunchRequested: function(gameId, focusId) {
                    const generation = ++root.launchGeneration
                    const correlated = root.model.launchCorrelation
                        && root.model.launchCorrelation.clientRequestId === true
                    const clientId = correlated ? "launch-" + Date.now().toString(36)
                        + "-" + generation + "-" + Math.random().toString(36).slice(2, 12) : ""
                    root.launchClientRequestId = clientId
                    root.launchRequestId = ""
                    launcherShell.expectedRequestId = ""
                    launcherShell.expectedClientRequestId = clientId
                    const request = {"gameId": gameId, "focusId": focusId}
                    if (root.selectedLaunchCheckpoint?.gameId === gameId)
                        request.checkpointId = root.selectedLaunchCheckpoint.checkpointId
                    root.selectedLaunchCheckpoint = null
                    if (clientId) request.clientRequestId = clientId
                    const channelAvailable = root.api !== "" && root.token !== ""
                    root._request("POST", "/launch",
                                  request,
                                  function(status, text) {
                                      if (generation !== root.launchGeneration
                                              || clientId !== root.launchClientRequestId)
                                          return
                                      if (status === 0 && channelAvailable) {
                                          launcherShell.markUnconfirmed()
                                          root.pollSession()
                                          return
                                      }
                                      if (status === 200) {
                                          try {
                                              const payload = JSON.parse(text)
                                              if (clientId && payload.clientRequestId !== clientId)
                                                  throw new Error("launch acknowledgment mismatch")
                                              root.launchRequestId = payload
                                                  && payload.requestId
                                                  ? String(payload.requestId) : ""
                                          } catch (error) {
                                              root.launchRequestId = ""
                                              launcherShell.markUnconfirmed()
                                          }
                                          launcherShell.expectedRequestId = root.launchRequestId
                                          root.pollSession()
                                      } else if (status === 204) {
                                          // Ponte sem contrato de recibo (release
                                          // anterior): a sessão canônica segue sendo
                                          // a única fonte de confirmação.
                                          root.pollSession()
                                      } else {
                                          const launchDetail = root.launchErrorText(status, text)
                                          launcherShell.failLaunch(launchDetail)
                                          if (journeyLoader.item)
                                              journeyLoader.item.reportOutcome("operation-failure")
                                          if (root.journeyLaunchActive)
                                              root.restoreJourneyAfterLaunch(launchDetail)
                                      }
                                  })
                }
                onSearchRequested: function() {
                    root.searching = true
                    searchField.forceActiveFocus()
                }
                onActionRequested: function(actionId) {
                    if (actionId === "library.add")
                        root.openLibrary()
                    else if (actionId === "library.retry")
                        root.refreshLibrary()
                }
            }
        }
    }

    Loader {
        id: journeyLoader
        objectName: "launcherJourneyLoader"
        anchors.fill: parent
        active: root.model !== null && root.model.journey
            && root.model.journey.active === true
        visible: active && root.journeyOverlayVisible
        focus: visible && !root.searching
        sourceComponent: Component {
            LauncherJourney {
                id: journeySurface
                objectName: "launcherJourney"
                anchors.fill: parent
                view: root.model ? root.model.journey : null
                controllerDevices: root.controllerModel?.devices || []
                minecraftAvailable: root.canOpenMinecraft
                minecraftMatchRunning: minecraftAvailable && root.minecraftWorld?.state === "running"
                minecraftPlayers: {
                    const slots = []
                    if (!minecraftMatchRunning || !Array.isArray(root.minecraftWorld?.players))
                        return slots
                    for (const player of root.minecraftWorld.players) {
                        // A still-running owner from an earlier version reports first entry time.
                        const pane = player?.pane === undefined && Number.isInteger(player?.joinMs)
                            ? slots.length + 1 : player?.pane
                        if (Number.isInteger(pane) && pane >= 1 && pane <= 4)
                            slots[pane - 1] = {name: player.name,
                                avatar: player.connection === "connected" ? player.avatar : null}
                    }
                    return slots
                }
                requestFunction: function(method, path, body, onDone) {
                    root._request(method, path, body, onDone)
                }
                onViewChanged: cinemaRefresh.restart()
                onLaunchRequested: function(gameId, focusId) {
                    root.launchJourneyGame(gameId, focusId)
                }
                onControllersRequested: controllerBoard.open()
                onMinecraftRequested: participants => root.openMinecraftSelector(participants)
            }
        }
    }

    Loader {
        objectName: "launcherAuthoredLaunchStage"
        anchors.fill: parent
        z: 70
        active: root.authoredLaunchStageVisible && (!root.sessionOverlayOpen || root.launchStageName === "exitFade")
        sourceComponent: Rectangle {
            color: "#071019"
            SceneEsdeView {
                anchors.fill: parent
                viewData: root.launchStageView
                highContrast: root.accessibility?.highContrast === true
                reducedMotion: root.accessibility?.reducedMotion === true
                runtimeModel: ({status: {
                    stageGameTitle: root.launchStageGameTitle,
                    stageMessage: root.launchStageName === "exitFade"
                        ? (root.showingJourneyExit ? qsTr("Voltando ao Launcher…") : qsTr("Encerrando a sessão…"))
                        : root.launchStageShell?.launchState === "preparing"
                            ? qsTr("Preparando o jogo…") : qsTr("Aguardando o emulador…")
                }})
            }
        }
    }

    LauncherSaveStateGallery {
        id: checkpointBrowser
        objectName: "launcherPrelaunchCheckpointGallery"
        anchors.fill: parent
        z: 85
        accessibility: root.accessibility
        canClose: !root.checkpointRecoveryPending
        visible: false
        onCloseRequested: {
            ++root.checkpointBrowserGeneration
            root.checkpointBrowserGameId = ""
            const shell = root._activeLauncherShell()
            if (shell) shell.restoreSurfaceFocus()
        }
        onSlotRequested: function(actionId, slot, checkpointId) {
            if (actionId === "launchCheckpoint")
                root.launchCheckpoint(root.checkpointBrowserGameId, checkpointId)
        }
        onBackupRecoveryRequested: function(identity, revision) {
            if (checkpointBrowser.busy || !root.checkpointBrowserGameId) return
            const gameId = root.checkpointBrowserGameId
            const generation = root.checkpointBrowserGeneration
            const requestId = "backup-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 12)
            root.checkpointRecoveryPending = true
            checkpointBrowser.busy = true
            checkpointBrowser.message = qsTr("Recuperando backup…")
            root._request("POST", "/checkpoints/recover", {gameId: gameId, checkpointId: identity,
                backupRevision: revision, requestId: requestId, confirmed: true}, function(status, text) {
                root.checkpointRecoveryPending = false
                if (generation !== root.checkpointBrowserGeneration || !checkpointBrowser.visible) return
                checkpointBrowser.busy = false
                if (status === 200) {
                    try {
                        const result = JSON.parse(text)
                        root.openCheckpointBrowser(gameId, false, qsTr("Backup recuperado no slot %1.").arg(result.slot))
                        return
                    } catch (error) {}
                }
                checkpointBrowser.message = qsTr("A recuperação não foi confirmada. Feche e abra a galeria para conferir antes de repetir.")
            })
        }
        onNativeRestoreRequested: function(saveKey, backupId) {
            if (checkpointBrowser.busy || !root.checkpointBrowserGameId) return
            const gameId = root.checkpointBrowserGameId
            const generation = root.checkpointBrowserGeneration
            const requestId = "native-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 12)
            checkpointBrowser.busy = true
            checkpointBrowser.message = qsTr("Restaurando o save do jogo…")
            root._request("POST", "/checkpoints/native/restore", {gameId: gameId, saveKey: saveKey,
                backupId: backupId, requestId: requestId, confirmed: true}, function(status, text) {
                if (generation !== root.checkpointBrowserGeneration || !checkpointBrowser.visible) return
                checkpointBrowser.busy = false
                if (status === 200) {
                    root.openCheckpointBrowser(gameId, false, qsTr("Save do jogo restaurado. O save anterior foi guardado."))
                    return
                }
                checkpointBrowser.message = qsTr("A restauração não foi confirmada. Feche e abra a galeria para conferir antes de repetir.")
            })
        }
    }

    LauncherSessionOverlay {
        id: sessionOverlay
        anchors.fill: parent
        overlayOpen: root.sessionOverlayOpen
        overlayModel: root.sessionOverlayModel
        gameTitle: {
            const shell = root._activeLauncherShell()
            return String(shell?.gamePage?.title || root.launchStageGameTitle || "")
        }
        accessibility: root.accessibility
        requestPending: root.sessionOverlayPending
        bridgeError: root.sessionOverlayError
        onActionRequested: function(actionId) {
            root.dispatchSessionOverlayAction(actionId, undefined, undefined,
                actionId === "exit" || actionId === "saveAndExit")
        }
        onTransmissionRequested: {
            const model = root.sessionOverlayModel
            if (!model?.sessionId || root.sessionOverlayPending) return
            root._request("POST", "/session/transmission",
                          {gameId: model.gameId, sessionId: model.sessionId},
                          function(status, text) {
                if (root.sessionOverlayModel?.sessionId !== model.sessionId) return
                if (status !== 200)
                    root.sessionOverlayError = root._overlayErrorText(status, text)
            })
        }
        onHdPackRequested: function(mode) {
            const model = root.sessionOverlayModel
            if (!model?.sessionId || root.sessionOverlayPending)
                return
            const generation = root.sessionOverlayGeneration
            const payload = {gameId: model.gameId, sessionId: model.sessionId}
            if (mode !== "")
                payload.mode = mode
            root.sessionOverlayPending = true
            root._request("POST", "/session/hd-pack", payload, function(status, text) {
                if (root.sessionOverlayGeneration !== generation)
                    return
                root.sessionOverlayPending = false
                if (root.sessionOverlayModel?.sessionId !== model.sessionId)
                    return
                try {
                    const result = JSON.parse(text)
                    if (status === 200)
                        sessionOverlay.finishHdPackRequest(result,
                            mode === "" ? "" : qsTr("Preferência salva."))
                    else
                        sessionOverlay.finishHdPackRequest(null, String(result.error
                            || root._overlayErrorText(status, text)))
                } catch (error) {
                    sessionOverlay.finishHdPackRequest(null, root._overlayErrorText(status, text))
                }
            })
        }
        onSaveStateRequested: function(actionId, slot, checkpointId) {
            root.dispatchSessionOverlayAction(actionId, slot, undefined, undefined, checkpointId)
        }
        onDiscRequested: function(discId) {
            // D-28: o id publicado é o id que o canal aceita (`swapDisc`).
            root.dispatchSessionOverlayAction("swapDisc", undefined, discId)
        }
        onCloseRequested: root.requestReturnToGame()
        onControllersRequested: controllerBoard.open()
        onCheckpointAnnotationRequested: (identity, changes) => root.annotateSessionCheckpoint(identity, changes)
        onAppearanceStageRequested: function(stageId) {
            root.refreshSessionOverlay(stageId)
        }
    }

    Rectangle {
        id: controllerHint
        objectName: "launcherControllerHint"
        visible: !!root.activeController
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        anchors.margins: 16
        z: 80
        radius: 10
        color: "#cc071019"
        border.color: "#4a6a86"
        implicitWidth: hintRow.implicitWidth + 20
        implicitHeight: hintRow.implicitHeight + 12
        Accessible.role: Accessible.StaticText
        Accessible.name: qsTr("Controle em uso: %1").arg(String(root.activeController?.model || root.activeController?.name || ""))
        Row {
            id: hintRow
            anchors.centerIn: parent
            spacing: 10
            Image {
                width: 56
                height: 40
                anchors.verticalCenter: parent.verticalCenter
                source: root.activeController?.iconUrl || ""
                sourceClipRect: {
                    const region = root.activeController?.clip
                    return region ? Qt.rect(region[0], region[1], region[2], region[3]) : Qt.rect(0, 0, 0, 0)
                }
                asynchronous: true
                fillMode: Image.PreserveAspectFit
                Accessible.ignored: true
            }
            Label {
                anchors.verticalCenter: parent.verticalCenter
                color: "#f5f1e9"
                textFormat: Text.PlainText
                text: qsTr("%1 · %2 Confirmar · %3 Voltar · %4 Buscar · Start Menu · Select Controles")
                    .arg(String(root.activeController?.model || root.activeController?.name || ""))
                    .arg(root.buttonLabel("confirm")).arg(root.buttonLabel("back")).arg(root.buttonLabel("search"))
            }
        }
    }

    LauncherControllerBoard {
        id: controllerBoard
        anchors.centerIn: parent
        width: Math.min(root.width - 32, 760)
        height: Math.min(root.height - 32, 660)
        dataModel: root.controllerModel
        updating: root.controllerPending
        sessionActive: root.sessionOverlayOpen
        authoredView: root.sessionOverlayOpen
            ? root.controllerScene(root.sessionOverlayModel?.journeyAppearance?.theme)
            : root.controllerScene(journeyLoader.item?.view?.theme)
        onRefreshRequested: root.updateControllers("GET", null)
        onStageRequested: stage => {
            root.sessionAppearanceStage = stage
            root.refreshSessionOverlay()
        }
        onPlayerRequested: (identity, player) => root.updateControllers("POST", {
            id: identity, player: player, revision: root.controllerModel?.revision
        })
    }

    LauncherMinecraft {
        id: minecraftDialog
        objectName: "launcherMinecraftDialog"
        anchors.centerIn: parent
        width: Math.min(root.width - 32, 740)
        height: Math.min(root.height - 32, 620)
        request: root._request
        onLocalChanged: {
            if (local.state) {
                ++root.minecraftWorldRead
                root.minecraftWorldPending = false
                root.minecraftWorld = local
            }
        }
        onAvatarHidden: (componentId, profileId) => {
            ++root.minecraftWorldRead
            root.minecraftWorldPending = false
            const world = root.minecraftWorld
            if (world?.componentId === componentId && Array.isArray(world.players)) {
                root.minecraftWorld = Object.assign({}, world, {players: world.players.map(player =>
                    player.profileId === profileId ? Object.assign({}, player, {avatar: null}) : player)})
            }
        }
        onReturnToWorld: (sessionId, menuToken, opener) => {
            root.lower()
            const payload = {
                "action": "local-focus", "componentId": root.minecraftWorld?.componentId || "minecraft-java", "sessionId": sessionId
            }
            if (menuToken) payload.menuToken = menuToken
            if (opener) payload.profileId = opener
            root.queueMinecraftFocus("/minecraft", payload)
        }
        onClosed: Qt.callLater(function() { minecraftButton.forceActiveFocus(Qt.OtherFocusReason) })
    }

    LauncherRoblox {
        id: robloxDialog
        anchors.centerIn: parent
        width: Math.min(root.width - 32, 700)
        height: Math.min(root.height - 32, 550)
        request: root._request
        onClosed: Qt.callLater(function() { robloxButton.forceActiveFocus(Qt.OtherFocusReason) })
    }
}
