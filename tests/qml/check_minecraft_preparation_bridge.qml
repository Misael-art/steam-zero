// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import "../../src/steamzero/ui/qml"

Main {
    id: window
    width: 1280
    height: 800
    visible: true

    property bool resumed: false
    property bool observedReconnect: false
    property bool observedProgress: false

    function findItem(item, name) {
        if (item.objectName === name)
            return item
        for (const child of item.children) {
            const found = findItem(child, name)
            if (found)
                return found
        }
        return null
    }

    Timer {
        interval: 35
        running: true
        repeat: true
        onTriggered: {
            if (window.emulationControl.servicePlatformId !== "minecraft"
                    && !window.emulationControl.openServicePlatform("minecraft")) {
                Qt.exit(4)
                return
            }
            const row = window.findItem(window.contentItem, "minecraft-java")
            if (!row)
                return
            const resume = window.findItem(row, "minecraft-add-profile")
            const progress = window.findItem(row, "minecraft-profile-preparation")
            if (!window.resumed && resume?.visible && resume.enabled
                    && resume.text === "Retomar preparação") {
                window.resumed = true
                resume.clicked()
            }
            if (progress?.visible && progress.text === "Reconectando ao preparo do cliente…")
                window.observedReconnect = true
            if (progress?.visible && progress.text === "Preparando cliente… 50%")
                window.observedProgress = true
            if (window.activeErrors.length) {
                Qt.exit(1)
                return
            }
            if (window.resumed && resume?.visible && resume.enabled
                    && resume.text === "Adicionar conta" && !progress?.visible)
                Qt.exit(window.observedReconnect && window.observedProgress ? 0 : 2)
        }
    }

    Timer {
        interval: 9000
        running: true
        onTriggered: {
            console.error("preparação:", window.resumed, window.observedReconnect, window.observedProgress)
            Qt.exit(3)
        }
    }
}
