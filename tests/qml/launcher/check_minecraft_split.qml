// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import "../../../src/steamzero/ui/qml/launcher/MinecraftSplit.js" as MinecraftSplit

Item {
    function window(pid, caption, app) {
        return {
            "pid": pid, "caption": caption, "resourceClass": app, "resourceName": app,
            "normalWindow": true, "minimized": false, "fullScreen": true, "noBorder": false,
            "activities": [], "desktops": ["desktop"],
            "output": "fixture", "frameGeometry": Qt.rect(420, 250, 531, 389),
            "setMaximize": function(vertical, horizontal) {
                this.fakeMaximized = vertical || horizontal
            }
        }
    }

    function checkGeometry(client, x, y, width, height) {
        const g = client.frameGeometry
        return client.noBorder && !client.fullScreen && g.x === x && g.y === y
            && g.width === width && g.height === height
    }

    Component.onCompleted: {
        const players = [
            window(41, "Minecraft 1.21.11", "org.lwjgl.glfw"),
            window(42, "Minecraft* 26.3", "Minecraft"),
            window(43, "Minecraft", "io.mrarm.mcpelauncher-client"),
            window(44, "Minecraft", "mcpelauncher-client-x86_64")
        ]
        const unrelated = window(25, "Minecraft 26.3", "java")
        const signIn = window(46, "Minecraft sign-in", "org.prismlauncher.PrismLauncher")
        const bedrockLauncher = window(47, "Minecraft Bedrock Launcher", "io.mrarm.mcpelauncher")
        const area = Qt.rect(-1280, 24, 1279, 777)
        const workspace = {
            "windowList": function() { return [unrelated, signIn, bedrockLauncher].concat(players) },
            "clientArea": function(type, output, desktop) { return area },
            "currentDesktopForScreen": () => "desktop",
            "currentActivity": "activity"
        }
        function arrange(pids, expandSingle) {
            MinecraftSplit.tilesMinecraft(workspace, 4, pids, expandSingle)
            MinecraftSplit.tilesMinecraft(workspace, 4, pids, expandSingle)
        }
        arrange([[41, 46]], false)
        if (!players[0].fullScreen || unrelated.noBorder || signIn.noBorder)
            return Qt.exit(1)

        MinecraftSplit.tilesMinecraft(workspace, 4, [[41, 46], [42]], false)
        if (players[0].fullScreen || !players[0].noBorder || players[0].frameGeometry.x !== 420)
            return Qt.exit(15)
        arrange([[41, 46], [42]], false)
        if (!checkGeometry(players[0], -1280, 24, 639, 777)
                || !checkGeometry(players[1], -641, 24, 640, 777))
            return Qt.exit(2)

        const latePlayer = players.splice(2, 1)[0]
        arrange([[41, 46], [42], [43]], false)
        if (!checkGeometry(players[0], -1280, 24, 639, 777)
                || !checkGeometry(players[1], -641, 24, 640, 777))
            return Qt.exit(34)
        players.splice(2, 0, latePlayer)
        arrange([[41, 46], [42], [43]], false)
        if (!checkGeometry(players[1], -641, 24, 640, 388)
                || !checkGeometry(players[2], -641, 412, 640, 389))
            return Qt.exit(3)

        arrange([[41, 46], [42], [43, 47], [44]], false)
        if (!checkGeometry(players[2], -1280, 412, 639, 389)
                || !checkGeometry(players[3], -641, 412, 640, 389) || bedrockLauncher.noBorder)
            return Qt.exit(4)

        players[1].minimized = true
        arrange([[41, 46], [42], [43, 47], [44]], false)
        if (!checkGeometry(players[2], -1280, 412, 639, 389)
                || !checkGeometry(players[3], -641, 412, 640, 389))
            return Qt.exit(14)
        players[1].minimized = false

        arrange([[41, 46]], true)
        if (!players[0].fullScreen || unrelated.noBorder || signIn.noBorder
                || unrelated.frameGeometry.x !== 420 || signIn.frameGeometry.y !== 250)
            return Qt.exit(5)

        const duplicate = window(41, "Minecraft 1.21.11", "java")
        players.push(duplicate)
        arrange([[41, 46], [42]], false)
        if (duplicate.noBorder || !players[0].fullScreen)
            return Qt.exit(6)

        // A process can leave another game window in a different desktop or activity.
        duplicate.desktops = ["other-desktop"]
        arrange([[41, 46], [42]], false)
        if (duplicate.noBorder || !checkGeometry(players[0], -1280, 24, 639, 777))
            return Qt.exit(16)
        duplicate.desktops = ["desktop"]
        duplicate.activities = ["other-activity"]
        players[0].fullScreen = true
        arrange([[41, 46], [42]], false)
        if (duplicate.noBorder || !checkGeometry(players[0], -1280, 24, 639, 777))
            return Qt.exit(17)
        players[0].desktops = ["other-desktop"]
        players[1].fullScreen = true
        arrange([[41, 46], [42]], false)
        if (!players[1].fullScreen)
            return Qt.exit(18)
        players[0].desktops = ["desktop"]
        players[1].fullScreen = false
        duplicate.activities = []
        duplicate.desktops = ["other-desktop"]

        const portrait = MinecraftSplit.slotBounds(Qt.rect(0, 0, 600, 1001), 2, 1)
        if (portrait.x !== 0 || portrait.y !== 500 || portrait.width !== 600 || portrait.height !== 501)
            return Qt.exit(7)

        const launcher = window(500, "SteamZero", "qml")
        const unrelatedLauncher = window(503, "SteamZero", "qml")
        const focusSpace = {
            "windowList": function() { return [launcher, unrelatedLauncher] },
            "stackingOrder": [players[0], players[1], launcher, unrelated, duplicate],
            "currentDesktopForScreen": () => "desktop",
            "activeWindow": unrelated
        }
        MinecraftSplit.focusLauncher(focusSpace, [500])
        if (focusSpace.activeWindow !== launcher)
            return Qt.exit(8)
        MinecraftSplit.focusMinecraft(focusSpace, [[41, 46], [42]])
        if (focusSpace.activeWindow !== players[1])
            return Qt.exit(9)
        duplicate.desktops = ["desktop"]
        focusSpace.activeWindow = launcher
        MinecraftSplit.focusMinecraft(focusSpace, [[41, 46]])
        if (focusSpace.activeWindow !== launcher)
            return Qt.exit(27)
        MinecraftSplit.focusMinecraft(focusSpace, [[41, 46], [42]])
        if (focusSpace.activeWindow !== players[1])
            return Qt.exit(28)
        focusSpace.activeWindow = launcher
        MinecraftSplit.focusMinecraft(focusSpace, [[42], [42, 46]])
        if (focusSpace.activeWindow !== launcher)
            return Qt.exit(29)
        duplicate.desktops = ["other-desktop"]
        focusSpace.activeWindow = players[1]
        focusSpace.windowList = () => [players[0], players[1], duplicate, launcher, signIn]
        MinecraftSplit.keepMinecraftKeyboardFocus(focusSpace, [41, 46], [[42], [43, 47]])
        if (focusSpace.activeWindow !== players[0])
            return Qt.exit(20)
        focusSpace.activeWindow = launcher
        MinecraftSplit.keepMinecraftKeyboardFocus(focusSpace, [41, 46], [[42]])
        if (focusSpace.activeWindow !== launcher)
            return Qt.exit(21)
        focusSpace.activeWindow = signIn
        MinecraftSplit.keepMinecraftKeyboardFocus(focusSpace, [41], [[42, 46]])
        if (focusSpace.activeWindow !== signIn)
            return Qt.exit(22)
        duplicate.desktops = ["desktop"]
        focusSpace.activeWindow = players[1]
        MinecraftSplit.keepMinecraftKeyboardFocus(focusSpace, [41], [[42]])
        if (focusSpace.activeWindow !== players[1])
            return Qt.exit(23)
        const otherSurface = window(42, "Minecraft 26.3", "java")
        focusSpace.windowList = () => [players[0], players[1], otherSurface]
        MinecraftSplit.keepMinecraftKeyboardFocus(focusSpace, [41], [[42]])
        if (focusSpace.activeWindow !== players[1])
            return Qt.exit(30)
        focusSpace.windowList = () => [players[0], players[1]]
        MinecraftSplit.keepMinecraftKeyboardFocus(focusSpace, [41], [[42], [41, 42]])
        if (focusSpace.activeWindow !== players[1])
            return Qt.exit(31)
        MinecraftSplit.keepMinecraftKeyboardFocus(focusSpace, [41], [[42], [41]])
        if (focusSpace.activeWindow !== players[1])
            return Qt.exit(32)

        players[0].clientGeometry = Qt.rect(-1280, 24, 639, 777)
        players[1].clientGeometry = Qt.rect(-641, 24, 640, 777)
        duplicate.desktops = ["desktop"]
        const hud = {
            stackingOrder: [players[0], players[1], unrelated],
            activeWindow: players[1],
            currentDesktopForScreen: () => "desktop",
            clientArea: () => area
        }
        const anchors = () => MinecraftSplit.minecraftAvatarAnchors(hud, 4, [[41], [42]], 999, 40)
        const initial = anchors()
        if (initial.length !== 2 || initial[0][1] !== 8 || initial[1][1] !== 647
                || initial[1][3][0] !== -1280)
            return Qt.exit(10)
        unrelated.frameGeometry = Qt.rect(-1240, 26, 50, 50)
        if (anchors().length !== 1 || anchors()[0][0] !== 1)
            return Qt.exit(11)
        hud.activeWindow = unrelated
        if (anchors().length)
            return Qt.exit(12)
        hud.activeWindow = players[1]
        hud.stackingOrder = [players[0], players[1], duplicate]
        if (anchors().map(row => row[0]).join() !== "1")
            return Qt.exit(13)

        const fractionalOutput = Qt.rect(-853.5, 0, 853.333, 480)
        hud.clientArea = () => fractionalOutput
        hud.stackingOrder = [players[0], players[1]]
        players[0].clientGeometry = Qt.rect(-853.5, 0, 426.5, 480)
        players[1].clientGeometry = Qt.rect(-427, 0, 426.8, 480)
        if (JSON.stringify(anchors()) !== JSON.stringify([
                [0, 9, 8, [-854, 0, 853, 480]], [1, 435, 8, [-854, 0, 853, 480]]
            ]))
            return Qt.exit(33)

        // A seat change and a resize must preserve the anchor for each process.
        players[1].clientGeometry = Qt.rect(-301.75, 150.25, 301.25, 299.25)
        const reordered = MinecraftSplit.minecraftAvatarAnchors(hud, 4, [[42], [41]], 999, 40)
        if (JSON.stringify(reordered) !== JSON.stringify([
                [0, 561, 159, [-854, 0, 853, 480]], [1, 9, 8, [-854, 0, 853, 480]]
            ]))
            return Qt.exit(35)

        // mGBA: one process, one window per player, numbered in the title in English
        // or Brazilian Portuguese; another process's window never takes a seat.
        const second = window(77, "mGBA - SKY RACE -  Player 2 of 2 (59.7 fps) - 0.11", "mgba")
        const first = window(77, "mGBA - SKY RACE - Jogador 1 de 2 - 0.11", "mGBA")
        const stranger = window(78, "mGBA - SKY RACE -  Player 1 of 2 - 0.11", "mgba")
        const gba = {
            "windowList": () => [second, stranger, first],
            "clientArea": () => Qt.rect(0, 0, 1280, 800),
            "currentDesktopForScreen": () => "desktop",
            "currentActivity": "activity"
        }
        MinecraftSplit.tilesPlayers(gba, 4, [77], 2, "mgba")
        MinecraftSplit.tilesPlayers(gba, 4, [77], 2, "mgba")
        if (!checkGeometry(first, 0, 0, 640, 800) || !checkGeometry(second, 640, 0, 640, 800)
                || stranger.noBorder)
            return Qt.exit(36)
        // Titles that do not count the same players leave the windows alone.
        const third = window(77, "mGBA - SKY RACE -  Player 3 of 3 - 0.11", "mgba")
        gba.windowList = () => [first, second, third]
        MinecraftSplit.tilesPlayers(gba, 4, [77], 3, "mgba")
        if (third.noBorder)
            return Qt.exit(37)
        return Qt.exit(0)
    }
}
