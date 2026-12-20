// SPDX-License-Identifier: GPL-3.0-or-later
package org.steamzero.minecraft;

import java.io.IOException;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.Arrays;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Consumer;
import java.util.function.Predicate;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public final class TouchBridge {
    private static final String PACKAGE = "top.fifthlight.touchcontroller.common.config.";
    private static final Pattern COMMAND = Pattern.compile("([0-9a-f]{32}) (enable|disable) ([0-9]{13})\n");
    private final Path channel;
    private final String prefix;
    private final Consumer<Runnable> clientThread;
    private final Predicate<Boolean> changeTouch;
    private volatile String lastCommand = "";

    TouchBridge(Path channel, Consumer<Runnable> clientThread, Predicate<Boolean> changeTouch) {
        this(channel, "", clientThread, changeTouch);
    }

    private TouchBridge(Path channel, String prefix, Consumer<Runnable> clientThread, Predicate<Boolean> changeTouch) {
        this.channel = channel;
        this.prefix = prefix;
        this.clientThread = clientThread;
        this.changeTouch = changeTouch;
    }

    public static void initialize() {
        if ("1".equals(System.getenv("STEAMZERO_GAMEPAD_BACKGROUND"))) {
            enableBackgroundGamepad();
        }
        Path frameChannel = channelFromEnvironment("STEAMZERO_FRAME_CHANNEL");
        if (frameChannel != null) {
            FrameTiming.initialize(frameChannel);
        }
        Path desktopChannel = channelFromEnvironment("STEAMZERO_DESKTOP_INPUT_CHANNEL");
        if (desktopChannel != null) {
            start(desktopChannel, "desktop-", !DesktopInput.blocked(), DesktopInput::allow);
        }
        Path channel = channelFromEnvironment("STEAMZERO_TOUCH_CHANNEL");
        if (channel != null) {
            start(channel, "", "enable".equals(System.getenv("STEAMZERO_TOUCH_INITIAL")), new TouchStatus());
        }
    }

    private static void start(Path channel, String prefix, boolean initiallyEnabled, Predicate<Boolean> switchMode) {
        var bridge = new TouchBridge(channel, prefix, TouchBridge::onClientThread, switchMode);
        var queued = new AtomicBoolean();
        var ready = new AtomicBoolean();
        var poller = new ScheduledThreadPoolExecutor(1, task -> {
            var thread = new Thread(task, "steamzero-touch-controls");
            thread.setDaemon(true);
            return thread;
        });
        poller.scheduleWithFixedDelay(() -> {
            if (ready.get()) {
                bridge.poll();
            } else if (queued.compareAndSet(false, true)) {
                try {
                    onClientThread(() -> {
                        if (switchMode.test(initiallyEnabled) && publish(channel, prefix + "ready", "ready\n")) {
                            ready.set(true);
                        } else {
                            poller.shutdown();
                        }
                    });
                } catch (IllegalStateException notReady) {
                    queued.set(false);
                }
            }
        }, 0, 80, TimeUnit.MILLISECONDS);
    }

    private static Path channelFromEnvironment(String name) {
        String value = System.getenv(name);
        if (value == null || value.isBlank()) {
            return null;
        }
        Path path = Path.of(value);
        return path.isAbsolute() && Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS) ? path : null;
    }

    private static void enableBackgroundGamepad() {
        var poller = new ScheduledThreadPoolExecutor(1, task -> {
            var thread = new Thread(task, "steamzero-background-gamepad");
            thread.setDaemon(true);
            return thread;
        });
        var queued = new AtomicBoolean();
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(45);
        poller.scheduleWithFixedDelay(() -> {
            if (System.nanoTime() >= deadline) {
                poller.shutdown();
            } else if (queued.compareAndSet(false, true)) {
                try {
                    onClientThread(() -> {
                        try {
                            Class<?> type = Class.forName("dev.isxander.controlify.Controlify");
                            Object controller = type.getMethod("instance").invoke(null);
                            Object config = type.getMethod("config").invoke(controller);
                            Object settings = config.getClass().getMethod("getSettings").invoke(config);
                            if (settings == null) {
                                return;
                            }
                            Object global = settings.getClass().getMethod("globalSettings").invoke(settings);
                            configureBackgroundGamepad(global);
                            poller.shutdown();
                        } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
                            poller.shutdown();
                        } finally {
                            queued.set(false);
                        }
                    });
                } catch (IllegalStateException notReady) {
                    queued.set(false);
                }
            }
        }, 250, 250, TimeUnit.MILLISECONDS);
    }

    static void configureBackgroundGamepad(Object globalSettings) throws ReflectiveOperationException {
        globalSettings.getClass().getField("outOfFocusInput").setBoolean(globalSettings, true);
    }

    void poll() {
        Path request = channel.resolve(prefix + "command");
        try {
            var attributes = Files.readAttributes(request, java.nio.file.attribute.BasicFileAttributes.class,
                LinkOption.NOFOLLOW_LINKS);
            if (!attributes.isRegularFile() || attributes.size() > 64) {
                return;
            }
            try (var input = Files.newInputStream(request, LinkOption.NOFOLLOW_LINKS)) {
                String command = new String(input.readNBytes(65), StandardCharsets.US_ASCII);
                Matcher fields = COMMAND.matcher(command);
                if (!fields.matches() || fields.group(1).equals(lastCommand)) {
                    return;
                }
                String identity = fields.group(1);
                long expires = Long.parseLong(fields.group(3));
                if (expired(expires)) {
                    return;
                }
                boolean enable = fields.group(2).equals("enable");
                lastCommand = identity;
                clientThread.accept(() -> apply(identity, enable, expires));
            }
        } catch (IOException | IllegalStateException ignored) {
            // The client may still be starting, or SteamZero has closed the channel.
        }
    }

    private static boolean expired(long expires) {
        long now = System.currentTimeMillis();
        return expires < now || expires > now + 2000;
    }

    private void apply(String identity, boolean enable, long expires) {
        if (!identity.equals(lastCommand) || expired(expires)) {
            return;
        }
        boolean accepted = changeTouch.test(enable);
        publish(channel, prefix + "reply", identity + (accepted ? " ok\n" : " failed\n"));
    }

    static boolean publish(Path channel, String name, String result) {
        try {
            Path temporary = Files.createTempFile(channel, ".response-", ".tmp");
            try {
                Files.writeString(temporary, result);
                Files.move(temporary, channel.resolve(name), StandardCopyOption.ATOMIC_MOVE,
                    StandardCopyOption.REPLACE_EXISTING);
                return true;
            } finally {
                Files.deleteIfExists(temporary);
            }
        } catch (IOException ignored) {
            // The client can keep playing if the launcher is no longer present.
            return false;
        }
    }

    private static void onClientThread(Runnable action) {
        try {
            Class<?> minecraft = Class.forName("net.minecraft.client.Minecraft");
            Object client = minecraft.getMethod("getInstance").invoke(null);
            if (client == null) {
                throw new IllegalStateException("Minecraft is starting");
            }
            minecraft.getMethod("execute", Runnable.class).invoke(client, action);
        } catch (ReflectiveOperationException | LinkageError error) {
            throw new IllegalStateException(error);
        }
    }

    private static final class TouchStatus implements Predicate<Boolean> {
        private String enabledStatus = "ENABLED";

        @Override
        public boolean test(Boolean enabled) {
            try {
                Class<?> holder = Class.forName(PACKAGE + "holder.GlobalConfigHolder");
                Class<?> function = Class.forName("kotlin.jvm.functions.Function1");
                Class<?> config = Class.forName(PACKAGE + "GlobalConfig");
                Class<?> statusConfig = Class.forName(PACKAGE + "data.StatusConfig");
                Class<?> status = Class.forName(PACKAGE + "data.StatusConfig$Status");
                Method copy = Arrays.stream(config.getMethods())
                    .filter(method -> method.getName().equals("copy$default") && method.getParameterCount() == 12)
                    .findFirst().orElseThrow(NoSuchMethodException::new);
                Object editor = Proxy.newProxyInstance(function.getClassLoader(), new Class<?>[]{ function },
                    (proxy, method, args) -> {
                        Object current = args[0];
                        Object currentStatus = statusConfig.getMethod("getStatus")
                            .invoke(config.getMethod("getStatus").invoke(current));
                        String name = ((Enum<?>) currentStatus).name();
                        if (!name.equals("DISABLED")) {
                            enabledStatus = name;
                        }
                        String selected = enabled ? enabledStatus : "DISABLED";
                        if (selected.equals(name)) {
                            return current;
                        }
                        Object next = statusConfig.getConstructor(status).newInstance(status.getField(selected).get(null));
                        // Kotlin's default-argument mask copies all fields except field 0 (status).
                        return copy.invoke(null, current, next, null, null, null, null, null, null, null, null,
                            0b111111110, null);
                    });
                holder.getMethod("updateConfig", function).invoke(holder.getField("INSTANCE").get(null), editor);
                return true;
            } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
                return false;
            }
        }
    }
}
