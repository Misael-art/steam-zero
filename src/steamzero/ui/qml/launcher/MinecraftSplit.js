// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 SteamZero contributors

function gameWindow(window, allowedPids) {
    const app = (String(window.resourceClass) + " " + String(window.resourceName)).toLowerCase()
    return allowedPids.indexOf(Number(window.pid)) >= 0
        && window.normalWindow && !window.minimized && !window.hiddenByShowDesktop
        && /(?:^|[.\s_-])(?:java|minecraft|glfw|lwjgl|mcpelauncher-client)(?:$|[.\s_-])/.test(app)
        && /^Minecraft(?:\*|\s|$)/.test(String(window.caption))
}

function slotBounds(area, count, slot) {
    let grid
    if (count === 2) {
        grid = [[0, 0, 1, 2], [1, 0, 1, 2]]
    } else if (count === 3) {
        grid = [[0, 0, 1, 2], [1, 0, 1, 1], [1, 1, 1, 1]]
    } else {
        grid = [[0, 0, 1, 1], [1, 0, 1, 1], [0, 1, 1, 1], [1, 1, 1, 1]]
    }
    let [column, row, columns, rows] = grid[slot]
    if (area.height > area.width)
        [column, row, columns, rows] = [row, column, rows, columns]
    const left = Math.floor(area.width * column / 2)
    const top = Math.floor(area.height * row / 2)
    return {
        "x": area.x + left,
        "y": area.y + top,
        "width": Math.floor(area.width * (column + columns) / 2) - left,
        "height": Math.floor(area.height * (row + rows) / 2) - top
    }
}

// A window of another owned game: its process tree and application class.
function ownedWindow(window, allowedPids, appPattern) {
    const app = (String(window.resourceClass) + " " + String(window.resourceName)).toLowerCase()
    return allowedPids.indexOf(Number(window.pid)) >= 0
        && window.normalWindow && !window.minimized && !window.hiddenByShowDesktop
        && new RegExp(appPattern).test(app)
}

function tilesOwned(workspace, areaType, panes, expandSingle, appPattern) {
    tilesWindows(workspace, areaType, panes, expandSingle,
        (window, pids) => ownedWindow(window, pids, appPattern))
}

function tilesMinecraft(workspace, areaType, panes, expandSingle) {
    tilesWindows(workspace, areaType, panes, expandSingle, gameWindow)
}

// Windows of one process that number their players in the title, as mGBA does:
// "Player 2 of 3" (English) or "Jogador 2 de 3" (Brazilian Portuguese).
function playerInCaption(window, count) {
    const found = /(?:Player|Jogador) (\d+) (?:of|de) (\d+)/.exec(String(window.caption))
    return found && Number(found[2]) === count ? Number(found[1]) : 0
}

function tilesPlayers(workspace, areaType, pids, count, appPattern) {
    const windows = workspace.windowList().filter(window => visibleOnMinecraftDesktop(workspace, window)
        && ownedWindow(window, pids, appPattern))
    const claimed = []
    for (let player = 1; player <= count; ++player) {
        const candidates = windows.filter(window => playerInCaption(window, count) === player)
        if (candidates.length !== 1)
            return
        claimed.push(candidates[0])
    }
    placeWindows(workspace, areaType, claimed, false)
}

function tilesWindows(workspace, areaType, panes, expandSingle, matches) {
    const windows = workspace.windowList().filter(window => visibleOnMinecraftDesktop(workspace, window))
    const claimed = []
    for (const pids of panes) {
        const candidates = windows.filter(window => matches(window, pids))
        if (candidates.length !== 1 || claimed.includes(candidates[0]))
            return
        claimed.push(candidates[0])
    }
    placeWindows(workspace, areaType, claimed, expandSingle)
}

function placeWindows(workspace, areaType, claimed, expandSingle) {
    const count = claimed.length
    if (count === 0)
        return
    const anchor = claimed[0]
    if (count === 1) {
        if (expandSingle && !anchor.fullScreen)
            anchor.fullScreen = true
        return
    }
    const area = workspace.clientArea(areaType, anchor)
    if (!area || area.width < 2 || area.height < 2)
        return
    const restoring = claimed.filter(window => window.fullScreen || !window.noBorder)
    if (restoring.length) {
        // KWin applies decoration and fullscreen changes asynchronously.
        // Reconcile geometry after the clients have acknowledged that configure.
        for (const window of restoring) {
            window.fullScreen = false
            window.noBorder = true
            window.setMaximize(false, false)
        }
        return
    }
    for (let index = 0; index < count; ++index) {
        const window = claimed[index]
        const desired = slotBounds(area, count, index)
        const geometry = window.frameGeometry
        if (geometry.x !== desired.x || geometry.y !== desired.y
                || geometry.width !== desired.width || geometry.height !== desired.height) {
            window.setMaximize(false, false)
            window.frameGeometry = desired
        }
    }
}

function focusMinecraft(workspace, panes) {
    const stack = workspace.stackingOrder.filter(window => visibleOnMinecraftDesktop(workspace, window))
    const candidates = panes.map(pids => stack.filter(window => gameWindow(window, pids)))
    for (let index = stack.length - 1; index >= 0; --index) {
        const window = stack[index]
        const matchingPanes = candidates.filter(matches => matches.includes(window))
        if (matchingPanes.length === 1 && matchingPanes[0].length === 1) {
            workspace.activeWindow = window
            return
        }
    }
}

