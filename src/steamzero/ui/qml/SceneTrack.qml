// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick

Item {
    id: track
    property string preferredSource: ""
    property string masterSource: ""
    property bool playbackEnabled: true
    property bool audioOnly: false
    property bool hideUntilReady: false
    property bool muted: true
    property var options: ({})
    property string failedSource: ""
    property bool armed: false
    property bool complete: false
    property bool decodeTimedOut: false
    property bool durationElapsed: false
    property bool selectionTriggered: false
    readonly property bool followsSelection: options.event === "highlightEnter"
    readonly property string clip: preferredSource !== "" && preferredSource !== failedSource
        ? preferredSource : masterSource
    readonly property bool softwareVideoUnavailable: hideUntilReady && GraphicsInfo.api === GraphicsInfo.Software
    readonly property int delayMs: Number(options.delayMs || 0)
    readonly property int durationMs: Number(options.durationMs || 0)
    readonly property bool ready: !!decoder.item && decoder.item.ready
    readonly property bool hasAudio: !!decoder.item && decoder.item.hasAudio
    readonly property bool audioOutputAvailable: !!decoder.item && decoder.item.audioOutputAvailable
    readonly property string playbackState: !playbackEnabled ? "idle"
        : clip === "" || softwareVideoUnavailable || decoder.status === Loader.Error ? "unavailable"
        : decodeTimedOut ? "failed"
        : durationElapsed ? "finished"
        : audioOnly && hasAudio && !audioOutputAvailable ? "unavailable"
        : decoder.item ? (decoder.item.finished ? "finished" : decoder.item.playbackState)
            : armed ? "loading" : "waiting"
    readonly property real position: decoder.item ? decoder.item.position : 0

    function schedule() {
        if (!complete) return
        delay.stop()
        armed = false
        decodeTimedOut = false
        durationElapsed = false
        if (!playbackEnabled || clip === "" || softwareVideoUnavailable
                || (followsSelection && !selectionTriggered)) return
        if (delayMs === 0) armed = true
        else delay.start()
    }

    function triggerSelection() {
        if (!followsSelection || !playbackEnabled) return
        selectionTriggered = true
        schedule()
    }

    function fallbackToMaster() {
        if (playbackState === "failed" && preferredSource !== "" && clip === preferredSource
                && masterSource !== "" && masterSource !== preferredSource)
            failedSource = preferredSource
    }

    onPreferredSourceChanged: failedSource = ""
    onPlaybackEnabledChanged: {
        if (!playbackEnabled) selectionTriggered = false
        schedule()
    }
    onFollowsSelectionChanged: {
        selectionTriggered = false
        schedule()
    }
    onClipChanged: schedule()
    onSoftwareVideoUnavailableChanged: schedule()
    onDelayMsChanged: schedule()
    onPlaybackStateChanged: if (playbackState === "failed") Qt.callLater(track.fallbackToMaster)
    Component.onCompleted: {
        complete = true
        schedule()
    }

    Timer {
        id: delay
        interval: track.delayMs
        onTriggered: track.armed = true
    }
    Timer {
        interval: 8000
        running: track.playbackState === "loading"
        onTriggered: track.decodeTimedOut = true
    }
    Timer {
        interval: track.durationMs
        running: track.durationMs > 0 && !!decoder.item && decoder.item.playing
        onTriggered: {
            track.durationElapsed = true
            track.armed = false
        }
    }

    // Keep the scene usable when the host lacks QtMultimedia.
    Loader {
        id: decoder
        anchors.fill: parent
        active: track.armed && track.playbackEnabled && !track.decodeTimedOut
        visible: !track.audioOnly && (!track.hideUntilReady || track.ready)
        source: "SceneMediaPlayer.qml"
        onLoaded: {
            item.muted = Qt.binding(() => track.muted)
            item.volume = Qt.binding(() => Number(track.options.volume || 0))
            item.loops = Qt.binding(() => track.options.loop === true ? -1 : 1)
            item.source = Qt.binding(() => track.clip)
        }
    }
}
