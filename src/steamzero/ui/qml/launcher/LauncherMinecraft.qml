// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors
import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

Dialog {
    id: root
    title: participantSessionId ? qsTr("Jogadores do mundo compartilhado") : qsTr("Minecraft")
    modal: true
    standardButtons: participantSessionId ? Dialog.NoButton : Dialog.Close

    required property var request
    property var editions: []
    property var preferredProfiles: ({})
    property var selectedProfiles: ({})
    property var profile: null
    property var local: ({})
    property var playerCountPlan: null
    property string participantSessionId: ""
    property string participantMenuToken: ""
    property string participantOpener: ""
    property Item gamepadTarget: null
    signal returnToWorld(string sessionId, string menuToken, string opener)
    signal avatarHidden(string componentId, string profileId)
    property string message: ""
    property string loadFailure: ""
    property bool pending: false
    property string preparationJobId: ""
    property string preparationComponentId: ""
    property var preparationProgress: null
    property string recoveryProfileId: ""
    property string recoveryEditionId: ""
    property int recoveryPollSerial: -1
    property var openedProfileToSelect: null
    readonly property bool recoveryProfileSelected: !!recoveryProfileId
        && recoveryProfileId === selected?.id && recoveryEditionId === edition?.id
    property bool showMatchDiagnostics: false
    property string bedrockArchiveUrl: ""
    property string bedrockArchiveSessionId: ""
    property var copySource: null
    readonly property bool copySourceMatches: !!copySource
        && copySource.componentId === edition?.id && copySource.profileId === selected?.id
        && (!javaEdition || copySource.instance === selectedLocalInstance?.instance)
    readonly property bool preparing: preparationJobId !== ""
    readonly property bool preparationInterrupted: preparationProgress?.stage === "opening-interrupted"
    property int serial: 0
    property int localPollSerial: -1
    readonly property var edition: editions[editionPicker.currentIndex] || null
    readonly property var selected: (edition?.profiles || [])[profilePicker.currentIndex] || null
    readonly property bool canPlay: edition?.available === true && profile?.accountState === "remembered"
    readonly property var instances: (profile?.destinations || []).filter(row => row.kind === "instance")
    readonly property string localJavaVersion: javaEdition && localRunning ? local.version || "" : ""
    readonly property var localInstances: {
        const candidates = profile?.id === selected?.id ? profile?.localInstances || [] : []
        return localRunning ? candidates.filter(row => row.version === localJavaVersion) : candidates
    }
    readonly property var selectedLocalInstance: localInstances[localInstance.currentIndex] || localInstances[0]
    readonly property var shareableWorlds: {
        if (!profile || profile.id !== selected?.id)
            return []
        const originals = bedrockEdition ? (profile.bedrockWorlds || []).filter(row => row.available)
            .map(row => ({"value": row.id, "name": row.name}))
            : (profile.destinations || []).filter(row =>
                row.kind === "world" && row.instance === selectedLocalInstance?.instance)
        const copies = (profile.sharedCopies || []).filter(row =>
            bedrockEdition || row.instance === selectedLocalInstance?.instance)
        const copiedIds = new Set(copies.map(row => row.sourceWorld))
        return copies.map(row => ({"value": row.sourceWorld, "name": row.name, "copied": true}))
            .concat(originals.filter(row => !copiedIds.has(row.value)))
    }
    readonly property var sharedRecent: bedrockEdition ? profile?.bedrockSharedRecent : profile?.sharedRecent
    readonly property bool canRecoverDisplay: localEditionMatches && local.displayRecovery === true
        && local.hostProfileId === selected?.id && !!local.sessionId
    readonly property bool javaEdition: edition?.id === "minecraft-java"
    readonly property bool bedrockEdition: edition?.id === "minecraft-bedrock"
    readonly property bool localEditionMatches: !local.componentId || local.componentId === edition?.id
    readonly property bool localBusy: local.state === "starting" || local.state === "stopping"
        || (!localEditionMatches && local.state === "running")
    readonly property bool localRunning: localEditionMatches && local.state === "running"
    readonly property bool localCanPlay: javaEdition ? canPlay
        : bedrockEdition && edition?.available === true
            && !!profile?.bedrockDownloaded && !!profile?.bedrockGamertag && !!profile?.bedrockCompatible
            && profile?.bedrockLocalReadiness !== "data-directory"
    readonly property var localPlayers: localEditionMatches ? local.players || [] : []
    readonly property int resizeTarget: local.targetPlayerCount || (local.soloPending === true ? 1 : 0)
    readonly property int localPlayerCount: localPlayers.length
    readonly property int connectedPlayerCount: localPlayers.filter(player => player.connection === "connected").length
    readonly property int requestedPlayerCount: playerCountPlan && playerCountPlan.sessionId === local.sessionId
        ? playerCountPlan.count : 0
    readonly property int nextGuestIndex: (edition?.profiles || []).findIndex(profile =>
        profile.id !== local.preparingProfileId && !localPlayers.some(player => player.profileId === profile.id))
    readonly property int failedProfileIndex: localRunning && local.failedProfileId && local.message
        ? (edition?.profiles || []).findIndex(profile => profile.id === local.failedProfileId) : -1
    readonly property bool localFull: localRunning && local.maxPlayers > 0
        && localPlayers.length >= local.maxPlayers
    readonly property var localParticipant: localPlayers.find(player => player.profileId === selected?.id)
    readonly property bool localJoined: !!localParticipant
    readonly property bool guestJoinPending: !!local.preparingProfileId && !local.guestJoinCancelling
    readonly property bool localPreparingPlayer: localRunning && !!local.preparingProfileId
        && local.preparingProfileId === selected?.id
    readonly property bool localProfileBusy: localJoined || localPreparingPlayer
        || (localEditionMatches && local.state === "starting"
        && !!selected && local.hostProfileId === selected.id)
    readonly property bool canReleaseForRecovery: localParticipant?.connection === "reconnecting"
        && !!localParticipant?.reconnectId && resizeTarget === 0
    readonly property bool canRecoverParticipant: localRunning && resizeTarget === 0 && !!selected && !!profile
        && (canReleaseForRecovery || (!localProfileBusy
            && (["sign-in", "multiple-accounts", "license-required"].includes(profile.accountState)
            || local.failedProfileId === selected.id
            || (bedrockEdition && !localCanPlay))))
    readonly property bool keyboardReserved: localRunning && local.splitScreen === true && !localJoined
        && profile?.controls?.mode === "keyboard-mouse"
        && localPlayers.some(player => player.keyboardReserved || player.controlMode === "keyboard-mouse")
    readonly property bool gamepadNavigable: !!participantMenuToken
        && localPlayers.some(player => player.gamepadMenu === "available")
    readonly property var destinations: (profile?.favorites || []).concat(
        (profile?.destinations || []).filter(row => !root.containsTarget(profile?.favorites || [], row)))
    readonly property var controlModes: [
        {"id": "auto", "label": qsTr("Automático")},
        {"id": "gamepad", "label": qsTr("Gamepad")},
        {"id": "keyboard-mouse", "label": qsTr("Teclado e mouse")},
        {"id": "touch", "label": qsTr("Toque estilo celular")}
    ]
    readonly property string chosenMode: controlModes[controlPicker.currentIndex]?.id || "auto"
    readonly property var inputDevices: profile?.inputDevices || ({})
    readonly property var padChoices: {
        const connected = inputDevices.gamepads || []
        const previous = profile?.controls?.deviceId
        const remembered = previous && !connected.some(pad => pad.id === previous)
            ? [{"id": previous, "name": qsTr("Controle salvo · desconectado")}] : []
        return [{"id": null, "name": chosenMode === "keyboard-mouse" ? qsTr("Sem gamepad reservado")
            : qsTr("Detectar automaticamente")}].concat(connected, remembered)
    }
    readonly property var chosenPad: padChoices[padPicker.currentIndex]?.id || null

    onOpened: refresh()
    onLocalPlayerCountChanged: playerCountPicker.resetChoice()
    onBedrockArchiveUrlChanged: bedrockArchiveSessionId = ""
    onSelectedChanged: {
        if (recoveryProfileId !== selected?.id || recoveryEditionId !== edition?.id) {
            recoveryProfileId = ""
            recoveryEditionId = ""
        }
    }
    onProfileChanged: {
        Qt.callLater(function() {
            controlPicker.currentIndex = Math.max(0, controlModes.findIndex(mode => mode.id === profile?.controls?.mode))
            gamertagField.text = profile?.bedrockGamertag || ""
            padPicker.currentIndex = Math.max(0, padChoices.findIndex(pad => pad.id === profile?.controls?.deviceId))
        })
    }
    onClosed: {
        const sessionId = participantSessionId
        const menuToken = participantMenuToken
        const opener = participantOpener
        participantSessionId = ""
        participantMenuToken = ""
        participantOpener = ""
        gamepadTarget = null
        ++serial
        pending = false
        clearPreparation()
        recoveryProfileId = ""
        recoveryEditionId = ""
        openedProfileToSelect = null
        selectedProfiles = ({})
        showMatchDiagnostics = false
        bedrockArchiveUrl = ""
        copySource = null
        message = ""
        local = ({})
        licenseCheck.checked = false
        if (sessionId)
            returnToWorld(sessionId, menuToken, opener)
    }

    FileDialog {
        id: bedrockArchivePicker
        title: qsTr("Selecionar ZIP oficial do servidor Bedrock %1")
            .arg(root.profile?.bedrockServerVersion || "")
        nameFilters: [qsTr("Pacotes ZIP (*.zip)")]
        onAccepted: {
            if (root.opened && root.bedrockEdition)
                root.bedrockArchiveUrl = String(selectedFile)
        }
    }

    Timer {
        interval: 1000
        running: root.opened
        repeat: true
        triggeredOnStart: true
        onTriggered: {
            if (root.preparing && !root.preparationInterrupted)
                root.pollPreparation()
            else
                root.refreshLocal()
        }
    }

    Timer {
        interval: 2000
        running: root.opened && root.recoveryProfileSelected && !root.localProfileBusy
            && (!root.participantSessionId || root.localRunning)
        repeat: true
        onTriggered: root.refreshRecoveryProfile()
    }

    function containsTarget(targets, candidate) {
        return targets.some(target => target.kind === candidate.kind && target.instance === candidate.instance
            && target.value === candidate.value)
    }

    function openParticipants(world, opener, menuToken) {
        if (opened || world?.state !== "running" || !world.sessionId)
            return false
        participantSessionId = world.sessionId
        participantOpener = opener || ""
        participantMenuToken = menuToken || ""
        syncPlayerCountPlan(world)
        local = world
        open()
        return true
    }

    function navigateParticipants(command) {
        if (!opened || !participantMenuToken)
            return
        if (command === "back") {
            close()
            return
        }
        if (pending)
            return
        const matchControls = [reconnectPlayer, recoverPlayer, refreshPlayer, localInstance, joinPlayer,
            cancelJoin, leavePlayer, soloPlayer, stopWorld, playerCountPicker, applyPlayerCount, matchDiagnostics]
        const controls = [profilePicker, retryLoadButton, playerAvatar, liveMode, cancelControlPreparation,
            selectFailedProfile, cancelPlayerCount, ...matchControls, returnToWorldButton]
            .filter(control => control.visible && control.enabled)
        if (!controls.length)
            return
        const current = controls.find(control => control.activeFocus)
            || (controls.includes(gamepadTarget) ? gamepadTarget : controls[0])
        if (command === "up" || command === "down") {
            const step = command === "up" ? -1 : 1
            const next = controls[(controls.indexOf(current) + step + controls.length) % controls.length]
            gamepadTarget = next
            next.forceActiveFocus(Qt.TabFocusReason)
            revealWorldControl(next)
            return
        }
        if (command === "accept" && typeof current.clicked === "function") {
            current.clicked()
        } else if (["left", "right", "accept"].includes(command) && current.count > 1) {
            const step = command === "left" ? -1 : 1
            const index = (current.currentIndex + step + current.count) % current.count
            current.currentIndex = index
            current.activated(index)
        }
    }

    function revealWorldControl(control) {
        const flick = participantScroll.contentItem
        let ancestor = control.parent
        while (ancestor && ancestor !== flick.contentItem)
            ancestor = ancestor.parent
        if (!ancestor)
            return
        const y = control.mapToItem(flick.contentItem, 0, 0).y
        if (y < flick.contentY)
            flick.contentY = y
        else if (y + control.height > flick.contentY + flick.height)
            flick.contentY = y + control.height - flick.height
    }

    function journeyKey(event, released) {
        const focused = journeyContent.Window.window?.activeFocusItem
        if (!opened || participantSessionId || !focused || focused.popup?.visible)
            return
        if (!released && (event.key === Qt.Key_Up || event.key === Qt.Key_Down)) {
            const next = focused.nextItemInFocusChain(event.key === Qt.Key_Down)
            next.forceActiveFocus(Qt.TabFocusReason)
            revealWorldControl(next)
            event.accepted = true
        } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            if (focused.popup && focused.count > 0) {
                if (released && !event.isAutoRepeat)
                    focused.popup.open()
                event.accepted = true
            } else if (!released && typeof focused.click === "function") {
                if (!event.isAutoRepeat)
                    focused.click()
                event.accepted = true
            }
        }
    }

    function requestData(method, path, payload, callback, onError) {
        const current = ++serial
        pending = true
        message = ""
        request(method, path, payload, function(status, text) {
            if (serial !== current || !opened)
                return
            pending = false
            let result
            try { result = JSON.parse(text) } catch (error) { result = null }
            if (status !== 200 || !result) {
                message = result?.error || qsTr("A ponte local não confirmou o pedido.")
                if (onError)
                    onError(status)
                if (status === 409 && payload?.sessionId)
                    refreshLocal()
                return
            }
            callback(result)
        })
    }

    function refresh() {
        loadFailure = ""
        const openedProfile = openedProfileToSelect
        const componentId = participantSessionId ? local.componentId || "minecraft-java" : edition?.id || ""
        const profileId = participantSessionId ? participantOpener || local.hostProfileId : selected?.id || ""
        profile = null
        requestData("GET", "/minecraft", null, function(result) {
            openedProfileToSelect = null
            editions = result.editions || []
            const preparation = participantSessionId ? null : result.pendingProfilePreparation
            const remembered = participantSessionId ? null : result.preferredProfile
            const preferences = {}
            for (const row of editions) {
                if (row.preferredProfileId)
                    preferences[row.id] = row.preferredProfileId
            }
            if (remembered)
                preferences[remembered.componentId] = remembered.profileId
            preferredProfiles = preferences
            const desiredEdition = openedProfile?.componentId || preparation?.componentId
                || (selectedProfiles[componentId] ? componentId : remembered?.componentId || componentId)
            editionPicker.currentIndex = Math.max(0, editions.findIndex(item => item.id === desiredEdition))
            const desiredProfile = openedProfile?.id || preparation?.profileId
                || (participantSessionId ? profileId : journeyProfileId() || profileId)
            selectProfile(desiredProfile)
            if (preparation?.jobId) {
                preparationComponentId = preparation.componentId
                preparationJobId = preparation.jobId
            }
            if (openedProfile && openedProfile.id === selected?.id && openedProfile.componentId === edition?.id) {
                recoveryProfileId = selected.id
                recoveryEditionId = edition.id
                loadProfile(javaEdition ? qsTr("Conclua a configuração no Prism e volte para jogar.")
                    : qsTr("Conclua a configuração no Bedrock e volte para jogar."), finishRecoveryIfReady)
            } else {
                loadProfile()
            }
            if (participantSessionId || openedProfile)
                profilePicker.forceActiveFocus(Qt.OtherFocusReason)
            else
                editionPicker.forceActiveFocus(Qt.OtherFocusReason)
        }, function() { loadFailure = "editions" })
    }

    function selectProfile(profileId) {
        profilePicker.currentIndex = Math.max(0, (edition?.profiles || []).findIndex(item => item.id === profileId))
    }

    function journeyProfileId() {
        const choice = selectedProfiles[edition?.id]
        return edition?.profiles?.some(item => item.id === choice) ? choice : preferredProfiles[edition?.id]
    }

    function rememberProfile(componentId, profileId) {
        if (profileId && preferredProfiles[componentId] !== profileId) {
            const preferences = Object.assign({}, preferredProfiles)
            preferences[componentId] = profileId
            preferredProfiles = preferences
        }
    }

    function loadProfile(previousMessage, settled) {
        loadFailure = ""
        profile = null
        if (!edition || !selected)
            return
        requestData("GET", profilePath(edition.id, selected.id), null, function(result) {
            profile = result
            if (previousMessage)
                message = previousMessage
            if (settled)
                settled()
        }, function() {
            loadFailure = "profile"
            if (settled)
                settled()
        })
    }

    function profilePath(componentId, profileId) {
        return "/minecraft/profile?componentId=" + encodeURIComponent(componentId)
            + "&profileId=" + encodeURIComponent(profileId)
    }

    function refreshRecoveryProfile() {
        if (pending || recoveryPollSerial === serial || !recoveryProfileSelected || localProfileBusy)
            return
        const componentId = recoveryEditionId
        const profileId = recoveryProfileId
        const current = serial
        recoveryPollSerial = current
        request("GET", profilePath(componentId, profileId), null, function(status, text) {
            if (recoveryPollSerial === current)
                recoveryPollSerial = -1
            if (!opened || !recoveryProfileSelected || localProfileBusy || current !== serial
                    || status !== 200 || recoveryProfileId !== profileId || recoveryEditionId !== componentId)
                return
            try {
                const snapshot = JSON.parse(text)
                if (snapshot?.id === profileId) {
                    if (JSON.stringify(snapshot) !== JSON.stringify(profile))
                        profile = snapshot
                    loadFailure = ""
                    finishRecoveryIfReady()
                }
            } catch (error) {}
        })
    }

    function finishRecoveryIfReady() {
        if (!recoveryProfileSelected || localRunning || profile?.id !== recoveryProfileId)
            return
        const ready = javaEdition ? profile.accountState === "remembered" : localCanPlay
        if (ready) {
            recoveryProfileId = ""
            recoveryEditionId = ""
            message = qsTr("Perfil pronto para jogar.")
        }
    }

    function finishProfileOpening(result, componentId) {
        const openedProfile = result.profile
        const needsSetup = ["sign-in", "multiple-accounts", "license-required"].includes(openedProfile?.accountState)
            || (componentId === "minecraft-bedrock"
                && (!localCanPlay || profile?.id !== openedProfile?.id))
        if (openedProfile?.id && needsSetup) {
            openedProfileToSelect = {"id": openedProfile.id, "componentId": componentId}
            refresh()
        } else {
            close()
        }
    }

    function clearPreparation() {
        preparationJobId = ""
        preparationComponentId = ""
        preparationProgress = null
    }

    function pollPreparation(retryOpening) {
        if (pending || !preparing)
            return
        const payload = {
            "action": "prepare-profile", "componentId": preparationComponentId,
            "jobId": preparationJobId
        }
        if (retryOpening === true)
            payload.retryOpening = true
        requestData("POST", "/minecraft", payload, function(result) {
            if (result.status === "preparing") {
                preparationProgress = result.progress
                message = result.message || ""
                return
            }
            clearPreparation()
            if (result.status === "requested")
                finishProfileOpening(result, payload.componentId)
            else
                message = result.message || qsTr("O cliente não ficou pronto.")
        }, function(status) {
            if (status === 0 || status === 502 || status === 503 || status === 504) {
                preparationProgress = {"stage": "waiting-bridge"}
                return
            }
            clearPreparation()
        })
    }

    function perform(action, target, enabled) {
        if (pending || preparing || !edition)
            return
        const payload = {"action": action, "componentId": edition.id}
        if (action !== "create") {
            if (!selected)
                return
            payload.profileId = selected.id
        }
        if (action === "resume-bedrock-world" || action === "bedrock-world-favorite") {
            if (!target?.id)
                return
            payload.worldId = target.id
        } else if (target)
            payload.destination = target
        if (action === "favorite" || action === "bedrock-world-favorite")
            payload.enabled = enabled
        requestData("POST", "/minecraft", payload, function(result) {
            if (result.status === "requested"
                    && ["play", "resume", "play-bedrock", "resume-bedrock-world"].includes(action))
                rememberProfile(payload.componentId, result.profile?.id)
            if (result.status === "preparing") {
                preparationComponentId = payload.componentId
                preparationProgress = result.progress
                preparationJobId = result.jobId
            } else if (result.status === "saved") {
                profile = result.profile
                message = qsTr("Favoritos atualizados.")
            } else if (action === "resume-bedrock-world" && result.message) {
                message = result.message
            } else if (action === "create" || action === "open") {
                finishProfileOpening(result, payload.componentId)
            } else if (action === "play-bedrock" || action === "resume-bedrock-world") {
                close()
            } else {
                message = result.message || qsTr("Pedido enviado ao Prism Launcher.")
                if (action === "play" && !result.message && profile && result.recent !== undefined)
                    profile = Object.assign({}, profile, {"recent": result.recent})
            }
        }, function(status) {
            if (status === 409 && selected?.id === payload.profileId && edition?.id === payload.componentId
                    && (action === "play" || action === "resume" || action === "play-bedrock"
                        || action === "resume-bedrock-world"
                        || ((action === "favorite" || action === "bedrock-world-favorite") && enabled)))
                loadProfile(message)
        })
    }

    function saveControls() {
        if (pending || !edition || !selected || !profile)
            return
        const canReserve = chosenMode === "keyboard-mouse"
        const device = chosenMode === "auto" || chosenMode === "gamepad" || canReserve ? chosenPad : null
        requestData("POST", "/minecraft", {
            "action": "controls", "componentId": edition.id, "profileId": selected.id,
            "controls": {"mode": chosenMode, "deviceId": device}
        }, function(result) {
            profile = result.profile
            message = qsTr("Controles salvos para a próxima abertura.")
        })
    }

    function bedrockServer(action, address, enabled) {
        if (pending || !selected || edition?.id !== "minecraft-bedrock")
            return
        const payload = {"action": action, "componentId": edition.id,
                         "profileId": selected.id, "address": address}
        if (action === "bedrock-favorite")
            payload.enabled = enabled
        requestData("POST", "/minecraft", payload, function(result) {
            if (action === "bedrock-server" && result.status === "requested")
                rememberProfile(payload.componentId, result.profile?.id)
            if (result.status === "saved")
                profile = result.profile
            else if (result.message)
                message = result.message
            else
                close()
        }, function(status) {
            if (status === 409 && action === "bedrock-server"
                    && selected?.id === payload.profileId && edition?.id === payload.componentId)
                loadProfile(message)
        })
    }

    function switchLiveControls(mode) {
        if (!participantSessionId || pending || resizeTarget > 0
                || !localParticipant?.controlModes?.includes(mode))
            return
        requestData("POST", "/minecraft", {
            "action": "local-controls", "componentId": edition.id,
            "sessionId": participantSessionId, "profileId": localParticipant.profileId, "mode": mode
        }, setLocalView)
    }

    function cancelLiveControls() {
        const participant = localParticipant
        if (!participantSessionId || pending || !participant?.controlPreparationId
                || participant.controlPreparationCancelling)
            return
        requestData("POST", "/minecraft", {
            "action": "local-cancel-controls", "componentId": edition.id,
            "sessionId": participantSessionId, "profileId": participant.profileId,
            "controlPreparationId": participant.controlPreparationId
        }, setLocalView, status => {
            if (status === 409)
                refreshLocal()
        })
    }

    function resumeRunningWorld() {
        if (pending || !localRunning || !localParticipant)
            return
        requestData("POST", "/minecraft", {
            "action": "local-focus", "componentId": edition.id,
            "sessionId": local.sessionId, "profileId": localParticipant.profileId
        }, function(result) {
            if (result.accepted)
                close()
            else
                message = qsTr("Não foi possível trazer esta janela para frente. Selecione-a no desktop.")
        })
    }

    function recoverParticipant() {
        if (!canRecoverParticipant || pending)
            return
        const componentId = edition.id
        const profileId = selected.id
        const payload = {
            "action": "recover-profile", "componentId": componentId, "profileId": profileId,
            "sessionId": local.sessionId
        }
        if (canReleaseForRecovery)
            payload.reconnectId = localParticipant.reconnectId
        requestData("POST", "/minecraft", payload, function() {
            if (selected?.id === profileId && edition?.id === componentId) {
                recoveryProfileId = profileId
                recoveryEditionId = componentId
                message = javaEdition ? qsTr("Confira a conta no Prism e volte para entrar no mundo.")
                    : qsTr("Confira a conta Xbox no Minecraft e volte para entrar no mundo.")
                refreshLocal()
                refreshRecoveryProfile()
            }
        }, refreshLocal)
    }

    function reconnectParticipant() {
        if (pending || !localRunning || !localParticipant?.reconnectId)
            return
        requestData("POST", "/minecraft", {
            "action": "local-reconnect", "componentId": edition.id,
            "sessionId": local.sessionId, "profileId": localParticipant.profileId,
            "reconnectId": localParticipant.reconnectId
        }, setLocalView)
    }

    function saveAvatar() {
        if (pending || !edition || !selected || !profile?.avatarSupported)
            return
        const componentId = edition.id
        const profileId = selected.id
        const payload = {
            "action": "avatar", "componentId": componentId, "profileId": profileId,
            "enabled": !profile.avatarEnabled
        }
        if (payload.enabled)
            payload.avatarRevision = profile.avatarRevision
        requestData("POST", "/minecraft", payload, function(result) {
            profile = result.profile
            if (profile?.id === profileId && profile.avatarEnabled === false) {
                if (localRunning && localParticipant?.avatar) {
                    local = Object.assign({}, local, {players: localPlayers.map(player =>
                        player.profileId === profileId ? Object.assign({}, player, {avatar: null}) : player)})
                }
                root.avatarHidden(componentId, profileId)
            }
            refreshLocal()
        }, function(status) {
            if (status === 409)
                loadProfile(message, refreshLocal)
        })
    }

    function refreshLocal() {
        if (pending || localPollSerial === serial)
            return
        const current = serial
        localPollSerial = current
        request("GET", "/minecraft/local", null, function(status, text) {
            if (localPollSerial === current)
                localPollSerial = -1
            if (!opened || serial !== current || status !== 200)
                return
            try { setLocalView(JSON.parse(text)) } catch (error) {}
        })
    }

    function setLocalView(world) {
        syncPlayerCountPlan(world)
        if (participantSessionId
                && (world.sessionId !== participantSessionId || world.state !== "running")) {
            if (world.sessionId === participantSessionId && world.displayRecovery === true) {
                participantSessionId = ""
                participantMenuToken = ""
                participantOpener = ""
                gamepadTarget = null
                const hostIndex = (edition?.profiles || []).findIndex(item => item.id === world.hostProfileId)
                if (hostIndex >= 0)
                    profilePicker.currentIndex = hostIndex
            } else if (world.sessionId !== participantSessionId || world.state !== "stopping") {
                participantSessionId = ""
                local = world
                close()
                return
            }
        }
        const finished = ["starting", "running", "stopping"].includes(local.state)
            && ["stopped", "failed"].includes(world.state)
        if (world.sessionId !== local.sessionId)
            showMatchDiagnostics = false
        if (bedrockArchiveSessionId && world.sessionId === bedrockArchiveSessionId
                && world.componentId === "minecraft-bedrock"
                && (world.bedrockArchivePrepared === true || world.state === "running"))
            bedrockArchiveUrl = ""
        local = world
        if (finished && !participantSessionId && selected && !pending)
            loadProfile(message)
    }

    function syncPlayerCountPlan(world) {
        if (playerCountPlan && (world.sessionId !== playerCountPlan.sessionId || world.state !== "running"
                || (world.players || []).filter(player => player.connection === "connected").length
                    >= playerCountPlan.count))
            playerCountPlan = null
    }

    function focusProfile(index) {
        profilePicker.currentIndex = index
        profilePicker.activated(index)
        gamepadTarget = profilePicker
        profilePicker.forceActiveFocus(Qt.OtherFocusReason)
    }

    function applyLocalPlayerCount(count) {
        if (count < localPlayerCount || (count === localPlayerCount && guestJoinPending)) {
            playerCountPlan = null
            localAction("local-resize", null, count)
        } else if (count > localPlayerCount) {
            playerCountPlan = {"sessionId": local.sessionId, "count": count}
            if (nextGuestIndex >= 0)
                focusProfile(nextGuestIndex)
        }
    }

    function elapsedSeconds(milliseconds) {
        return (milliseconds / 1000).toFixed(1)
    }

    function residentMiB(bytes) {
        return Math.round(bytes / 1048576)
    }

    function localAction(action, savedWorld, playerCount) {
        if (pending || !edition)
            return
        const payload = {"action": action, "componentId": edition.id}
        if (action !== "local-start") {
            if (!localEditionMatches || !local.sessionId)
                return
            payload.sessionId = local.sessionId
        }
        if (action !== "local-stop") {
            if (!selected)
                return
            payload.profileId = selected.id
        }
        if (action === "local-resize")
            payload.playerCount = playerCount
        if (action === "local-cancel-join") {
            if (!localPreparingPlayer || !local.joinPreparationId)
                return
            payload.joinPreparationId = local.joinPreparationId
        }
        if (javaEdition && (action === "local-start" || action === "local-join")) {
            const instance = savedWorld || selectedLocalInstance
            if (!instance)
                return
            payload.instance = instance.instance
        }
        if (action === "local-start") {
            if (!savedWorld && localSource.currentIndex < 0)
                return
            payload.acceptLicense = licenseCheck.checked
            payload.splitScreen = true
            if (bedrockEdition && bedrockArchiveUrl)
                payload.bedrockArchive = bedrockArchiveUrl
            const savedCopy = localSource.model[localSource.currentIndex]?.copied === true
            if (savedWorld || savedCopy) {
                if (bedrockEdition)
                    payload.resumeSaved = true
                else
                    payload.resumeVersion = savedWorld ? savedWorld.version : selectedLocalInstance.version
            }
            const sourceWorld = savedWorld ? savedWorld.sourceWorld : localSource.currentValue
            if (sourceWorld)
                payload.sourceWorld = sourceWorld
        }
        requestData("POST", "/minecraft", payload, function(world) {
            if (!participantSessionId && ["local-start", "local-recover-display"].includes(action)
                    && ["starting", "running"].includes(world.state) && world.componentId === payload.componentId
                    && world.hostProfileId === payload.profileId)
                rememberProfile(payload.componentId, payload.profileId)
            if (payload.bedrockArchive && payload.bedrockArchive === bedrockArchiveUrl)
                bedrockArchiveSessionId = world.sessionId || ""
            setLocalView(world)
        }, function(status) {
            if (status === 409 && selected?.id === payload.profileId && edition?.id === payload.componentId
                    && (action === "local-start" || action === "local-join"))
                loadProfile(message, action === "local-join" ? refreshLocal : null)
        })
    }

    function titleFor(target) {
        if (!target || !target.value)
            return target?.instance || ""
        return qsTr("%1 · %2").arg(target.value).arg(target.instance)
    }

    function controlDownloadStatus(progress) {
        if (!(progress?.total > 0))
            return ""
        if (progress.current < progress.total)
            return qsTr("Baixando um pacote de controle… %1%").arg(
                Math.floor(100 * progress.current / progress.total))
        return qsTr("Verificando o pacote de controle…")
    }

    contentItem: ColumnLayout {
        id: journeyContent
        Keys.onPressed: event => root.journeyKey(event, false)
        Keys.onReleased: event => root.journeyKey(event, true)
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            ComboBox {
                id: editionPicker
                Keys.forwardTo: [journeyContent]
                objectName: "minecraft-edition"
                visible: !root.participantSessionId
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                enabled: !root.pending && !root.preparing
                Accessible.name: qsTr("Edição")
                textRole: "label"
                model: root.editions
                onActivated: {
                    root.selectProfile(root.journeyProfileId())
                    root.loadProfile()
                }
            }
            ComboBox {
                id: profilePicker
                Keys.forwardTo: [journeyContent]
                objectName: "minecraft-profile"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                enabled: !root.pending && !root.preparing && count > 0
                Accessible.name: qsTr("Perfil")
                displayText: root.selected ? (root.profile?.id === root.selected.id
                    ? root.profile.playerName || qsTr("Perfil %1").arg(currentIndex + 1)
                    : currentText) : qsTr("Sem perfil")
                model: (root.edition?.profiles || []).map((row, index) => row.playerName || qsTr("Perfil %1").arg(index + 1))
                onActivated: {
                    if (!root.participantSessionId && root.selected && root.edition) {
                        const choices = Object.assign({}, root.selectedProfiles)
                        choices[root.edition.id] = root.selected.id
                        root.selectedProfiles = choices
                    }
                    root.loadProfile()
                }
            }
            Button {
                id: retryLoadButton
                objectName: "minecraft-retry-profile-load"
                visible: root.loadFailure !== ""
                enabled: !root.pending
                Layout.minimumHeight: 48
                text: qsTr("Tentar novamente")
                onClicked: {
                    if (root.loadFailure === "editions")
                        root.refresh()
                    else
                        root.loadProfile()
                }
            }
            CheckBox {
                id: playerAvatar
                objectName: "minecraft-show-avatar"
                visible: root.profile?.avatarSupported === true
                enabled: !root.pending
                text: root.bedrockEdition ? qsTr("Mostrar emblema do jogador") : qsTr("Mostrar avatar")
                checked: root.profile?.avatarEnabled === true
                nextCheckState: function() { return checkState }
                onClicked: root.saveAvatar()
            }
        }

        RowLayout {
            visible: root.bedrockEdition && !!root.profile
                && !root.profile.bedrockGamertagAutomatic
            Layout.fillWidth: true
            TextField {
                id: gamertagField
                objectName: "minecraft-bedrock-gamertag"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                Accessible.name: qsTr("Gamertag Xbox para multiplayer")
                placeholderText: qsTr("Gamertag Xbox para multiplayer")
                maximumLength: 32
            }
            Button {
                objectName: "minecraft-save-bedrock-gamertag"
                text: qsTr("Salvar gamertag")
                Layout.minimumHeight: 48
                enabled: !root.pending && !root.localJoined
                    && gamertagField.text.trim() !== (root.profile?.bedrockGamertag || "")
                onClicked: root.requestData("POST", "/minecraft", {
                    "action": "bedrock-gamertag", "componentId": root.edition.id,
                    "profileId": root.selected.id, "gamertag": gamertagField.text.trim() || null
                }, function(result) {
                    root.profile = result.profile
                    root.message = qsTr("Gamertag vinculado a este perfil.")
                })
            }
        }

        RowLayout {
            visible: !!root.profile && !root.participantSessionId
            Layout.fillWidth: true
            ComboBox {
                id: controlPicker
                Keys.forwardTo: [journeyContent]
                objectName: "minecraft-input-mode"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                Accessible.name: qsTr("Modo de controle do perfil")
                textRole: "label"
                model: root.controlModes
                enabled: !root.pending
            }
            ComboBox {
                id: padPicker
                Keys.forwardTo: [journeyContent]
                objectName: "minecraft-input-gamepad"
                visible: root.chosenMode === "auto" || root.chosenMode === "gamepad"
                    || root.chosenMode === "keyboard-mouse"
                enabled: !root.pending && root.padChoices.length > 1
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                textRole: "name"
                model: root.padChoices
                Accessible.name: qsTr("Gamepad do perfil")
            }
            Button {
                objectName: "minecraft-save-input"
                text: qsTr("Salvar controles")
                Layout.minimumHeight: 48
                enabled: !root.pending
                onClicked: root.saveControls()
            }
        }

        RowLayout {
            visible: !!root.participantSessionId && liveMode.count > 0
            Layout.fillWidth: true
            Label { text: qsTr("Controle nesta partida") }
            ComboBox {
                id: liveMode
                objectName: "minecraft-live-input-mode"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                enabled: !root.pending && root.resizeTarget === 0
                    && !root.localParticipant?.preparingControls
                    && (root.localParticipant?.connection === "connected"
                    || root.localParticipant?.connection === undefined)
                Accessible.name: qsTr("Modo de controle nesta partida")
                textRole: "label"
                model: root.controlModes.filter(row => root.localParticipant?.controlModes?.includes(row.id))
                currentIndex: model.findIndex(row => row.id === root.localParticipant?.controlMode)
                onActivated: index => {
                    const requested = model[index]?.id
                    currentIndex = Qt.binding(() => model.findIndex(row => row.id === root.localParticipant?.controlMode))
                    root.switchLiveControls(requested)
                }
            }
        }

        RowLayout {
            visible: root.localParticipant?.preparingControls === true
                || root.localParticipant?.switchingControls === true
                || !!root.localParticipant?.controlError
            Layout.fillWidth: true
            Label {
                objectName: "minecraft-switching-controls"
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: root.localParticipant?.controlPreparationCancelling === true
                    ? qsTr("Cancelando a preparação do gamepad…")
                    : root.localParticipant?.preparingControls === true
                        ? qsTr("Preparando o gamepad deste jogador…")
                        : root.localParticipant?.switchingControls === true
                            ? qsTr("Reconectando este jogador com o controle escolhido…")
                            : root.localParticipant?.controlError || ""
            }
            Button {
                id: cancelControlPreparation
                objectName: "minecraft-cancel-control-preparation"
                visible: !!root.localParticipant?.controlPreparationId
                enabled: !root.pending && !root.localParticipant?.controlPreparationCancelling
                Layout.minimumHeight: 48
                text: qsTr("Cancelar preparação")
                onClicked: root.cancelLiveControls()
            }
        }

        Label {
            visible: !!root.profile && !root.participantSessionId && text !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: {
                if (root.chosenMode === "gamepad" && !root.inputDevices.gamepadIsolation)
                    return qsTr("O isolamento de gamepad precisa de Bubblewrap e flock.")
                if (root.chosenMode === "gamepad" && root.edition?.id === "minecraft-java")
                    return qsTr("O SteamZero prepara o Controlify em Java 26.2 e 26.3 com Fabric Loader 0.19.5 ou mais recente. Você também pode usar o Controlify da sua instância.")
                if (root.javaEdition && root.chosenMode === "keyboard-mouse" && root.chosenPad)
                    return qsTr("O gamepad reservado permite alternar durante um mundo compartilhado com Controlify.")
                if (root.chosenMode === "touch" && (!root.inputDevices.wayland || !root.inputDevices.touchDetected))
                    return qsTr("O toque precisa de uma tela detectada em uma sessão Wayland.")
                if (root.chosenMode === "touch" && root.edition?.id === "minecraft-java")
                    return qsTr("O SteamZero prepara o toque em Java 26.2 e 26.3 com Fabric Loader 0.19.5 ou mais recente. Você também pode usar o TouchController da sua instância.")
                return ""
            }
        }

        RowLayout {
            visible: !root.participantSessionId
            Layout.fillWidth: true
            Button {
                objectName: "minecraft-add-account"
                text: root.preparationInterrupted ? qsTr("Abrir conta")
                    : root.edition?.preparing ? qsTr("Retomar preparação")
                    : root.edition?.canPrepare ? qsTr("Preparar cliente e entrar") : qsTr("Adicionar conta")
                enabled: !root.pending && (root.preparationInterrupted || (!root.preparing
                    && (root.edition?.available === true || root.edition?.canPrepare === true)))
                Layout.minimumHeight: 48
                onClicked: {
                    if (root.preparationInterrupted)
                        root.pollPreparation(true)
                    else
                        root.perform("create")
                }
            }
            Button {
                objectName: "minecraft-open-profile"
                text: root.profile?.accountState === "multiple-accounts" ? qsTr("Gerenciar contas no Prism")
                    : root.profile?.accountState === "license-required" ? qsTr("Conferir acesso no Prism")
                    : root.profile?.accountState === "sign-in" ? qsTr("Entrar no Prism")
                    : root.profile?.bedrockLocalReadiness === "download-required" ? qsTr("Preparar jogo Bedrock")
                    : root.profile?.bedrockLocalReadiness === "incompatible" ? qsTr("Conferir versão no Bedrock")
                    : root.profile?.bedrockLocalReadiness === "xbox-required" ? qsTr("Entrar no Xbox")
                    : root.profile?.bedrockLocalReadiness === "data-directory" ? qsTr("Conferir pasta no Bedrock")
                    : qsTr("Abrir perfil")
                enabled: (root.edition?.available === true || root.edition?.canPrepare === true)
                    && !!root.selected && !root.pending && !root.preparing && !root.localProfileBusy
                Layout.minimumHeight: 48
                onClicked: root.perform("open")
            }
            Button {
                objectName: "minecraft-bedrock-play"
                visible: root.edition?.id === "minecraft-bedrock" && !!root.profile?.bedrockDownloaded
                text: qsTr("Jogar Bedrock")
                enabled: root.edition?.available === true && !!root.selected && !root.pending && !root.localProfileBusy
                Layout.minimumHeight: 48
                onClicked: root.perform("play-bedrock")
            }
            Button {
                objectName: "minecraft-resume"
                visible: !!root.profile?.recent
                text: qsTr("Retomar %1").arg(root.titleFor(root.profile?.recent))
                enabled: root.canPlay && !root.pending && !root.localProfileBusy
                Layout.fillWidth: true
                Layout.minimumWidth: 100
                Layout.minimumHeight: 48
                onClicked: root.perform("resume")
            }
        }

        RowLayout {
            visible: !root.participantSessionId && root.bedrockEdition
                && (!!root.profile?.bedrockRecent || !!root.profile?.bedrockRecentWorld)
            enabled: root.edition?.available === true && !!root.profile?.bedrockDownloaded
                && !root.pending && !root.localProfileBusy
            Layout.fillWidth: true
            Button {
                objectName: "minecraft-bedrock-resume-server"
                visible: !!root.profile?.bedrockRecent
                text: qsTr("Retomar servidor %1").arg(root.profile?.bedrockRecent || "")
                highlighted: root.profile?.bedrockResumeKind === "server"
                Accessible.description: highlighted ? qsTr("Destino mais recente deste perfil") : ""
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.minimumWidth: 0
                Layout.minimumHeight: 48
                onClicked: root.bedrockServer("bedrock-server", root.profile.bedrockRecent)
            }
            Button {
                objectName: "minecraft-bedrock-resume-world"
                visible: !!root.profile?.bedrockRecentWorld
                text: qsTr("Retomar %1").arg(root.profile?.bedrockRecentWorld?.name || "")
                highlighted: root.profile?.bedrockResumeKind === "world"
                Accessible.description: highlighted ? qsTr("Destino mais recente deste perfil") : ""
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.minimumWidth: 0
                Layout.minimumHeight: 48
                onClicked: root.perform("resume-bedrock-world", root.profile.bedrockRecentWorld)
            }
        }

        Label {
            objectName: "minecraft-account-conflict"
            visible: root.profile?.accountState === "multiple-accounts"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: qsTr("Há mais de uma conta neste perfil. Mantenha uma no Prism e use Adicionar conta para jogar com outra.")
        }

        Label {
            objectName: "minecraft-account-license"
            visible: root.profile?.accountState === "license-required"
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: qsTr("Confira no Prism se esta conta tem acesso ao Minecraft Java.")
        }

        Label {
            objectName: "minecraft-profile-preparation-status"
            visible: text !== ""
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: {
                if (root.preparing) {
                    const progress = root.preparationProgress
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
                    if (root.preparationInterrupted)
                        return root.message || qsTr("A abertura foi interrompida. Se a janela da conta estiver aberta, volte para ela.")
                    if (progress?.unit === "bytes" && progress.total > 0)
                        return qsTr("Preparando o cliente… %1%").arg(Math.floor(100 * progress.current / progress.total))
                    return qsTr("Preparando o cliente…")
                }
                if (root.pending)
                    return qsTr("Consultando Minecraft…")
                return root.message || root.edition?.message || (
                    root.canPlay && root.instances.length === 0 ? qsTr("Crie uma instância no Prism para jogar daqui.") : "")
            }
        }

        RowLayout {
            visible: root.failedProfileIndex >= 0 && root.local.preparingProfileId !== root.local.failedProfileId
            Layout.fillWidth: true
            Label {
                objectName: "minecraft-join-failure"
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: root.local.message || ""
                Accessible.role: Accessible.AlertMessage
            }
            Button {
                id: selectFailedProfile
                objectName: "minecraft-select-failed-profile"
                visible: root.selected?.id !== root.local.failedProfileId
                enabled: !root.pending
                Layout.minimumHeight: 48
                text: qsTr("Selecionar perfil")
                onClicked: root.focusProfile(root.failedProfileIndex)
            }
        }

        RowLayout {
            visible: root.localRunning && root.requestedPlayerCount > 0
            Layout.fillWidth: true
            Label {
                objectName: "minecraft-player-count-guide"
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
                text: root.localPlayerCount >= root.requestedPlayerCount
                    ? qsTr("Aguardando os jogadores se conectarem…")
                    : root.nextGuestIndex < 0 && !root.local.preparingProfileId
                        ? qsTr("Adicione mais perfis de Minecraft para chegar a %1 jogadores.")
                            .arg(root.requestedPlayerCount)
                        : qsTr("Escolha um perfil e selecione Entrar no mundo. %1 de %2 jogadores conectados.")
                            .arg(root.connectedPlayerCount).arg(root.requestedPlayerCount)
            }
            Button {
                id: cancelPlayerCount
                Layout.minimumHeight: 48
                text: qsTr("Encerrar orientação")
                enabled: !root.pending
                onClicked: root.playerCountPlan = null
            }
        }

        ScrollView {
            id: participantScroll
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth

            ColumnLayout {
                width: parent.width
                Button {
                    objectName: "minecraft-resume-running"
                    visible: root.localRunning && root.localJoined && !root.participantSessionId
                        && root.localParticipant.connection !== "reconnecting"
                    text: qsTr("Voltar à partida em andamento")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    enabled: !root.pending
                    onClicked: root.resumeRunningWorld()
                }
                Button {
                    id: reconnectPlayer
                    objectName: "minecraft-reconnect-participant"
                    visible: root.localRunning && !!root.localParticipant?.reconnectId
                    text: qsTr("Reconectar %1").arg(root.localParticipant?.name || "")
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    enabled: !root.pending
                    onClicked: root.reconnectParticipant()
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: root.canRecoverParticipant
                    Button {
                        id: recoverPlayer
                        objectName: "minecraft-recover-participant"
                        text: root.javaEdition ? qsTr("Conferir conta no Prism") : qsTr("Conferir conta Xbox")
                        Layout.minimumHeight: 48
                        enabled: !root.pending
                        onClicked: root.recoverParticipant()
                    }
                    Button {
                        id: refreshPlayer
                        objectName: "minecraft-refresh-participant"
                        text: qsTr("Atualizar perfil")
                        Layout.minimumHeight: 48
                        enabled: !root.pending
                        onClicked: root.loadProfile()
                    }
                }
                Label {
                    visible: root.bedrockEdition && (root.profile?.bedrockLocalReadiness === "data-directory"
                        || (!!root.profile?.bedrockDownloaded && root.profile?.bedrockCompatible === false))
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: root.profile?.bedrockLocalReadiness === "data-directory"
                        ? qsTr("Escolha uma pasta de dados dentro deste perfil no Bedrock.")
                        : qsTr("Bedrock %1 incompatível com o servidor local %2. Confira a versão do jogo no perfil.")
                        .arg(root.profile?.bedrockClientVersion || "").arg(root.profile?.bedrockServerVersion || "")
                }
                RowLayout {
                    visible: root.localEditionMatches
                        && (root.javaEdition ? root.instances.length > 0 || root.localRunning || root.localBusy
                                            : root.bedrockEdition && !!root.profile?.bedrockDownloaded)
                    Layout.fillWidth: true
                    ComboBox {
                        id: localInstance
                        Keys.forwardTo: [journeyContent]
                        objectName: "minecraft-local-instance"
                        visible: root.javaEdition && !root.localJoined && count > 1
                        Layout.fillWidth: true
                        Layout.minimumHeight: 48
                        textRole: "instance"
                        model: root.localInstances
                        enabled: !root.pending && !root.localBusy && !root.localPreparingPlayer && count > 0
                        onModelChanged: currentIndex = model.length > 0
                            ? Math.max(0, model.findIndex(row => row.instance === root.local.instance)) : -1
                        Accessible.name: qsTr("Instância para o mundo compartilhado")
                    }
                    Button {
                        id: joinPlayer
                        objectName: "minecraft-local-open"
                        visible: !root.localJoined && !root.localPreparingPlayer
                        text: {
                            if (root.localRunning) {
                                if (root.resizeTarget === 1)
                                    return qsTr("Aguarde a volta a 1 jogador")
                                if (root.resizeTarget > 1)
                                    return qsTr("Aguarde o ajuste de jogadores")
                                if (root.localFull)
                                    return qsTr("Partida cheia")
                                if (root.local.preparingProfileId)
                                    return qsTr("Aguarde a entrada em preparação")
                                return qsTr("Entrar no mundo")
                            }
                            return localSource.currentValue ? qsTr("Abrir cópia compartilhada")
                                : qsTr("Abrir mundo compartilhado")
                        }
                        Layout.minimumHeight: 48
                        enabled: root.localCanPlay && !root.pending && !root.localBusy && !root.keyboardReserved
                            && root.resizeTarget === 0 && !root.local.preparingProfileId
                            && (!root.javaEdition || root.localInstances.length > 0)
                            && (root.localRunning ? !root.localJoined && root.localPlayers.length < root.local.maxPlayers
                                : localSource.currentIndex >= 0
                                    && (root.local.eulaAccepted === true || licenseCheck.checked))
                        onClicked: root.localAction(root.localRunning ? "local-join" : "local-start")
                    }
                    Button {
                        objectName: "minecraft-local-resume"
                        visible: !root.localRunning && !root.participantSessionId
                            && (root.canRecoverDisplay || !!root.sharedRecent)
                        text: root.canRecoverDisplay ? qsTr("Retomar sem tela dividida")
                            : qsTr("Retomar mundo compartilhado")
                        Layout.minimumHeight: 48
                        enabled: root.localCanPlay && !root.pending && !root.localBusy
                            && (root.local.eulaAccepted === true || licenseCheck.checked)
                        onClicked: root.canRecoverDisplay ? root.localAction("local-recover-display")
                            : root.localAction("local-start", root.sharedRecent)
                    }
                    Button {
                        id: cancelJoin
                        objectName: "minecraft-cancel-join"
                        visible: root.localPreparingPlayer
                        text: root.local.guestJoinCancelling ? qsTr("Cancelando entrada…") : qsTr("Cancelar entrada")
                        Layout.minimumHeight: 48
                        enabled: !root.pending && root.resizeTarget === 0
                            && !root.local.guestJoinCancelling && !!root.local.joinPreparationId
                        onClicked: root.localAction("local-cancel-join")
                    }
                    Button {
                        id: leavePlayer
                        objectName: "minecraft-local-leave"
                        visible: root.localRunning && root.localJoined
                        text: qsTr("Remover este jogador")
                        Layout.minimumHeight: 48
                        enabled: !root.pending && root.resizeTarget === 0
                        onClicked: root.localAction("local-leave")
                    }
                    Button {
                        id: soloPlayer
                        objectName: "minecraft-return-to-solo"
                        visible: root.localRunning && (root.localPlayers.length > 1 || !!root.local.preparingProfileId)
                            && root.selected?.id === root.local.hostProfileId
                        enabled: !root.pending && root.resizeTarget === 0
                            && root.localParticipant?.connection === "connected"
                        text: root.resizeTarget === 1 ? qsTr("Voltando a 1 jogador…") : qsTr("Voltar a 1 jogador")
                        Layout.minimumHeight: 48
                        onClicked: {
                            root.playerCountPlan = null
                            root.localAction("local-solo")
                        }
                    }
                    Button {
                        id: stopWorld
                        visible: root.localRunning || root.local.state === "starting"
                        text: root.localRunning ? qsTr("Salvar e encerrar") : qsTr("Cancelar")
                        Layout.minimumHeight: 48
                        enabled: !root.pending
                        onClicked: root.localAction("local-stop")
                    }
                }
                RowLayout {
                    visible: root.localRunning && root.selected?.id === root.local.hostProfileId
                    Layout.fillWidth: true
                    ComboBox {
                        id: playerCountPicker
                        Keys.forwardTo: [journeyContent]
                        objectName: "minecraft-player-count"
                        Layout.minimumHeight: 48
                        Accessible.name: qsTr("Número de jogadores")
                        enabled: !root.pending && root.resizeTarget === 0
                            && root.localParticipant?.connection === "connected"
                        textRole: "label"
                        valueRole: "count"
                        model: Array.from({length: root.local.maxPlayers || 0}, (_, index) => ({
                            "count": index + 1,
                            "label": index === 0 ? qsTr("1 jogador") : qsTr("%1 jogadores").arg(index + 1)
                        }))
                        function resetChoice() {
                            currentIndex = indexOfValue(root.localPlayerCount)
                        }
                        onCountChanged: resetChoice()
                        onVisibleChanged: if (visible) resetChoice()
                    }
                    Button {
                        id: applyPlayerCount
                        objectName: "minecraft-apply-player-count"
                        readonly property bool keepingCount: playerCountPicker.currentValue === root.localPlayerCount
                        text: {
                            if (root.resizeTarget > 0)
                                return qsTr("Ajustando…")
                            if (keepingCount && root.local.guestJoinCancelling)
                                return qsTr("Cancelando entrada…")
                            if (keepingCount && root.guestJoinPending)
                                return qsTr("Manter %1").arg(playerCountPicker.currentText)
                            return qsTr("Ajustar jogadores")
                        }
                        Layout.minimumHeight: 48
                        enabled: playerCountPicker.enabled && playerCountPicker.currentIndex >= 0
                            && (!keepingCount || root.guestJoinPending)
                        onClicked: root.applyLocalPlayerCount(playerCountPicker.currentValue)
                    }
                }
                Label {
                    visible: playerCountPicker.visible && playerCountPicker.currentIndex >= 0
                        && root.guestJoinPending && playerCountPicker.currentValue <= root.localPlayerCount
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: qsTr("A entrada em preparação será cancelada.")
                }
                Label {
                    visible: playerCountPicker.visible && playerCountPicker.currentIndex >= 0
                        && playerCountPicker.currentValue < root.localPlayerCount
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: qsTr("Saem da partida %1.").arg(root.localPlayers
                        .filter(player => player.profileId !== root.local.hostProfileId)
                        .slice(Math.max(0, (playerCountPicker.currentValue || 1) - 1))
                        .map(player => player.name).join(", "))
                }
                ComboBox {
                    id: localSource
                    Keys.forwardTo: [journeyContent]
                    objectName: "minecraft-local-source-world"
                    visible: !root.participantSessionId && !root.localRunning
                        && (root.shareableWorlds.length > 0 || root.copySourceMatches)
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    enabled: !root.pending && !root.localBusy
                    Accessible.name: qsTr("Mundo para compartilhar")
                    textRole: "label"
                    valueRole: "world"
                    displayText: currentIndex < 0 ? qsTr("O mundo escolhido está indisponível") : currentText
                    model: [{"label": root.bedrockEdition ? qsTr("Mundo compartilhado do perfil")
                        : qsTr("Mundo compartilhado da instância"), "world": ""}].concat(
                        root.shareableWorlds.map(row => ({
                            "label": (row.copied ? qsTr("Retomar cópia de %1") : qsTr("Copiar %1"))
                                .arg(row.name || row.value),
                            "world": row.value, "copied": row.copied === true
                        })))
                    onModelChanged: currentIndex = root.copySourceMatches
                        ? model.findIndex(row => row.world === root.copySource.world) : 0
                    onActivated: root.copySource = currentValue ? {
                        "componentId": root.edition.id, "profileId": root.selected.id,
                        "instance": root.selectedLocalInstance?.instance, "world": currentValue
                    } : null
                }
                RowLayout {
                    visible: root.bedrockEdition && !root.participantSessionId
                        && root.localCanPlay && !root.localRunning && !root.localBusy
                    Layout.fillWidth: true
                    Button {
                        objectName: "minecraft-bedrock-server-zip"
                        text: root.bedrockArchiveUrl ? qsTr("Trocar ZIP do servidor")
                            : root.local.bedrockArchiveRequired ? qsTr("Selecionar ZIP oficial") : qsTr("Usar ZIP do servidor")
                        Layout.minimumHeight: 48
                        enabled: !root.pending
                        onClicked: bedrockArchivePicker.open()
                    }
                    Button {
                        visible: !root.bedrockArchiveUrl
                        text: qsTr("Obter ZIP oficial")
                        Layout.minimumHeight: 48
                        onClicked: Qt.openUrlExternally("https://www.minecraft.net/en-us/download/server/bedrock")
                    }
                    Button {
                        visible: !!root.bedrockArchiveUrl
                        text: qsTr("Limpar seleção do ZIP")
                        Layout.minimumHeight: 48
                        enabled: !root.pending
                        onClicked: root.bedrockArchiveUrl = ""
                    }
                }
                ColumnLayout {
                    visible: !root.participantSessionId && root.localCanPlay
                        && (!root.javaEdition || root.instances.length > 0) && !!root.local.eulaUrl
                        && root.local.eulaAccepted === false && !root.localRunning
                    Layout.fillWidth: true
                    Flow {
                        Layout.fillWidth: true
                        spacing: 8
                        Button {
                            objectName: "minecraft-local-eula-link"
                            text: qsTr("Licença do Minecraft")
                            height: 48
                            onClicked: Qt.openUrlExternally(root.local.eulaUrl)
                        }
                        Button {
                            objectName: "minecraft-local-privacy-link"
                            visible: !!root.local.privacyUrl
                            text: qsTr("Privacidade da Microsoft")
                            height: 48
                            onClicked: Qt.openUrlExternally(root.local.privacyUrl)
                        }
                    }
                    CheckBox {
                        id: licenseCheck
                        objectName: "minecraft-local-eula"
                        text: root.local.privacyUrl ? qsTr("Li os documentos e aceito a licença")
                            : qsTr("Aceito a licença do servidor Minecraft")
                        Layout.minimumHeight: 48
                        enabled: !root.localBusy && !root.pending
                    }
                }
                Label {
                    visible: root.keyboardReserved
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: qsTr("Outro jogador está usando teclado e mouse. Escolha Gamepad ou Toque no perfil antes de entrar.")
                }
                Label {
                    objectName: "minecraft-no-compatible-instance"
                    visible: root.javaEdition && root.localRunning && !root.localJoined && root.canPlay
                        && root.profile?.id === root.selected?.id && root.localInstances.length === 0
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: qsTr("Este perfil precisa de uma instância Java %1 para entrar neste mundo.")
                        .arg(root.local.version)
                }
                Label {
                    visible: root.localEditionMatches && text !== ""
                    objectName: "minecraft-local-status"
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: {
                        if (root.local.state === "starting") {
                            if (root.local.preparation === "copying-world")
                                return qsTr("Copiando o mundo original…")
                            if (root.local.preparation === "client-preparation")
                                return root.controlDownloadStatus(root.local.preparationProgress)
                                    || qsTr("Preparando os arquivos e controles do Minecraft…")
                            if (root.local.preparation === "local-server-package")
                                return qsTr("Verificando o ZIP do servidor Bedrock…")
                            if (root.local.preparation === "server-package") {
                                const packageProgress = root.local.preparationProgress
                                if (packageProgress?.total > 0 && packageProgress.current < packageProgress.total) {
                                    const percent = Math.floor(100 * packageProgress.current / packageProgress.total)
                                    return root.bedrockEdition ? qsTr("Baixando o servidor Bedrock… %1%").arg(percent)
                                        : qsTr("Baixando o servidor Java… %1%").arg(percent)
                                }
                                return qsTr("Verificando os arquivos do servidor…")
                            }
                            if (root.local.preparation === "java-runtime") {
                                const progress = root.local.preparationProgress
                                if (progress?.total > 0 && progress.current < progress.total)
                                    return qsTr("Baixando o Java… %1%").arg(Math.floor(100 * progress.current / progress.total))
                                if (progress?.total > 0)
                                    return qsTr("Verificando o Java…")
                                return qsTr("Preparando o Java…")
                            }
                            if (root.local.preparation === "loading-world")
                                return qsTr("Carregando o mundo…")
                            if (root.local.preparation === "split-display")
                                return qsTr("Preparando a janela de tela dividida…")
                            return qsTr("Preparando o servidor e o mundo…")
                        }
                        if (root.local.state === "stopping")
                            return qsTr("Gravando o mundo e encerrando…")
                        const recovery = root.local.recoverySecondsRemaining
                        const summary = typeof recovery === "number"
                            ? qsTr("Mundo aberto para recuperar a conta · %1 s restantes").arg(recovery)
                            : root.localRunning
                                ? qsTr("Clientes abertos (%1/%2) · %3 %4").arg(root.localPlayers.length)
                                .arg(root.local.maxPlayers).arg(root.javaEdition ? "Java" : "Bedrock")
                                .arg(root.local.version)
                                : ""
                        let layout = ""
                        if (root.localRunning && root.local.layout === "disabled" && root.local.splitScreen)
                            layout = qsTr("Tela dividida desativada nesta retomada.")
                        if (root.localRunning && root.local.layout === "unavailable")
                            layout = root.local.layoutBackend === "gamescope"
                                ? qsTr("Tela dividida indisponível no modo de jogo.")
                                : qsTr("Tela dividida indisponível nesta sessão gráfica.")
                        if (root.localRunning && root.localPlayers.length > 1) {
                            if (root.local.layout === "requested")
                                layout = qsTr("Tela dividida solicitada ao KDE")
                            else if (root.local.layout === "failed")
                                layout = qsTr("O KDE ainda não aceitou a organização das janelas.")
                        }
                        const allowlist = root.local.allowlistPending
                            ? qsTr("Atualizando as contas autorizadas no servidor…") : ""
                        const guest = root.local.preparingProfileId
                            ? (root.local.guestJoinCancelling ? qsTr("Cancelando a entrada…")
                                : root.controlDownloadStatus(root.local.guestPreparationProgress)
                                    || qsTr("Preparando os arquivos e controles de quem vai entrar…")) : ""
                        const detail = root.failedProfileIndex < 0 ? root.local.message : ""
                        return [summary, layout, allowlist, guest, detail].filter(Boolean).join("\n")
                    }
                }
                Button {
                    id: matchDiagnostics
                    objectName: "minecraft-match-diagnostics"
                    visible: root.localRunning
                    text: root.showMatchDiagnostics ? qsTr("Ocultar desempenho") : qsTr("Ver desempenho")
                    Layout.minimumHeight: 48
                    onClicked: root.showMatchDiagnostics = !root.showMatchDiagnostics
                }
                Label {
                    objectName: "minecraft-server-diagnostics"
                    visible: root.localRunning && root.showMatchDiagnostics && text !== ""
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    Accessible.description: qsTr("Tempos desde a abertura do mundo e memória residente do servidor")
                    text: {
                        const metrics = []
                        if (typeof root.local.serverReadyMs === "number")
                            metrics.push(qsTr("Mundo pronto em %1 s").arg(root.elapsedSeconds(root.local.serverReadyMs)))
                        if (typeof root.local.firstPlayMs === "number")
                            metrics.push(qsTr("Primeira entrada em %1 s").arg(root.elapsedSeconds(root.local.firstPlayMs)))
                        if (typeof root.local.serverRssBytes === "number")
                            metrics.push(qsTr("Servidor %1 MiB").arg(root.residentMiB(root.local.serverRssBytes)))
                        if (typeof root.local.serverPeakRssBytes === "number")
                            metrics.push(qsTr("Pico amostrado do servidor %1 MiB")
                                .arg(root.residentMiB(root.local.serverPeakRssBytes)))
                        return metrics.join(" · ")
                    }
                }
                Repeater {
                    objectName: "minecraft-participants"
                    model: root.localRunning ? root.localPlayers : []
                    delegate: RowLayout {
                        id: participant
                        required property var modelData
                        Layout.fillWidth: true
                        Image {
                            objectName: "minecraft-avatar-" + participant.modelData.profileId
                            visible: source.toString() !== ""
                            source: participant.modelData.avatar || ""
                            Layout.preferredWidth: 32
                            Layout.preferredHeight: 32
                            fillMode: Image.PreserveAspectFit
                            smooth: false
                            cache: false
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 0
                            Label {
                                Layout.fillWidth: true
                                text: participant.modelData.name
                                elide: Text.ElideRight
                            }
                            Label {
                                objectName: "minecraft-player-diagnostics-" + participant.modelData.profileId
                                visible: root.showMatchDiagnostics && text !== ""
                                Layout.fillWidth: true
                                wrapMode: Text.Wrap
                                Accessible.description: qsTr("Painel, tempos de entrada e reconexão e memória residente do jogador")
                                text: {
                                    const metrics = []
                                    if (Number.isInteger(participant.modelData.pane))
                                        metrics.push(qsTr("Painel %1").arg(participant.modelData.pane))
                                    if (typeof participant.modelData.joinMs === "number")
                                        metrics.push(qsTr("Entrada em %1 s").arg(root.elapsedSeconds(participant.modelData.joinMs)))
                                    if (participant.modelData.connection === "connected" && typeof participant.modelData.reconnectMs === "number")
                                        metrics.push(qsTr("Reconexão em %1 s").arg(root.elapsedSeconds(participant.modelData.reconnectMs)))
                                    if (typeof participant.modelData.rssBytes === "number")
                                        metrics.push(qsTr("%1 MiB").arg(root.residentMiB(participant.modelData.rssBytes)))
                                    if (typeof participant.modelData.peakRssBytes === "number")
                                        metrics.push(qsTr("Pico amostrado %1 MiB")
                                            .arg(root.residentMiB(participant.modelData.peakRssBytes)))
                                    return metrics.join(" · ")
                                }
                            }
                        }
                        Label {
                            objectName: "minecraft-frame-timing-" + participant.modelData.profileId
                            visible: participant.modelData.connection === "connected"
                                && !!participant.modelData.frameTiming
                            Accessible.description: qsTr("Quadros produzidos pelo cliente e percentil 95 do intervalo entre quadros")
                            text: {
                                const sample = participant.modelData.frameTiming
                                if (!sample)
                                    return ""
                                const fps = Math.round(sample.samples * 1e9 / sample.durationNs)
                                return qsTr("%1 FPS · p95 %2 ms").arg(fps).arg((sample.p95Ns / 1e6).toFixed(1))
                            }
                        }
                        Label {
                            objectName: "minecraft-gamepad-menu-" + participant.modelData.profileId
                            Layout.maximumWidth: participant.width * 0.55
                            elide: Text.ElideRight
                            text: {
                                if (participant.modelData.connection === "connecting")
                                    return qsTr("Entrando no mundo…")
                                if (participant.modelData.connection === "reconnecting")
                                    return qsTr("Reconectando ao mundo…")
                                switch (participant.modelData.gamepadMenu) {
                                case "available": return participant.modelData.gamepadGuide === false
                                    ? qsTr("Controle conectado") : qsTr("Guide abre o menu")
                                case "disconnected": return qsTr("Reconecte o gamepad")
                                case "unavailable": return qsTr("Menu pelo gamepad indisponível")
                                default: return ""
                                }
                            }
                            visible: text !== ""
                        }
                    }
                }
                Repeater {
                    model: root.participantSessionId ? [] : root.destinations
                    delegate: RowLayout {
                        id: destinationRow
                        required property var modelData
                        readonly property bool favorite: root.containsTarget(root.profile?.favorites || [], modelData)
                        Layout.fillWidth: true
                        Button {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.minimumHeight: 48
                            text: root.titleFor(destinationRow.modelData)
                            Accessible.name: qsTr("Jogar %1").arg(text)
                            enabled: root.canPlay && !root.pending && !root.localProfileBusy
                            onClicked: root.perform("play", destinationRow.modelData)
                        }
                        Button {
                            text: destinationRow.favorite ? qsTr("Remover favorito") : qsTr("Favoritar")
                            Layout.minimumHeight: 48
                            enabled: !root.pending
                            onClicked: root.perform("favorite", destinationRow.modelData, !destinationRow.favorite)
                        }
                    }
                }
                Repeater {
                    model: root.edition?.id === "minecraft-bedrock" && !root.participantSessionId
                        ? root.profile?.bedrockWorlds || [] : []
                    delegate: RowLayout {
                        id: bedrockWorld
                        required property var modelData
                        Layout.fillWidth: true
                        Button {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            Layout.minimumHeight: 48
                            text: bedrockWorld.modelData.name || qsTr("Mundo indisponível")
                            Accessible.name: qsTr("Abrir mundo %1 no Bedrock").arg(text)
                            enabled: root.edition?.available === true && !!root.profile?.bedrockDownloaded
                                && bedrockWorld.modelData.available && !root.pending && !root.localProfileBusy
                            onClicked: root.perform("resume-bedrock-world", bedrockWorld.modelData)
                        }
                        Button {
                            objectName: "minecraft-bedrock-world-favorite-" + bedrockWorld.modelData.id
                            text: bedrockWorld.modelData.favorite ? qsTr("Remover favorito") : qsTr("Favoritar")
                            Layout.minimumHeight: 48
                            enabled: !root.pending
                            onClicked: root.perform("bedrock-world-favorite", bedrockWorld.modelData,
                                                    !bedrockWorld.modelData.favorite)
                        }
                    }
                }
                Repeater {
                    model: root.edition?.id === "minecraft-bedrock" ? root.profile?.bedrockServers || [] : []
                    delegate: RowLayout {
                        id: bedrockFavorite
                        required property string modelData
                        Layout.fillWidth: true
                        Button {
                            Layout.fillWidth: true
                            Layout.minimumHeight: 48
                            text: bedrockFavorite.modelData
                            Accessible.name: qsTr("Abrir servidor %1 no Bedrock").arg(text)
                            enabled: root.edition?.available === true
                                && !!root.profile?.bedrockDownloaded && !root.pending && !root.localProfileBusy
                            onClicked: root.bedrockServer("bedrock-server", bedrockFavorite.modelData)
                        }
                        Button {
                            text: qsTr("Remover favorito")
                            Layout.minimumHeight: 48
                            enabled: !root.pending
                            onClicked: root.bedrockServer("bedrock-favorite", bedrockFavorite.modelData, false)
                        }
                    }
                }
            }
        }

        RowLayout {
            visible: !!root.participantSessionId
            Layout.fillWidth: true
            Label {
                visible: root.gamepadNavigable
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                text: qsTr("↑ ↓ movem  ·  ← → escolhem  ·  A confirma  ·  B volta")
            }
            Item { Layout.fillWidth: true; visible: !root.gamepadNavigable }
            Button {
                id: returnToWorldButton
                objectName: "minecraft-return-to-world"
                text: qsTr("Voltar ao jogo")
                Layout.minimumHeight: 48
                onClicked: root.close()
            }
        }

        RowLayout {
            visible: !root.participantSessionId && (root.instances.length > 0
                || (root.edition?.id === "minecraft-bedrock" && !!root.profile))
            Layout.fillWidth: true
            ComboBox {
                id: instancePicker
                Keys.forwardTo: [journeyContent]
                visible: root.javaEdition
                Accessible.name: qsTr("Instância do servidor")
                Layout.minimumHeight: 48
                Layout.preferredWidth: 140
                model: root.instances.map(row => row.instance)
            }
            TextField {
                id: address
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                Accessible.name: qsTr("Endereço do servidor")
                placeholderText: qsTr("Servidor (host:porta)")
                maximumLength: 260
            }
            Button {
                text: qsTr("Salvar servidor")
                Layout.minimumHeight: 48
                enabled: !root.pending && address.text.trim() !== ""
                    && (!root.javaEdition || instancePicker.currentIndex >= 0)
                onClicked: {
                    if (root.javaEdition)
                        root.perform("favorite", {"kind": "server", "instance": instancePicker.currentText,
                                                  "value": address.text.trim()}, true)
                    else
                        root.bedrockServer("bedrock-favorite", address.text.trim(), true)
                }
            }
        }
    }
}
