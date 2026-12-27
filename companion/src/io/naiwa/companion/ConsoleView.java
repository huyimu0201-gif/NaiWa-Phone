// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Single, scrollable control surface. Text can grow without truncating the task buttons. */
final class ConsoleView extends ScrollView {
    private static final int INK = 0xff113d3b, MUTED = 0xff456763, TEAL = 0xff00695c;
    private static final int MINT = 0xffe2f4ef, PAPER = 0xfff3f8f7, WHITE = 0xffffffff;
    private final LinearLayout page;
    private LinearLayout card;

    ConsoleView(Context context) {
        super(context);
        setFitsSystemWindows(true);
        setFillViewport(true);
        setBackgroundColor(PAPER);
        page = new LinearLayout(context);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(16), dp(12), dp(16), dp(30));
        addView(page);

        LinearLayout header = new LinearLayout(context);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPadding(dp(4), dp(4), dp(4), dp(6));
        ImageView mark = new ImageView(context);
        mark.setImageResource(R.mipmap.ic_launcher);
        header.addView(mark, dp(40), dp(40));
        TextView name = text("NaiWa Companion", 22, true);
        name.setPaddingRelative(dp(12), 0, 0, 0);
        header.addView(name);
        page.addView(header);
    }

    private int dp(int n) {
        return Math.round(getResources().getDisplayMetrics().density * n);
    }

    private GradientDrawable tile(int color, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    LinearLayout section(String title) {
        card = new LinearLayout(getContext());
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(tile(WHITE, 21));
        card.setPadding(dp(18), dp(12), dp(18), dp(16));
        LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        layout.topMargin = dp(12);
        page.addView(card, layout);
        if (title != null) {
            card.setTag(title);
            label(title, 18, true);
        }
        return card;
    }

    private TextView text(String title, int size, boolean heading) {
        TextView text = new TextView(getContext());
        text.setText(title);
        text.setTextSize(size);
        text.setTextColor(heading ? INK : MUTED);
        if (heading) {
            text.setTypeface(Typeface.DEFAULT_BOLD);
            text.setAccessibilityHeading(true);
        }
        text.setPadding(0, dp(4), 0, dp(4));
        return text;
    }

    TextView label(String title, int size, boolean heading) {
        TextView view = text(title, size, heading);
        card.addView(view);
        return view;
    }

    CheckBox control() {
        CheckBox view = new CheckBox(getContext());
        view.setText("允许已配对电脑本次读取界面、点击及输入");
        view.setTextColor(INK);
        view.setTextSize(14);
        view.setMinHeight(dp(48));
        view.setButtonTintList(ColorStateList.valueOf(TEAL));
        view.setFilterTouchesWhenObscured(true);
        view.setSaveEnabled(false);
        card.addView(view);
        return view;
    }

    Button button(String title) {
        Button button = new Button(getContext());
        button.setAllCaps(false);
        button.setText(title);
        button.setTextSize(15);
        button.setTypeface(Typeface.DEFAULT_BOLD);
        button.setStateListAnimator(null);
        button.setFilterTouchesWhenObscured(true);
        button.setMinHeight(dp(48));
        button.setPadding(dp(10), dp(9), dp(10), dp(9));
        LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        layout.topMargin = dp(7);
        card.addView(button, layout);
        style(button, MINT, TEAL);
        return button;
    }

    void projection(Button button, boolean running) {
        style(button, running ? 0xffa73842 : TEAL, WHITE);
        button.setTextSize(17);
        button.setMinHeight(dp(54));
    }

    private void style(Button button, int background, int foreground) {
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(0x24000000),
                tile(background, 14), null));
        button.setTextColor(new ColorStateList(new int[][]{
                {-android.R.attr.state_enabled}, {}}, new int[]{foreground == WHITE ? WHITE : MUTED, foreground}));
    }

    void reveal(View child) {
        post(() -> {
            if (!child.isShown()) return;
            smoothScrollTo(0, Math.max(0, child.getTop() - dp(8)));
            if (child.getTag() instanceof String) child.announceForAccessibility((String) child.getTag());
        });
    }
}
