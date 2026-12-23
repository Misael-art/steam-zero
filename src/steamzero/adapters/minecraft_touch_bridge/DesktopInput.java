// SPDX-License-Identifier: GPL-3.0-or-later
package org.steamzero.minecraft;

import java.lang.reflect.Field;

public final class DesktopInput {
    private static volatile boolean blocked =
        "block".equals(System.getenv("STEAMZERO_DESKTOP_INPUT_INITIAL"));

    public static boolean blocked() {
        return blocked;
    }

    static boolean allow(boolean allowed) {
        boolean nextBlocked = !allowed;
        if (blocked == nextBlocked) {
            return true;
        }
        try {
            Class<?> minecraft = Class.forName("net.minecraft.client.Minecraft");
            Object client = minecraft.getMethod("getInstance").invoke(null);
            Object mouse = minecraft.getField("mouseHandler").get(client);
            resetHeldInput(mouse, () -> Class.forName("net.minecraft.client.KeyMapping")
                .getMethod("releaseAll").invoke(null));
            blocked = nextBlocked;
            return true;
        } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
            return false;
        }
    }

    @FunctionalInterface
    interface ReleaseKeys {
        void run() throws ReflectiveOperationException;
    }

    static void resetHeldInput(Object mouse, ReleaseKeys keys) throws ReflectiveOperationException {
        Class<?> type = mouse.getClass();
        Field[] buttons = {
            type.getDeclaredField("isLeftPressed"), type.getDeclaredField("isMiddlePressed"),
            type.getDeclaredField("isRightPressed"),
        };
        Field[] deltas = { type.getDeclaredField("accumulatedDX"), type.getDeclaredField("accumulatedDY") };
        Field active = type.getDeclaredField("activeButton");
        for (Field field : buttons) {
            field.setAccessible(true);
        }
        for (Field field : deltas) {
            field.setAccessible(true);
        }
        active.setAccessible(true);

        keys.run();
        for (Field field : buttons) {
            field.setBoolean(mouse, false);
        }
        for (Field field : deltas) {
            field.setDouble(mouse, 0);
        }
        active.set(mouse, null);
        type.getMethod("setIgnoreFirstMove").invoke(mouse);
    }
}
