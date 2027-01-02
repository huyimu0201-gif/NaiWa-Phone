// SPDX-License-Identifier: Apache-2.0
package io.naiwa.access;

import android.graphics.Rect;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;

/** Both transports must distinguish a passive label from an unfocused control. */
public final class NodeActions {
    private NodeActions() {}

    public static boolean systemBar(AccessibilityWindowInfo window, Rect area, Rect screen) {
        return window.getType() == AccessibilityWindowInfo.TYPE_SYSTEM
                && !window.isFocused() && !window.isActive()
                && ((area.width() < screen.width() / 6 && area.height() == screen.height()
                && (area.left == 0 || area.right == screen.right))
                || (area.height() < screen.height() / 6 && area.width() == screen.width()
                && (area.top == 0 || area.bottom == screen.bottom)));
    }

    public static boolean interactive(AccessibilityNodeInfo node) {
        if (node.isCheckable() || node.isContextClickable() || node.isDismissable()) return true;
        // Screen-reader navigation is also advertised on ordinary static text.
        // Treat any other action, including app-defined actions, as interactive.
        for (AccessibilityNodeInfo.AccessibilityAction action : node.getActionList()) {
            int id = action.getId();
            if (id != AccessibilityNodeInfo.ACTION_ACCESSIBILITY_FOCUS
                    && id != AccessibilityNodeInfo.ACTION_CLEAR_ACCESSIBILITY_FOCUS
                    && id != AccessibilityNodeInfo.ACTION_NEXT_AT_MOVEMENT_GRANULARITY
                    && id != AccessibilityNodeInfo.ACTION_PREVIOUS_AT_MOVEMENT_GRANULARITY
                    && id != AccessibilityNodeInfo.AccessibilityAction.ACTION_SHOW_ON_SCREEN.getId()) {
                return true;
            }
        }
        return false;
    }
}
