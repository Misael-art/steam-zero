// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import "../../src/steamzero/ui/qml"

Window {
    id: window
    visible: true
    width: 640
    height: 360
    property var calls: []
    property int diagnosticReads: 0
    property int diagnosticRequest: 0
    property int preparationRetries: 0
    property int preparationPolls: 0

    MinecraftComponentRows {
        id: components
        width: parent.width
        textColor: "white"
        mutedColor: "grey"
        rows: [{
            "id": "minecraft-java", "name": "Minecraft Java", "detail": "Perfil Java isolado",
            "statusLabel": "Instalação existente", "profilesAvailable": true,
            "profiles": [{"id": "player-1", "playerName": null,
                "componentId": "minecraft-java", "accountState": "multiple-accounts"}],
            "action": {"kind": "component-launch", "label": "Abrir launcher", "enabled": true}
        }, {
            "id": "minecraft-bedrock", "name": "Minecraft Bedrock", "detail": "Edição Android",
            "statusLabel": "Não instalado", "profilesCanPrepare": true, "profilesPreparing": true,
            "action": {"kind": "component-plan", "label": "Preparar launcher", "enabled": true}
        }]
        onAddProfile: function(id) {
            window.calls.push(id + ":new")
            if (id === "minecraft-bedrock")
                updatePreparation(id, {
                    "status": "preparing", "jobId": "job-bedrock",
                    "progress": {"unit": "bytes", "current": 15, "total": 20}
                })
        }
        onOpenProfile: function(id, profile) { window.calls.push(id + ":" + profile) }
        onPollPreparation: function(id, job, retryOpening) {
            if (id !== "minecraft-bedrock" || job !== "job-bedrock") {
                Qt.exit(6)
                return
            }
            const android = window.findItem(components, id)
            const progress = window.findItem(android, "minecraft-profile-preparation")
            const add = window.findItem(android, "minecraft-add-profile")
            if (retryOpening) {
                if (++window.preparationRetries !== 1 || progress.text !== "Abrindo o cliente da conta…"
                        || add.enabled) {
                    Qt.exit(13)
                    return
                }
                updatePreparation(id, {"status": "requested"})
                Qt.exit(add.enabled && !progress.visible ? 0 : 8)
                return
            }
            if (++window.preparationPolls === 1) {
                if (!progress.visible || !progress.text.includes("75%") || add.enabled) {
                    Qt.exit(7)
                    return
                }
                if (!preparationRequestFailed(id, job, 503) || !progress.visible
                        || progress.text !== "Reconectando ao preparo do cliente…" || add.enabled) {
                    Qt.exit(15)
                }
                return
            }
            if (!progress.visible || progress.text !== "Reconectando ao preparo do cliente…" || add.enabled) {
                Qt.exit(7)
                return
            }
            updatePreparation(id, {"status": "preparing", "jobId": job + "-old"})
            if (preparationRequestFailed(id, job, 503)
                    || preparations[id].jobId !== job + "-old"
                    || preparationRequestFailed(id, job + "-old", 409)
                    || progress.visible || !add.enabled) {
                Qt.exit(16)
                return
            }
            for (const [stage, label] of [
                ["resolving-source", "Verificando a versão do cliente…"],
                ["waiting-network", "Aguardando a rede para retomar…"],
                ["retrying-download", "Retomando o download…"],
                ["waiting-client", "Aguardando confirmação da instalação do cliente."]
            ]) {
                updatePreparation(id, {
                    "status": "preparing", "jobId": job, "progress": {"stage": stage}
                })
                if (progress.text !== label || add.enabled) {
                    Qt.exit(10)
                    return
                }
            }
            updatePreparation(id, {"status": "preparing", "jobId": job,
                "progress": {"stage": "opening-interrupted"}, "message": "O provedor falhou."})
            if (!add.enabled || add.text !== "Tentar abrir novamente"
                    || progress.text !== "O provedor falhou.") {
                Qt.exit(14)
                return
            }
            add.clicked()
        }
        onLoadControls: function(id, profile, name) {
            showControls(id, profile, name, {
                "controls": {"mode": "gamepad", "deviceId": "fixture-disconnected"},
                "inputDevices": {"gamepads": []}
            })
        }
        onSaveControls: function(id, profile, controls) {
            window.calls.push(id + ":" + profile + ":" + controls.mode + ":" + controls.deviceId)
            finishSavingControls(true)
        }
        onLoadMatchDiagnostics: function(requestId) {
            window.diagnosticRequest = requestId
            ++window.diagnosticReads
            if (window.diagnosticReads === 1) {
                updateMatchDiagnostics(requestId, null)
                return
            }
            updateMatchDiagnostics(requestId, {
                "state": "running", "componentId": "minecraft-bedrock", "version": "1.26.66.1",
                "layoutBackend": "kwin-wayland",
                "serverReadyMs": 2200, "firstPlayMs": 9100, "serverRssBytes": 320 * 1048576,
                "serverPeakRssBytes": 448 * 1048576,
                "players": [{
                    "name": "Anfitrião", "pane": 1, "connection": "connected", "rssBytes": 210 * 1048576,
                    "peakRssBytes": 256 * 1048576,
                    "reconnectMs": 2500,
                    "frameTiming": {"samples": 60, "durationNs": 1e9, "p95Ns": 18500000}
                }, {
                    "name": "Convidado", "pane": 2, "connection": "reconnecting", "joinMs": 4200,
                    "frameTiming": {"samples": 30, "durationNs": 1e9, "p95Ns": 37000000}
                }]
            })
        }
    }

    function findItem(item, name) {
        if (item.objectName === name)
            return item
        for (let i = 0; i < item.children.length; ++i) {
            const match = findItem(item.children[i], name)
            if (match)
                return match
        }
        return null
    }

    Timer {
        interval: 50
        running: true
        onTriggered: {
            const java = window.findItem(components, "minecraft-java")
            const android = window.findItem(components, "minecraft-bedrock")
            if (!java || !android) {
                Qt.exit(1)
                return
            }
            const add = window.findItem(java, "minecraft-add-profile")
            const open = window.findItem(java, "minecraft-open-profile")
            const prepare = window.findItem(android, "minecraft-add-profile")
            const controls = window.findItem(java, "minecraft-profile-controls")
            if (!add || !open || !prepare || !add.visible || !open.visible || !prepare.visible
                || !prepare.enabled || add.height < 48 || open.text !== "Perfil 1 · Conferir contas"
                || window.findItem(java, "minecraft-component-action").visible
                || prepare.text !== "Retomar preparação"
                || window.findItem(android, "minecraft-component-action").visible) {
                Qt.exit(2)
                return
            }
            const states = {
                "download-required": "Preparar jogo",
                "incompatible": "Conferir versão",
                "xbox-required": "Entrar no Xbox",
                "data-directory": "Conferir pasta"
            }
            for (const state in states) {
                const row = {"componentId": "minecraft-bedrock", "bedrockLocalReadiness": state}
                if (components.profileOpenLabel(row, "Conta Bedrock") !== "Conta Bedrock · " + states[state]) {
                    Qt.exit(19)
                    return
                }
            }
            add.clicked()
            open.clicked()
            prepare.clicked()
            if (!controls) {
                Qt.exit(3)
                return
            }
            controls.clicked()
            const save = window.findItem(window.contentItem, "minecraft-save-controls")
            if (!save || !save.visible || !save.enabled) {
                Qt.exit(4)
                return
            }
            save.clicked()
            controls.clicked()
            const device = window.findItem(window.contentItem, "minecraft-control-device")
            device.currentIndex = 0
            if (!save.enabled || device.currentText !== "Detectar automaticamente") {
                Qt.exit(14)
                return
            }
            save.clicked()
            controls.clicked()
            const mode = window.findItem(window.contentItem, "minecraft-control-mode")
            mode.currentIndex = mode.find("Toque estilo celular")
            save.clicked()
            if (window.calls.join(",") !== [
                "minecraft-java:new", "minecraft-java:player-1", "minecraft-bedrock:new",
                "minecraft-java:player-1:gamepad:fixture-disconnected",
                "minecraft-java:player-1:gamepad:null",
                "minecraft-java:player-1:touch:null"
            ].join(",")) {
                Qt.exit(5)
                return
            }
            window.findItem(components, "minecraft-match-diagnostics").clicked()
            const status = window.findItem(window.contentItem, "minecraft-diagnostics-status")
            const retry = window.findItem(window.contentItem, "minecraft-retry-match-diagnostics")
            if (!retry?.visible || !status?.text.includes("perdeu a conexão")) {
                Qt.exit(11)
                return
            }
            retry.clicked()
            const server = window.findItem(window.contentItem, "minecraft-diagnostics-server")
            const player = window.findItem(window.contentItem, "minecraft-diagnostics-player-0")
            const guest = window.findItem(window.contentItem, "minecraft-diagnostics-player-1")
            if (retry.visible || status.text !== "Bedrock 1.26.66.1 · KDE Wayland"
                    || server?.text !== "Mundo pronto em 2.2 s · Primeira entrada em 9.1 s · Servidor 320 MiB · Pico amostrado do servidor 448 MiB"
                    || player?.text !== "Anfitrião · Painel 1 · Reconexão em 2.5 s · 210 MiB · Pico amostrado 256 MiB · 60 FPS · p95 18.5 ms"
                    || guest?.text !== "Convidado · Painel 2 · Reconectando · Entrada em 4.2 s") {
                Qt.exit(12)
                return
            }
            const notice = window.findItem(window.contentItem, "minecraft-diagnostics-layout")
            const layoutFailure = {state: "running", layout: "failed", layoutBackend: "gamescope"}
            components.updateMatchDiagnostics(window.diagnosticRequest, layoutFailure)
            if (!notice?.visible || notice.text !== "O KDE ainda não aceitou a organização das janelas.") {
                Qt.exit(17)
                return
            }
            const stopping = Object.assign({}, layoutFailure, {
                state: "stopping", message: "A tela dividida encerrou. Gravando o mundo…"
            })
            components.updateMatchDiagnostics(window.diagnosticRequest, stopping)
            if (!notice.visible || notice.text !== stopping.message) {
                Qt.exit(18)
                return
            }
            const stopped = {state: "stopped", message: "A tela dividida encerrou. O mundo foi salvo."}
            components.updateMatchDiagnostics(window.diagnosticRequest, stopped)
            if (status.text !== stopped.message || notice.visible)
                Qt.exit(19)
        }
    }
    Timer {
        interval: 2500
        running: true
        onTriggered: Qt.exit(9)
    }
}