function keepMinecraftKeyboardFocus(workspace, keyboardPids, gamepadPanes) {
    const active = workspace.activeWindow
    if (!active || !visibleOnMinecraftDesktop(workspace, active))
        return
    const activePanes = gamepadPanes.filter(pids => gameWindow(active, pids))
    if (activePanes.length !== 1)
        return
    const windows = workspace.windowList().filter(window => visibleOnMinecraftDesktop(workspace, window))
    const gamepadWindows = windows.filter(window => gameWindow(window, activePanes[0]))
    if (gamepadWindows.length !== 1 || gamepadWindows[0] !== active)
        return
    const candidates = windows.filter(window => gameWindow(window, keyboardPids))
    if (candidates.length === 1 && !gamepadPanes.some(pids => gameWindow(candidates[0], pids)))
        workspace.activeWindow = candidates[0]
}

function focusLauncher(workspace, pids) {
    const windows = workspace.windowList().filter(window => window.normalWindow
        && String(window.caption) === "SteamZero" && pids.indexOf(Number(window.pid)) >= 0)
    if (windows.length === 1) {
        windows[0].minimized = false
        workspace.activeWindow = windows[0]
    }
}

function visibleOnMinecraftDesktop(workspace, window) {
    if (window.deleted || window.hidden || window.minimized || window.hiddenByShowDesktop || !window.output)
        return false
    const desktop = workspace.currentDesktopForScreen(window.output)
    return (window.onAllDesktops || window.desktops.length === 0 || window.desktops.includes(desktop))
        && (window.activities.length === 0 || window.activities.includes(workspace.currentActivity))
}

function waylandOutputOrigin(value) {
    return value < 0 ? -Math.round(-value) : Math.round(value)
}

function minecraftAvatarAnchors(workspace, areaType, panes, overlayPid, badgeSize) {
    const stack = workspace.stackingOrder
    const players = panes.map(pids => {
        const matches = stack.filter(window => gameWindow(window, pids)
            && visibleOnMinecraftDesktop(workspace, window))
        return matches.length === 1 ? matches[0] : null
    })
    if (!workspace.activeWindow || !players.includes(workspace.activeWindow))
        return []

    const positions = []
    for (let slot = 0; slot < players.length; ++slot) {
        const window = players[slot]
        if (!window || players.indexOf(window) !== players.lastIndexOf(window))
            continue
        const screen = workspace.clientArea(areaType, window)
        const pane = window.clientGeometry
        // Match xdg-output's rounded logical geometry used by GTK.
        const screenX = waylandOutputOrigin(screen.x)
        const screenY = waylandOutputOrigin(screen.y)
        const width = Math.round(screen.width)
        const height = Math.round(screen.height)
        const inset = 8
        const x = Math.ceil(Math.max(screen.x, screenX, pane.x)) + inset
        const y = Math.ceil(Math.max(screen.y, screenY, pane.y)) + inset
        if (x + badgeSize + inset > Math.min(screen.x + screen.width, screenX + width, pane.x + pane.width)
                || y + badgeSize + inset > Math.min(screen.y + screen.height, screenY + height, pane.y + pane.height))
            continue
        const covered = stack.slice(stack.indexOf(window) + 1).some(other => {
            if (Number(other.pid) === overlayPid || !visibleOnMinecraftDesktop(workspace, other))
                return false
            const frame = other.frameGeometry
            return frame.x < x + badgeSize && frame.x + frame.width > x
                && frame.y < y + badgeSize && frame.y + frame.height > y
        })
        if (!covered)
            positions.push([slot, x - screenX, y - screenY, [screenX, screenY, width, height]])
    }
    return positions
}

function watchMinecraftAvatars(workspace, areaType, panes, overlayPid, badgeSize, send) {
    const watched = new Set()
    let last = null
    function publish() {
        const current = JSON.stringify(minecraftAvatarAnchors(
            workspace, areaType, panes, overlayPid, badgeSize))
        if (current !== last) {
            last = current
            send(current)
        }
    }
    function watch(window) {
        if (Number(window.pid) === overlayPid || watched.has(window))
            return
        watched.add(window)
        for (const signal of ["clientGeometryChanged", "frameGeometryChanged", "captionChanged",
                "windowClassChanged", "minimizedChanged", "desktopsChanged", "activitiesChanged",
                "hiddenChanged", "hiddenByShowDesktopChanged", "outputChanged", "stackingOrderChanged"])
            if (window[signal]?.connect)
                window[signal].connect(publish)
    }
    workspace.windowList().forEach(watch)
    workspace.windowAdded.connect(window => {
        watch(window)
        publish()
    })
    workspace.windowRemoved.connect(window => {
        watched.delete(window)
        publish()
    })
    for (const signal of ["windowActivated", "currentDesktopChanged", "currentActivityChanged",
            "screensChanged", "virtualScreenGeometryChanged"])
        workspace[signal].connect(publish)
    publish()
}
