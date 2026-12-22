// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
//
// Superfície visual do OSD de sessão. O componente não executa operações nem
// interpreta capabilities: só desenha o read model allowlisted e encaminha a
// ação semântica escolhida para a ponte.

import QtQuick
import QtQuick.Controls
import ".."

Item {
    id: overlay

    property var overlayModel: null
    property var accessibility: ({"highContrast": false, "visualScale": 1.0,
        "reducedMotion": false})
    property string gameTitle: ""
    property string bridgeError: ""
    property string localError: ""
    property bool overlayOpen: false
    property bool allowScenePlayback: true
    property bool saveGalleryOpen: false
    property bool peripheralOpen: false
    property var hdPackPreview: null
    readonly property bool hdPackOpen: hdPackDialog.visible
    readonly property string hdPackComparisonText: hdPackDialog.profile?.comparison?.reason || ""
    property bool requestPending: false
    property int selectedIndex: _initialIndex()
    readonly property var actions: overlayModel && Array.isArray(overlayModel.actions)
        ? _visibleActions(overlayModel.actions) : []
    readonly property var saveStates: overlayModel && overlayModel.saveStates
        ? overlayModel.saveStates : null
    readonly property string checkpointRestoreMessage: saveStates?.restoreStatus === "waiting"
        ? qsTr("Aguardando o jogo para solicitar a restauração.")
        : saveStates?.restoreStatus === "requested"
            ? qsTr("Restauração solicitada. O núcleo não confirmou o progresso carregado.")
            : saveStates?.restoreStatus === "failed"
                ? qsTr("Não foi possível solicitar a restauração. Confira os checkpoints.")
                : saveStates?.restoreStatus === "cancelled"
                    ? qsTr("A restauração inicial foi cancelada.") : ""
    readonly property var peripherals: overlayModel && overlayModel.peripherals
        ? overlayModel.peripherals : null
    readonly property var criticalError: overlayModel?.criticalError || null
    readonly property var journeyAppearance: overlayModel && overlayModel.journeyAppearance
        ? overlayModel.journeyAppearance : ({})
    readonly property var journeyTheme: journeyAppearance.theme || ({})
    readonly property var menuPresentation: journeyAppearance.sessionMenu || ({})
    readonly property string menuLayout: menuPresentation.layout || "cards"
    readonly property var drawnScene: journeyAppearance.appearance?.mode === "authored-scene"
        ? journeyTheme.compiledScene?.views?.[0] : null
    property bool forceStandardMenu: false
    readonly property var authoredEventActions: ({
        "session-pause": "pause", "session-save": "saveState", "session-load": "loadState",
        "session-disc": "swapDisc", "session-exit": "exit", "session-screenshot": "screenshot",
        "session-hd-pack": "open-hd-pack",
        "session-mute": "mute", "session-fast-forward": "fastForward", "session-rewind": "rewind",
        "open-controllers": "open-controllers", "session-transmission": "open-transmission",
        "session-record-video": "record-video"
    })
    readonly property var authoredAvailability: {
        const events = {"session-close": true}
        for (const event in authoredEventActions)
            events[event] = actions.some(
                action => action.id === authoredEventActions[event] && action.enabled === true)
        return events
    }
    readonly property var authoredEvents: requestPending ? {"session-close": true} : authoredAvailability
    readonly property var drawnMenuView: {
        if (!drawnScene || !menuPresentation.hideUnavailable)
            return drawnScene
        return Object.assign({}, drawnScene, {
            elements: (drawnScene.elements || []).filter(element =>
                !authoredEventActions[element.sceneAction] || authoredAvailability[element.sceneAction])
        })
    }
    readonly property bool useDrawnControls: !forceStandardMenu && menuPresentation.useSceneControls === true
        && !!drawnScene && (drawnScene.elements || []).some(element =>
            !!authoredEventActions[element.sceneAction] && authoredAvailability[element.sceneAction])
    readonly property var themeTokens: journeyTheme.resolved || ({})
    readonly property var themeColors: themeTokens.color || ({})
    readonly property var sceneSurfaceBook: journeyTheme.sceneSurfaces || ({})
    readonly property var sceneSurfaceSlots: sceneSurfaceBook.slots || ({})
    readonly property var sceneSurfaceComponents: sceneSurfaceBook.components || ({})
    readonly property bool highContrast: !!(accessibility && accessibility.highContrast)
        || journeyTheme.highContrast === true
    readonly property bool reducedMotion: !!(accessibility && accessibility.reducedMotion)
        || journeyTheme.reducedMotion === true
    readonly property real visualScale: accessibility && Number(accessibility.visualScale) > 0
        ? Number(accessibility.visualScale) : 1.0
    readonly property string activeSurfaceSlot: journeyAppearance.stageId === "saves"
        ? "saveStates" : journeyAppearance.stageId === "bezel" ? "bezel" : "osd"
    readonly property var activeSurface: _surfaceComponent(activeSurfaceSlot)
    readonly property int actionPageSize: !Array.isArray(menuPresentation.actions)
        && Number(activeSurface?.maxItems) > 0 ? Math.max(1, Math.floor(Number(activeSurface.maxItems)))
        : Math.max(1, actions.length)
    readonly property int actionPageStart: Math.floor(selectedIndex / actionPageSize) * actionPageSize
    readonly property int actionPageCount: Math.max(1, Math.ceil(actions.length / actionPageSize))
    readonly property var visibleActions: actions.slice(actionPageStart, actionPageStart + actionPageSize)
    readonly property color backgroundColor: highContrast ? "#000000"
        : _safeColor(themeColors.background, "#071019")
    readonly property color panelColor: highContrast ? "#000000"
        : _safeColor(themeColors.surface, "#101c2b")
    readonly property color accentColor: highContrast ? "#ffffff"
        : _safeColor(themeColors.accent, "#7dd3fc")
    readonly property color primaryTextColor: highContrast ? "#ffffff"
        : _safeColor(themeColors.text, "#f8fafc")
    readonly property color mutedTextColor: highContrast ? "#e8e8e8"
        : _safeColor(themeColors.textMuted, "#a8b8ca")
    readonly property color borderColor: highContrast ? "#ffffff"
        : _safeColor(themeColors.border, "#2b4963")
    readonly property int motionDuration: reducedMotion ? 0
        : Math.max(0, Math.min(1000, Number(themeTokens.motion
            && themeTokens.motion.durationNormal || 160)))
    readonly property string currentActionId: selectedIndex >= 0 && selectedIndex < actions.length
        ? String(actions[selectedIndex].id || "") : ""

    signal actionRequested(string actionId)
    signal saveStateRequested(string actionId, int slot, string checkpointId)
    signal discRequested(string discId)
    signal appearanceStageRequested(string stageId)
    signal checkpointAnnotationRequested(string identity, var changes)
    signal closeRequested()
    signal controllersRequested()
    signal transmissionRequested()
    signal hdPackRequested(string mode)


    function _safeColor(value, fallback) {
        if (typeof value !== "string")
            return fallback
        const candidate = value.trim()
        return /^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$/.test(candidate)
            ? candidate : fallback
    }

    function _surfaceComponent(slotId) {
        const slot = sceneSurfaceSlots[String(slotId)]
        return slot && typeof slot.component === "string"
            ? sceneSurfaceComponents[slot.component] || null : null
    }

    function _visibleActions(source) {
        let result = source
        if (overlayModel.sessionMenuCatalog === true) {
            result = source.concat([
                {id: "open-controllers", label: qsTr("Controles"), enabled: true},
                {id: "open-transmission", label: qsTr("Compartilhar tela"),
                    enabled: overlayModel.transmissionSettingsAvailable === true}
            ])
            if (overlayModel.hdPackNextLaunch === true)
                result = result.concat([{id: "open-hd-pack", label: qsTr("HD Pack"), enabled: true}])
        }
        const hasSurfaceItems = activeSurface && Array.isArray(activeSurface.items)
            && activeSurface.items.length > 0
        const standardMenu = overlayModel.sessionMenuCatalog === true
            && !Array.isArray(menuPresentation.actions) && !hasSurfaceItems
        if (standardMenu) {
            // The native menu groups play, saves and devices before optional
            // capture and speed commands. Studio can still expose every action.
            const order = ["pause", "saveState", "loadState", "open-hd-pack", "open-controllers",
                "screenshot", "record-video", "open-transmission", "swapDisc",
                "mute", "fastForward", "rewind", "exit"]
            result = order.map(id => result.find(action => action.id === id))
                .filter(action => !!action)
        }
        if (Array.isArray(menuPresentation.actions)) {
            result = menuPresentation.actions.map(id => result.find(action => action.id === id))
                .filter(action => !!action)
        } else if (hasSurfaceItems) {
            result = result.filter(function(action) {
                return activeSurface.items.indexOf(String(action.id || "")) >= 0
            })
        }
        if (menuPresentation.hideUnavailable === true)
            result = result.filter(action => action.enabled === true)
        return result
    }

    function _initialIndex() {
        if (!actions.length)
            return 0
        const requested = overlayModel.sessionMenuCatalog === true
            ? String(actions.find(action => action.enabled === true)?.id || "")
            : String(overlayModel.focusedAction || "")
        for (let i = 0; i < actions.length; ++i)
            if (String(actions[i].id || "") === requested)
                return i
        return 0
    }

    function setModel(value) {
        // O estado da sessão é republicado enquanto o overlay está aberto. A
        // escolha do usuário sobrevive à atualização: voltar ao foco inicial a
        // cada leitura desfazia a seta antes do Enter e deixava Pausar e Sair
        // inalcançáveis pelo teclado.
        const current = overlay.overlayOpen && selectedIndex >= 0 && selectedIndex < actions.length
            ? String(actions[selectedIndex].id || "") : ""
        overlay.overlayModel = value
        if (current === "" || !overlay.focusAction(current))
            overlay.selectedIndex = _initialIndex()
        if (overlay.saveGalleryOpen)
            saveGallery.setModel(overlay.saveStates)
        if (overlay.peripheralOpen)
            peripheralSurface.setModel(overlay.peripherals)
        overlay.localError = ""
    }

    function openOverlay(value) {
        if (value !== undefined)
            setModel(value)
        overlay.overlayOpen = true
        overlay.saveGalleryOpen = false
        overlay.peripheralOpen = false
        saveGallery.visible = false
        peripheralSurface.visible = false
        overlay.forceActiveFocus()
    }

    function closeOverlay() {
        if (!overlay.overlayOpen)
            return false
        overlay.closeRequested()
        return true
    }

    readonly property string focusedReason: {
        const action = selectedIndex >= 0 && selectedIndex < actions.length
            ? actions[selectedIndex] : null
        if (!action || action.enabled === true)
            return ""
        return qsTr("%1: %2").arg(String(action.label || action.id || ""))
            .arg(_text(action.reason, qsTr("indisponível nesta sessão.")))
    }

    function stateLabel(state) {
        const labels = {
            "launching": qsTr("iniciando"), "running": qsTr("em jogo"),
            "suspending": qsTr("pausando"), "suspended": qsTr("pausado"),
            "resuming": qsTr("retomando"), "closing": qsTr("encerrando")
        }
        return labels[String(state || "")] || qsTr("indisponível")
    }

    function focusAction(actionId) {
        for (let i = 0; i < actions.length; ++i) {
            if (String(actions[i].id || "") !== String(actionId))
                continue
            overlay.selectedIndex = i
            return true
        }
        return false
    }

    function move(direction) {
        if (actions.length === 0)
            return false
        let step = (direction === "left" || direction === "up") ? -1 : 1
        if (menuLayout === "cards" && (direction === "up" || direction === "down"))
            step *= actionGrid.columns
        step %= actions.length
        if (step === 0) step = direction === "left" || direction === "up" ? -1 : 1
        let next = overlay.selectedIndex
        for (let count = 0; count < actions.length; ++count) {
            next = (next + step + actions.length) % actions.length
            if (actions[next] !== undefined) {
                overlay.selectedIndex = next
                return true
            }
        }
        return false
    }

    function activateFocused() {
        if (requestPending || selectedIndex < 0 || selectedIndex >= actions.length)
            return false
        const action = actions[selectedIndex]
        if (!action || action.enabled !== true) {
            overlay.localError = action && action.reason
                ? String(action.reason)
                : qsTr("Esta ação está indisponível nesta sessão.")
            return false
        }
        if (action.id === "open-controllers") {
            overlay.controllersRequested()
            return true
        }
        if (action.id === "open-transmission") {
            overlay.transmissionRequested()
            return true
        }
        if (action.id === "open-hd-pack") {
            hdPackDialog.profile = overlay.hdPackPreview
            hdPackDialog.notice = ""
            hdPackDialog.open()
            if (!overlay.hdPackPreview)
                overlay.hdPackRequested("")
            return true
        }
        if ((String(action.id) === "saveState" || String(action.id) === "loadState")
                && overlay.saveStates
                && (overlay.saveStates.saveAvailable === true
                    || overlay.saveStates.loadAvailable === true)) {
            return overlay.openSaveGallery(String(action.id))
        }
        if (String(action.id) === "swapDisc" && overlay.peripherals
                && overlay.peripherals.available === true) {
            overlay.peripheralOpen = true
            peripheralSurface.setModel(overlay.peripherals)
            peripheralSurface.openSurface()
            return true
        }
        if (String(action.id) === "exit") {
            exitConfirmation.open()
            return true
        }
        // D-20: sem save existente a galeria não abre e não há slot escolhível na
        // tela. O adapter recusa o despacho sem slot, então salvar cai no slot
        // livre padrão da UI (0) — o mesmo que a galeria oferece quando existe.
        if (String(action.id) === "saveState") {
            overlay.localError = ""
            overlay.saveStateRequested("saveState", 0, "")
            return true
        }
        overlay.localError = ""
        overlay.actionRequested(String(action.id))
        return true
    }

    function openSaveGallery(mode) {
        if (!overlay.saveStates || !(overlay.saveStates.checkpoints || overlay.saveStates.saveAvailable
                                     || overlay.saveStates.loadAvailable || overlay.saveStates.available))
            return false
        overlay.saveGalleryOpen = true
        saveGallery.setModel(overlay.saveStates)
        saveGallery.openGallery(mode)
        overlay.appearanceStageRequested("saves")
        return true
    }

    function closeSaveGallery() {
        if (!overlay.saveGalleryOpen)
            return false
        overlay.saveGalleryOpen = false
        saveGallery.visible = false
        overlay.forceActiveFocus()
        overlay.appearanceStageRequested(
            overlay.overlayModel && overlay.overlayModel.state === "suspended" ? "pause" : "osd")
        return true
    }

    function closePeripheralSurface() {
        if (!overlay.peripheralOpen)
            return false
        overlay.peripheralOpen = false
        peripheralSurface.visible = false
        overlay.forceActiveFocus()
        return true
    }

    function _text(value, fallback) {
        return typeof value === "string" && value.length > 0 ? value : fallback
    }

    visible: overlay.overlayOpen
    focus: overlay.overlayOpen
    // A sessão pode deixar a página de detalhes visível no mesmo frame em que
    // o modal abre. Este é um limite de composição, não só de foco: manter o
    // overlay numa camada explícita e recortada evita que o conteúdo abaixo
    // atravesse a superfície durante a troca de estado.
    z: 100
    clip: true
    layer.enabled: true

    Rectangle {
        objectName: "sessionOverlayBackdrop"
        anchors.fill: parent
        // O OSD precisa ser uma superfície legível sobre a página e sobre
        // qualquer janela de retorno. Opacidade total impede vazamento de
        // títulos/metadados por trás do contraste cinematográfico.
        color: overlay.backgroundColor
        opacity: overlay.overlayOpen ? 1 : 0
        visible: overlay.overlayOpen && !overlay.saveGalleryOpen && !overlay.peripheralOpen
        Behavior on opacity {
            NumberAnimation { duration: overlay.motionDuration }
        }
    }

    Rectangle {
        id: panel
        objectName: "sessionOverlayPanel"
        anchors.centerIn: parent
        width: Math.min(parent.width - 64, 900)
        height: Math.min(parent.height - 64, 650)
        radius: 18
        color: overlay.panelColor
        border.width: overlay.highContrast ? 3 : 1
        border.color: overlay.borderColor
        visible: overlay.overlayOpen && !overlay.saveGalleryOpen && !overlay.peripheralOpen
            && !overlay.useDrawnControls
        z: 1
        opacity: 1

        Column {
            anchors.fill: parent
            anchors.margins: 28
            spacing: 18

            Row {
                width: parent.width
                spacing: 18

                readonly property bool showControllerShortcut: !overlay.actions.some(
                    action => action.id === "open-controllers" && action.enabled)
                id: sessionHeader
                Column {
                    width: Math.max(0, parent.width - closeButton.width - parent.spacing
                        - (sessionHeader.showControllerShortcut ? controllersButton.width + parent.spacing : 0))
                    spacing: 4
                    Text {
                        text: qsTr("CONTROLE DA SESSÃO")
                        color: overlay.accentColor
                        font.pixelSize: 13 * overlay.visualScale
                        font.bold: true
                    }
                    Text {
                        text: overlay.gameTitle !== "" ? overlay.gameTitle
                            : _text(overlay.overlayModel ? overlay.overlayModel.gameId : "",
                                    qsTr("Jogo em execução"))
                        color: overlay.primaryTextColor
                        font.pixelSize: 26 * overlay.visualScale
                        font.bold: true
                        elide: Text.ElideRight
                        width: parent.width
                    }
                }

                Rectangle {
                    id: closeButton
                    width: 116
                    height: 44
                    radius: 8
                    color: overlay.panelColor
                    border.width: activeFocus ? 3 : 1
                    border.color: activeFocus ? overlay.accentColor : overlay.borderColor
                    Accessible.name: qsTr("Fechar controle da sessão")
                    Accessible.role: Accessible.Button
                    Text {
                        anchors.centerIn: parent
                        text: qsTr("Voltar ao jogo")
                        color: overlay.primaryTextColor
                        font.pixelSize: 14 * overlay.visualScale
                    }
                    Accessible.onPressAction: overlay.closeOverlay()
                    TapHandler { onTapped: overlay.closeOverlay() }
                }
                Button {
                    id: controllersButton
                    objectName: "sessionOverlayControllers"
                    visible: sessionHeader.showControllerShortcut
                    width: 116
                    height: 44
                    text: qsTr("Controles")
                    onClicked: overlay.controllersRequested()
                }
            }

            Row {
                spacing: 12
                Text {
                    text: qsTr("Estado: %1").arg(overlay.stateLabel(overlay.overlayModel
                        ? overlay.overlayModel.state : ""))
                    color: overlay.mutedTextColor
                    font.pixelSize: 14 * overlay.visualScale
                }
                Text {
                    visible: overlay.requestPending
                    text: qsTr("Atualizando…")
                    color: overlay.accentColor
                    font.pixelSize: 14 * overlay.visualScale
                }
            }

            Flickable {
                id: actionViewport
                width: parent.width
                readonly property int inset: 2
                height: Math.min(contentHeight, Math.max(80, panel.height - 250))
                contentWidth: actionGrid.width + 2 * inset
                contentHeight: actionGrid.height + 2 * inset
                clip: true
                ScrollBar.vertical: ScrollBar { }
                ScrollBar.horizontal: ScrollBar { }

                Grid {
                id: actionGrid
                x: actionViewport.inset
                y: actionViewport.inset
                readonly property real innerWidth: actionViewport.width - 2 * actionViewport.inset
                readonly property real itemWidth: overlay.menuLayout === "horizontal" ? 156
                    : Math.floor((innerWidth - columnSpacing * (columns - 1)) / columns)
                width: overlay.menuLayout === "horizontal"
                    ? Math.max(innerWidth, columns * itemWidth + (columns - 1) * columnSpacing)
                    : innerWidth
                columns: overlay.menuLayout === "horizontal" ? Math.max(1, overlay.visibleActions.length)
                    : overlay.menuLayout === "cards" ? Math.min(overlay.actionPageSize, actionViewport.width < 540 ? 2 : 4) : 1
                rowSpacing: 10
                columnSpacing: 10

                Repeater {
                    id: actionRepeater
                    model: overlay.visibleActions
                    delegate: Rectangle {
                        required property var modelData
                        required property int index
                        width: actionGrid.itemWidth
                        height: overlay.menuLayout === "vertical" ? 46 : 58
                        radius: 8
                        // Foco é borda e peso, como no botão Jogar e na
                        // confirmação: o preenchimento de destaque deixava o
                        // rótulo branco sobre azul claro.
                        color: modelData.enabled === true
                            ? (index + overlay.actionPageStart === overlay.selectedIndex ? overlay.backgroundColor : overlay.panelColor)
                            : (index + overlay.actionPageStart === overlay.selectedIndex ? "#3b2f20" : overlay.backgroundColor)
                        opacity: modelData.enabled === true ? 1 : 0.62
                        border.width: index + overlay.actionPageStart === overlay.selectedIndex ? 3 : 1
                        border.color: index + overlay.actionPageStart === overlay.selectedIndex
                            ? (modelData.enabled === true ? overlay.accentColor : "#fbbf24")
                            : overlay.borderColor
                        Accessible.name: String(modelData.label || modelData.id || "")
                        Accessible.role: Accessible.Button
                        Accessible.description: modelData.enabled === true
                            ? qsTr("Ação disponível")
                            : String(modelData.reason || qsTr("Ação indisponível"))
                        Text {
                            anchors.fill: parent
                            anchors.margins: 8
                            text: String(modelData.label || modelData.id || "")
                                + (overlay.menuLayout === "list" && modelData.enabled !== true && modelData.reason
                                    ? "\n" + modelData.reason : "")
                            color: modelData.enabled === true
                                ? overlay.primaryTextColor : overlay.mutedTextColor
                            font.pixelSize: 13 * overlay.visualScale
                            font.bold: index === overlay.selectedIndex
                            horizontalAlignment: overlay.menuLayout === "list" ? Text.AlignLeft : Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            wrapMode: Text.Wrap
                        }
                        Accessible.onPressAction: {
                            overlay.selectedIndex = index + overlay.actionPageStart
                            overlay.activateFocused()
                        }
                        TapHandler {
                            onTapped: {
                                overlay.selectedIndex = index + overlay.actionPageStart
                                overlay.activateFocused()
                            }
                        }
                    }
                }
                }
            }

            // O motivo aparece com o foco, não só depois do Enter: a ação
            // esmaecida sem explicação parecia defeito.
            Row {
                visible: overlay.actionPageCount > 1
                spacing: 12
                Button {
                    text: qsTr("Página anterior")
                    enabled: overlay.actionPageStart > 0 && !overlay.requestPending
                    onClicked: overlay.selectedIndex = Math.max(0, overlay.actionPageStart - overlay.actionPageSize)
                }
                Text {
                    text: qsTr("Página %1 de %2").arg(Math.floor(overlay.actionPageStart / overlay.actionPageSize) + 1)
                        .arg(overlay.actionPageCount)
                    color: overlay.mutedTextColor
                }
                Button {
                    text: qsTr("Próxima página")
                    enabled: overlay.actionPageStart + overlay.actionPageSize < overlay.actions.length && !overlay.requestPending
                    onClicked: overlay.selectedIndex = overlay.actionPageStart + overlay.actionPageSize
                }
            }

            Text {
                objectName: "launcherSessionOverlayFocusedReason"
                width: parent.width
                visible: text !== ""
                text: overlay.focusedReason
                color: overlay.mutedTextColor
                font.pixelSize: 14 * overlay.visualScale
                wrapMode: Text.Wrap
                maximumLineCount: 2
                elide: Text.ElideRight
            }

            Text {
                width: parent.width
                visible: overlay.checkpointRestoreMessage !== ""
                text: overlay.checkpointRestoreMessage
                color: overlay.mutedTextColor
                font.pixelSize: 14 * overlay.visualScale
                wrapMode: Text.Wrap
            }

            Rectangle {
                width: parent.width
                height: Math.max(72, errorText.implicitHeight + 24)
                radius: 8
                visible: overlay.bridgeError !== "" || overlay.localError !== ""
                    || (overlay.overlayModel && overlay.overlayModel.diagnostic)
                    || overlay.criticalError !== null
                color: overlay.highContrast ? "#000000" : _safeColor(themeColors.error, "#241a1e")
                border.width: 1
                border.color: _safeColor(themeColors.error, "#fb7185")
                Text {
                    id: errorText
                    anchors.fill: parent
                    anchors.margins: 12
                    text: overlay.bridgeError !== "" ? overlay.bridgeError
                        : overlay.localError !== "" ? overlay.localError
                        : overlay.criticalError !== null
                        ? [_text(overlay.criticalError.code, "AURA-OSD-ERROR-004"),
                           _text(overlay.criticalError.message
                                 || overlay.criticalError.detail,
                                 qsTr("A sessão registrou um erro crítico.")),
                           _text(overlay.criticalError.impact, ""),
                           _text(overlay.criticalError.nextAction,
                                 qsTr("Verifique a sessão e tente novamente."))]
                            .filter(function(value) { return value !== "" }).join("\n")
                        : _text(overlay.overlayModel ? overlay.overlayModel.diagnostic : "",
                                qsTr("A sessão ainda não está disponível para controle."))
                    color: overlay.primaryTextColor
                    font.pixelSize: 14 * overlay.visualScale
                    wrapMode: Text.Wrap
                    maximumLineCount: 5
                    elide: Text.ElideRight
                }
            }

            Item { width: 1; height: 1 }

            Text {
                width: parent.width
                text: qsTr("← ↑ ↓ → Navegar   Enter Selecionar   Esc Fechar")
                color: overlay.mutedTextColor
                font.pixelSize: 13 * overlay.visualScale
                horizontalAlignment: Text.AlignHCenter
            }
        }
    }

    function finishHdPackRequest(profile, message) {
        if (!hdPackDialog.visible)
            return
        if (profile)
            hdPackDialog.profile = profile
        hdPackDialog.notice = message || ""
    }

    function closeHdPack() {
        hdPackDialog.close()
    }

    Dialog {
        id: hdPackDialog
        objectName: "launcherSessionHdPack"
        property var profile: null
        property string notice: ""
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        focus: true
        width: Math.min(560, Math.max(280, overlay.width - 32))
        padding: 20
        onOpened: (profile ? hdPackMode : hdPackBack).forceActiveFocus()
        onProfileChanged: {
            if (opened && profile)
                hdPackMode.forceActiveFocus()
        }
        onClosed: overlay.forceActiveFocus()
        Overlay.modal: Rectangle { color: "#a6000000" }
        background: Rectangle {
            color: overlay.panelColor
            radius: 12
            border.width: 1
            border.color: overlay.borderColor
        }
        contentItem: Column {
            spacing: 12
            Text {
                width: parent.width
                text: qsTr("NES / Famicom · HD Pack")
                color: overlay.primaryTextColor
                font.pixelSize: 20 * overlay.visualScale
                font.bold: true
            }
            Text {
                width: parent.width
                text: qsTr("A escolha vale no próximo lançamento.")
                color: overlay.primaryTextColor
                font.pixelSize: 15 * overlay.visualScale
                wrapMode: Text.WordWrap
            }
            Text {
                objectName: "launcherSessionHdPackComparison"
                width: parent.width
                text: hdPackDialog.profile?.comparison?.reason || ""
                visible: text !== ""
                color: overlay.mutedTextColor
                font.pixelSize: 13 * overlay.visualScale
                wrapMode: Text.WordWrap
            }
            Row {
                id: hdPackFrames
                objectName: "launcherSessionHdPackFrames"
                width: parent.width
                spacing: 8
                visible: hdPackDialog.profile !== null
                readonly property var observedFrames: {
                    const value = hdPackDialog.profile && hdPackDialog.profile.comparison
                        ? hdPackDialog.profile.comparison.frames : null
                    // A lista publicada pelo Python chega como sequência do Qt.
                    // Array.isArray seria falso e os quadros sumiriam.
                    if (value == null || typeof value === "string" || typeof value.length !== "number")
                        return []
                    const frames = []
                    for (let index = 0; index < value.length; ++index) {
                        if (value[index])
                            frames.push(value[index])
                    }
                    return frames
                }
                function frameFor(modeId) {
                    for (let index = 0; index < observedFrames.length; ++index) {
                        const frame = observedFrames[index]
                        if (frame && frame.id === modeId)
                            return frame
                    }
                    return null
                }
                Repeater {
                    model: [
                        {modeId: "original", title: qsTr("Original")},
                        {modeId: "enhanced", title: qsTr("HD Pack")}
                    ]
                    delegate: Column {
                        id: frameColumn
                        required property var modelData
                        width: (hdPackFrames.width - hdPackFrames.spacing) / 2
                        spacing: 4
                        readonly property var frame: hdPackFrames.frameFor(modelData.modeId)
                        Text {
                            width: frameColumn.width
                            text: modelData.title
                            color: overlay.primaryTextColor
                            font.pixelSize: 13 * overlay.visualScale
                            font.bold: true
                        }
                        Rectangle {
                            objectName: "launcherSessionHdPackFrame-" + modelData.modeId
                            width: frameColumn.width
                            height: 96
                            radius: 8
                            color: overlay.backgroundColor
                            border.width: 1
                            border.color: overlay.borderColor
                            Loader {
                                anchors.fill: parent
                                anchors.margins: 6
                                active: !!frameColumn.frame
                                sourceComponent: Image {
                                    objectName: "launcherSessionHdPackImage-" + frameColumn.modelData.modeId
                                    anchors.fill: parent
                                    source: frameColumn.frame.imageUrl
                                    fillMode: Image.PreserveAspectFit
                                    asynchronous: true
                                    cache: false
                                }
                            }
                            Text {
                                anchors.centerIn: parent
                                width: parent.width - 12
                                visible: !frameColumn.frame
                                text: qsTr("Sem captura observada")
                                color: overlay.mutedTextColor
                                font.pixelSize: 12 * overlay.visualScale
                                horizontalAlignment: Text.AlignHCenter
                                wrapMode: Text.WordWrap
                            }
                        }
                        Text {
                            width: frameColumn.width
                            visible: !!frameColumn.frame
                            text: frameColumn.frame
                                ? frameColumn.frame.width + "×" + frameColumn.frame.height : ""
                            color: overlay.mutedTextColor
                            font.pixelSize: 12 * overlay.visualScale
                        }
                    }
                }
            }
            Text {
                width: parent.width
                text: hdPackDialog.notice || hdPackDialog.profile?.reason
                    || (overlay.requestPending ? qsTr("Consultando o jogo…") : "")
                color: overlay.mutedTextColor
                font.pixelSize: 13 * overlay.visualScale
                wrapMode: Text.WordWrap
                visible: text !== ""
            }
            SteamComboBox {
                id: hdPackMode
                objectName: "launcherSessionHdPackMode"
                width: parent.width
                visible: !!hdPackDialog.profile
                enabled: !overlay.requestPending
                model: hdPackDialog.profile?.choices || []
                textRole: "label"
                valueRole: "id"
                currentIndex: Math.max(0, (hdPackDialog.profile?.choices || []).findIndex(
                    choice => choice.id === hdPackDialog.profile?.selected))
                surfaceColor: overlay.backgroundColor
                raisedColor: overlay.panelColor
                borderColor: overlay.borderColor
                textColor: overlay.primaryTextColor
                mutedColor: overlay.mutedTextColor
                focus: visible
                KeyNavigation.priority: KeyNavigation.BeforeItem
                KeyNavigation.down: hdPackSave.enabled ? hdPackSave : hdPackBack
            }
            DarkButton {
                id: hdPackSave
                objectName: "launcherSessionHdPackSave"
                width: parent.width
                implicitHeight: Math.max(44, 44 * overlay.visualScale)
                text: qsTr("Salvar para o próximo lançamento")
                visible: !!hdPackDialog.profile
                enabled: !overlay.requestPending && !!hdPackMode.currentValue
                    && hdPackMode.currentValue !== hdPackDialog.profile?.selected
                    && (hdPackMode.currentValue !== "enhanced" || hdPackDialog.profile?.state === "ready")
                palette.button: overlay.panelColor
                palette.buttonText: overlay.primaryTextColor
                labelColor: enabled ? overlay.backgroundColor : overlay.mutedTextColor
                background: Rectangle {
                    color: hdPackSave.enabled ? overlay.accentColor : overlay.backgroundColor
                    radius: 8
                    border.width: hdPackSave.activeFocus ? 2 : 1
                    border.color: hdPackSave.activeFocus ? overlay.primaryTextColor : overlay.borderColor
                }
                KeyNavigation.up: hdPackMode
                KeyNavigation.down: hdPackBack
                onClicked: {
                    hdPackDialog.notice = ""
                    if (overlay.hdPackPreview) {
                        hdPackDialog.profile = Object.assign({}, hdPackDialog.profile,
                            {selected: hdPackMode.currentValue})
                        hdPackDialog.notice = qsTr("Escolha de exemplo.")
                    } else {
                        overlay.hdPackRequested(String(hdPackMode.currentValue))
                    }
                }
            }
            DarkButton {
                id: hdPackBack
                width: parent.width
                implicitHeight: Math.max(44, 44 * overlay.visualScale)
                text: qsTr("Voltar")
                palette.button: overlay.panelColor
                palette.buttonText: overlay.primaryTextColor
                background: Rectangle {
                    color: overlay.panelColor
                    radius: 8
                    border.width: hdPackBack.activeFocus ? 2 : 1
                    border.color: hdPackBack.activeFocus ? overlay.accentColor : overlay.borderColor
                }
                KeyNavigation.up: hdPackSave.enabled ? hdPackSave : hdPackMode
                onClicked: hdPackDialog.close()
            }
        }
    }

    Dialog {
        id: exitConfirmation
        objectName: "launcherSessionExitConfirmation"
        modal: true
        focus: true
        anchors.centerIn: parent
        width: Math.max(280, Math.min(520, overlay.width - 32))
        padding: 20
        title: qsTr("Sair do jogo?")
        parent: Overlay.overlay
        // O foco nasce em Cancelar para evitar encerramentos acidentais.
        property int choice: 0
        readonly property bool canSave: overlay.overlayModel?.state === "running"
            && overlay.saveStates?.saveAvailable === true && Number.isInteger(overlay.saveStates?.nextSlot)
        readonly property var choices: canSave
            ? [qsTr("Cancelar"), qsTr("Sair sem checkpoint"), qsTr("Salvar checkpoint e sair")]
            : [qsTr("Cancelar"), qsTr("Sair do jogo")]
        function activateChoice() {
            if (exitConfirmation.choice > 0 && exitConfirmation.choice < exitConfirmation.choices.length)
                exitConfirmation.accept()
            else
                exitConfirmation.reject()
        }
        onOpened: {
            exitConfirmation.choice = 0
            exitChoices.forceActiveFocus()
        }
        onAccepted: {
            overlay.localError = ""
            overlay.actionRequested(exitConfirmation.choice === 2 && exitConfirmation.canSave
                ? "saveAndExit" : "exit")
            overlay.forceActiveFocus()
        }
        onRejected: overlay.forceActiveFocus()
        // Os botões padrão do estilo não recebiam foco de teclado e o painel
        // branco do sistema deixava o texto do tema ilegível.
        background: Rectangle {
            color: overlay.panelColor
            radius: 12
            border.width: 1
            border.color: overlay.accentColor
        }
        header: Text {
            text: exitConfirmation.title
            color: overlay.primaryTextColor
            font.pixelSize: 20 * overlay.visualScale
            font.bold: true
            padding: 20
            bottomPadding: 0
        }
        contentItem: FocusScope {
            id: exitChoices
            objectName: "launcherSessionExitChoices"
            implicitHeight: exitColumn.implicitHeight
            focus: true
            Keys.onLeftPressed: exitConfirmation.choice = Math.max(0, exitConfirmation.choice - 1)
            Keys.onRightPressed: exitConfirmation.choice = Math.min(exitConfirmation.choices.length - 1, exitConfirmation.choice + 1)
            Keys.onUpPressed: exitConfirmation.choice = Math.max(0, exitConfirmation.choice - 1)
            Keys.onDownPressed: exitConfirmation.choice = Math.min(exitConfirmation.choices.length - 1, exitConfirmation.choice + 1)
            Keys.onReturnPressed: exitConfirmation.activateChoice()
            Keys.onEnterPressed: exitConfirmation.activateChoice()
            Keys.onSpacePressed: exitConfirmation.activateChoice()
            Keys.onEscapePressed: exitConfirmation.reject()
            Column {
                id: exitColumn
                width: parent.width
                spacing: 16
                Text {
                    width: parent.width
                    text: exitConfirmation.canSave
                        ? qsTr("Salvar e sair cria um checkpoint em um slot livre antes de encerrar a sessão.")
                        : qsTr("Confirme que o progresso está salvo antes de encerrar a sessão.")
                    color: overlay.primaryTextColor
                    font.pixelSize: 14 * overlay.visualScale
                    wrapMode: Text.WordWrap
                }
                Column {
                    width: parent.width
                    spacing: 8
                    Repeater {
                        model: exitConfirmation.choices
                        delegate: Rectangle {
                            required property string modelData
                            required property int index
                            objectName: index === 1 ? "launcherSessionExitConfirm"
                                : index === 2 ? "launcherSessionSaveAndExit" : "launcherSessionExitCancel"
                            width: parent.width
                            height: Math.max(48, 40 * overlay.visualScale)
                            radius: 8
                            color: overlay.backgroundColor
                            border.width: index === exitConfirmation.choice ? 3 : 1
                            border.color: index === exitConfirmation.choice
                                ? overlay.accentColor : overlay.borderColor
                            Accessible.name: modelData
                            Accessible.role: Accessible.Button
                            Accessible.onPressAction: {
                                exitConfirmation.choice = index
                                exitConfirmation.activateChoice()
                            }
                            TapHandler {
                                onTapped: {
                                    exitConfirmation.choice = index
                                    exitConfirmation.activateChoice()
                                }
                            }
                            Text {
                                id: choiceText
                                anchors.centerIn: parent
                                text: parent.modelData
                                color: overlay.primaryTextColor
                                font.pixelSize: 15 * overlay.visualScale
                                font.bold: parent.index === exitConfirmation.choice
                            }
                        }
                    }
                }
                Text {
                    text: qsTr("← → Escolher   Enter Confirmar   Esc Cancelar")
                    color: overlay.mutedTextColor
                    font.pixelSize: 12 * overlay.visualScale
                }
            }
        }
    }

    onSelectedIndexChanged: Qt.callLater(function() {
        const item = actionRepeater.itemAt(overlay.selectedIndex - overlay.actionPageStart)
        if (!item || !actionViewport.visible) return
        const right = item.x + item.width + 2 * actionViewport.inset
        const bottom = item.y + item.height + 2 * actionViewport.inset
        if (item.x < actionViewport.contentX) actionViewport.contentX = item.x
        else if (right > actionViewport.contentX + actionViewport.width)
            actionViewport.contentX = right - actionViewport.width
        if (item.y < actionViewport.contentY) actionViewport.contentY = item.y
        else if (bottom > actionViewport.contentY + actionViewport.height)
            actionViewport.contentY = bottom - actionViewport.height
    })

    Loader {
        id: authoredMenu
        objectName: "launcherAuthoredSessionMenu"
        anchors.fill: parent
        z: overlay.useDrawnControls ? 2 : 0
        focus: overlay.useDrawnControls
        active: overlay.overlayOpen && !overlay.saveGalleryOpen && !overlay.peripheralOpen
            && !!overlay.drawnScene
        onLoaded: if (overlay.useDrawnControls) item.forceActiveFocus()
        sourceComponent: SceneEsdeView {
            viewData: overlay.drawnMenuView
            highContrast: overlay.highContrast
            reducedMotion: overlay.reducedMotion
            mediaPlaybackEnabled: overlay.allowScenePlayback && overlay.visible
            interactive: overlay.useDrawnControls
            authoredActionNavigation: overlay.useDrawnControls
            sceneActions: overlay.authoredEvents
            onSceneActionRequested: event => {
                if (event === "session-close") overlay.closeOverlay()
                else if (overlay.focusAction(overlay.authoredEventActions[event]))
                    overlay.activateFocused()
            }
            runtimeModel: ({status: {
                stageGameTitle: overlay.gameTitle,
                stageMessage: overlay.stateLabel(overlay.overlayModel?.state)
            }})
        }
    }
    Button {
        z: 3
        anchors.top: parent.top
        anchors.right: parent.right
        anchors.margins: 16
        visible: overlay.useDrawnControls && authoredMenu.active
        text: qsTr("Ver opções da sessão")
        onClicked: {
            overlay.forceStandardMenu = true
            overlay.forceActiveFocus()
        }
    }
    onOverlayOpenChanged: {
        if (overlayOpen)
            return
        forceStandardMenu = false
        exitConfirmation.close()
        hdPackDialog.close()
        localError = ""
    }
    onUseDrawnControlsChanged: if (useDrawnControls && authoredMenu.item) authoredMenu.item.forceActiveFocus()

    LauncherSaveStateGallery {
        id: saveGallery
        objectName: "launcherSessionSaveStateGallery"
        anchors.fill: parent
        model: overlay.saveStates
        accessibility: overlay.accessibility
        theme: overlay.journeyTheme
        authoringEnabled: overlay.journeyAppearance.stageId === "saves"
            && overlay.journeyAppearance.appearance?.mode === "authored-scene"
        gameTitle: overlay.gameTitle
        busy: overlay.requestPending
        message: overlay.localError || overlay.bridgeError || overlay.checkpointRestoreMessage
        onAnnotationRequested: (identity, changes) => overlay.checkpointAnnotationRequested(identity, changes)
        onSlotRequested: function(actionId, slot, checkpointId) {
            overlay.saveStateRequested(actionId, slot, checkpointId)
        }
        onCloseRequested: overlay.closeSaveGallery()
    }

    LauncherSessionPeripherals {
        id: peripheralSurface
        anchors.fill: parent
        model: overlay.peripherals
        accessibility: overlay.accessibility
        theme: overlay.journeyTheme
        onDiscRequested: function(discId) {
            overlay.discRequested(discId)
        }
        onCloseRequested: overlay.closePeripheralSurface()
    }

    Keys.onEscapePressed: overlay.saveGalleryOpen ? overlay.closeSaveGallery()
        : overlay.peripheralOpen ? overlay.closePeripheralSurface() : overlay.closeOverlay()
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_F1 || event.key === Qt.Key_Menu) {
            if (overlay.saveGalleryOpen)
                overlay.closeSaveGallery()
            else if (overlay.peripheralOpen)
                overlay.closePeripheralSurface()
            else
                overlay.closeOverlay()
            event.accepted = true
        }
    }
    Keys.onLeftPressed: overlay.saveGalleryOpen ? saveGallery.move("left")
        : overlay.peripheralOpen ? peripheralSurface.move("left") : overlay.move("left")
    Keys.onRightPressed: overlay.saveGalleryOpen ? saveGallery.move("right")
        : overlay.peripheralOpen ? peripheralSurface.move("right") : overlay.move("right")
    Keys.onUpPressed: overlay.saveGalleryOpen ? saveGallery.move("left")
        : overlay.peripheralOpen ? peripheralSurface.move("left") : overlay.move("up")
    Keys.onDownPressed: overlay.saveGalleryOpen ? saveGallery.move("right")
        : overlay.peripheralOpen ? peripheralSurface.move("right") : overlay.move("down")
    Keys.onReturnPressed: overlay.saveGalleryOpen ? saveGallery.activateFocused()
        : overlay.peripheralOpen ? peripheralSurface.activateFocused() : overlay.activateFocused()
    Keys.onEnterPressed: overlay.saveGalleryOpen ? saveGallery.activateFocused()
        : overlay.peripheralOpen ? peripheralSurface.activateFocused() : overlay.activateFocused()
    Keys.onSpacePressed: overlay.saveGalleryOpen ? saveGallery.activateFocused()
        : overlay.peripheralOpen ? peripheralSurface.activateFocused() : overlay.activateFocused()
}
