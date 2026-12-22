// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtTest
import "../../../src/steamzero/ui/qml/launcher"

Item {
    id: harness
    width: 1100
    height: 820

    property var checkpointTransport: null
    property var currentReply: null
    property var requests: []
    property var delayedResponse: null
    property bool delayNextPlay: false
    property string launchedGameId: ""
    property var nextView: ({
        "active": true,
        "journeyId": "org.steamzero.qml-journey",
        "journeyName": "Jornada QML",
        "menuId": "platforms",
        "menuName": "Plataformas",
        "generation": 0,
        "selectedItemId": "nes",
        "scrollPosition": 0,
        "focusId": "row:nes",
        "canGoBack": false,
        "sourceState": "available",
        "resultState": "available",
        "totalCount": 2,
        "resultCount": 2,
        "items": [
            {"id": "nes", "title": "NES"},
            {"id": "snes", "title": "Super Nintendo"}
        ],
        "availableEvents": [
            {"event": "select", "action": "navigate", "label": "Abrir"},
            {"event": "route", "connectionId": "platforms-years",
             "action": "navigate", "label": "Explorar por ano"}
        ],
        "facets": [],
        "diagnosticCode": "",
        "diagnosticMessage": "",
        "recoveryAction": ""
    })
    property var cinemaScene: ({
        "focusId": "library:celeste",
        "selected": 0,
        "items": [],
        "layoutId": "journeyCovers",
        "layouts": {"journeyCovers": {"entries": [
            {"x": 120, "y": 80, "width": 300, "height": 420,
             "scale": 1, "opacity": 1, "z": 0, "highlighted": true}
        ]}},
        "performanceTier": "balanced",
        "theme": {
            "resolutionState": "resolved",
            "sceneResolutionState": "resolved",
            "compiledScene": {"views": [{"id": "gamelist", "elements": [
                {"id": "xml-heading", "kind": "text", "text": "Cena XML executada",
                 "layout": {"x": 0.08, "y": 0.08, "width": 0.42, "height": 0.08},
                 "appearance": {}}
            ]}]},
            "highContrast": false,
            "reducedMotion": false,
            "resolved": {
                "color": {"accent": "#cc22dd", "text": "#112233", "textMuted": "#445566"},
                "motion": {"durationNormal": 345},
                "performance": {"defaultTier": "balanced"}
            },
            "effects": {
                "contextualBackdrop": [
                    {"type": "vignette", "parameters": {"color": "#000000", "strength": 0.4}}
                ],
                "focusedCover": [],
                "peripheralCover": []
            }
        }
    })

    LauncherJourney {
        id: journey
        anchors.fill: parent
        view: harness.nextView
        requestFunction: function(method, path, body, done) {
            if (harness.checkpointTransport && path.startsWith("/session"))
                return harness.checkpointTransport(method, path, body, done)
            if (method === "GET" && path === "/journey/current") {
                if (harness.currentReply !== null) {
                    done(harness.currentReply.status, harness.currentReply.text)
                    return true
                }
                done(200, JSON.stringify(harness.nextView))
                return true
            }
            if (method === "GET" && path.indexOf("/cinema?") === 0) {
                done(200, JSON.stringify(Object.assign({}, harness.cinemaScene, {
                    "focusId": journey.cinemaFocusId,
                    "journeyId": journey.view.journeyId,
                    "menuId": journey.view.menuId,
                    "journeyGeneration": journey.view.generation,
                    "layoutId": "journeyCovers"
                })))
                return true
            }
            harness.requests = harness.requests.concat([body])
            if (body.event === "select") {
                done(200, JSON.stringify({
                    "requestId": body.requestId,
                    "state": "navigated",
                    "view": {
                        "active": true,
                        "journeyId": "org.steamzero.qml-journey",
                        "journeyName": "Jornada QML",
                        "menuId": "games",
                        "menuName": "Jogos",
                        "generation": Number(body.generation) + 1,
                        "selectedItemId": "game:celeste",
                        "scrollPosition": 0,
                        "focusId": "row:celeste",
                        "canGoBack": true,
                        "sourceState": "available",
                        "resultState": "available",
                        "totalCount": 1,
                        "resultCount": 1,
                        "items": [
                            {"id": "game:celeste", "gameId": "celeste", "title": "Celeste"}
                        ],
                        "availableEvents": [{"event": "play", "action": "launch", "label": "Jogar"}],
                        "facets": [{
                            "fieldId": "year",
                            "label": "Ano",
                            "type": "integer",
                            "selected": false,
                            "options": [
                                {"kind": "all", "label": "Todos", "count": 1},
                                {"kind": "value", "value": 2018, "label": "2018", "count": 1}
                            ]
                        }],
                        "diagnosticCode": "",
                        "diagnosticMessage": "",
                        "recoveryAction": ""
                    }
                }))
                return true
            }
            if (body.event === "play" && harness.delayNextPlay) {
                harness.delayNextPlay = false
                harness.delayedResponse = done
                return true
            }
            if (body.event === "play") {
                done(200, JSON.stringify({
                    "requestId": body.requestId,
                    "state": "operation-request",
                    "operationRequest": {
                        "action": "launch",
                        "gameId": "celeste",
                        "focusId": "library:celeste"
                    }
                }))
                return true
            }
            if (body.event === "open-saves") {
                done(200, JSON.stringify({
                    "requestId": body.requestId,
                    "state": "operation-confirmed",
                    "saveStates": {
                        "state": "ready",
                        "available": true,
                        "saveAvailable": true,
                        "loadAvailable": true,
                        "reason": "",
                        "entries": [{
                            "slot": 4,
                            "timestamp": "2026-10-04T12:00:00Z",
                            "available": true,
                            "compatibility": "native"
                        }]
                    },
                    "view": Object.assign({}, journey.view, {
                        "generation": Number(body.generation) + 1
                    })
                }))
                return true
            }
            if (body.event === "load") {
                done(200, JSON.stringify({
                    requestId: body.requestId,
                    state: "operation-pending",
                    operationResult: {operation: "loadState", confirmed: false},
                    diagnosticMessage: "Confira o progresso no jogo.",
                    view: journey.view
                }))
                return true
            }
            if (body.event === "exit") {
                done(200, JSON.stringify({
                    "requestId": body.requestId,
                    "state": "operation-pending",
                    "diagnosticCode": "JOURNEY-SESSION-EXIT-PENDING",
                    "diagnosticMessage": "aguardando closed",
                    "view": journey.view
                }))
                return true
            }
            if (body.event === "route" && body.connectionId === "platforms-years") {
                done(200, JSON.stringify({
                    "requestId": body.requestId,
                    "state": "navigated",
                    "view": Object.assign({}, harness.nextView, {
                        "menuId": "years",
                        "menuName": "Anos",
                        "generation": Number(body.generation) + 1,
                        "selectedItemId": "emulation:celeste",
                        "items": [{"id": "emulation:celeste", "gameId": "celeste", "title": "Celeste"}]
                    })
                }))
                return true
            }
            done(200, JSON.stringify({
                "requestId": body.requestId,
                "state": "filtered",
                "view": Object.assign({}, journey.view, {
                    "generation": Number(body.generation) + 1,
                    "filters": {"year": 2018},
                    "selected": true
                })
            }))
            return true
        }
        onLaunchRequested: function(gameId, _focusId) { harness.launchedGameId = gameId }
    }

    LauncherCinema {
        id: cinema
        x: 0
        y: 0
        width: 1
        height: 1
        visible: false
        scene: harness.cinemaScene
    }

    TestCase {
        name: "LauncherJourneyKeyboardAndTheme"
        when: windowShown

        function test_authored_exit_continues_after_the_next_menu_opens() {
            const element = {
                id: "exit-logo-label", kind: "text", text: "Saída",
                origin: {kind: "steamzero-scene-authoring-v2"},
                layout: {x: 0.2, y: 0.4, width: 0.3, height: 0.1},
                appearance: {},
                on: {exit: [
                    {duration: 0, animations: [{property: "alpha", to: 1}]},
                    {duration: 1.8, animations: [{property: "alpha", to: 0}]}
                ]}
            }
            const outgoing = Object.assign({}, harness.nextView, {
                appearance: {mode: "authored-scene"},
                theme: {compiledScene: {views: [{id: "authored", elements: [element]}]}}
            })
            journey.applyView(outgoing)
            tryVerify(() => !!findChild(journey, "launcherJourneyAuthoredScene")?.elementAt(0))
            verify(journey.applyView(Object.assign({}, harness.nextView, {menuId: "new-menu"})))
            compare(journey.view.menuId, "new-menu")
            verify(!!journey.authoredExit)
            const exit = findChild(journey, "launcherJourneyAuthoredExit")
            tryVerify(() => exit?.exiting)
            verify(exit.elementAt(0).parent.opacity > 0)
            journey.forceActiveFocus()
            keyClick(Qt.Key_Down)
            tryCompare(journey, "currentIndex", 1)
            verify(exit.exiting)
            tryVerify(() => journey.authoredExit === null, 3000)
            journey.applyView(harness.nextView)
        }

        function test_authored_route_rows_and_letter_index_receive_keyboard_input() {
            const saved = harness.nextView
            const request = journey.requestFunction
            let routeBody = null
            try {
                journey.requestFunction = function(_method, _path, body, done) {
                    routeBody = body
                    done(200, JSON.stringify({requestId: body.requestId}))
                }
                journey.applyView(Object.assign({}, saved, {
                    readModelId: "journey.routes",
                    selectedItemId: "first",
                    canGoBack: true,
                    items: [{id: "first", title: "Arcade"}, {id: "next", title: "Consoles"}],
                    appearance: {mode: "authored-scene"},
                    theme: {reducedMotion: true, compiledScene: {views: [{
                        id: "categories", elements: [{
                            id: "current", kind: "text", binding: {source: "item", field: "title", titleOffset: 0},
                            layout: {x: 0.1, y: 0.2, width: 0.4, height: 0.08}, appearance: {}
                        }, {
                            id: "index", kind: "text", binding: {source: "scene", field: "indexLetter"},
                            layout: {x: 0.6, y: 0.2, width: 0.2, height: 0.08}, appearance: {indexOverlay: true}
                        }]
                    }]}}
                }))
                const scene = findChild(journey, "launcherJourneyAuthoredScene")
                verify(scene !== null)
                tryCompare(scene, "activeFocus", true)
                keyClick(Qt.Key_PageUp)
                compare(journey.activeItem.id, "next")
                compare(scene.indexLetter, "C")
                keyClick(Qt.Key_Escape)
                compare(scene.indexLetter, "")
                compare(routeBody, null)
                keyClick(Qt.Key_Return)
                verify(routeBody !== null)
                compare(routeBody.event, "route")
                compare(routeBody.connectionId, "next")
                compare(routeBody.recordId, "next")
                routeBody = null
                const titleBox = scene.geometryFor(scene.focusableElements[0])
                mouseClick(scene, titleBox.x + titleBox.width / 2, titleBox.y + titleBox.height / 2)
                verify(routeBody !== null)
                compare(routeBody.connectionId, "next")
                const showList = findChild(journey, "journeyAuthoredList")
                verify(showList.visible && showList.width >= journey.minimumInteractiveTarget)
                mouseClick(showList)
                tryCompare(journey, "showAuthoredScene", false)
                compare(journey.activeItem.id, "next")
                const showScene = findChild(journey, "journeyCinemaToggle")
                mouseClick(showScene)
                tryCompare(journey, "showAuthoredScene", true)
            } finally {
                journey.requestFunction = request
                journey.applyView(saved)
            }
        }

        function test_selection_audio_waits_for_the_confirmed_record() {
            const savedCinema = harness.cinemaScene
            const savedFocus = cinema.currentFocus
            const items = [{id: "first"}, {id: "second"}, {id: "third"}]
            const theme = Object.assign({}, savedCinema.theme, {compiledScene: {views: [{
                id: "gamelist", elements: [{id: "cue", kind: "audio",
                    source: "file:///fixture/launcher-track.wav",
                    layout: {x: 0.1, y: 0.1, width: 0.4, height: 0.1},
                    playback: {volume: 0, delayMs: 10000, event: "highlightEnter"}}]
            }]}})
            function present(focus, index) {
                harness.cinemaScene = Object.assign({}, savedCinema, {
                    focusId: focus, selected: index, items: items, theme: theme
                })
            }
            try {
                cinema.currentFocus = "first"
                present("first", 0)
                cinema.visible = true
                const shared = findChild(cinema, "launcherCinemaXmlScene")
                tryVerify(() => shared.elementAt(0) !== null)
                const track = shared.elementAt(0)
                tryCompare(shared, "d_lastConfirmedSelection", "first")
                compare(track.playbackState, "waiting")
                verify(!track.selectionTriggered)

                cinema.currentFocus = "third"
                present("second", 1)
                tryCompare(track, "playbackState", "idle")
                verify(!track.selectionTriggered)
                present("third", 2)
                tryCompare(track, "selectionTriggered", true)

                cinema.visible = false
                tryCompare(track, "playbackState", "idle")
                cinema.visible = true
                present("third", 2)
                tryCompare(track, "playbackState", "waiting")
                verify(!track.selectionTriggered)
            } finally {
                cinema.visible = false
                cinema.currentFocus = savedFocus
                harness.cinemaScene = savedCinema
            }
        }

        function test_authored_action_uses_the_journey_request_and_rejects_reentry() {
            const savedCinema = harness.cinemaScene
            const item = {id: "game:celeste", gameId: "celeste", title: "Celeste"}
            try {
                journey.applyView(Object.assign({}, harness.nextView, {
                    menuId: "games", generation: 3, items: [item], selectedItemId: item.id,
                    canGoBack: true,
                    availableEvents: [{event: "play", action: "launch", label: "Jogar"},
                                      {event: "open-saves", action: "open-saves", label: "Saves"}],
                    sessionCapabilities: {"open-saves": {available: false}}
                }))
                const theme = Object.assign({}, savedCinema.theme, {compiledScene: {views: [{
                    id: "gamelist", elements: [{id: "jogar", kind: "boundText", sceneAction: "play",
                        binding: {source: "item", field: "title", valueType: "string"},
                        layout: {x: 0.1, y: 0.1, width: 0.4, height: 0.1}, fallbackText: "Jogar"}]
                }]}})
                harness.cinemaScene = Object.assign({}, savedCinema, {items: [item], theme: theme})
                journey.cinemaMode = true
                const scene = findChild(journey, "launcherCinemaXmlScene")
                tryVerify(() => scene.visible && !!scene.elementAt(0)?.available)
                compare(scene.elementAt(0).text, "Celeste")
                verify(!scene.runSceneAction("open-saves"))
                verify(!scene.runSceneAction("retry"))
                tryVerify(() => scene.activeFocus && scene.currentFocusId === "jogar")
                harness.delayNextPlay = true
                keyClick(Qt.Key_Return)
                compare(harness.requests.length, 1)
                const request = harness.requests[0]
                compare(request.event, "play")
                compare(request.recordId, item.id)
                compare(request.menuId, "games")
                compare(request.generation, 3)
                verify(journey.busy)
                verify(!scene.runSceneAction("play"))
                scene.sceneActionRequested("play")
                compare(harness.requests.length, 1)
                harness.delayedResponse(200, JSON.stringify({requestId: request.requestId,
                    state: "operation-request", operationRequest: {
                        action: "launch", gameId: "celeste", focusId: "library:celeste"}}))
                compare(harness.launchedGameId, "celeste")
                verify(scene.runSceneAction("back"))
                compare(harness.requests[1].event, "back")
                verify(harness.requests[1].recordId === undefined)
            } finally {
                journey.cinemaMode = false
                journey.applyView(harness.nextView)
                journey.busy = false
                harness.cinemaScene = savedCinema
                harness.requests = []
                harness.delayedResponse = null
                harness.delayNextPlay = false
                harness.launchedGameId = ""
            }
        }

        function test_checkpoint_responses_stay_with_the_current_request() {
            const gallery = {checkpoints: true, entries: [], nextSlot: 0}
            const request = {actionId: "newCheckpoint", requestId: "one"}
            const receipt = {requestId: "one", accepted: true, gameId: "game", sessionId: "session",
                operation: "saveState", slot: 0, confirmed: true}
            let callbacks = []
            harness.checkpointTransport = function(method, path, body, done) {
                callbacks.push(done)
                return true
            }
            try {
                journey.saveGameId = "game"
                journey.saveSessionId = "session"
                journey.saveGallery = gallery
                journey.checkpointRequest("/session/action", request, true)
                callbacks.shift()(200, JSON.stringify(Object.assign({}, receipt, {requestId: "other"})))
                compare(callbacks.length, 0)
                verify(!journey.busy && journey.messageIsError)

                journey.checkpointRequest("/session/action", request, true)
                callbacks.shift()(200, "null")
                verify(!journey.busy && journey.messageIsError)

                journey.checkpointRequest("/session/action", request, true)
                callbacks.shift()(200, JSON.stringify(receipt))
                compare(callbacks.length, 1)
                journey.saveGallery = null
                callbacks.shift()(200, JSON.stringify({overlay: {sessionId: "session",
                    gameId: "game", saveStates: gallery}}))
                compare(journey.saveGallery, null)
                verify(!journey.busy)

                journey.saveGallery = gallery
                journey.checkpointRequest("/session/action", request, true)
                callbacks.shift()(200, JSON.stringify(receipt))
                callbacks.shift()(200, JSON.stringify({overlay: {sessionId: "other",
                    gameId: "game", saveStates: {entries: [], nextSlot: 1}}}))
                compare(journey.saveGallery.nextSlot, 0)
                verify(!journey.busy && journey.messageIsError)

                journey.checkpointRequest("/session/action", request, true)
                callbacks.shift()(200, JSON.stringify(receipt))
                callbacks.shift()(200, JSON.stringify({overlay: {sessionId: "session",
                    gameId: "game", saveStates: {entries: [{slot: 0, available: true}], nextSlot: 1}}}))
                compare(journey.saveGallery.nextSlot, 1)
                verify(!journey.busy && !journey.messageIsError)

                const load = {actionId: "resumeCheckpoint", requestId: "load", slot: 0}
                const currentGallery = journey.saveGallery
                journey.checkpointRequest("/session/action", load, true)
                callbacks.shift()(200, JSON.stringify({requestId: "load", accepted: true,
                    gameId: "game", sessionId: "session", operation: "loadState", slot: 0,
                    confirmed: false, detail: "Confira o progresso."}))
                compare(journey.saveGallery, currentGallery)
                compare(journey.message, "Confira o progresso.")
                verify(!journey.busy)
            } finally {
                harness.checkpointTransport = null
                journey.saveGallery = null
                journey.saveSessionId = ""
                journey.saveGameId = ""
                journey.busy = false
                journey.message = ""
                journey.messageIsError = false
            }
        }

        function test_cinema_only_builds_native_nodes_for_recipe_layouts() {
            const original = harness.cinemaScene
            const native = findChild(cinema, "cinemaNativeComposition")
            verify(native !== null)
            compare(native.entryCount, 0)
            try {
                const label = {kind: "text", id: "label", text: "Celeste", x: 0, y: 0, visible: true,
                    color: "#ffffff", opacity: 1, fontFamily: "sans-serif", fontPixelSize: 16,
                    fontWeight: 400, fontItalic: false, horizontalAlignment: "AlignLeft",
                    verticalAlignment: "AlignVCenter"}
                harness.cinemaScene = Object.assign({}, original, {
                    layouts: {journeyCovers: {kind: "wheel", entries: [label]}}
                })
                tryCompare(native, "entryCount", 1)
                tryVerify(() => native.entryAt(0)?.text === "Celeste")
            } finally {
                harness.cinemaScene = original
            }
            tryCompare(native, "entryCount", 0)
            compare(cinema.entries.length, 1)
        }

        function test_keyboard_facets_theme_and_stale_response_recovery() {
            journey.forceActiveFocus(Qt.OtherFocusReason)
            tryVerify(function() { return journey.activeFocus }, 2000,
                      "LauncherJourney precisa receber foco antes das teclas")
            compare(journey.items.length, 2)
            compare(cinema.motionDuration, 345)
            compare(String(cinema.accentColor), "#cc22dd")
            compare(String(cinema.primaryTextColor), "#112233")
            compare(cinema.contextualEffectStack.length, 1)
            compare(cinema.contextualEffectStack[0].type, "vignette")

            keyClick(Qt.Key_Down)
            compare(journey.currentIndex, 1)
            keyClick(Qt.Key_Return)
            compare(harness.requests.length, 1)
            compare(harness.requests[0].event, "select")
            compare(harness.requests[0].recordId, "snes")
            compare(journey.view.menuId, "games")
            compare(journey.items[0].gameId, "celeste")

            journey.chooseFacet("year", {"kind": "value", "value": 2018})
            compare(harness.requests[1].event, "facet")
            compare(harness.requests[1].fieldId, "year")
            compare(harness.requests[1].value, 2018)

            journey.cinemaMode = true
            tryVerify(function() { return journey.cinemaScene !== null })
            const cinemaComponent = findChild(journey, "journeyCinema")
            verify(cinemaComponent !== null)
            compare(journey.cinemaScene.menuId, "games")
            compare(journey.cinemaScene.theme.resolved.color.accent, "#cc22dd")
            compare(cinemaComponent.activeLayout.entries[0].width, 300)
            compare(cinemaComponent.externalSceneAvailable, true)
            compare(cinemaComponent.externalViewData.id, "gamelist")
            compare(findChild(cinemaComponent, "launcherCinemaXmlScene").drawnCount, 1)
            compare(journey.cinemaMode, true)

            harness.delayNextPlay = true
            verify(journey.playCurrent())
            verify(typeof harness.delayedResponse === "function")
            const staleResponse = harness.delayedResponse
            verify(journey.refresh())
            staleResponse(200, JSON.stringify({
                "requestId": "late",
                "state": "operation-unavailable",
                "diagnosticCode": "STALE",
                "diagnosticMessage": "resposta atrasada"
            }))
            compare(journey.view.menuId, "platforms")
            compare(journey.message, "")
            compare(journey.busy, false)

            journey.view = Object.assign({}, harness.nextView, {
                "menuId": "games",
                "menuName": "Jogos",
                "generation": 3,
                "selectedItemId": "game:celeste",
                "items": [{"id": "game:celeste", "gameId": "celeste", "title": "Celeste"}],
                "availableEvents": [
                    {"event": "play", "action": "launch", "label": "Jogar"},
                    {"event": "open-saves", "action": "open-saves", "label": "Saves"},
                    {"event": "save", "action": "save", "label": "Salvar"},
                    {"event": "load", "action": "load", "label": "Carregar"}
                ],
                "sessionCapabilities": {
                    "open-saves": {"available": true, "reason": ""},
                    "save": {"available": true, "reason": ""},
                    "load": {"available": true, "reason": ""}
                },
                "facets": []
            })
            journey.forceActiveFocus(Qt.OtherFocusReason)
            keyClick(Qt.Key_P)
            compare(harness.requests[harness.requests.length - 1].event, "play")
            verify(journey.playCurrent())
            compare(harness.launchedGameId, "celeste")

            const savesButton = findChild(journey, "journeySessionEvent_open-saves")
            verify(savesButton !== null)
            verify(savesButton.enabled)
            const footer = findChild(journey, "journeyFooter")
            verify(footer !== null)
            verify(waitForPolish(footer, 3000), "o footer precisa concluir o layout antes do toque")
            verify(savesButton.width > 0 && savesButton.height > 0)
            mousePress(savesButton, savesButton.width / 2, savesButton.height / 2)
            verify(savesButton.pressed, "o botão de saves precisa receber o toque real")
            mouseRelease(savesButton, savesButton.width / 2, savesButton.height / 2)
            tryVerify(function() { return journey.saveGallery !== null })
            verify(findChild(journey, "journeySavesDialog").visible)
            const saveButton = findChild(journey, "journeySaveSlotSave")
            verify(saveButton !== null && saveButton.enabled)
            journey.saveSlot = 7
            mouseClick(saveButton)
            compare(harness.requests[harness.requests.length - 1].event, "save")
            compare(harness.requests[harness.requests.length - 1].slot, 7)

            const loadButton = findChild(journey, "journeySaveLoad_4")
            verify(loadButton !== null && loadButton.enabled)
            mouseClick(loadButton)
            compare(harness.requests[harness.requests.length - 1].event, "load")
            compare(harness.requests[harness.requests.length - 1].slot, 4)
            compare(journey.message, "Confira o progresso no jogo.")
            verify(!journey.messageIsError)

            journey.view = Object.assign({}, harness.nextView, {
                "availableEvents": [
                    {"event": "select", "action": "navigate", "label": "Abrir"},
                    {"event": "route", "connectionId": "platforms-years",
                     "action": "navigate", "label": "Explorar por ano"}
                ]
            })
            journey.currentIndex = 0
            const routeButton = findChild(journey, "journeyRoute_platforms-years")
            verify(routeButton !== null && routeButton.enabled)
            mouseClick(routeButton)
            compare(harness.requests[harness.requests.length - 1].event, "route")
            compare(harness.requests[harness.requests.length - 1].connectionId, "platforms-years")
            compare(journey.view.menuId, "years")

            journey.view = Object.assign({}, harness.nextView, {
                "menuId": "games",
                "menuName": "Jogos",
                "generation": 4,
                "selectedItemId": "emulation:celeste",
                "items": [{"id": "emulation:celeste", "gameId": "celeste", "title": "Celeste"}],
                "availableEvents": [{"event": "exit", "action": "exit", "label": "Sair do jogo"}],
                "sessionCapabilities": {"exit": {"available": true, "reason": ""}},
                "saveBeforeExitAvailable": true,
                "facets": []
            })
            const beforeExit = harness.requests.length
            const exitButton = findChild(journey, "journeySessionEvent_exit")
            verify(exitButton !== null && exitButton.enabled)
            mouseClick(exitButton)
            const confirmation = findChild(journey, "journeyExitConfirmation")
            verify(confirmation !== null)
            tryCompare(confirmation, "visible", true)
            compare(harness.requests.length, beforeExit)
            confirmation.reject()
            compare(harness.requests.length, beforeExit)
            mouseClick(exitButton)
            const saveExit = findChild(journey, "journeySaveAndExit")
            verify(saveExit !== null && saveExit.visible)
            saveExit.clicked()
            compare(harness.requests.length, beforeExit + 1)
            compare(harness.requests[harness.requests.length - 1].event, "exit")
            compare(harness.requests[harness.requests.length - 1].confirmed, true)
            compare(harness.requests[harness.requests.length - 1].saveBeforeExit, true)
            compare(journey.message.indexOf("aguardando") >= 0, true)
        }

        function test_refresh_failure_does_not_resurrect_an_old_launch_error_data() {
            return [
                {tag: "malformed-json", status: 200, text: "{",
                    code: "JOURNEY-LAUNCHER-RESPONSE-002"},
                {tag: "null-json", status: 200, text: "null",
                    code: "JOURNEY-LAUNCHER-RESPONSE-002"},
                {tag: "http-unavailable", status: 503, text: "unavailable",
                    code: "JOURNEY-LAUNCHER-OFFLINE-001"},
                {tag: "inactive-view", status: 200,
                    text: JSON.stringify({active: false, diagnosticMessage: "Fonte indisponível"}),
                    code: "Fonte indisponível"}
            ]
        }

        function test_refresh_failure_does_not_resurrect_an_old_launch_error(data) {
            journey.cinemaMode = false
            journey.view = harness.nextView
            journey.showLaunchError("OLD-LAUNCH-REFUSED")
            harness.currentReply = {status: data.status, text: data.text}
            verify(journey.refresh())
            compare(journey.busy, false)
            verify(journey.message.indexOf(data.code) >= 0)
            compare(journey.pendingLaunchError, "",
                    "a causa atual substituiu a recusa antiga; ela não pode ressurgir")
            const recovered = Object.assign({}, harness.nextView, {
                selectedItemId: "snes", focusId: "row:snes", scrollPosition: 42
            })
            harness.currentReply = {status: 200, text: JSON.stringify(recovered)}
            verify(journey.refresh())
            compare(journey.message, "")
            compare(journey.messageIsError, false)
            compare(journey.view.selectedItemId, "snes")
            compare(journey.currentIndex, 1)
            compare(journey.view.scrollPosition, 42)
            harness.currentReply = null
        }

        function test_valid_refresh_publishes_a_launch_error_only_once() {
            harness.currentReply = null
            journey.showLaunchError("CURRENT-LAUNCH-REFUSED")
            verify(journey.refresh())
            compare(journey.message, "CURRENT-LAUNCH-REFUSED")
            compare(journey.messageIsError, true)
            compare(journey.pendingLaunchError, "")
            verify(journey.refresh())
            compare(journey.message, "")
            compare(journey.messageIsError, false)
        }

        function test_many_facets_stay_inside_the_window() {
            const facets = []
            for (let i = 0; i < 12; ++i) {
                facets.push({
                    "fieldId": "field" + i,
                    "label": "Campo " + i,
                    "type": "string",
                    "selected": false,
                    "options": [{"kind": "all", "label": "Todos", "count": 0}]
                })
            }
            journey.view = Object.assign({}, harness.nextView, {
                "menuId": "genres",
                "menuName": "Gêneros",
                "generation": 8,
                "items": [],
                "resultCount": 0,
                "totalCount": 12,
                "canGoBack": true,
                "facets": facets
            })
            const bar = findChild(journey, "journeyFacets")
            const count = findChild(journey, "journeyResultCount")
            const empty = findChild(journey, "journeyEmptyTitle")
            const last = findChild(journey, "journeyFacet_field11")
            verify(bar !== null && count !== null && empty !== null && last !== null)
            tryVerify(function() { return bar.width > 0 && last.width > 0 && empty.width > 0 })
            verify(bar.width <= journey.width)
            const countPos = count.mapToItem(journey, 0, 0)
            const emptyPos = empty.mapToItem(journey, 0, 0)
            const lastPos = last.mapToItem(journey, 0, 0)
            verify(countPos.x >= 0)
            verify(countPos.x + count.width <= journey.width + 1)
            verify(emptyPos.x >= -1)
            verify(emptyPos.x + empty.width <= journey.width + 1)
            verify(lastPos.x >= 0)
            verify(lastPos.x + last.width <= journey.width + 1)
        }
    }
}
