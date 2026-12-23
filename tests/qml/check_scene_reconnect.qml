// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import "../../src/steamzero/ui/qml"

Window {
    id: root
    width: 1024
    height: 740
    visible: true
    property int attempts: 0
    property string loaded: ""
    StudioSceneEditor {
        id: editor
        anchors.fill: parent
        requestAction: function(action, payload, success, failure) {
            if (action === "studio.scene.list") {
                root.attempts++
                if (root.attempts === 1)
                    return false
                success({projects: [editor.projectId]})
                return true
            }
            if (action === "studio.scene.load") {
                root.loaded = payload.projectId
                failure({detail: "Projeto indisponível"})
                return true
            }
            Qt.exit(5)
            return false
        }
    }
    function find(item, name) {
        if (item.objectName === name)
            return item
        for (const child of item.children) {
            const match = find(child, name)
            if (match) return match
        }
        return null
    }
    Timer {
        interval: 200
        running: true
        onTriggered: {
            const retry = root.find(editor, "sceneReconnect")
            const save = root.find(editor, "sceneSave")
            const back = root.find(editor, "sceneReturn")
            if (!back?.visible || back.Accessible.name !== back.text || retry?.Accessible.name !== retry?.text
                    || Math.min(back.height, retry.height) < 48) {
                Qt.exit(3)
                return
            }
            if (!retry?.visible || !retry.enabled || save?.visible || !editor.noticeIsError) {
                Qt.exit(1)
                return
            }
            retry.clicked()
            Qt.exit(root.attempts === 2 && root.loaded === editor.projectId
                    && editor.notice === "Projeto indisponível" && !editor.busy
                    && retry.visible && retry.enabled && !save.visible ? 0 : 2)
        }
    }
}
