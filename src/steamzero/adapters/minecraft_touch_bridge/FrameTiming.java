// SPDX-License-Identifier: GPL-3.0-or-later
package org.steamzero.minecraft;

import java.lang.reflect.Proxy;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

final class FrameTiming {
    private static final String HUD_API = "net.fabricmc.fabric.api.client.rendering.v1.hud.";
    private static final long MAX_INTERVAL = TimeUnit.SECONDS.toNanos(5);
    private final long[] intervals = new long[4096];
    private long previous;
    private int count;

    static void initialize(Path channel) {
        var frames = new FrameTiming();
        try {
            Class<?> identifier = Class.forName("net.minecraft.resources.Identifier");
            Class<?> element = Class.forName(HUD_API + "HudElement");
            Class<?> registry = Class.forName(HUD_API + "HudElementRegistry");
            Object id = identifier.getMethod("fromNamespaceAndPath", String.class, String.class)
                .invoke(null, "steamzero", "frame_timing");
            Object hook = Proxy.newProxyInstance(element.getClassLoader(), new Class<?>[]{ element },
                (proxy, method, args) -> switch (method.getName()) {
                    case "extractRenderState" -> {
                        frames.record(System.nanoTime());
                        yield null;
                    }
                    case "hashCode" -> System.identityHashCode(proxy);
                    case "equals" -> proxy == args[0];
                    case "toString" -> "SteamZero frame timing";
                    default -> null;
                });
            registry.getMethod("addLast", identifier, element).invoke(null, id, hook);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError unavailable) {
            return; // The profile can run without Fabric's rendering API.
        }
        var writer = new ScheduledThreadPoolExecutor(1, task -> {
            var thread = new Thread(task, "steamzero-frame-timing");
            thread.setDaemon(true);
            return thread;
        });
        writer.scheduleWithFixedDelay(() -> {
            if (!Files.isDirectory(channel, LinkOption.NOFOLLOW_LINKS)) {
                writer.shutdown();
                return;
            }
            String sample = frames.sample();
            if (sample != null) {
                TouchBridge.publish(channel, "frames", sample);
            }
        }, 2, 2, TimeUnit.SECONDS);
    }

    synchronized void record(long now) {
        long last = previous;
        previous = now;
        long interval = now - last;
        if (last != 0 && interval > 0 && interval <= MAX_INTERVAL && count < intervals.length) {
            intervals[count++] = interval;
        }
    }

    private synchronized long[] drain() {
        long[] values = Arrays.copyOf(intervals, count);
        count = 0;
        return values;
    }

    String sample() {
        long[] values = drain();
        if (values.length < 2) {
            return null;
        }
        Arrays.sort(values);
        long duration = 0;
        for (long value : values) {
            duration += value;
        }
        long p95 = values[(values.length * 95 + 99) / 100 - 1];
        return values.length + " " + duration + " " + p95 + "\n";
    }
}
