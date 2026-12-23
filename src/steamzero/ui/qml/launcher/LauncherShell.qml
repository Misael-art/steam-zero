// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
//
// Shell do AURA Launcher: home e página de jogo no mesmo processo.
//
// O shell guarda de onde o usuário saiu e devolve exatamente ali na volta. Cair
// no topo da home depois de fechar um jogo é o defeito que faz o usuário
// percorrer a biblioteca de novo a cada partida.
//
// Ele não resolve foco nem decide ações: a home aplica o mapa do domínio e a
// página recebe as ações já decididas. Aqui só há a costura entre as duas e o
// contexto de retorno.

import QtQuick

Item {
    id: shell

    required property var focusMap
    required property var sections
    property var catalogSummary: ({})
    property var cinemaScene: null
    // Preferências de acessibilidade herdadas do host (highContrast etc.).
    property var accessibility: ({"highContrast": false, "visualScale": 1.0, "reducedMotion": false})
    // Função que devolve a página de um jogo, injetada por quem monta o shell.
    property var resolveGamePage: null
    property var readinessRequest: null
    // Contexto gravado antes do lançamento, lido na inicialização.
    property var returnContext: null
    property string returnFocus: ""
    property var recoveryContext: null
    signal sessionRestored()

    Component.onCompleted: {
        if (recoveryContext && recoveryContext.gameId && recoveryContext.sessionId) {
            sessionGameId = recoveryContext.gameId
            observedSessionId = recoveryContext.sessionId
            expectedRequestId = recoveryContext.requestId
            exitFocus = homeFocus
            launchState = "launching"
            markUnconfirmed()
            sessionRestored()
        }
    }

    readonly property string screen: gamePage !== null ? "game" : "home"
    readonly property var launchStates: ["idle", "preparing", "launching",
        "emulator-visible", "returning", "recovered", "failed"]
    property string launchState: "idle"
    property string launchError: ""
    property string observedSessionId: ""
    property string sessionGameId: ""
    property bool sessionUncertain: false
    property bool sessionRecoveryAvailable: false
    property bool sessionRecoveryPending: false
    signal sessionRecoveryRequested(string gameId, string sessionId)
    // A volta confirmada cobre a troca do jogo pela home sem deixar um frame
    // exposto. O lifecycle continua semântico; esta camada só anima a
    // superfície visual e respeita reducedMotion.
    property bool returnFadeActive: false
    property real returnFadeOpacity: 0.0
    // requestId do lançamento atual, publicado no retorno do POST /launch.
    // Uma falha sem sessionId só é aceita se o requestId coincide: resposta
    // de tentativa antiga não pode encerrar um pedido novo.
    property string expectedRequestId: ""
    property string expectedClientRequestId: ""

    function observeSession(observation) {
        if (!observation || observation.gameId !== shell.sessionGameId)
            return false
        if (shell.expectedClientRequestId !== ""
                && observation.clientRequestId !== shell.expectedClientRequestId)
            return false
        const attempt = observation.attempt || null
        if (shell.expectedClientRequestId !== "" && attempt) {
            if (typeof attempt.requestId !== "string" || attempt.requestId === ""
                    || (shell.expectedRequestId !== ""
                        && attempt.requestId !== shell.expectedRequestId))
                return false
            shell.expectedRequestId = attempt.requestId
        }
        if (attempt && attempt.state === "notStarted") {
            if (!shell.expectedRequestId
                    || attempt.requestId !== shell.expectedRequestId)
                return false
            const detail = attempt.error || null
            let reason = ""
            if (detail && detail.code) {
                const explanation = detail.detail || detail.what || detail.probableCause
                const recovery = detail.manualAction || detail.action
                reason = [detail.code, explanation, detail.impact, recovery]
                    .filter(function(value) { return typeof value === "string" && value.length > 0 })
                    .join("\n")
            }
            shell.failLaunch(reason !== "" ? reason
                : qsTr("LAUNCHER-LAUNCH-NOT-STARTED-001\nO jogo não chegou a iniciar. Verifique a causa na central e tente novamente."))
            return true
        }
        if (!observation.sessionId)
            return false
        if (shell.observedSessionId !== "" && observation.sessionId !== shell.observedSessionId)
            return false
        if (shell.launchState !== "launching" && shell.launchState !== "emulator-visible")
            return false
        shell.observedSessionId = observation.sessionId
        if (observation.state === "unknown") {
            shell.sessionUncertain = true
            shell.sessionRecoveryAvailable = !!(observation.recovery && observation.recovery.available)
            shell.launchError = qsTr("LAUNCHER-SESSION-UNCERTAIN-001\nO estado atual desta sessão não pôde ser confirmado. Um novo lançamento permanece bloqueado.")
            if (shell.sessionRecoveryAvailable)
                shell.launchError += "\n" + qsTr("O jogo anterior já não está ativo. Selecione Verificar sessão para liberar uma nova tentativa.")
            else
                shell.launchError += "\n" + qsTr("A observação continua. Sem evidência suficiente, consulte a sessão na central.")
            return true
        }
        if (observation.state === "running") {
            shell.sessionUncertain = false
            shell.sessionRecoveryAvailable = false
            return shell.markEmulatorVisible()
        }
        if (observation.state === "failed") {
            shell.failLaunch(observation.failureCode === "E-SESSION-ORPHANED"
                ? qsTr("E-SESSION-ORPHANED\nA sessão foi interrompida e o registro foi recuperado. O tempo de jogo não pôde ser confirmado. Volte para tentar novamente.")
                : qsTr("LAUNCHER-SESSION-FAILED-001\nA sessão registrou falha. Verifique os requisitos do jogo na central antes de tentar novamente."))
            return true
        }
        if (observation.state === "closed") {
            shell.sessionUncertain = false
            shell.sessionRecoveryAvailable = false
            shell.sessionRecoveryPending = false
            // Even a short game may close between two polls. A canonical
            // terminal record is evidence; window focus is not.
            if (shell.launchState === "launching")
                shell.markEmulatorVisible()
            shell.startReturnFade()
            shell.markReturning()
            if (shell.gamePage !== null)
                shell.back()
            else
                shell.recoverLaunch()
            return true
        }
        return false
    }
    property var gamePage: null
    property string homeFocus: _restoredFocus()
    // De onde o jogo foi aberto. É isto que a volta restaura.
    property string exitFocus: ""

    signal launchRequested(string gameId, string focusId)
    signal checkpointsRequested(string gameId)
    signal continueCheckpointRequested(string gameId)
    signal groupPlayRequested(string gameId)
    signal searchRequested()
    signal actionRequested(string actionId)
    signal feedbackRequested(string kind)
    signal launchStateRequested(string state)
    signal exitRequested()

    Timer {
        id: launchTimeout
        interval: 10000
        repeat: false
        running: shell.launchState === "launching"
        onTriggered: shell.markUnconfirmed()
    }

    Timer {
        id: returnFadeTimer
        interval: 180
        repeat: false
        onTriggered: shell.returnFadeActive = false
    }

    function startReturnFade() {
        if (accessibility && accessibility.reducedMotion) {
            returnFadeActive = false
            returnFadeOpacity = 0
            return false
        }
        returnFadeActive = true
        returnFadeOpacity = 1
        returnFadeTimer.restart()
        return true
    }

    function markUnconfirmed() {
        if (shell.launchState !== "launching" || shell.sessionUncertain)
            return false
        shell.launchError = qsTr("LAUNCHER-SESSION-UNCONFIRMED-001\nO início do jogo ainda não foi confirmado. A observação continua; um novo lançamento está bloqueado para evitar duplicação. Consulte a sessão na central.")
        shell.feedbackRequested("launch-unconfirmed")
        return true
    }

    function requestSessionRecovery() {
        if (!sessionUncertain || !sessionRecoveryAvailable || sessionRecoveryPending)
            return false
        sessionRecoveryPending = true
        sessionRecoveryRequested(sessionGameId, observedSessionId)
        return true
    }

    function _restoredFocus() {
        const fallback = focusMap && focusMap.initial ? focusMap.initial : ""
        if (focusMap && focusMap.nodes && focusMap.nodes[returnFocus] !== undefined)
            return returnFocus
        if (!returnContext || !focusMap || !focusMap.nodes)
            return fallback
        const saved = returnContext.focusId
        // Item que saiu da biblioteca enquanto o jogo rodava não pode deixar o
        // shell sem foco; o domínio já trata o caso, e aqui a defesa é a mesma.
        if (typeof saved !== "string" || focusMap.nodes[saved] === undefined)
            return fallback
        return saved
    }

    function moveHome(direction) {
        return home.move(direction)
    }

    function restoreHomeFocus() {
        // Depois de fechar uma superfície modal, o foco precisa voltar ao
        // componente que publica o currentFocus semântico. Focar apenas o
        // shell pai deixa a cena desenhada, mas com selectionReady falso e
        // teclas de navegação sem destinatário.
        home.forceActiveFocus()
        return true
    }

    function restoreSurfaceFocus() {
        if (shell.launchState === "failed")
            recoverButton.forceActiveFocus()
        else if (gamePage !== null)
            page.forceActiveFocus()
        else
            home.forceActiveFocus()
        return true
    }

    function openGame(gameId) {
        if (launchState === "launching" || launchState === "emulator-visible")
            return false
        if (typeof resolveGamePage !== "function")
            return false
        const page = resolveGamePage(gameId)
        if (!page)
            return false
        exitFocus = homeFocus
        gamePage = page
        return true
    }

    function launchFocused() {
        if (gamePage === null || (launchState !== "idle" && launchState !== "recovered"
                                  && launchState !== "failed"))
            return false
        launchError = ""
        observedSessionId = ""
        sessionUncertain = false
        sessionRecoveryAvailable = false
        sessionRecoveryPending = false
        sessionGameId = gamePage.gameId
        launchState = "preparing"
        launchStateRequested("preparing")
        launchState = "launching"
        launchStateRequested("launching")
        // O foco de saída viaja junto: é ele que o contexto de retorno grava.
        shell.launchRequested(gamePage.gameId, exitFocus)
        return true
    }

    function markEmulatorVisible() {
        if (launchState !== "launching")
            return false
        launchState = "emulator-visible"
        launchError = ""
        launchStateRequested("emulator-visible")
        return true
    }

    function markReturning() {
        if (launchState !== "emulator-visible")
            return false
        launchState = "returning"
        launchStateRequested("returning")
        return true
    }

    function recoverLaunch() {
        if (launchState !== "failed" && launchState !== "returning")
            return false
        launchError = ""
        launchState = "recovered"
        launchStateRequested("recovered")
        restoreSurfaceFocus()
        return true
    }

    function failLaunch(reason) {
        sessionUncertain = false
        sessionRecoveryAvailable = false
        sessionRecoveryPending = false
        launchError = String(reason || "Não foi possível iniciar o jogo.")
        launchState = "failed"
        launchStateRequested("failed")
        shell.feedbackRequested("launch-failed")
        return false
    }

    function back() {
        if (gamePage === null)
            return false
        // Leaving the details page does not end the game. Keep the session
        // lock and let its canonical terminal observation trigger recovery.
        gamePage = null
        if (exitFocus !== "")
            homeFocus = exitFocus
        if (launchState === "returning")
            recoverLaunch()
        return true
    }

    function handleEscape() {
        if (shell.gamePage !== null)
            return shell.back()
        shell.exitRequested()
        return true
    }

    Keys.onEscapePressed: shell.handleEscape()
    Keys.onPressed: function(event) {
        // 'F' abre a busca (rota de entrada por teclado/controle); o Steam Input
        // emula teclado, então esta é a via do "controle" também.
        if (event.text === "f" || event.text === "F") {
            shell.searchRequested()
            event.accepted = true
        }
    }
    focus: true

    LauncherHome {
        id: home
        objectName: "launcherHome"
        anchors.fill: parent
        visible: shell.screen === "home"
        focus: visible
        focusMap: shell.focusMap
        sections: shell.sections
        readinessRequest: shell.readinessRequest
        catalogSummary: shell.catalogSummary
        cinemaScene: shell.cinemaScene
        currentFocus: shell.homeFocus
        accessibility: shell.accessibility
        onCurrentFocusChanged: shell.homeFocus = currentFocus
        onEscapeRequested: shell.handleEscape()
        onGameActivated: function(gameId) {
            if (!shell.openGame(gameId))
                shell.feedbackRequested("activation-failed")
        }
        onActionActivated: function(actionId) { shell.actionRequested(actionId) }
        onFeedbackRequested: function(kind) { shell.feedbackRequested(kind) }
    }

    LauncherGamePage {
        id: page
        anchors.fill: parent
        visible: shell.screen === "game"
        focus: visible
        model: shell.gamePage !== null
            ? shell.gamePage
            : ({"gameId": "", "title": "", "platform": "", "lastPlayed": null,
                "initialFocus": "", "actions": []})
        accessibility: shell.accessibility
        readinessRequest: shell.readinessRequest
        onActivated: function(actionId) {
            if (actionId === "play")
                shell.launchFocused()
            else if (actionId === "checkpoints" && shell.gamePage)
                shell.checkpointsRequested(shell.gamePage.gameId)
            else if (actionId === "continueCheckpoint" && shell.gamePage)
                shell.continueCheckpointRequested(shell.gamePage.gameId)
            else if (actionId === "groupPlay" && shell.gamePage)
                shell.groupPlayRequested(shell.gamePage.gameId)
        }
        onBackRequested: shell.back()
    }

    Rectangle {
        id: returnFadeLayer
        objectName: "returnFadeLayer"
        anchors.fill: parent
        z: 9
        color: "#000000"
        visible: shell.returnFadeActive || opacity > 0.01
        opacity: shell.returnFadeActive ? shell.returnFadeOpacity : 0
        Behavior on opacity {
            enabled: !(shell.accessibility && shell.accessibility.reducedMotion)
            NumberAnimation { duration: 180; easing.type: Easing.OutCubic }
        }
    }

    Rectangle {
        id: launchOverlay
        objectName: "launchFailureOverlay"
        anchors.fill: parent
        z: 10
        visible: shell.launchState === "preparing"
            || shell.launchState === "launching" || shell.launchState === "failed"
            || shell.sessionUncertain
        // QML interpreta oito dígitos como #AARRGGBB. O valor anterior punha
        // 0x07 no alfa e deixava a página vazar por trás do texto da falha.
        color: "#ee071019"
        opacity: visible ? 1 : 0
        Behavior on opacity {
            NumberAnimation {
                duration: shell.accessibility && shell.accessibility.reducedMotion ? 0 : 180
            }
        }
        Accessible.name: shell.launchState === "failed"
            ? qsTr("Falha na sessão") : shell.sessionUncertain
            ? qsTr("Sessão não confirmada") : qsTr("Preparando o jogo")
        Accessible.description: shell.launchState === "failed" || shell.sessionUncertain
            ? shell.launchError : qsTr("Aguarde enquanto o jogo é iniciado")

        Column {
            anchors.centerIn: parent
            width: Math.min(parent.width - 48, 520)
            spacing: 16

            Text {
                id: launchFailureText
                objectName: "launchFailureText"
                width: parent.width
                height: Math.min(implicitHeight, launchOverlay.height - recoverButton.height - 96)
                text: shell.launchError !== ""
                    ? shell.launchError
                    : qsTr("Preparando %1…").arg(shell.gamePage
                        ? shell.gamePage.title : qsTr("o jogo"))
                color: "#f2f6fb"
                font.pixelSize: 22
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                maximumLineCount: 8
                elide: Text.ElideRight
            }

            Rectangle {
                id: sessionRecoveryButton
                objectName: "sessionRecoveryButton"
                anchors.horizontalCenter: parent.horizontalCenter
                visible: shell.sessionUncertain && shell.sessionRecoveryAvailable
                enabled: !shell.sessionRecoveryPending
                onVisibleChanged: { if (visible) forceActiveFocus() }
                width: 220; height: 48; radius: 8
                color: "#0b1622"
                border.width: activeFocus ? 3 : 1
                border.color: activeFocus ? "#55d8ff" : "#68839b"
                focus: visible
                Accessible.name: qsTr("Verificar sessão")
                Accessible.role: Accessible.Button
                Accessible.description: qsTr("Recuperar apenas o registro comprovadamente interrompido, sem encerrar processos")
                Text {
                    anchors.centerIn: parent
                    text: shell.sessionRecoveryPending ? qsTr("Verificando…") : qsTr("Verificar sessão")
                    color: "#ffffff"; font.pixelSize: 14
                }
                TapHandler { onTapped: shell.requestSessionRecovery() }
                Keys.onPressed: function(event) {
                    if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                        shell.requestSessionRecovery(); event.accepted = true
                    }
                }
            }

            Rectangle {
                id: recoverButton
                objectName: "launchFailureRetry"
                anchors.horizontalCenter: parent.horizontalCenter
                visible: shell.launchState === "failed"
                onVisibleChanged: {
                    if (visible) forceActiveFocus()
                }
                width: 220
                height: 48
                radius: 8
                color: "#0b1622"
                border.width: activeFocus ? 3 : 1
                border.color: activeFocus ? "#55d8ff" : "#68839b"
                focus: visible
                Accessible.name: qsTr("Voltar para a página do jogo")
                Accessible.role: Accessible.Button
                Accessible.description: qsTr("Dispensar a falha e tentar novamente")
                Text {
                    anchors.centerIn: parent
                    text: qsTr("Voltar e tentar")
                    color: "#ffffff"
                    font.pixelSize: 14
                }
                TapHandler { onTapped: shell.recoverLaunch() }
                Keys.onPressed: function(event) {
                    if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter
                            || event.key === Qt.Key_Space) {
                        shell.recoverLaunch()
                        event.accepted = true
                    }
                }
            }
        }
    }

}
