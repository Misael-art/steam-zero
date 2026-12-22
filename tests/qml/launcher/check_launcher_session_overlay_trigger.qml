// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
//
// A superfície de OSD já tinha contrato e componentes, mas não tinha uma
// entrada de teclado na cena raiz. Este harness prova o caminho de produção:
// sessão canônica ativa -> tecla de menu -> OSD aberto -> mesma tecla fecha.
import QtQuick
import QtTest
import "../../../src/steamzero/ui/qml/launcher"

Item {
    id: harness
    width: 1280
    height: 800

    readonly property var focusMap: ({
        "initial": "library:game",
        "rows": ["library:game"],
        "diagnostics": [],
        "nodes": {
            "library:game": {"id": "library:game", "section": "library",
                             "column": 0, "up": null, "down": null,
                             "left": null, "right": null, "action": null}
        }
    })
    readonly property var model: ({
        "focusMap": harness.focusMap,
        "sections": [{"id": "library", "title": "Biblioteca",
                      "items": [{"id": "game", "title": "AURA Test"}]}],
        "catalogSummary": {},
        "returnContext": null
    })

    Component { id: sceneComponent; LauncherMain {} }
    Component {
        id: returnScene
        LauncherMain {
            property var resumeRequest
            property var replyToResume
            function _request(method, path, payload, done) {
                if (method === "POST" && path === "/session/action") {
                    resumeRequest = payload
                    replyToResume = done
                } else {
                    done(503, "{}")
                }
            }
        }
    }
    Component { id: overlayComponent; LauncherSessionOverlay {} }
    Component { id: peripheralsComponent; LauncherSessionPeripherals {} }
    SignalSpy {
        id: actionSpy
        objectName: "sessionOverlayActionSpy"
        signalName: "actionRequested"
    }

    TestCase {
        name: "LauncherSessionOverlayTrigger"
        when: windowShown

        function test_authored_loading_progress_uses_the_observed_launch_state() {
            const scene = createActiveSessionScene()
            const shell = scene._activeLauncherShell()
            shell.launchState = "launching"
            scene.journeyLaunchActive = true
            scene.launchStageName = "loading"
            scene.launchStageGameTitle = "Meridiano"
            scene.launchStages = {loading: {theme: {compiledScene: {views: [{id: "loading", elements: [
                {id: "progress", kind: "progress", origin: {kind: "steamzero-scene-authoring-v2"},
                 layout: {x: 0.2, y: 0.7, width: 0.6, height: 0.05}, appearance: {color: "#88ccff"}}
            ]}]}}}}
            const staged = findChild(scene, "launcherAuthoredLaunchStage")
            verify(staged !== null)
            tryVerify(() => !!staged.item)
            const meter = findChild(staged.item, "sceneLoadingProgress")
            verify(!!meter && meter.indeterminate)
            shell.launchState = "emulator-visible"
            tryVerify(() => !staged.active && staged.item === null)
        }

        function test_authored_exit_renders_after_a_fast_emulator_close() {
            const scene = createActiveSessionScene()
            scene.journeyLaunchActive = true
            scene.launchStages = {exitFade: {theme: {compiledScene: {views: [{
                id: "end", elements: []
            }]}}}}
            const stage = findChild(scene, "launcherAuthoredLaunchStage")
            scene.presentJourneyExit()
            compare(scene.launchStageName, "exitFade")
            verify(scene.showingJourneyExit && stage.active)
            tryVerify(() => !scene.journeyLaunchActive && !stage.active)
        }

        function createActiveSessionScene() {
            const scene = createTemporaryObject(sceneComponent, harness)
            verify(scene !== null)
            scene.model = harness.model
            scene.loadState = "ready"
            scene.requestActivate()
            tryVerify(function() { return scene.active }, 5000)
            const shell = scene._activeLauncherShell()
            verify(shell !== null)
            shell.sessionGameId = "game"
            shell.launchState = "emulator-visible"
            return scene
        }

        function test_menu_key_opens_and_closes_osd_for_active_session() {
            const scene = createActiveSessionScene()
            keyClick(Qt.Key_F1)
            tryCompare(scene, "sessionOverlayOpen", true)
            verify(scene.sessionOverlayError.indexOf("AURA-OSD-") === 0,
                   "sem bridge no harness, o erro precisa continuar diagnosticável")
            keyClick(Qt.Key_F1)
            tryCompare(scene, "sessionOverlayOpen", false)
            keyClick(Qt.Key_Menu)
            tryCompare(scene, "sessionOverlayOpen", true)
            keyClick(Qt.Key_Menu)
            tryCompare(scene, "sessionOverlayOpen", false)
        }

        function test_menu_key_is_ignored_without_canonical_session() {
            const scene = createActiveSessionScene()
            const shell = scene._activeLauncherShell()
            shell.sessionGameId = ""
            compare(scene.sessionOverlayOpen, false)
            compare(scene.toggleSessionOverlay(), false)
            keyClick(Qt.Key_F1)
            compare(shell.sessionGameId, "")
            compare(scene.sessionOverlayOpen, false)
        }

        function test_return_from_paused_menu_requires_confirmed_resume() {
            const scene = createTemporaryObject(returnScene, harness)
            verify(scene !== null)
            scene.sessionOverlayOpen = true
            scene.sessionOverlayModel = {gameId: "game", sessionId: "session", state: "suspended"}

            verify(scene.requestReturnToGame())
            compare(scene.resumeRequest.actionId, "resume")
            compare(scene.resumeRequest.sessionId, "session")
            verify(scene.sessionOverlayOpen)
            const respond = (state, confirmed) => scene.replyToResume(200, JSON.stringify({
                requestId: scene.resumeRequest.requestId, gameId: "game", sessionId: "session",
                operation: "resume", state: state, accepted: true, confirmed: confirmed
            }))

            respond("suspended", false)
            verify(scene.sessionOverlayOpen)
            verify(scene.sessionOverlayError.indexOf("retomada") >= 0)

            verify(scene.requestReturnToGame())
            respond("running", true)
            verify(!scene.sessionOverlayOpen)
        }

        function test_checkpoint_load_without_core_confirmation_keeps_gallery_open() {
            const scene = createTemporaryObject(returnScene, harness)
            scene.sessionOverlayOpen = true
            scene.sessionOverlayModel = {gameId: "game", sessionId: "session", state: "running"}
            verify(scene.dispatchSessionOverlayAction("resumeCheckpoint", 2, undefined, undefined, "id"))
            scene.replyToResume(200, JSON.stringify({requestId: scene.resumeRequest.requestId,
                gameId: "game", sessionId: "session", operation: "loadState", state: "running",
                slot: 2, accepted: true, confirmed: false, detail: "Confira o progresso."}))
            verify(scene.sessionOverlayOpen)
            compare(scene.sessionOverlayError, "Confira o progresso.")
        }

        function test_checkpoint_requests_have_a_bounded_longer_deadline() {
            const scene = createTemporaryObject(sceneComponent, harness)
            compare(scene.requestDeadline("/session/action", {actionId: "saveAndExit"}), 190000)
            compare(scene.requestDeadline("/session/action", {actionId: "resumeCheckpoint"}), 190000)
            compare(scene.requestDeadline("/journey/event", {event: "save"}), 190000)
            compare(scene.requestDeadline("/session/action", {actionId: "exit"}), 3000)
            compare(scene.requestDeadline("/model", null), 3000)
        }

        function test_exit_offers_checkpoint_only_when_a_free_slot_is_available() {
            const overlay = createTemporaryObject(overlayComponent, harness, {width: 1280, height: 800})
            const requested = []
            overlay.actionRequested.connect(function(actionId) { requested.push(actionId) })
            overlay.setModel({state: "running", focusedAction: "exit",
                saveStates: {saveAvailable: true, nextSlot: 2},
                actions: [{id: "exit", label: "Sair do jogo", enabled: true}]})
            overlay.openOverlay()
            verify(overlay.activateFocused())
            const dialog = findChild(overlay, "launcherSessionExitConfirmation")
            tryCompare(dialog, "opened", true)
            compare(dialog.choice, 0)
            compare(dialog.choices.length, 3)
            dialog.choice = 2
            dialog.activateChoice()
            tryCompare(dialog, "opened", false)
            compare(requested[0], "saveAndExit")

            overlay.setModel({state: "running", focusedAction: "exit",
                saveStates: {saveAvailable: true, nextSlot: null},
                actions: [{id: "exit", label: "Sair do jogo", enabled: true}]})
            verify(overlay.activateFocused())
            tryCompare(dialog, "opened", true)
            compare(dialog.choices.length, 2)
            dialog.reject()
        }

        function test_standard_options_group_play_and_saves_without_duplicate_resume() {
            const overlay = createTemporaryObject(overlayComponent, harness,
                                                  {width: 1024, height: 740, overlayOpen: true})
            overlay.setModel({
                sessionMenuCatalog: true, state: "suspended",
                actions: [
                    {id: "resume", label: "Retomar", enabled: true},
                    {id: "listSaveStates", enabled: false},
                    {id: "exit", enabled: true},
                    {id: "saveState", enabled: false},
                    {id: "pause", label: "Retomar", enabled: true}
                ]
            })
            compare(overlay.actions.map(action => action.id),
                    ["pause", "saveState", "open-controllers", "open-transmission", "exit"])
            const controllers = findChild(overlay, "sessionOverlayControllers")
            verify(controllers !== null)
            verify(!controllers.visible)
        }

        function test_session_menu_respects_layout_order_and_disabled_actions() {
            const overlay = createTemporaryObject(overlayComponent, harness,
                                                  {width: 1024, height: 740, overlayOpen: true})
            verify(overlay !== null)
            overlay.setModel({
                sessionMenuCatalog: true,
                transmissionSettingsAvailable: false,
                actions: [
                    {id: "exit", enabled: true},
                    {id: "saveState", enabled: true}
                ],
                journeyAppearance: {
                    stageId: "osd",
                    sessionMenu: {layout: "horizontal", hideUnavailable: true,
                        actions: ["record-video", "saveState", "exit", "open-transmission"]}
                }
            })
            compare(overlay.menuLayout, "horizontal")
            compare(overlay.actions.map(action => action.id), ["saveState", "exit"])
            verify(overlay.focusAction("saveState"))
            verify(overlay.move("right"))
            compare(overlay.currentActionId, "exit")
        }

        function test_authored_buttons_respect_runtime_capabilities() {
            const overlay = createTemporaryObject(overlayComponent, harness,
                                                  {width: 1024, height: 740, overlayOpen: true})
            verify(overlay !== null)
            const eventFor = (id, eventId, x) => ({
                id: id, kind: "text", sceneAction: eventId,
                layout: {x: x, y: 0.4, width: 0.24, height: 0.18},
                appearance: {text: id, color: "#ffffff"}
            })
            overlay.setModel({
                actions: [{id: "mute", enabled: true}, {id: "record-video", enabled: false}],
                journeyAppearance: {
                    stageId: "osd", appearance: {mode: "authored-scene"},
                    sessionMenu: {layout: "list", useSceneControls: true, hideUnavailable: true},
                    theme: {compiledScene: {views: [{id: "menu", elements: [
                        eventFor("sound", "session-mute", 0.15),
                        eventFor("capture", "session-record-video", 0.45),
                        eventFor("return", "session-close", 0.75)
                    ]}]}}
                }
            })
            const scene = findChild(overlay, "launcherAuthoredSessionMenu")
            tryVerify(() => !!scene?.item && overlay.useDrawnControls)
            compare(scene.item.elements.map(element => element.id), ["sound", "return"])
            actionSpy.target = overlay
            actionSpy.clear()
            verify(!scene.item.runSceneAction("session-record-video"))
            compare(actionSpy.count, 0)
            verify(scene.item.runSceneAction("session-mute"))
            compare(actionSpy.count, 1)
            compare(actionSpy.signalArguments[0][0], "mute")
            overlay.requestPending = true
            verify(overlay.useDrawnControls)
            verify(!scene.item.runSceneAction("session-mute"))
            actionSpy.target = null
        }

        function test_controller_board_opens_on_frontend_and_from_session() {
            const scene = createActiveSessionScene()
            const board = findChild(scene, "launcherControllerBoard")
            verify(board !== null)
            keyClick(Qt.Key_F2)
            tryVerify(() => board.opened)
            scene.controllerModel = {available: true, capacity: 8, revision: "fixture",
                devices: [{id: "pad", name: "Controle de teste", player: 1}]}
            const list = findChild(board, "launcherControllerDevices")
            tryCompare(list, "count", 1)
            const player = findChild(list.contentItem, "launcherAssignPlayer-pad")
            verify(player !== null)
            tryCompare(player, "text", "Jogador 1")
            // A periodic inventory read disables the row while it is in flight.
            tryVerify(() => player.enabled && !board.updating)
            // The clipped list only delivers the click once the row is inside it.
            tryVerify(() => {
                const top = player.mapToItem(list, 0, 0).y
                return board.opened && list.height > 0 && top >= 0
                    && top + player.height <= list.height + 0.5
            }, 3000, "a linha do controle precisa estar dentro da lista visível")
            mouseClick(player)
            tryCompare(board, "selectedDeviceId", "pad")
            const request = createTemporaryObject(controllerRequestSpy, harness, {target: board})
            const ports = findChild(board, "launcherControllerPorts")
            tryCompare(ports, "count", 8)
            const port = ports.itemAt(1)
            tryVerify(() => port?.enabled && port.width > 0 && port.x > ports.itemAt(0).x)
            mouseClick(port)
            tryCompare(request, "count", 1)
            compare(request.signalArguments[0][0], "pad")
            compare(request.signalArguments[0][1], 2)
            keyClick(Qt.Key_Escape)
            tryVerify(() => !board.opened)
            keyClick(Qt.Key_F1)
            tryCompare(scene, "sessionOverlayOpen", true)
            const entry = findChild(scene, "sessionOverlayControllers")
            tryVerify(() => entry?.visible)
            mouseClick(entry)
            tryVerify(() => board.opened && board.sessionActive)
        }

        function test_journey_stage_theme_changes_the_session_consumer() {
            const overlay = createTemporaryObject(overlayComponent, harness,
                {"width": 1280, "height": 800})
            verify(overlay !== null)
            const theme = {
                "highContrast": false,
                "reducedMotion": false,
                "resolved": {"color": {
                    "background": "#010203",
                    "surface": "#121314",
                    "accent": "#cc22dd",
                    "text": "#f0f0f0",
                    "textMuted": "#b0b0b0"
                }},
                "sceneSurfaces": {
                    "slots": {
                        "osd": {"component": "compactOsd"},
                        "saveStates": {"component": "compactSaves"}
                    },
                    "components": {
                        "compactOsd": {"kind": "osd", "items": ["pause"], "maxItems": 1},
                        "compactSaves": {"kind": "saveGallery", "maxItems": 1}
                    }
                }
            }
            const overlayModel = {
                "gameId": "celeste",
                "sessionId": "synthetic-session",
                "state": "suspended",
                "visible": true,
                "focusedAction": "pause",
                "actions": [
                    {"id": "pause", "label": "Retomar", "enabled": true},
                    {"id": "saveState", "label": "Salvar", "enabled": true}
                ],
                "saveStates": {
                    "state": "ready", "available": true, "saveAvailable": true,
                    "loadAvailable": true, "reason": "",
                    "entries": [
                        {"slot": 4, "timestamp": "2026-10-04T12:00:00Z", "available": true},
                        {"slot": 5, "timestamp": "2026-10-04T12:10:00Z", "available": true}
                    ]
                },
                "journeyAppearance": {"stageId": "pause", "theme": theme}
            }
            overlay.setModel(overlayModel)
            overlay.openOverlay()
            compare(String(overlay.accentColor), "#cc22dd")
            compare(overlay.actions.length, 1)
            compare(overlay.actions[0].id, "pause")
            compare(overlay.activeSurfaceSlot, "osd")

            overlay.setModel(Object.assign({}, overlayModel, {
                "journeyAppearance": {"stageId": "saves", "theme": theme}
            }))
            compare(overlay.activeSurfaceSlot, "saveStates")
            const gallery = findChild(overlay, "launcherSessionSaveStateGallery")
            verify(gallery !== null)
            compare(gallery.visibleEntries.length, 1)

            const pagedTheme = Object.assign({}, theme, {sceneSurfaces: {
                slots: {osd: {component: "compactOsd"}},
                components: {compactOsd: {kind: "osd", items: ["pause", "saveState"], maxItems: 1}}
            }})
            overlay.setModel(Object.assign({}, overlayModel, {
                journeyAppearance: {stageId: "pause", theme: pagedTheme}
            }))
            compare(overlay.actions.length, 2)
            compare(overlay.visibleActions.length, 1)
            verify(overlay.move("right"))
            compare(overlay.visibleActions[0].id, "saveState")
            compare(overlay.currentActionId, "saveState")
        }

        function test_model_refresh_keeps_the_action_the_user_moved_to() {
            const overlay = createTemporaryObject(overlayComponent, harness,
                {"width": 1280, "height": 800})
            verify(overlay !== null)
            const model = {
                "state": "running", "focusedAction": "saveState",
                "actions": [
                    {"id": "saveState", "label": "Galeria de saves", "enabled": true},
                    {"id": "pause", "label": "Pausar", "enabled": true},
                    {"id": "exit", "label": "Sair do jogo", "enabled": true}
                ]
            }
            overlay.setModel(model)
            overlay.openOverlay()
            compare(overlay.actions[overlay.selectedIndex].id, "saveState")

            verify(overlay.move("right"))
            compare(overlay.actions[overlay.selectedIndex].id, "pause")
            // A sessão republica o estado enquanto o overlay está aberto.
            overlay.setModel(Object.assign({}, model))
            compare(overlay.actions[overlay.selectedIndex].id, "pause",
                    "a atualização do estado devolveu o foco à ação inicial")

            // Ação que sumiu do modelo: o foco volta ao inicial, não a um índice órfão.
            overlay.setModel(Object.assign({}, model, {"actions": [model.actions[0], model.actions[2]]}))
            compare(overlay.actions[overlay.selectedIndex].id, "saveState")
        }

        function test_exit_confirmation_is_operable_by_keyboard_and_defaults_to_cancel() {
            const overlay = createTemporaryObject(overlayComponent, harness,
                {"width": 1280, "height": 800})
            verify(overlay !== null)
            const requested = []
            overlay.actionRequested.connect(function(actionId) { requested.push(actionId) })
            overlay.setModel({
                "state": "suspended", "focusedAction": "exit",
                "actions": [
                    {"id": "pause", "label": "Retomar", "enabled": true},
                    {"id": "exit", "label": "Sair do jogo", "enabled": true}
                ]
            })
            overlay.openOverlay()
            verify(overlay.activateFocused())
            const dialog = findChild(overlay, "launcherSessionExitConfirmation")
            verify(dialog !== null, "a confirmação de saída não foi encontrada")
            tryCompare(dialog, "opened", true)
            compare(dialog.choice, 0, "o foco da confirmação precisa nascer em Cancelar")

            dialog.activateChoice()
            tryCompare(dialog, "opened", false)
            compare(requested.length, 0, "Cancelar não pode pedir o encerramento")

            verify(overlay.activateFocused())
            tryCompare(dialog, "opened", true)
            compare(dialog.choice, 0, "reabrir precisa voltar o foco para Cancelar")
            dialog.choice = 1
            dialog.activateChoice()
            tryCompare(dialog, "opened", false)
            compare(requested.length, 1)
            compare(requested[0], "exit")
        }

        function test_action_labels_state_and_unavailable_reason_are_readable() {
            const overlay = createTemporaryObject(overlayComponent, harness,
                {"width": 1280, "height": 800})
            verify(overlay !== null)
            overlay.setModel({
                "state": "running", "focusedAction": "rewind",
                "actions": [
                    {"id": "rewind", "label": "Rebobinar", "enabled": false,
                     "reason": "O adapter não declarou suporte para esta ação."},
                    {"id": "pause", "label": "Pausar", "enabled": true}
                ]
            })
            overlay.openOverlay()
            compare(overlay.stateLabel("running"), "em jogo")
            compare(overlay.stateLabel("suspended"), "pausado")
            compare(overlay.focusedReason,
                    "Rebobinar: O adapter não declarou suporte para esta ação.")
            verify(overlay.move("right"))
            compare(overlay.focusedReason, "")
        }

        function test_session_bezel_reports_launch_configuration_without_claiming_pixels() {
            const peripherals = createTemporaryObject(peripheralsComponent, harness,
                {"width": 1280, "height": 800})
            verify(peripherals !== null)
            const resourceId = "asset://bezels/org.test.bezel@1.2.3-" + "a".repeat(64) + ".png"
            peripherals.setModel({
                "state": "ready",
                "selectedBezel": resourceId,
                "appliedBezel": null,
                "bezelExecutionState": "launch-configured-unconfirmed",
                "bezelApplyMode": "next-launch",
                "bezels": [{
                    "id": resourceId,
                    "label": "Bezel de teste",
                    "assetUrl": resourceId,
                    "available": true,
                    "compatible": true,
                    "selected": true,
                    "applied": false,
                    "origin": "custom-theme",
                    "version": "1.2.3",
                    "license": "CC-BY-4.0",
                    "applyMode": "next-launch",
                    "executionState": "launch-configured-unconfirmed",
                    "reason": "runtime e pixels ainda não confirmados"
                }]
            })
            peripherals.openSurface()
            const execution = findChild(peripherals, "sessionBezelExecutionStatus")
            verify(execution !== null)
            verify(execution.text.indexOf("ainda não confirmaram") >= 0, execution.text)
            verify(execution.text.indexOf("próximo launch") >= 0, execution.text)
            const catalog = findChild(peripherals, "sessionBezelCatalog")
            verify(catalog !== null)
            compare(catalog.count, 1)
            verify(catalog.itemAt(0).text.indexOf("CC-BY-4.0") >= 0)
            verify(catalog.itemAt(0).text.indexOf("selecionado") >= 0)
        }

        function test_exit_requests_confirmation_before_dispatch() {
            const overlay = createTemporaryObject(overlayComponent, harness,
                {"width": 900, "height": 640})
            verify(overlay !== null)
            overlay.setModel({
                "gameId": "celeste",
                "sessionId": "synthetic-session",
                "state": "running",
                "visible": true,
                "focusedAction": "exit",
                "actions": [
                    {"id": "exit", "label": "Sair do jogo", "enabled": true}
                ]
            })
            overlay.openOverlay()
            actionSpy.target = overlay
            actionSpy.clear()

            verify(overlay.activateFocused())
            const confirmation = findChild(overlay, "launcherSessionExitConfirmation")
            verify(confirmation !== null)
            tryCompare(confirmation, "visible", true)
            confirmation.reject()
            compare(actionSpy.count, 0)

            verify(overlay.activateFocused())
            confirmation.accept()
            compare(actionSpy.count, 1)
            compare(actionSpy.signalArguments[0][0], "exit")
        }
    }

    Component { id: controllerRequestSpy; SignalSpy { signalName: "playerRequested" } }
}
