// SPDX-License-Identifier: GPL-3.0-or-later
package org.steamzero.minecraft;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;

public final class TouchBridgeSmoke {
    public static final class ControllerSettings {
        public boolean outOfFocusInput;
        public boolean mixedInput;
    }

    public static final class MouseState {
        private boolean isLeftPressed = true;
        private boolean isMiddlePressed = true;
        private boolean isRightPressed = true;
        private double accumulatedDX = 8;
        private double accumulatedDY = -9;
        private Object activeButton = new Object();
        private boolean ignoreFirstMove;

        public void setIgnoreFirstMove() {
            ignoreFirstMove = true;
        }
    }

    public static void main(String[] args) throws Exception {
        Path directory = Path.of(args[0]);
        Path first = Files.createDirectory(directory.resolve("first"));
        Path second = Files.createDirectory(directory.resolve("second"));
        var jobs = new ArrayDeque<Runnable>();
        var modes = new ArrayList<Boolean>();
        var bridge = new TouchBridge(first, jobs::add, enable -> {
            modes.add(enable);
            return true;
        });
        String identity = "42".repeat(16);
        Files.writeString(second.resolve("command"), identity + " disable " + (System.currentTimeMillis() + 1500) + "\n");
        bridge.poll();
        require(jobs.isEmpty(), "Request from another profile");
        Files.writeString(first.resolve("command"), identity + " disable " + (System.currentTimeMillis() - 10) + "\n");
        bridge.poll();
        require(jobs.isEmpty(), "Expired request");
        Files.writeString(first.resolve("command"), identity + " disable " + (System.currentTimeMillis() + 1500) + "\n");
        bridge.poll();
        bridge.poll();
        require(modes.isEmpty() && jobs.size() == 1, "Client-thread queueing and deduplication");
        jobs.remove().run();
        require(modes.equals(List.of(false)), "Unexpected change");
        require(Files.readString(first.resolve("reply")).equals(identity + " ok\n"), "Missing acknowledgment");
        require(!Files.exists(second.resolve("reply")), "Acknowledgment outside the active profile");
        var settings = new ControllerSettings();
        TouchBridge.configureBackgroundGamepad(settings);
        require(settings.outOfFocusInput && !settings.mixedInput, "Only enable background controller input");
        var mouse = new MouseState();
        var keys = new ArrayList<Boolean>();
        DesktopInput.resetHeldInput(mouse, () -> keys.add(true));
        require(keys.equals(List.of(true)), "Clear held keyboard state during change");
        require(!mouse.isLeftPressed && !mouse.isMiddlePressed && !mouse.isRightPressed
            && mouse.accumulatedDX == 0 && mouse.accumulatedDY == 0
            && mouse.activeButton == null && mouse.ignoreFirstMove, "Clear held pointer state during change");
        var frames = new FrameTiming();
        long now = 1_000_000;
        frames.record(now);
        for (int frame = 0; frame < 19; frame++) {
            frames.record(now += 16_000_000);
        }
        frames.record(now + 70_000_000);
        require("20 374000000 16000000\n".equals(frames.sample()), "Frame interval summary");
        require(frames.sample() == null, "No previous samples in a new interval");
        require(TouchBridge.publish(second, "frames", "20 374000000 16000000\n"),
            "Write frame summary inside the selected profile");
        require(!Files.exists(first.resolve("frames")), "Frame summary leaked to another profile");
        System.out.println("Touch bridge smoke passed");
    }

    private static void require(boolean valid, String message) {
        if (!valid) {
            throw new AssertionError(message);
        }
    }
}
