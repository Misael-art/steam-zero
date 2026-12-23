// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: timelineDialog
    objectName: "sceneTimelineDialog"
    required property var tracks
    required property var repeatedEvents
    required property var controls
    required property int referenceWidth
    required property int referenceHeight
    readonly property real previewRatio: referenceWidth / referenceHeight
    property bool busy: false
    property bool reducedMotion: false
    property bool blurAvailable: false
    property int defaultBlur: 0
    property string errorMessage: ""
    property var preview: null
    property int selectedIndex: -1
    signal changed(string event, var frames, bool repeat)
    signal previewRequested()

    readonly property string eventName: eventChoice ? controls.events[eventChoice.currentIndex] || "enter" : "enter"
    readonly property var frames: Array.from(tracks[eventName] || [])
    readonly property var selectedFrame: frames[selectedIndex] || null
    readonly property int duration: frames.length ? frames[frames.length - 1].timeMs : 0
    readonly property bool repeats: repeatedEvents.includes(eventName)
    readonly property bool canRepeat: (controls.loopEvents || []).includes(eventName) && duration > 0
    readonly property int previewDuration: preview && preview.durations ? preview.durations[eventName] || 0 : 0
    readonly property bool duplicateTime: !!timeField && frames.some(function(frame, index) {
        return index !== selectedIndex && frame.timeMs === timeField.value
    })
    readonly property int nextFrameTime: !frames.length ? 0 : Math.round(playhead.value) > 0
        && !frames.some(function(frame) { return frame.timeMs === Math.round(playhead.value) })
        ? Math.round(playhead.value) : Math.min(controls.maxTimeMs, duration + 250)

    modal: true
    title: qsTr("Timeline da camada")
    padding: 14
    background: Rectangle {
        radius: 10
        color: timelineDialog.palette.window
        border.color: timelineDialog.palette.mid
    }
    header: Label {
        text: timelineDialog.title
        leftPadding: timelineDialog.padding
        topPadding: timelineDialog.padding
        bottomPadding: 6
        color: timelineDialog.palette.windowText
        font.pixelSize: 20
        font.bold: true
    }
    footer: DialogButtonBox {
        Button { text: qsTr("Fechar"); DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
        onRejected: timelineDialog.close()
    }
    onOpened: {
        selectedIndex = frames.length ? 0 : -1
        previewRequested()
    }
    onClosed: {
        playback.stop()
        preview = null
    }
    onEventNameChanged: {
        playback.stop()
        selectedIndex = frames.length ? 0 : -1
        if (playhead) playhead.value = 0
    }
    onSelectedFrameChanged: if (selectedFrame) loadFrame(selectedFrame)

    function loadFrame(frame) {
        timeField.value = frame.timeMs
        xField.value = Math.round(frame.offsetX * referenceWidth)
        yField.value = Math.round(frame.offsetY * referenceHeight)
        opacityField.value = Math.round(frame.opacity * 100)
        scaleField.value = Math.round(frame.scale * 100)
        blurOverride.checked = frame.blur !== undefined
        blurField.value = Math.round(frame.blur ?? defaultBlur)
        easingChoice.currentIndex = controls.easings.indexOf(frame.easing)
    }

    function addFrame() {
        playback.stop()
        const next = Array.from(frames)
        const frame = Object.assign({offsetX: 0, offsetY: 0, opacity: 1, scale: 1, easing: "linear"},
                                    selectedFrame || {}, {timeMs: nextFrameTime})
        next.push(frame)
        next.sort(function(a, b) { return a.timeMs - b.timeMs })
        selectedIndex = next.indexOf(frame)
        changed(eventName, next, repeats)
    }

    function applyFrame() {
        playback.stop()
        const next = Array.from(frames)
        const frame = {timeMs: timeField.value, offsetX: xField.value / referenceWidth,
            offsetY: yField.value / referenceHeight, opacity: opacityField.value / 100,
            scale: scaleField.value / 100, easing: controls.easings[easingChoice.currentIndex]}
        if (blurAvailable && blurOverride.checked)
            frame.blur = blurField.value
        next[selectedIndex] = frame
        next.sort(function(a, b) { return a.timeMs - b.timeMs })
        selectedIndex = next.indexOf(frame)
        changed(eventName, next, repeats)
    }

    function removeFrame() {
        playback.stop()
        const next = Array.from(frames)
        next.splice(selectedIndex, 1)
        selectedIndex = Math.min(selectedIndex, next.length - 1)
        changed(eventName, next, repeats && next.length >= 2)
    }

    function eventLabel(event) {
        if (event === "exit") return qsTr("Saída")
        if (event === "highlightEnter") return qsTr("Mudança de destaque")
        return qsTr("Entrada")
    }

    NumberAnimation {
        id: playback
        target: playhead
        property: "value"
        from: 0
        to: timelineDialog.previewDuration
        duration: timelineDialog.previewDuration
        loops: timelineDialog.repeats ? Animation.Infinite : 1
    }

    contentItem: ColumnLayout {
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            ComboBox {
                id: eventChoice
                objectName: "sceneTimelineEvent"
                model: timelineDialog.controls.events.map(timelineDialog.eventLabel)
                Accessible.name: qsTr("Evento da timeline")
                enabled: !timelineDialog.busy
            }
            CheckBox {
                objectName: "sceneTimelineRepeat"
                text: qsTr("Repetir")
                checked: timelineDialog.repeats
                enabled: timelineDialog.canRepeat && !timelineDialog.busy
                visible: (timelineDialog.controls.loopEvents || []).includes(timelineDialog.eventName)
                Accessible.description: qsTr("Repete enquanto a cena ou o destaque estiver ativo.")
                onToggled: {
                    playback.stop()
                    timelineDialog.changed(timelineDialog.eventName, timelineDialog.frames, checked)
                }
            }
            Label {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                text: !timelineDialog.preview ? qsTr("Preparando prévia…")
                    : timelineDialog.preview.draft ? qsTr("Prévia do rascunho") : qsTr("Prévia da cena salva")
            }
        }
        Rectangle {
            id: previewFrame
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 130
            color: timelineDialog.palette.base
            border.color: timelineDialog.palette.mid
            clip: true
            SceneEsdeView {
                objectName: "sceneTimelineRenderer"
                anchors.centerIn: parent
                width: Math.min(previewFrame.width, previewFrame.height * timelineDialog.previewRatio)
                height: width / timelineDialog.previewRatio
                viewData: timelineDialog.preview ? timelineDialog.preview.view : null
                motionPreviewEvent: timelineDialog.eventName
                motionPreviewTime: Math.round(playhead.value)
                mediaPlaybackEnabled: false
                reducedMotion: timelineDialog.reducedMotion
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Button {
                objectName: "sceneTimelinePlay"
                text: playback.running ? qsTr("Parar") : qsTr("Reproduzir")
                enabled: timelineDialog.previewDuration > 0 && !timelineDialog.reducedMotion
                onClicked: {
                    if (playback.running) playback.stop()
                    else playback.restart()
                }
            }
            Slider {
                id: playhead
                objectName: "sceneTimelinePlayhead"
                Layout.fillWidth: true
                to: timelineDialog.controls.maxTimeMs
                stepSize: 1
                Accessible.name: qsTr("Posição no tempo")
                onPressedChanged: if (pressed) playback.stop()
            }
            Label { text: qsTr("%1 ms").arg(Math.round(playhead.value)) }
        }
        Label {
            visible: timelineDialog.reducedMotion
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: qsTr("Movimento reduzido ativo. A prévia mostra o quadro final.")
        }
        ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: 52
            contentHeight: availableHeight
            ScrollBar.vertical.policy: ScrollBar.AlwaysOff
            clip: true
            Row {
                spacing: 6
                Repeater {
                    model: timelineDialog.frames
                    delegate: Button {
                        required property var modelData
                        required property int index
                        objectName: "sceneTimelineFrame-" + modelData.timeMs
                        text: qsTr("%1 ms").arg(modelData.timeMs)
                        highlighted: index === timelineDialog.selectedIndex
                        onClicked: {
                            playback.stop()
                            timelineDialog.selectedIndex = index
                            playhead.value = modelData.timeMs
                        }
                    }
                }
                Button {
                    objectName: "sceneTimelineAdd"
                    text: qsTr("Adicionar quadro")
                    enabled: !timelineDialog.busy && timelineDialog.frames.length < timelineDialog.controls.maxKeyframes
                        && !timelineDialog.frames.some(function(frame) { return frame.timeMs === timelineDialog.nextFrameTime })
                    onClicked: timelineDialog.addFrame()
                }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: 3
            visible: timelineDialog.selectedFrame !== null

            Label { text: qsTr("Tempo (ms)") }
            Label { text: qsTr("Deslocamento X (px)") }
            Label { text: qsTr("Deslocamento Y (px)") }
            SpinBox {
                id: timeField
                objectName: "sceneTimelineTime"
                Layout.fillWidth: true
                editable: true
                from: timelineDialog.selectedIndex === 0 ? 0 : 1
                to: timelineDialog.selectedIndex === 0 ? 0 : timelineDialog.controls.maxTimeMs
                Accessible.name: qsTr("Tempo em milissegundos")
            }
            SpinBox {
                id: xField
                objectName: "sceneTimelineX"
                Layout.fillWidth: true
                editable: true
                from: -timelineDialog.referenceWidth
                to: timelineDialog.referenceWidth
                Accessible.name: qsTr("Deslocamento horizontal em pixels")
            }
            SpinBox {
                id: yField
                Layout.fillWidth: true
                editable: true
                from: -timelineDialog.referenceHeight
                to: timelineDialog.referenceHeight
                Accessible.name: qsTr("Deslocamento vertical em pixels")
            }
            Label { text: qsTr("Opacidade (%)") }
            Label { text: qsTr("Escala (%)") }
            Label { text: qsTr("Curva até este quadro") }
            SpinBox {
                id: opacityField
                objectName: "sceneTimelineOpacity"
                Layout.fillWidth: true
                editable: true
                to: 100
                Accessible.name: qsTr("Opacidade em porcentagem")
            }
            SpinBox {
                id: scaleField
                Layout.fillWidth: true
                editable: true
                from: 50; to: 200
                Accessible.name: qsTr("Escala em porcentagem")
            }
            ComboBox {
                id: easingChoice
                Layout.fillWidth: true
                enabled: timelineDialog.selectedIndex > 0
                model: [qsTr("Linear"), qsTr("Acelerar"), qsTr("Desacelerar"), qsTr("Suave")]
                Accessible.name: qsTr("Curva de movimento")
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: timelineDialog.blurAvailable && timelineDialog.selectedFrame !== null
            CheckBox {
                id: blurOverride
                objectName: "sceneTimelineUseBlur"
                text: qsTr("Definir desfoque neste quadro")
            }
            SpinBox {
                id: blurField
                objectName: "sceneTimelineBlur"
                editable: true
                enabled: blurOverride.checked
                to: 64
                Accessible.name: qsTr("Raio do desfoque em pixels")
            }
            Label { text: qsTr("px") }
            Item { Layout.fillWidth: true }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: timelineDialog.selectedFrame !== null
            Button {
                text: qsTr("Remover quadro")
                enabled: !timelineDialog.busy && (timelineDialog.selectedIndex > 0 || timelineDialog.frames.length === 1)
                onClicked: timelineDialog.removeFrame()
            }
            Item { Layout.fillWidth: true }
            Button {
                objectName: "sceneTimelineApply"
                text: qsTr("Aplicar quadro")
                highlighted: true
                enabled: !timelineDialog.busy && !timelineDialog.duplicateTime
                onClicked: timelineDialog.applyFrame()
            }
        }
        Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            visible: timelineDialog.duplicateTime || timelineDialog.errorMessage !== ""
            color: timelineDialog.palette.brightText
            text: timelineDialog.duplicateTime ? qsTr("Já existe um quadro nesse tempo.") : timelineDialog.errorMessage
        }
    }
}
