// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."

FocusScope {
    id: journey
    clip: true

    property var view: null
    property var controllerDevices: []
    property var minecraftPlayers: []
    property bool minecraftAvailable: false
    property bool minecraftMatchRunning: false
    property var requestFunction: null
    property bool busy: false
    property string message: ""
    property bool messageIsError: false
    property int requestSequence: 0
    property int cinemaRequestSequence: 0
    property int currentIndex: 0
    property bool cinemaMode: false
    property bool preferAuthoredScene: true
    property var cinemaScene: null
    property var saveGallery: null
    property var saveAppearance: ({})
    property string saveGameId: ""
    property string saveSessionId: ""
    readonly property bool modernCheckpointGallery: saveGallery !== null
        && (saveGallery.checkpoints === true || saveAppearance.appearance?.mode === "authored-scene")
    readonly property var checkpointEvents: ({
        create: supportsEvent("save") && sessionEventAvailable("save"),
        resume: supportsEvent("load") && sessionEventAvailable("load")
    })
    onSaveGalleryChanged: updateCheckpointGallery()
    onCheckpointEventsChanged: updateCheckpointGallery()
    property var pendingExitRecord: null
    // D-08: o 409 estruturado do lançamento precisa chegar à sobreposição.
    // Ele nasce no shell (launchErrorText) e é entregue por showLaunchError;
    // o próximo refresh bem-sucedido o publica em vez de apagar a mensagem.
    property string pendingLaunchError: ""
    property int saveSlot: 0
    // v3: token of a launch whose destination waits for the outcome observed
    // by the session service (success, failure or timeout).
    property string pendingOperationToken: ""
    property int pendingOperationTimeoutSeconds: 0
    property int minimumInteractiveTarget: 48
    readonly property var items: view && Array.isArray(view.items) ? view.items : []
    readonly property var facets: view && Array.isArray(view.facets) ? view.facets : []
    readonly property var availableEvents: view && Array.isArray(view.availableEvents)
        ? view.availableEvents : []
    readonly property var routeEvents: availableEvents.filter(function(item) {
        return item.action === "navigate" && item.event === "route"
    })
    readonly property var sessionEvents: availableEvents.filter(function(item) {
        return ["pause", "resume", "open-saves", "save", "load", "exit", "retry"].indexOf(item.event) >= 0
    })
    readonly property var sessionCapabilities: view && view.sessionCapabilities
        ? view.sessionCapabilities : ({})
    readonly property var activeItem: currentIndex >= 0 && currentIndex < items.length
        ? items[currentIndex] : null
    readonly property bool routeMenu: view && view.readModelId === "journey.routes"
    readonly property var theme: view && view.theme ? view.theme : ({})
    readonly property var authoredView: {
        const views = theme.compiledScene?.views
        if (view?.appearance?.mode !== "authored-scene" || !views?.length)
            return null
        return views[0]
    }
    readonly property bool showAuthoredScene: preferAuthoredScene && !!authoredView
    readonly property bool minecraftContextRequired: showAuthoredScene
        && authoredView.elements?.some(element => element.sceneAction === "open-minecraft-participants"
            || element.binding?.source === "minecraftPlayers"
            || element.contextualImage?.source === "minecraftPlayers") === true
    property var authoredExit: null
    property bool gameReturnPending: false
    readonly property var colors: theme && theme.resolved && theme.resolved.color
        ? theme.resolved.color : ({})
    readonly property color pageColor: theme.highContrast === true ? "#000000"
        : String(colors.background || "#071019")
    readonly property color panelColor: theme.highContrast === true ? "#000000"
        : String(colors.surface || "#10202c")
    readonly property color textColor: String(colors.text || "#f2f6fb")
    readonly property color mutedColor: String(colors.textMuted || "#a9b8c4")
    readonly property color accentColor: String(colors.accent || "#22d3ee")
    readonly property string cinemaFocusId: view && activeItem
        ? "journey:" + String(view.menuId || "") + ":" + String(activeItem.id || "") : ""
    signal launchRequested(string gameId, string focusId)
    signal controllersRequested()
    signal minecraftRequested(bool participants)

    component RouteChoices: ListView {
        id: routeStrip
        property string namePrefix: "journeyRoute_"
        visible: count > 0
        Layout.minimumWidth: 0
        Layout.preferredHeight: journey.minimumInteractiveTarget + 12
        model: journey.routeMenu ? [] : journey.routeEvents
        orientation: ListView.Horizontal
        spacing: 8
        clip: true
        activeFocusOnTab: visible
        keyNavigationEnabled: true
        Keys.onReturnPressed: if (currentItem && currentItem.enabled) currentItem.clicked()
        ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AsNeeded }
        delegate: SceneControl {
            required property var modelData
            objectName: routeStrip.namePrefix + String(modelData.connectionId || modelData.event)
            text: String(modelData.label || modelData.event)
            Accessible.name: text
            width: Math.min(Math.max(48, routeStrip.width), implicitWidth)
            enabled: !journey.busy && (!modelData.requiresSelection || !!journey.activeItem)
            onClicked: journey.sendEvent("route", journey.activeItem, {
                connectionId: String(modelData.connectionId || "")
            })
        }
    }

    component SceneControl: Button {
        id: control
        implicitHeight: journey.minimumInteractiveTarget
        leftPadding: 14
        rightPadding: 14
        contentItem: Text {
            text: control.text
            color: control.enabled ? "#f2f6fb" : "#a9b8c4"
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            color: control.down ? journey.panelColor : "#e619232b"
            border.color: control.visualFocus || control.hovered ? journey.accentColor : "#526779"
            radius: 4
        }
    }

    Dialog {
        id: exitConfirmation
        objectName: "journeyExitConfirmation"
        modal: true
        focus: true
        width: Math.max(280, Math.min(520, journey.width - 40))
        implicitHeight: Math.max(220, Math.min(340, journey.height - 40))
        title: qsTr("Sair do jogo?")
        property bool saveRequested: false
        standardButtons: Dialog.NoButton
        onOpened: {
            saveRequested = false
            cancelExit.forceActiveFocus()
        }
        onAccepted: {
            const selected = journey.pendingExitRecord
            journey.pendingExitRecord = null
            if (selected)
                journey.sendEvent("exit", selected, {confirmed: true, saveBeforeExit: saveRequested})
        }
        onRejected: journey.pendingExitRecord = null
        contentItem: ColumnLayout {
            width: exitConfirmation.availableWidth
            Text {
                Layout.fillWidth: true
                text: qsTr("Escolha como encerrar a sessão. O encerramento exige confirmação do processo.")
                color: journey.textColor
                wrapMode: Text.WordWrap
            }
            Button {
                id: cancelExit
                Layout.fillWidth: true
                text: qsTr("Cancelar")
                onClicked: exitConfirmation.reject()
            }
            Button {
                Layout.fillWidth: true
                text: qsTr("Sair sem checkpoint")
                onClicked: exitConfirmation.accept()
            }
            Button {
                objectName: "journeySaveAndExit"
                Layout.fillWidth: true
                visible: journey.view?.saveBeforeExitAvailable === true
                text: qsTr("Salvar checkpoint e sair")
                onClicked: {
                    exitConfirmation.saveRequested = true
                    exitConfirmation.accept()
                }
            }
        }
    }

    function supportsEvent(eventId) {
        return availableEvents.some(function(item) { return String(item.event) === String(eventId) })
    }

    function sessionEventAvailable(eventId) {
        const capability = sessionCapabilities[String(eventId)]
        return !!capability && capability.available === true
    }

    function refreshCinema() {
        if (!cinemaMode || !view || view.active !== true || typeof requestFunction !== "function") {
            ++cinemaRequestSequence
            cinemaScene = null
            return false
        }
        if (!activeItem || !cinemaFocusId) {
            cinemaScene = null
            message = qsTr("CINEMA-JOURNEY-EMPTY-001\nSelecione um resultado para abrir o Cinema.")
            messageIsError = false
            return false
        }
        const serial = ++cinemaRequestSequence
        const expectedMenuId = String(view.menuId || "")
        const expectedGeneration = Number(view.generation || 0)
        const expectedFocusId = cinemaFocusId
        const path = "/cinema?focus=" + encodeURIComponent(expectedFocusId)
            + "&width=" + Math.max(1, Math.round(width))
            + "&height=" + Math.max(1, Math.round(height))
        requestFunction("GET", path, null, function(status, text) {
            if (serial !== cinemaRequestSequence || !cinemaMode
                    || expectedFocusId !== cinemaFocusId
                    || expectedGeneration !== Number(view.generation || 0)
                    || expectedMenuId !== String(view.menuId || ""))
                return
            if (status !== 200) {
                cinemaScene = null
                message = qsTr("CINEMA-JOURNEY-OFFLINE-002\nA cena não respondeu. A lista da Jornada continua disponível.")
                messageIsError = true
                return
            }
            try {
                const scene = JSON.parse(text)
                if (scene.focusId !== expectedFocusId
                        || scene.journeyId !== view.journeyId
                        || scene.menuId !== expectedMenuId
                        || Number(scene.journeyGeneration) !== expectedGeneration
                        || !scene.layouts || !scene.layoutId || !scene.layouts[scene.layoutId]) {
                    cinemaScene = null
                    message = qsTr("CINEMA-JOURNEY-STALE-003\nA cena pertence a outra seleção. Atualize para recuperá-la.")
                    messageIsError = true
                    return
                }
                cinemaScene = scene
                message = scene.layoutResolutionState === "aura-fallback"
                    ? String(scene.layoutDiagnostic || "") : ""
                messageIsError = false
            } catch (error) {
                cinemaScene = null
                message = qsTr("CINEMA-JOURNEY-RESPONSE-004\nA cena recebida está ilegível. A lista continua disponível.")
                messageIsError = true
            }
        })
        return true
    }

    function activateCinemaCurrent() {
        if (supportsEvent("complete")) return sendEvent("complete", null)
        if (routeMenu || supportsEvent("select"))
            return activateCurrent()
        if (supportsEvent("play"))
            return playCurrent()
        return false
    }

    function sceneActionAvailable(eventId) {
        if (busy || !cinemaMode || !cinemaScene || cinemaScene.focusId !== cinemaFocusId)
            return false
        if (eventId === "back")
            return view && view.canGoBack === true
        if (!activeItem || !supportsEvent(eventId))
            return false
        switch (eventId) {
        case "select":
        case "retry": return true
        case "play": return !!activeItem.gameId
        case "open-saves": return sessionEventAvailable(eventId)
        default: return false
        }
    }

    function applyView(next) {
        if (!next || next.active !== true)
            return false
        const previousMenuId = view ? String(view.menuId || "") : ""
        const returning = gameReturnPending && previousMenuId !== ""
            && previousMenuId === String(next.menuId || "")
        if (previousMenuId !== String(next.menuId || "")) {
            gameReturnPending = false
            const drawn = authoredScene.item
            authoredExit = null
            authoredExit = drawn?.elements.some(element => drawn.timeline(element, "exit")) ? {
                viewData: drawn.viewData, runtimeModel: drawn.runtimeModel,
                highContrast: drawn.highContrast, reducedMotion: drawn.reducedMotion
            } : null
        }
        journey.view = next
        let restored = -1
        if (next.selectedItemId) {
            for (let i = 0; i < items.length; ++i) {
                if (String(items[i].id || "") === String(next.selectedItemId)) {
                    restored = i
                    break
                }
            }
        }
        currentIndex = restored >= 0 ? restored
            : previousMenuId !== String(next.menuId || "") ? 0
            : Math.min(currentIndex, Math.max(0, items.length - 1))
        // A faixa de rotas pode reter Enter mesmo após ficar oculta.
        // Mova apenas o foco local do escopo, sem roubar o foco de diálogos.
        if (previousMenuId !== String(next.menuId || "") && resultList.visible && items.length)
            resultList.focus = true
        Qt.callLater(function() {
            if (next.scrollPosition !== undefined)
                resultList.contentY = Math.max(0, Number(next.scrollPosition || 0))
            if (cinemaMode)
                refreshCinema()
            if (showAuthoredScene && previousMenuId !== String(next.menuId || ""))
                authoredScene.item?.resetFocus()
        })
        if (returning)
            Qt.callLater(journey.playGameReturn)
        return true
    }

    function playGameReturn() {
        gameReturnPending = false
        authoredScene.item?.playGameExit()
    }

    function showLaunchError(text) {
        const detail = String(text || "")
        if (detail === "")
            return
        pendingLaunchError = detail
        message = detail
        messageIsError = true
    }

    function refresh() {
        if (typeof requestFunction !== "function")
            return false
        const serial = ++requestSequence
        busy = true
        requestFunction("GET", "/journey/current", null, function(status, text) {
            if (serial !== requestSequence)
                return
            busy = false
            if (status !== 200) {
                message = qsTr("JOURNEY-LAUNCHER-OFFLINE-001\nA Jornada não respondeu. A Home AURA continua disponível.")
                messageIsError = true
                // Fix round 1 (D-08): este refresh sobrescreveu `message` sem
                // consumir o 409 pendente. Deixá-lo vivo faria o erro de uma
                // recusa antiga ressurgir na primeira janela limpa seguinte.
                pendingLaunchError = ""
                return
            }
            try {
                const response = JSON.parse(text)
                if (!applyView(response)) {
                    message = String(response.diagnosticMessage || qsTr("Nenhuma Jornada ativa."))
                    messageIsError = false
                    // Mesmo contrato do ramo não-200: a mensagem foi
                    // substituída por outra causa e o pendente não tem mais
                    // superfície para ser publicado uma única vez.
                    pendingLaunchError = ""
                    return
                }
                if (pendingLaunchError !== "") {
                    // D-08: a restauração pós-recusa atualiza a view, mas o
                    // erro da tentativa de lançamento é a publicação da vez.
                    message = pendingLaunchError
                    messageIsError = true
                    pendingLaunchError = ""
                } else {
                    message = ""
                    messageIsError = false
                }
            } catch (error) {
                message = qsTr("JOURNEY-LAUNCHER-RESPONSE-002\nA resposta da Jornada está ilegível.")
                messageIsError = true
                // A causa de leitura substituiu a recusa anterior, como nos
                // outros ramos de falha; recuperá-la não pode ressuscitar o erro.
                pendingLaunchError = ""
            }
        })
        return true
    }

    function reportOutcome(outcome) {
        const token = pendingOperationToken
        if (token === "")
            return false
        pendingOperationToken = ""
        pendingOperationTimeoutSeconds = 0
        busy = false
        return sendEvent("operation-outcome", null, {operationToken: token, outcome: String(outcome)})
    }

    function sendEvent(eventId, row, extra) {
        if (busy || typeof requestFunction !== "function" || !view)
            return false
        const serial = ++requestSequence
        const requestId = "journey-" + Date.now().toString(36) + "-"
            + serial.toString(36) + "-" + Math.random().toString(36).slice(2, 8)
        const body = Object.assign({
            requestId: requestId,
            event: String(eventId),
            menuId: String(view.menuId || ""),
            generation: Number(view.generation || 0),
            scrollPosition: Math.max(0, Number(resultList.contentY || 0)),
            focusId: row ? "item:" + String(row.id || "") : String(view.focusId || "")
        }, extra || {})
        if (row && row.id !== undefined)
            body.recordId = String(row.id)
        busy = true
        message = ""
        requestFunction("POST", "/journey/event", body, function(status, text) {
            if (serial !== requestSequence)
                return
            busy = false
            if (status !== 200) {
                message = qsTr("JOURNEY-LAUNCHER-EVENT-003\nA ação não foi aceita (%1). Tente novamente.").arg(status)
                messageIsError = true
                return
            }
            let result
            try {
                result = JSON.parse(text)
            } catch (error) {
                message = qsTr("JOURNEY-LAUNCHER-EVENT-004\nA resposta da ação está ilegível.")
                messageIsError = true
                return
            }
            if (String(result.requestId || "") !== requestId)
                return
            if (result.view)
                applyView(result.view)
            if (result.saveStates) {
                saveGallery = result.saveStates
                if (String(eventId) === "open-saves") {
                    saveAppearance = result.saveAppearance || ({})
                    saveGameId = String(result.saveGameId || activeItem?.gameId || "")
                    saveSessionId = String(result.sessionId || "")
                    if (modernCheckpointGallery) checkpointGallery.openGallery("loadState")
                }
            } else if (result.view && result.view.saveStates && saveGallery !== null)
                saveGallery = result.view.saveStates
            if (result.operationRequest && result.operationRequest.action === "launch") {
                const operation = result.operationRequest
                journey.pendingOperationToken = String(operation.operationToken || "")
                journey.pendingOperationTimeoutSeconds = Number(operation.timeoutSeconds || 0)
                journey.launchRequested(String(operation.gameId || ""), String(operation.focusId || ""))
            }
            if (result.state === "operation-confirmed") {
                const operation = result.operationResult || {}
                message = qsTr("Operação confirmada pela sessão · %1").arg(operation.state || "")
                messageIsError = false
            } else if (result.state === "operation-pending") {
                message = result.operationResult?.operation === "loadState"
                    ? String(result.diagnosticMessage || qsTr("Confira o progresso no jogo."))
                    : qsTr("JOURNEY-SESSION-EXIT-PENDING\nEncerramento solicitado; aguardando a confirmação real de closed.")
                messageIsError = false
            } else if (result.diagnosticMessage) {
                message = String(result.diagnosticCode || "") + "\n" + String(result.diagnosticMessage)
                messageIsError = result.state !== "unmatched" && result.state !== "recovery-required"
            } else if (result.state === "unmatched") {
                message = qsTr("Este evento ainda não tem uma conexão. Edite o mapa da Jornada no Studio.")
                messageIsError = false
            }
        })
        return true
    }

    function chooseFacet(fieldId, option) {
        if (!option)
            return
        const extra = {fieldId: String(fieldId)}
        if (option.kind === "all")
            extra.clear = true
        else if (option.kind === "unknown")
            extra.unknown = true
        else
            extra.value = option.value
        sendEvent("facet", null, extra)
    }

    function activateCurrent() {
        if (supportsEvent("complete"))
            return sendEvent("complete", null)
        if (!activeItem)
            return false
        if (routeMenu)
            return sendEvent("route", activeItem, {connectionId: String(activeItem.id)})
        return sendEvent("select", activeItem)
    }

    function selectAuthoredItem(itemId) {
        const index = items.findIndex(item => String(item.id) === itemId)
        if (index >= 0)
            currentIndex = index
        return index >= 0
    }

    function playCurrent() {
        if (!supportsEvent("play") || !activeItem || !activeItem.gameId)
            return false
        const accepted = sendEvent("play", activeItem)
        if (accepted)
            gameReturnPending = true
        return accepted
    }

    function back() {
        if (view && view.canGoBack === true)
            return sendEvent("back", null)
        return false
    }

    onViewChanged: {
        if (view && view.diagnosticMessage) {
            message = String(view.diagnosticCode || "") + "\n" + String(view.diagnosticMessage)
            messageIsError = view.resultState === "source-unavailable"
                || view.resultState === "invalid-filter"
        }
        if (cinemaMode)
            Qt.callLater(refreshCinema)
    }

    onCinemaModeChanged: {
        if (cinemaMode)
            Qt.callLater(refreshCinema)
        else {
            ++cinemaRequestSequence
            cinemaScene = null
        }
    }

    onCurrentIndexChanged: {
        if (cinemaMode)
            Qt.callLater(refreshCinema)
    }

    Keys.onUpPressed: currentIndex = Math.max(0, currentIndex - 1)
    Keys.onDownPressed: currentIndex = Math.min(items.length - 1, currentIndex + 1)
    Keys.onReturnPressed: showAuthoredScene ? activateCinemaCurrent() : activateCurrent()
    Keys.onEnterPressed: showAuthoredScene ? activateCinemaCurrent() : activateCurrent()
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_P && supportsEvent("play")) {
            playCurrent()
            event.accepted = true
        }
    }

    Keys.onEscapePressed: {
        if (showAuthoredScene && authoredScene.item?.dismissLetterIndex())
            return
        if (modernCheckpointGallery)
            checkpointGallery.closeGallery()
        else if (saveGallery !== null)
            saveGallery = null
        else
            back()
    }
    focus: visible

    Rectangle {
        anchors.fill: parent
        color: journey.pageColor
    }

    Loader {
        id: authoredScene
        anchors.fill: parent
        active: journey.showAuthoredScene
        focus: active
        sourceComponent: SceneEsdeView {
            objectName: "launcherJourneyAuthoredScene"
            viewData: journey.authoredView
            runtimeModel: ({items: journey.items, selectedIndex: journey.currentIndex,
                controllers: journey.controllerDevices, minecraftPlayers: journey.minecraftPlayers, status: {
                    stageMessage: String(journey.view?.diagnosticMessage || ""),
                    stageGameTitle: String(journey.activeItem?.title || "")
                }})
            interactive: true
            activateTitleOnTap: journey.routeMenu
            highContrast: journey.theme.highContrast === true
            reducedMotion: journey.theme.reducedMotion === true
            sceneActions: ({
                select: !journey.busy && (journey.routeMenu || journey.supportsEvent("select")),
                play: !journey.busy && journey.supportsEvent("play") && !!journey.activeItem?.gameId,
                back: !journey.busy && journey.view?.canGoBack === true,
                retry: !journey.busy && journey.supportsEvent("retry") && !!journey.activeItem,
                "open-saves": !journey.busy && journey.sessionEventAvailable("open-saves"),
                "open-controllers": !journey.busy,
                "open-minecraft": !journey.busy && journey.minecraftAvailable,
                "open-minecraft-participants": !journey.busy && journey.minecraftMatchRunning
            })
            onItemFocused: function(itemId) { journey.selectAuthoredItem(itemId) }
            onItemActivated: function(itemId) {
                if (journey.selectAuthoredItem(itemId))
                    journey.activateCinemaCurrent()
            }
            onSceneActionRequested: function(eventId) {
                if (eventId === "back")
                    journey.back()
                else if (eventId === "play")
                    journey.playCurrent()
                else if (eventId === "select")
                    journey.activateCurrent()
                else if (eventId === "open-controllers")
                    journey.controllersRequested()
                else if (eventId === "open-minecraft" || eventId === "open-minecraft-participants")
                    journey.minecraftRequested(eventId === "open-minecraft-participants")
                else if (["retry", "open-saves"].includes(eventId))
                    journey.sendEvent(eventId, journey.activeItem)
            }
        }
    }

    Loader {
        id: authoredExitScene
        anchors.fill: parent
        z: 15
        active: journey.authoredExit !== null
        sourceComponent: SceneEsdeView {
            objectName: "launcherJourneyAuthoredExit"
            viewData: journey.authoredExit?.viewData
            runtimeModel: journey.authoredExit?.runtimeModel || ({})
            highContrast: journey.authoredExit?.highContrast === true
            reducedMotion: journey.authoredExit?.reducedMotion === true
            mediaPlaybackEnabled: false
            startSettled: true
            onExitFinished: journey.authoredExit = null
        }
        onLoaded: item.playExit()
    }

    ColumnLayout {
        visible: journey.showAuthoredScene
        anchors.top: parent.top
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.margins: 12
        width: Math.max(0, journey.width - 24)
        RouteChoices {
            Layout.fillWidth: true
            namePrefix: "journeyAuthoredRoute_"
        }
        RowLayout {
            visible: journey.message !== ""
            Label {
                text: journey.message
                color: "white"
                wrapMode: Text.WordWrap
                Layout.maximumWidth: Math.max(100, journey.width - 24)
                padding: 8
                background: Rectangle { color: "#e619232b"; radius: 4 }
            }
        }
        RowLayout {
            Layout.alignment: Qt.AlignHCenter
            SceneControl {
                objectName: "journeyAuthoredBack"
                text: qsTr("Voltar")
                visible: journey.view?.canGoBack === true
                enabled: !journey.busy
                onClicked: journey.back()
            }
            SceneControl {
                visible: journey.supportsEvent("complete")
                text: qsTr("Continuar")
                enabled: !journey.busy
                onClicked: journey.sendEvent("complete", null)
            }
            SceneControl {
                objectName: "journeyAuthoredList"
                text: qsTr("Lista")
                onClicked: {
                    journey.cinemaMode = false
                    journey.preferAuthoredScene = false
                    journey.forceActiveFocus()
                }
            }
        }
    }

    ColumnLayout {
        visible: !journey.showAuthoredScene
        anchors.fill: parent
        anchors.margins: 28
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            Label {
                objectName: "journeyMenuTitle"
                text: view ? String(view.menuName || view.journeyName || qsTr("Jornada")) : qsTr("Jornada")
                color: journey.textColor
                font.pixelSize: 26
                font.bold: true
                Layout.fillWidth: true
                elide: Text.ElideRight
                Accessible.role: Accessible.Heading
            }
            Label {
                objectName: "journeyResultCount"
                text: view ? qsTr("%1 de %2").arg(view.resultCount || 0).arg(view.totalCount || 0) : ""
                color: journey.mutedColor
                font.pixelSize: 16
            }
            Button {
                objectName: "journeyRefresh"
                text: qsTr("Atualizar")
                Accessible.name: text
                enabled: !journey.busy
                Layout.minimumHeight: journey.minimumInteractiveTarget
                onClicked: journey.refresh()
            }
            Button {
                objectName: "journeyCinemaToggle"
                text: journey.authoredView ? qsTr("Cena") : journey.cinemaMode ? qsTr("Lista") : qsTr("Cinema")
                Accessible.name: text
                visible: journey.items.length > 0 || journey.cinemaMode
                enabled: !journey.busy
                Layout.minimumHeight: journey.minimumInteractiveTarget
                onClicked: {
                    if (journey.authoredView)
                        journey.preferAuthoredScene = true
                    else
                        journey.cinemaMode = !journey.cinemaMode
                }
            }
            Button {
                objectName: "journeyPlay"
                // D-19: "Jogar" aqui e "Jogar <título>" na página de jogo eram
                // uma armadilha de foco — a árvore AT-SPI não dizia qual
                // control ativa o quê. A jornada retoma o fluxo em andamento,
                // então nomeia-se pelo fluxo, visível e acessível.
                text: qsTr("Continuar jornada")
                Accessible.name: text
                Accessible.description: qsTr("Retomar o jogo a partir da jornada atual")
                visible: journey.supportsEvent("play")
                enabled: !journey.busy && journey.activeItem !== null
                    && !!journey.activeItem.gameId
                Layout.minimumHeight: journey.minimumInteractiveTarget
                onClicked: journey.playCurrent()
            }
        }

        Item {
            id: facetHost
            objectName: "journeyFacets"
            // Two rows leave a positive list height in the 300px facet harness.
            // Extra facets scroll inside the bar instead of covering the results.
            readonly property int facetBarLimit: journey.minimumInteractiveTarget * 2 + 10
            Layout.fillWidth: true
            Layout.minimumHeight: journey.minimumInteractiveTarget
            Layout.maximumHeight: facetBarLimit
            implicitHeight: Math.min(
                Math.max(facetFlow.implicitHeight, journey.minimumInteractiveTarget),
                facetBarLimit)
            Layout.preferredHeight: implicitHeight
            clip: true

            Flickable {
                id: facetScroll
                anchors.fill: parent
                contentWidth: width
                contentHeight: facetFlow.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                flickableDirection: Flickable.VerticalFlick

                Flow {
                    id: facetFlow
                    width: Math.max(facetScroll.width, 1)
                    spacing: 10

                    Repeater {
                        model: journey.facets
                        delegate: ComboBox {
                            required property var modelData
                            objectName: "journeyFacet_" + String(modelData.fieldId)
                            width: 180
                            implicitHeight: journey.minimumInteractiveTarget
                            Accessible.name: String(modelData.label || modelData.fieldId)
                            textRole: "label"
                            model: modelData.options || []
                            currentIndex: {
                                const options = modelData.options || []
                                for (let i = 0; i < options.length; ++i) {
                                    const option = options[i]
                                    if (!modelData.selected && option.kind === "all")
                                        return i
                                    if (modelData.selected && modelData.selectedValue === null
                                            && option.kind === "unknown")
                                        return i
                                    if (modelData.selected && option.kind === "value"
                                            && option.value === modelData.selectedValue)
                                        return i
                                }
                                return 0
                            }
                            enabled: !journey.busy && count > 1
                            onActivated: journey.chooseFacet(
                                String(modelData.fieldId), model[currentIndex])
                        }
                    }
                    Button {
                        objectName: "journeyBack"
                        text: qsTr("Voltar")
                        Accessible.name: text
                        enabled: !journey.busy && view && view.canGoBack === true
                        implicitHeight: journey.minimumInteractiveTarget
                        onClicked: journey.back()
                    }
                }

                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            }
        }

        RowLayout {
            objectName: "journeyRouteChoices"
            visible: !journey.routeMenu && journey.routeEvents.length > 0 || journey.supportsEvent("complete")
            Layout.fillWidth: true
            Button {
                text: qsTr("Continuar")
                visible: journey.supportsEvent("complete")
                enabled: !journey.busy
                onClicked: journey.sendEvent("complete", null)
            }
            RouteChoices { Layout.fillWidth: true }
        }

        Label {
            objectName: "journeyStatus"
            visible: journey.message !== ""
            text: journey.message
            color: journey.messageIsError ? "#ff8990" : journey.mutedColor
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: items.length === 0
            ColumnLayout {
                anchors.centerIn: parent
                width: Math.min(parent.width, 680)
                Label {
                    objectName: "journeyEmptyTitle"
                    text: view && view.sourceState === "unavailable"
                        ? qsTr("Fonte indisponível") : qsTr("Nenhum resultado")
                    color: journey.textColor
                    font.pixelSize: 24
                    font.bold: true
                    Layout.alignment: Qt.AlignHCenter
                }
                Label {
                    text: view && view.diagnosticMessage ? String(view.diagnosticMessage)
                        : qsTr("Limpe uma faceta, verifique os filtros ou atualize a fonte no Studio.")
                    color: journey.mutedColor
                    wrapMode: Text.WordWrap
                    horizontalAlignment: Text.AlignHCenter
                    Layout.fillWidth: true
                }
                Button {
                    text: qsTr("Tentar novamente")
                    Accessible.name: text
                    Layout.alignment: Qt.AlignHCenter
                    Layout.minimumHeight: journey.minimumInteractiveTarget
                    onClicked: journey.refresh()
                }
            }
        }

        ListView {
            id: resultList
            objectName: "journeyResultList"
            visible: items.length > 0 && (!journey.cinemaMode || journey.cinemaScene === null)
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 62
            clip: true
            spacing: 8
            model: journey.items
            currentIndex: journey.currentIndex
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: Rectangle {
                required property var modelData
                required property int index
                objectName: "journeyResult_" + String(modelData.id || index)
                width: resultList.width
                height: 62
                radius: 8
                color: index === journey.currentIndex ? journey.panelColor : "transparent"
                border.width: index === journey.currentIndex ? 2 : 1
                border.color: index === journey.currentIndex ? journey.accentColor : "#526779"
                Accessible.role: Accessible.ListItem
                Accessible.name: modelData.facet === true
                    ? qsTr("%1, %2 jogos").arg(modelData.title || modelData.name || "").arg(modelData.count || 0)
                    : String(modelData.title || modelData.name || modelData.id || "")
                Accessible.selected: index === journey.currentIndex
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 16
                    anchors.rightMargin: 16
                    Label {
                        text: String(modelData.title || modelData.name || modelData.id || "")
                        color: journey.textColor
                        font.pixelSize: 18
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                    }
                    Label {
                        objectName: "journeyResultMeta_" + index
                        text: modelData.facet === true
                            ? (Number(modelData.count) === 1
                                ? qsTr("1 jogo")
                                : qsTr("%1 jogos").arg(modelData.count || 0))
                            : [modelData.platformName || modelData.platformId,
                               modelData.year, modelData.genre]
                                .filter(function(value) {
                                    return value !== undefined && value !== null && value !== ""
                                })
                                .join(" · ")
                        color: journey.mutedColor
                        font.pixelSize: 14
                        elide: Text.ElideRight
                    }
                }
                TapHandler {
                    onTapped: {
                        journey.currentIndex = index
                        journey.activateCurrent()
                    }
                }
            }
            onCurrentIndexChanged: journey.currentIndex = currentIndex
            onContentYChanged: {
                if (journey.view && !journey.busy)
                    journey.view.scrollPosition = contentY
            }
        }

        LauncherCinema {
            id: journeyCinema
            objectName: "journeyCinema"
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: journey.cinemaMode && journey.cinemaScene !== null
            scene: journey.cinemaScene
            currentFocus: journey.cinemaFocusId
            sceneActions: ({
                select: !!journey.sceneActionAvailable("select"),
                play: !!journey.sceneActionAvailable("play"),
                back: !!journey.sceneActionAvailable("back"),
                retry: !!journey.sceneActionAvailable("retry"),
                "open-saves": !!journey.sceneActionAvailable("open-saves"),
                "open-controllers": !journey.busy
            })
            onSceneActionRequested: function(eventId) {
                if (eventId === "open-controllers")
                    journey.controllersRequested()
                else if (journey.sceneActionAvailable(eventId))
                    journey.sendEvent(eventId, eventId === "back" ? null : journey.activeItem)
            }
            accessibility: ({
                highContrast: theme.highContrast === true,
                reducedMotion: theme.reducedMotion === true,
                visualScale: Number(colors.visualScale || 1)
            })
            focus: visible
            onActivated: journey.activateCinemaCurrent()
            onMoveRequested: function(direction) {
                const delta = direction === "left" || direction === "up" ? -1 : 1
                journey.currentIndex = Math.max(0, Math.min(items.length - 1,
                    journey.currentIndex + delta))
                resultList.positionViewAtIndex(journey.currentIndex, ListView.Contain)
            }
        }

        // D-10: a régua da jornada física (853x534 lógico) não cabe uma única
        // linha com a linha de atalhos inteira (~392px) e as seis ações de
        // sessão (~502px) — no RowLayout antigo o Label era esmagado a 263px.
        // O rodapé passa a grid: a linha de atalhos ocupa a primeira linha
        // inteira e as ações de sessão ocupam as linhas seguintes, todas
        // visíveis. Onde as métricas de fonte pedem mais largura do que a
        // linha disponível (ex.: Qt 6.11 do CI, que fixava o grid em 866 px
        // numa janela de 853), o Label quebra de verdade e as ações refluem
        // para três colunas — elisão ou clip apenas esconderiam o corte,
        // nunca o corrigem.
        GridLayout {
            id: journeyFooter
            objectName: "journeyFooter"
            Layout.fillWidth: true
            columns: journey.width >= 900 ? 6 : 3
            columnSpacing: 10
            rowSpacing: 8
            Label {
                text: journey.supportsEvent("play")
                    ? qsTr("↑ ↓ navegar · Enter abrir · P jogar · Esc voltar · Ações de sessão abaixo")
                    : qsTr("↑ ↓ navegar · Enter abrir · Esc voltar · Ações de sessão abaixo")
                color: journey.mutedColor
                Layout.fillWidth: true
                Layout.columnSpan: journeyFooter.columns
                Layout.minimumWidth: 0
                wrapMode: Text.WordWrap
            }
            Repeater {
                model: journey.sessionEvents
                delegate: Button {
                    required property var modelData
                    objectName: "journeySessionEvent_" + String(modelData.event)
                    text: String(modelData.label || modelData.event)
                    Accessible.name: text
                    Accessible.description: String(journey.sessionCapabilities[String(modelData.event)]
                        ? journey.sessionCapabilities[String(modelData.event)].reason || ""
                        : "Capability ainda não publicada.")
                    enabled: !journey.busy && journey.activeItem !== null
                        && journey.sessionEventAvailable(String(modelData.event))
                    Layout.minimumHeight: journey.minimumInteractiveTarget
                    ToolTip.visible: hovered && !enabled
                    ToolTip.text: Accessible.description
                    onClicked: {
                        if (String(modelData.event) === "exit") {
                            journey.pendingExitRecord = journey.activeItem
                            exitConfirmation.open()
                            return
                        }
                        journey.sendEvent(String(modelData.event), journey.activeItem,
                            (modelData.event === "save" || modelData.event === "load")
                                ? {slot: journey.saveSlot} : {})
                    }
                }
            }
        }
    }

    function checkpointRequest(path, payload, refresh) {
        if (busy || !saveSessionId || !saveGameId || !saveGallery) return
        const sessionId = saveSessionId
        const gameId = saveGameId
        const serial = ++requestSequence
        const original = saveGallery
        function current() {
            if (serial !== requestSequence || !busy) return false
            if (sessionId === saveSessionId && gameId === saveGameId && original === saveGallery)
                return true
            busy = false
            return false
        }
        function fail(detail) {
            busy = false
            message = detail
            messageIsError = true
        }
        busy = true
        message = ""
        messageIsError = false
        requestFunction("POST", path, Object.assign({gameId: gameId, sessionId: sessionId}, payload),
            (status, text) => {
                if (!current()) return
                let result
                try { result = JSON.parse(text) } catch (error) {}
                if (status !== 200 || !result || (refresh && result.accepted !== true)) {
                    fail(String(result?.detail || result?.error || qsTr("A operação do checkpoint falhou.")))
                    return
                }
                if (!refresh) {
                    if (!Array.isArray(result.entries)) {
                        fail(qsTr("A resposta da galeria está incompleta."))
                        return
                    }
                    saveGallery = result
                    busy = false
                    return
                }
                const loading = payload.actionId === "resumeCheckpoint"
                if (result.requestId !== payload.requestId || result.sessionId !== sessionId
                        || result.gameId !== gameId || result.operation !== (loading ? "loadState" : "saveState")
                        || !Number.isInteger(result.slot)
                        || result.slot !== (loading ? payload.slot : original.nextSlot)
                        || (!loading && result.confirmed !== true)) {
                    fail(qsTr("Resposta incompatível com o pedido. Confira os saves antes de repetir."))
                    return
                }
                if (loading) {
                    busy = false
                    message = String(result.detail || qsTr("Confira o progresso no jogo."))
                    if (result.confirmed === true)
                        checkpointGallery.closeGallery()
                    return
                }
                requestFunction("GET", "/session?gameId=" + encodeURIComponent(gameId) + "&overlay=1&stage=saves",
                    null, (readStatus, readText) => {
                        if (!current()) return
                        let overlay
                        try { overlay = JSON.parse(readText)?.overlay } catch (error) {}
                        if (readStatus !== 200 || overlay?.sessionId !== sessionId || overlay.gameId !== gameId
                                || !Array.isArray(overlay.saveStates?.entries)
                                || !overlay.saveStates.entries.some(row => row?.slot === result.slot && row.available === true)) {
                            fail(qsTr("Gravação enviada. Reabra a galeria para conferir o novo checkpoint."))
                            return
                        }
                        saveGallery = overlay.saveStates
                        busy = false
                    })
            })
    }

    function updateCheckpointGallery() {
        if (!checkpointGallery) return
        checkpointGallery.setModel(saveGallery ? Object.assign({}, saveGallery, {
            saveAvailable: saveGallery.saveAvailable && checkpointEvents.create,
            loadAvailable: saveGallery.loadAvailable && checkpointEvents.resume
        }) : null)
    }

    LauncherSaveStateGallery {
        id: checkpointGallery
        objectName: "journeyCheckpointGallery"
        anchors.fill: parent
        z: 60
        visible: journey.modernCheckpointGallery
        theme: journey.saveAppearance.theme || journey.theme
        authoringEnabled: journey.saveAppearance.appearance?.mode === "authored-scene"
        gameTitle: String(journey.activeItem?.title || "")
        message: journey.message
        busy: journey.busy
        onCloseRequested: {
            journey.saveGallery = null
            journey.forceActiveFocus()
        }
        onAnnotationRequested: (identity, changes) => journey.checkpointRequest(
            "/session/checkpoint", {checkpointId: identity, changes: changes}, false)
        onSlotRequested: (action, slot, checkpointId) => {
            if (action === "saveState" || action === "loadState") {
                journey.sendEvent(action === "saveState" ? "save" : "load", journey.activeItem, {slot: slot})
                return
            }
            const payload = {actionId: action, requestId: "checkpoint-" + Date.now().toString(36)
                + "-" + (++journey.requestSequence)}
            if (slot >= 0) payload.slot = slot
            if (checkpointId) payload.checkpointId = checkpointId
            journey.checkpointRequest("/session/action", payload, true)
        }
    }

    Rectangle {
        objectName: "journeySavesDialog"
        anchors.fill: parent
        z: 20
        visible: journey.saveGallery !== null && !journey.modernCheckpointGallery
        color: "#c9000000"

        Rectangle {
            anchors.centerIn: parent
            width: Math.max(320, Math.min(parent.width - 40, 720))
            height: Math.max(300, Math.min(parent.height - 40, 560))
            radius: 12
            color: journey.panelColor
            border.width: 2
            border.color: journey.accentColor

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 20
                spacing: 12

                RowLayout {
                    Layout.fillWidth: true
                    Label {
                        text: qsTr("Save-states da sessão")
                        color: journey.textColor
                        font.pixelSize: 22
                        font.bold: true
                        Layout.fillWidth: true
                    }
                    Button {
                        objectName: "journeySavesClose"
                        text: qsTr("Fechar")
                        Accessible.name: text
                        Layout.minimumHeight: journey.minimumInteractiveTarget
                        onClicked: journey.saveGallery = null
                    }
                }

                Label {
                    text: journey.saveGallery
                        ? qsTr("Estado: %1 · %2").arg(String(journey.saveGallery.state || "unknown"))
                            .arg(String(journey.saveGallery.reason || ""))
                        : ""
                    color: journey.mutedColor
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }

                RowLayout {
                    Layout.fillWidth: true
                    Label { text: qsTr("Slot"); color: journey.textColor }
                    SpinBox {
                        objectName: "journeySaveSlot"
                        from: 0
                        to: 999
                        value: journey.saveSlot
                        editable: true
                        Accessible.name: qsTr("Slot de save-state")
                        Layout.minimumHeight: journey.minimumInteractiveTarget
                        onValueModified: journey.saveSlot = value
                    }
                    Button {
                        objectName: "journeySaveSlotSave"
                        text: qsTr("Salvar neste slot")
                        Accessible.name: text
                        visible: journey.supportsEvent("save")
                        enabled: !journey.busy && journey.sessionEventAvailable("save")
                        Layout.minimumHeight: journey.minimumInteractiveTarget
                        onClicked: journey.sendEvent("save", journey.activeItem,
                            {slot: journey.saveSlot})
                    }
                }

                ListView {
                    objectName: "journeySaveEntries"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 6
                    model: journey.saveGallery && Array.isArray(journey.saveGallery.entries)
                        ? journey.saveGallery.entries : []
                    delegate: Rectangle {
                        required property var modelData
                        width: ListView.view.width
                        height: 56
                        radius: 6
                        color: "#172b39"
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 8
                            Label {
                                text: qsTr("Slot %1 · %2").arg(modelData.slot)
                                    .arg(String(modelData.timestamp || ""))
                                color: journey.textColor
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                            }
                            Button {
                                objectName: "journeySaveLoad_" + String(modelData.slot)
                                text: qsTr("Carregar")
                                Accessible.name: qsTr("Carregar slot %1").arg(modelData.slot)
                                enabled: !journey.busy && modelData.available === true
                                    && journey.supportsEvent("load")
                                    && journey.sessionEventAvailable("load")
                                Layout.minimumHeight: journey.minimumInteractiveTarget
                                onClicked: {
                                    journey.saveSlot = Number(modelData.slot)
                                    journey.sendEvent("load", journey.activeItem,
                                        {slot: Number(modelData.slot)})
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
