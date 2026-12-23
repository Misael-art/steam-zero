// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtTest
import "../../../src/steamzero/ui/qml/launcher"

Item {
    id: harness
    width: 900
    height: 680
    property var openedProfile: null
    property var startedWorld: null

    LauncherMinecraft {
        id: dialog
        width: 700
        height: 600
        request: function(method, route, payload, callback) {
            if (method === "POST") {
                if (payload.action === "local-start") {
                    harness.startedWorld = payload
                    callback(200, JSON.stringify({"state": "starting", "componentId": "minecraft-java"}))
                } else {
                    harness.openedProfile = payload.profileId
                    callback(200, JSON.stringify({"status": "requested"}))
                }
            } else if (route === "/minecraft") {
                callback(200, JSON.stringify({"editions": [
                    {"id": "minecraft-java", "label": "Java", "available": true,
                        "profiles": [{"id": "first", "playerName": "Primeiro"},
                            {"id": "second", "playerName": "Segundo"}]},
                    {"id": "minecraft-bedrock", "label": "Bedrock", "available": true, "profiles": []}
                ], "preferredProfile": harness.openedProfile
                    ? {"componentId": "minecraft-java", "profileId": harness.openedProfile} : null}))
            } else if (route === "/minecraft/local") {
                callback(200, JSON.stringify({"state": "idle", "players": [], "eulaAccepted": true}))
            } else {
                callback(200, JSON.stringify({"id": dialog.selected?.id,
                    "accountState": "remembered",
                    "destinations": [{"kind": "instance", "instance": "Vanilla"}],
                    "localInstances": [{"instance": "Vanilla", "version": "26.3"}]}))
            }
        }
    }

    TestCase {
        name: "MinecraftDirectionalNavigation"
        when: windowShown

        function test_controls_move_focus_and_confirm_a_profile() {
            dialog.open()
            tryVerify(() => dialog.opened && dialog.profile?.id === "first")
            const edition = findChild(dialog.contentItem, "minecraft-edition")
            const profile = findChild(dialog.contentItem, "minecraft-profile")
            const play = findChild(dialog.contentItem, "minecraft-open-profile")
            tryCompare(edition, "activeFocus", true)
            keyClick(Qt.Key_Down)
            tryCompare(profile, "activeFocus", true)
            compare(edition.currentIndex, 0)
            keyClick(Qt.Key_Return)
            tryCompare(profile.popup, "opened", true)
            keyClick(Qt.Key_Down)
            keyClick(Qt.Key_Return)
            tryVerify(() => !profile.popup.visible && dialog.profile?.id === "second")
            for (let step = 0; step < 8 && !play.activeFocus; ++step)
                keyClick(Qt.Key_Down)
            tryCompare(play, "activeFocus", true)
            keyClick(Qt.Key_Return)
            tryCompare(harness, "openedProfile", "second")
            tryCompare(dialog, "visible", false)
            dialog.open()
            tryVerify(() => dialog.opened && dialog.profile?.id === "second")
            dialog.refreshLocal()
            const world = findChild(dialog.contentItem, "minecraft-local-open")
            tryCompare(world, "enabled", true)
            for (let step = 0; step < 16 && !world.activeFocus; ++step)
                keyClick(Qt.Key_Down)
            tryCompare(world, "activeFocus", true)
            keyClick(Qt.Key_Return)
            tryVerify(() => harness.startedWorld?.profileId === "second")
            compare(harness.startedWorld.instance, "Vanilla")
        }
    }
}
