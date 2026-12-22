// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtTest
import "../../../src/steamzero/ui/qml/launcher"
Item {
    id: harness
    width: 1280; height: 800
    Component { id: sceneComponent; LauncherMain {} }
    Component { id: shellComponent; LauncherShell {} }
    TestCase {
        name: "LauncherOwnerLoss"
        when: windowShown
        function capture(scene, config, name, rendered) {
            if (!config.capture) return
            verify(waitForPolish(scene.contentItem,3000))
            const frame=rendered || grabImage(scene.contentItem)
            verify(frame.width>0 && frame.height>0)
            frame.save(config.capture + "/" + name + ".png")
        }
        function waitForLostTerminal(scene) {
            let counts=null
            let pending=false
            tryVerify(function() {
                if (counts && counts.terminalDrops > 0) return true
                if (!pending) {
                    pending=true
                    scene._request("GET","/owner-control/count",null,function(status,text) {
                        pending=false
                        if(status===200) counts=JSON.parse(text)
                    })
                }
                return false
            },5000)
            compare(counts.launches,0)
            return counts
        }
        function test_owner_loss_recovery_is_explicit() {
            const request=new XMLHttpRequest()
            request.open("GET", Qt.resolvedUrl("owner-loss-config.json"), false)
            request.send()
            const config=JSON.parse(request.responseText)
            const scene=createTemporaryObject(sceneComponent,harness)
            scene.api=config.api; scene.token=config.token; scene._start()
            tryCompare(scene,"loadState","ready")
            const shell=scene._activeLauncherShell()
            if (config.mode === "closed-finish-lost" || config.mode === "closed-restart-lost") {
                if (config.mode === "closed-finish-lost") {
                    tryCompare(shell,"launchState","emulator-visible",5000)
                    capture(scene,config,"01-original-game-running")
                    scene._request("GET","/owner-control/finish",null,function(){})
                }
                const lostClose=waitForLostTerminal(scene)
                compare(lostClose.recoveries,0)
                verify(shell.launchState!=="failed" && shell.launchState!=="recovered")
                compare(shell.observedSessionId,config.identity)
                compare(shell.homeFocus,config.returnFocus)
                compare(shell.launchFocused(),false)
                capture(scene,config,config.mode === "closed-finish-lost"
                    ? "02-closed-get-lost" : "03-second-closed-get-lost")
                return
            }
            const normalReturn = config.mode === "closed-reopened"
            if (normalReturn) {
                tryCompare(shell,"launchState","recovered",5000)
                compare(shell.gamePage,null)
                compare(shell.homeFocus,config.returnFocus)
                compare(shell.sessionUncertain,false)
                compare(shell.observedSessionId,config.identity)
                compare(findChild(shell,"launchFailureOverlay").visible,false)
                tryVerify(function(){return !findChild(shell,"returnFadeLayer").visible},2000)
                capture(scene,config,"04-closed-return-restored")
            }
            if (config.mode === "restart-lost-terminal") {
                compare(shell.observedSessionId,config.identity)
                const repeated=waitForLostTerminal(scene)
                compare(repeated.recoveries,0)
                verify(shell.launchState!=="failed")
                compare(shell.homeFocus,config.returnFocus)
                capture(scene,config,"02-terminal-get-lost-again")
                return
            }
            if (config.mode === "observe") {
                tryCompare(shell,"launchState","emulator-visible",5000)
                compare(shell.sessionUncertain,false)
                compare(shell.requestSessionRecovery(),false)
                capture(scene,config,"01-game-survives-owner-loss")
                scene._request("GET","/owner-control/finish",null,function(){})
            }
            if (!normalReturn && config.mode !== "recover-reopened") {
                tryCompare(shell,"sessionUncertain",true,5000)
                tryCompare(shell,"sessionRecoveryAvailable",true,3000)
                compare(shell.launchFocused(),false)
            }
            let counts=null
            scene._request("GET","/owner-control/count",null,function(status,text){
                if(status===200)counts=JSON.parse(text)
            })
            tryVerify(function(){return counts!==null},2000)
            compare(counts.launches,0); compare(counts.recoveries,0)
            if (!normalReturn && config.mode !== "recover-reopened") {
                tryVerify(function(){return findChild(shell,"sessionRecoveryButton").activeFocus},2000)
                capture(scene,config,"02-explicit-recovery-available")
                if(config.mode === "observe") return
                keyClick(Qt.Key_Return)
                compare(shell.requestSessionRecovery(),false)
                if(config.mode === "lost-terminal") {
                    const lost=waitForLostTerminal(scene)
                    compare(lost.recoveries,1)
                    verify(shell.launchState!=="failed")
                    capture(scene,config,"01-terminal-get-lost")
                    return
                }
            }
            if (!normalReturn) {
                tryCompare(shell,"launchState","failed",6000)
                compare(shell.observedSessionId,config.identity)
                verify(shell.launchError.indexOf("E-SESSION-ORPHANED")>=0)
                compare(shell.sessionUncertain,false)
                tryVerify(function(){return findChild(shell,"launchFailureRetry").activeFocus},2000)
                capture(scene,config,"03-canonical-failure-without-estimate")
                keyClick(Qt.Key_Return)
                compare(shell.launchState,"recovered")
            }
            if (config.emptyCatalog) {
                const home=findChild(shell,"launcherHome")
                verify(home.activeFocus)
                compare(home.empty,true)
                compare(home.currentNode.action,"library.add")
                compare(counts.models,1)
                keyClick(Qt.Key_Up)
                compare(shell.homeFocus,"header:home")
                keyClick(Qt.Key_Down)
                compare(shell.homeFocus,"empty:action")
                const generation=scene.modelGeneration
                // The empty action opens the Central picker; returning rereads the catalog.
                keyClick(Qt.Key_Return)
                tryCompare(scene,"libraryRefreshOnReturn",true)
                scene.refreshLibrary()
                tryCompare(scene,"modelGeneration",generation+1)
                if (config.reloadError) {
                    tryCompare(scene,"loadState","error")
                    const retry=findChild(scene,"launcherRetry")
                    tryVerify(function(){return retry.visible && retry.activeFocus},2000)
                    verify(scene.failure.indexOf("503")>=0)
                    compare(shell.homeFocus,"empty:action")
                    compare(shell.gamePage,null)
                    compare(scene.model.returnContext.launchRequestId,config.identity)
                    capture(scene,config,"05-empty-reload-error")
                    keyClick(Qt.Key_Return)
                    tryCompare(scene,"modelGeneration",generation+2)
                }
                tryCompare(scene,"loadState","ready")
                compare(shell.homeFocus,"empty:action")
                compare(shell.gamePage,null)
                compare(shell.launchState,"recovered")
                compare(shell.observedSessionId,config.identity)
                compare(shell.sessionUncertain,false)
                compare(scene.model.returnContext.launchRequestId,config.identity)
                compare(scene.model.launchRecovery.sessionId,config.identity)
                let reloaded=null
                scene._request("GET","/owner-control/count",null,function(status,text){
                    if(status===200)reloaded=JSON.parse(text)
                })
                tryVerify(function(){return reloaded!==null},2000)
                compare(reloaded.models,config.reloadError ? 3 : 2)
                compare(reloaded.launches,0)
                compare(reloaded.recoveries,config.mode === "recover" ? 1 : 0)
                verify(home.activeFocus)
                keyClick(Qt.Key_Up)
                compare(shell.homeFocus,"header:home")
                keyClick(Qt.Key_Down)
                compare(shell.homeFocus,"empty:action")
                tryVerify(function(){return !findChild(shell,"returnFadeLayer").visible},2000)
                const action=findChild(home,"launcherEmptyAction")
                verify(action.visible && action.width>0 && action.height>0)
                const sample=action.mapToItem(scene.contentItem,20,20)
                let rendered=null
                tryVerify(function() {
                    rendered=grabImage(scene.contentItem)
                    const x=Math.round(sample.x), y=Math.round(sample.y)
                    return rendered.red(x,y)+rendered.green(x,y)+rendered.blue(x,y)>0
                },3000,"empty action was not rendered after reload")
                capture(scene,config,config.reloadError
                    ? "06-empty-reload-recovered" : "05-empty-reload-navigable",rendered)
                return
            }
            keyClick(Qt.Key_Return)
            tryVerify(function(){return shell.gamePage!==null},3000)
            compare(shell.gamePage.gameId,config.nextGame)
            const play=findChild(shell,"gameAction")
            tryVerify(function(){return play!==null && play.modelData.enabled===true},3000)
            keyClick(Qt.Key_Return)
            tryCompare(shell,"launchState","emulator-visible",6000)
            compare(shell.launchFocused(),false)
            capture(scene,config,normalReturn ? "05-explicit-next-running" : "04-explicit-retry-running")
            scene._request("GET","/owner-control/finish",null,function(){})
            tryCompare(shell,"launchState","recovered",5000)
            compare(shell.gamePage,null)
            compare(shell.homeFocus,config.nextFocus)
            tryVerify(function(){return !findChild(shell,"returnFadeLayer").visible},2000)
            capture(scene,config,normalReturn ? "06-next-canonical-return" : "05-canonical-return")
        }
        function test_transient_uncertainty_still_accepts_canonical_close() {
            const shell=createTemporaryObject(shellComponent,harness,{
                focusMap:{initial:"",nodes:{}},sections:[],
                launchState:"emulator-visible",sessionGameId:"probe",observedSessionId:"exact"})
            verify(shell!==null)
            verify(shell.observeSession({gameId:"probe",sessionId:"exact",state:"unknown",recovery:{available:false}}))
            compare(shell.sessionUncertain,true)
            verify(shell.observeSession({gameId:"probe",sessionId:"exact",state:"closed"}))
            compare(shell.launchState,"recovered")
            compare(shell.sessionUncertain,false)
        }
    }
}
