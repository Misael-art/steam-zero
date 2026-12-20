// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: root
    required property var rows
    required property color textColor
    required property color mutedColor

    signal componentAction(var row)
    signal addProfile(string componentId)
    signal openProfile(string componentId, string profileId)
    signal pollPreparation(string componentId, string jobId, bool retryOpening)
    signal loadControls(string componentId, string profileId, string profileName)
    signal saveControls(string componentId, string profileId, var controls)
    signal loadMatchDiagnostics(int requestId)
    property var preparations: ({})

    function profileOpenLabel(profile, name) {
        if (profile.accountState === "multiple-accounts")
            return qsTr("%1 · Conferir contas").arg(name)
        if (profile.accountState === "license-required")
            return qsTr("%1 · Conferir acesso").arg(name)
        switch (profile.bedrockLocalReadiness) {
        case "download-required": return qsTr("%1 · Preparar jogo").arg(name)
        case "incompatible": return qsTr("%1 · Conferir versão").arg(name)
        case "xbox-required": return qsTr("%1 · Entrar no Xbox").arg(name)
        case "data-directory": return qsTr("%1 · Conferir pasta").arg(name)
        case "unavailable": return qsTr("%1 · Conferir perfil").arg(name)
        default: return name
        }
    }

    function updatePreparation(componentId, result) {
        const next = Object.assign({}, preparations)
        if (result?.status === "preparing")
            next[componentId] = result
        else
            delete next[componentId]
        preparations = next
    }

    function resumePreparation(componentId, jobId, retryOpening) {
        updatePreparation(componentId, {
            "status": "preparing", "jobId": jobId,
            "progress": retryOpening ? {"stage": "opening-in-progress"} : null
        })
        pollPreparation(componentId, jobId, retryOpening)
    }

    function preparationRequestFailed(componentId, jobId, status) {
        if (preparations[componentId]?.jobId !== jobId)
            return false
        const retryable = status === 0 || status === 502 || status === 503 || status === 504
        updatePreparation(componentId, retryable ? {
            "status": "preparing", "jobId": jobId, "progress": {"stage": "waiting-bridge"}
        } : null)
        return retryable
    }

    Timer {
        interval: 850
        running: Object.values(root.preparations).some(row => row.progress?.stage !== "opening-interrupted")
        repeat: true
        onTriggered: {
            for (const componentId of Object.keys(root.preparations)) {
                const row = root.preparations[componentId]
                if (row.progress?.stage !== "opening-interrupted")
                    root.pollPreparation(componentId, row.jobId, false)
            }
        }
    }

    function showControls(componentId, profileId, profileName, preferences) {
        settings.componentId = componentId
        settings.profileId = profileId
        settings.title = qsTr("Controles · %1").arg(profileName)
        settings.preferences = preferences
        mode.currentIndex = mode.model.findIndex(item => item.id === preferences.controls.mode)
        device.currentIndex = Math.max(0, device.model.findIndex(
            item => item.id === preferences.controls.deviceId))
        settings.saving = false
        settings.open()
    }

    function finishSavingControls(success) {
        settings.saving = false
        if (success)
            settings.close()
    }

    function updateMatchDiagnostics(requestId, result) {
        if (diagnostics.opened && requestId === diagnostics.requestId) {
            diagnostics.match = result || {"state": "unavailable"}
            diagnostics.transportFailed = !result
            diagnostics.loading = false
        }
    }

    spacing: 12

    Dialog {
        id: settings
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(parent ? parent.width - 24 : 440, 440)
        modal: true
        closePolicy: saving ? Popup.NoAutoClose : Popup.CloseOnEscape
        property string componentId
        property string profileId
        property var preferences: ({})
        property bool saving: false
        readonly property string selectedMode: mode.currentValue || "auto"

        contentItem: ColumnLayout {
            enabled: !settings.saving
            Label { text: qsTr("Modo de controle") }
            ComboBox {
                id: mode
                objectName: "minecraft-control-mode"
                Layout.fillWidth: true
                Accessible.name: qsTr("Modo de controle")
                textRole: "label"
                valueRole: "id"
                model: [
                    {"id": "auto", "label": qsTr("Automático")},
                    {"id": "gamepad", "label": qsTr("Gamepad")},
                    {"id": "keyboard-mouse", "label": qsTr("Teclado e mouse")},
                    {"id": "touch", "label": qsTr("Toque estilo celular")}
                ]
            }
            Label {
                visible: device.visible
                text: qsTr("Gamepad")
            }
            ComboBox {
                id: device
                objectName: "minecraft-control-device"
                visible: settings.selectedMode !== "touch"
                Layout.fillWidth: true
                Accessible.name: qsTr("Gamepad")
                textRole: "name"
                valueRole: "id"
                model: {
                    const connected = settings.preferences.inputDevices?.gamepads || []
                    const saved = settings.preferences.controls?.deviceId
                    const missing = saved && !connected.some(pad => pad.id === saved)
                        ? [{"id": saved, "name": qsTr("Controle salvo · desconectado")}] : []
                    return [{"id": "", "name": settings.selectedMode === "keyboard-mouse"
                        ? qsTr("Sem gamepad reservado") : qsTr("Detectar automaticamente")}]
                        .concat(connected, missing)
                }
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                Button {
                    text: qsTr("Cancelar")
                    onClicked: settings.close()
                }
                Button {
                    objectName: "minecraft-save-controls"
                    text: qsTr("Salvar")
                    onClicked: {
                        settings.saving = true
                        root.saveControls(settings.componentId, settings.profileId, {
                            "mode": settings.selectedMode,
                            "deviceId": settings.selectedMode === "touch" ? null : device.currentValue || null
                        })
                    }
                }
            }
        }
    }

    Dialog {
        id: diagnostics
        objectName: "minecraft-diagnostics-dialog"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(parent ? parent.width - 24 : 540, 540)
        title: qsTr("Diagnóstico da partida Minecraft")
        modal: true
        standardButtons: Dialog.Close
        property var match: ({})
        property int requestId: 0
        property bool loading: false
        property bool transportFailed: false

        function refresh() {
            if (!loading) {
                loading = true
                root.loadMatchDiagnostics(++requestId)
            }
        }

        function seconds(ms) { return (ms / 1000).toFixed(1) }
        function mib(bytes) { return Math.round(bytes / 1048576) }

        onOpened: refresh()
        onClosed: {
            ++requestId
            loading = false
            transportFailed = false
            match = ({})
        }

        Timer {
            interval: 4000
            running: diagnostics.opened && !diagnostics.transportFailed
            repeat: true
            onTriggered: diagnostics.refresh()
        }

        contentItem: ColumnLayout {
            Label {
                objectName: "minecraft-diagnostics-status"
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: {
                    const match = diagnostics.match
                    if (["starting", "running", "stopping"].includes(match.state)) {
                        const edition = match.componentId === "minecraft-bedrock" ? "Bedrock" : "Java"
                        const backend = ({
                            "kwin-wayland": qsTr("KDE Wayland"),
                            "kwin-x11": qsTr("KDE X11"),
                            "gamescope": qsTr("Gamescope")
                        })[match.layoutBackend]
                        return [[edition, match.version].filter(Boolean).join(" "), backend]
                            .filter(Boolean).join(" · ")
                    }
                    if (diagnostics.transportFailed)
                        return qsTr("A Central perdeu a conexão com a bridge local.")
                    if (match.state === "unavailable" || match.state === "failed")
                        return match.message || qsTr("Diagnóstico indisponível. Tentando novamente…")
                    if (match.state === "stopped" && match.message)
                        return match.message
                    return diagnostics.loading ? qsTr("Consultando partida…") : qsTr("Nenhuma partida ativa.")
                }
            }
            Button {
                objectName: "minecraft-retry-match-diagnostics"
                visible: diagnostics.transportFailed
                enabled: !diagnostics.loading
                text: qsTr("Atualizar")
                Layout.minimumHeight: 48
                onClicked: diagnostics.refresh()
            }
            Label {
                objectName: "minecraft-diagnostics-layout"
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                visible: text !== ""
                text: {
                    const match = diagnostics.match
                    if (["starting", "running", "stopping"].includes(match.state) && match.message)
                        return match.message
                    if (match.state !== "running")
                        return ""
                    if (match.layout === "unavailable")
                        return qsTr("Tela dividida indisponível nesta sessão.")
                    if (match.layout === "failed")
                        return qsTr("O KDE ainda não aceitou a organização das janelas.")
                    return ""
                }
            }
            Label {
                objectName: "minecraft-diagnostics-server"
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                visible: text !== ""
                text: {
                    const match = diagnostics.match
                    if (!["starting", "running", "stopping"].includes(match.state))
                        return ""
                    const values = []
                    if (typeof match.serverReadyMs === "number")
                        values.push(qsTr("Mundo pronto em %1 s").arg(diagnostics.seconds(match.serverReadyMs)))
                    if (typeof match.firstPlayMs === "number")
                        values.push(qsTr("Primeira entrada em %1 s").arg(diagnostics.seconds(match.firstPlayMs)))
                    if (typeof match.serverRssBytes === "number")
                        values.push(qsTr("Servidor %1 MiB").arg(diagnostics.mib(match.serverRssBytes)))
                    if (typeof match.serverPeakRssBytes === "number")
                        values.push(qsTr("Pico amostrado do servidor %1 MiB")
                            .arg(diagnostics.mib(match.serverPeakRssBytes)))
                    return values.join(" · ")
                }
            }
            Repeater {
                model: diagnostics.match.players || []
                delegate: Label {
                    required property var modelData
                    required property int index
                    objectName: "minecraft-diagnostics-player-" + index
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: {
                        const player = modelData
                        const values = [player.name]
                        if (Number.isInteger(player.pane))
                            values.push(qsTr("Painel %1").arg(player.pane))
                        if (player.connection === "connecting")
                            values.push(qsTr("Entrando"))
                        else if (player.connection === "reconnecting")
                            values.push(qsTr("Reconectando"))
                        if (typeof player.joinMs === "number")
                            values.push(qsTr("Entrada em %1 s").arg(diagnostics.seconds(player.joinMs)))
                        if (player.connection === "connected" && typeof player.reconnectMs === "number")
                            values.push(qsTr("Reconexão em %1 s").arg(diagnostics.seconds(player.reconnectMs)))
                        if (typeof player.rssBytes === "number")
                            values.push(qsTr("%1 MiB").arg(diagnostics.mib(player.rssBytes)))
                        if (typeof player.peakRssBytes === "number")
                            values.push(qsTr("Pico amostrado %1 MiB").arg(diagnostics.mib(player.peakRssBytes)))
                        const frames = player.connection === "connected" ? player.frameTiming : null
                        if (frames)
                            values.push(qsTr("%1 FPS · p95 %2 ms")
                                .arg(Math.round(frames.samples * 1e9 / frames.durationNs))
                                .arg((frames.p95Ns / 1e6).toFixed(1)))
                        return values.join(" · ")
                    }
                }
            }
        }
    }

    Repeater {
        model: root.rows
        delegate: RowLayout {
            id: componentRow
            required property var modelData
            readonly property var preparation: root.preparations[modelData.id]
            readonly property bool openingInterrupted: preparation?.progress?.stage === "opening-interrupted"
            readonly property var pendingPreparation: modelData.profilePreparation
            readonly property bool canOpenProfile: modelData.profilesAvailable === true
                || modelData.profilesCanPrepare === true
            objectName: modelData.id
            Layout.fillWidth: true
            spacing: 12

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Label {
                    text: componentRow.modelData.name
                    color: root.textColor
                    font.bold: true
                }
                Label {
                    text: componentRow.modelData.detail
                    color: root.mutedColor
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
                Label {
                    text: componentRow.modelData.statusLabel
                    color: root.mutedColor
                }
                Label {
                    objectName: "minecraft-profile-preparation"
                    visible: Boolean(componentRow.preparation)
                    color: root.mutedColor
                    text: {
                        const progress = componentRow.preparation?.progress
                        if (progress?.stage === "resolving-source")
                            return qsTr("Verificando a versão do cliente…")
                        if (progress?.stage === "waiting-network")
                            return qsTr("Aguardando a rede para retomar…")
                        if (progress?.stage === "retrying-download")
                            return qsTr("Retomando o download…")
                        if (progress?.stage === "rolling-back")
                            return qsTr("Restaurando o estado anterior do cliente…")
                        if (progress?.stage === "waiting-bridge")
                            return qsTr("Reconectando ao preparo do cliente…")
                        if (progress?.stage === "waiting-client")
                            return qsTr("Aguardando confirmação da instalação do cliente.")
                        if (progress?.stage === "opening-in-progress")
                            return qsTr("Abrindo o cliente da conta…")
                        if (componentRow.openingInterrupted)
                            return componentRow.preparation?.message || qsTr("O cliente não abriu.")
                        if (progress?.unit === "bytes" && progress.total > 0) {
                            const percentage = Math.min(100, Math.floor(100 * progress.current / progress.total))
                            return qsTr("Preparando cliente… %1%").arg(percentage)
                        }
                        return qsTr("Preparando cliente…")
                    }
                }
                Repeater {
                    model: componentRow.modelData.profiles || []
                    delegate: RowLayout {
                        id: profileRow
                        required property var modelData
                        required property int index
                        readonly property string profileName: modelData.playerName
                            || qsTr("Perfil %1").arg(index + 1)

                        Button {
                            objectName: "minecraft-open-profile"
                            text: root.profileOpenLabel(profileRow.modelData, profileRow.profileName)
                            enabled: componentRow.canOpenProfile && !componentRow.preparation
                                && !componentRow.pendingPreparation
                            Layout.minimumHeight: 48
                            Accessible.name: qsTr("Abrir perfil %1").arg(text)
                            onClicked: root.openProfile(profileRow.modelData.componentId, profileRow.modelData.id)
                        }
                        Button {
                            objectName: "minecraft-profile-controls"
                            text: qsTr("Controles")
                            Layout.minimumHeight: 48
                            Accessible.name: qsTr("Controles de %1").arg(profileRow.profileName)
                            onClicked: root.loadControls(profileRow.modelData.componentId,
                                profileRow.modelData.id, profileRow.profileName)
                        }
                    }
                }
            }
            Button {
                visible: Boolean(componentRow.modelData.updateAction) && !componentRow.preparation
                text: visible ? componentRow.modelData.updateAction.label : ""
                Layout.minimumHeight: 48
                Accessible.name: qsTr("Atualizar %1").arg(componentRow.modelData.name)
                onClicked: root.componentAction({
                    "id": componentRow.modelData.id,
                    "name": componentRow.modelData.name,
                    "action": componentRow.modelData.updateAction
                })
            }
            Button {
                objectName: "minecraft-add-profile"
                visible: componentRow.canOpenProfile
                enabled: !componentRow.preparation || componentRow.openingInterrupted
                text: componentRow.openingInterrupted ? qsTr("Tentar abrir novamente")
                    : componentRow.pendingPreparation || (componentRow.modelData.profilesPreparing === true
                    && !(componentRow.modelData.profiles || []).length
                    ) ? qsTr("Retomar preparação") : qsTr("Adicionar conta")
                Layout.minimumHeight: 48
                Accessible.name: qsTr("%1 · %2").arg(text).arg(componentRow.modelData.name)
                onClicked: {
                    const id = componentRow.modelData.id
                    if (componentRow.openingInterrupted)
                        root.resumePreparation(id, componentRow.preparation.jobId, true)
                    else if (componentRow.pendingPreparation)
                        root.resumePreparation(id, componentRow.pendingPreparation.jobId, false)
                    else
                        root.addProfile(id)
                }
            }
            Button {
                objectName: "minecraft-component-action"
                visible: !componentRow.canOpenProfile
                text: componentRow.modelData.action.label
                enabled: componentRow.modelData.action.enabled === true
                Layout.minimumHeight: 48
                Accessible.name: qsTr("%1 · %2").arg(text).arg(componentRow.modelData.name)
                onClicked: root.componentAction(componentRow.modelData)
            }
        }
    }

    Button {
        objectName: "minecraft-match-diagnostics"
        visible: root.rows.length > 0
        text: qsTr("Diagnóstico da partida")
        Layout.minimumHeight: 48
        onClicked: diagnostics.open()
    }
}
