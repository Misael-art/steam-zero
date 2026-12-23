// SPDX-License-Identifier: GPL-3.0-or-later
package org.steamzero.minecraft.mixins;

import org.steamzero.minecraft.DesktopInput;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Pseudo;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

// Hook the raw platform callbacks. Mods that send controller actions through
// Minecraft's handlers do not pass through this filter.
@Mixin(targets = "net.minecraft.client.KeyboardHandler", remap = false)
abstract class GlfwKeyboardGate {
    @Inject(method = {"lambda$setup$0(JIIII)V", "lambda$setup$2(JI)V", "lambda$setup$4(JIJIJII)V"},
        at = @At("HEAD"), cancellable = true, require = 0)
    private void steamzeroFilter(CallbackInfo callback) {
        if (DesktopInput.blocked()) {
            callback.cancel();
        }
    }
}

@Mixin(targets = "net.minecraft.client.MouseHandler", remap = false)
abstract class GlfwMouseGate {
    @Inject(method = {"lambda$setup$0(JDD)V", "lambda$setup$2(JIII)V", "lambda$setup$4(JDD)V"},
        at = @At("HEAD"), cancellable = true, require = 0)
    private void steamzeroFilter(CallbackInfo callback) {
        if (DesktopInput.blocked()) {
            callback.cancel();
        }
    }
}

@Pseudo
@Mixin(targets = "com.mojang.blaze3d.platform.SDLEventHandler", remap = false)
abstract class SdlDesktopGate {
    @Inject(method = {"handleKeyEvent", "handleTextInputEvent", "handleTextEditingEvent",
        "handleMouseMotionEvent", "handleMouseButtonEvent", "handleMouseWheelEvent"},
        at = @At("HEAD"), cancellable = true, require = 6)
    private void steamzeroFilter(CallbackInfo callback) {
        if (DesktopInput.blocked()) {
            callback.cancel();
        }
    }
}

@Mixin(targets = "com.mojang.blaze3d.platform.InputConstants", remap = false)
abstract class PolledKeyGate {
    @Inject(method = "isKeyDown", at = @At("HEAD"), cancellable = true, require = 1)
    private static void steamzeroFilter(CallbackInfoReturnable<Boolean> callback) {
        if (DesktopInput.blocked()) {
            callback.setReturnValue(false);
        }
    }
}
