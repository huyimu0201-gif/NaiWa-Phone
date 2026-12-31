// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.animation.ValueAnimator;
import android.content.Context;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.Insets;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.LayerDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Build;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.TextUtils;
import android.text.style.TypefaceSpan;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.animation.PathInterpolator;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Single, scrollable control surface. Text can grow without truncating the task buttons. */
final class ConsoleView extends ScrollView {
    static final int CANVAS = 0xff0c1114, MINT = 0xff7ed4c0, EDGE = 0x26ffffff;
    private static final int CANVAS_MID = 0xff091216, CANVAS_DEEP = 0xff080d10;
    private static final int AURORA_TEAL = 0x362dd4bf, AURORA_CYAN = 0x1e38bdf8, AURORA_AMBER = 0x22f5ce93;
    private static final int GLASS_TOP = 0xc8172125, GLASS_BOTTOM = 0xb8121b20;
    private static final int SPECULAR_RIM = 0x3ce2fff8, GLASS_GLAZE = 0x1ce2fff8;
    private static final int INK = 0xffedf6f5, MUTED = 0xffb3c8c9, ON_MINT = 0xff081312;
    private static final int ACCENT_EDGE = 0x447ed4c0, HALO_MINT = 0x247ed4c0;
    private static final PathInterpolator EASE = new PathInterpolator(.22f, 1f, .36f, 1f);
    private static final int PRESS = 100, CHANGE = 160, MOVE = 220;
    private final boolean light;
    private final int ink, muted, accent, edge;
    private final Rect visible = new Rect();
    private final LinearLayout page;
    private final TextView capsule;
    private LinearLayout card, heading;

    ConsoleView(Context context) {
        super(context);
        light = lightMode(context);
        ink = light ? 0xff112e30 : INK;
        muted = light ? 0xff415e60 : MUTED;
        accent = light ? 0xff006757 : MINT;
        edge = light ? 0x26163236 : EDGE;
        setBackground(auroraBackdrop(context));
        setOnApplyWindowInsetsListener((view, insets) -> {
            Insets safe = Build.VERSION.SDK_INT >= 30
                    ? insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout())
                    : insets.getSystemWindowInsets();
            view.setPadding(safe.left, safe.top, safe.right, safe.bottom);
            return insets;
        });
        setFillViewport(true);
        setClipToPadding(false);

        page = new LinearLayout(context);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(16), dp(14), dp(16), dp(30));
        addView(page);

        capsule = text("", 13, false);
        capsule.setTextColor(ink);
        capsule.setGravity(Gravity.CENTER);
        capsule.setTextDirection(TEXT_DIRECTION_LTR);
        capsule.setAccessibilityLiveRegion(ACCESSIBILITY_LIVE_REGION_POLITE);
        LinearLayout.LayoutParams center = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        center.gravity = Gravity.CENTER_HORIZONTAL;
        page.addView(capsule, center);

        LinearLayout header = new LinearLayout(context);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPadding(dp(4), dp(18), dp(4), dp(6));

        FrameLayout halo = new FrameLayout(context);
        halo.setBackground(badgeHalo(context));
        int inset = dp(6);
        halo.setPadding(inset, inset, inset, inset);
        ImageView mark = new ImageView(context);
        mark.setImageResource(R.drawable.naiwa_badge);
        mark.setScaleType(ImageView.ScaleType.FIT_CENTER);
        mark.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        halo.addView(mark, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT, Gravity.CENTER));
        header.addView(halo, dp(46), dp(46));

        LinearLayout titles = new LinearLayout(context);
        titles.setOrientation(LinearLayout.VERTICAL);
        titles.setPaddingRelative(dp(13), 0, 0, 0);
        TextView name = text("NaiWa 伴侣", 22, true);
        name.setLetterSpacing(-0.02f);
        name.setPadding(0, 0, 0, dp(1));
        TextView sub = text("局域网加密伴侣 · 本机双向认证", 12, false);
        sub.setPadding(0, 0, 0, 0);
        titles.addView(name);
        titles.addView(sub);
        header.addView(titles);
        page.addView(header);
    }

    static boolean lightMode(Context context) {
        return (context.getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_NO;
    }

    static int dp(Context context, int n) {
        return Math.round(context.getResources().getDisplayMetrics().density * n);
    }

    private int dp(int n) {
        return dp(getContext(), n);
    }

    private Drawable auroraBackdrop(Context context) {
        GradientDrawable base = new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                light ? new int[]{0xffedf8f7, 0xfff3f7fc, 0xffeff5f5} : new int[]{CANVAS, CANVAS_MID, CANVAS_DEEP});

        GradientDrawable teal = new GradientDrawable();
        teal.setGradientType(GradientDrawable.RADIAL_GRADIENT);
        teal.setGradientCenter(0.14f, 0.12f);
        teal.setGradientRadius(dp(context, 340));
        teal.setColors(new int[]{AURORA_TEAL, 0x160f6253, 0x000c1114});

        GradientDrawable cyan = new GradientDrawable();
        cyan.setGradientType(GradientDrawable.RADIAL_GRADIENT);
        cyan.setGradientCenter(0.88f, 0.22f);
        cyan.setGradientRadius(dp(context, 250));
        cyan.setColors(new int[]{AURORA_CYAN, 0x000c1114});

        GradientDrawable amber = new GradientDrawable();
        amber.setGradientType(GradientDrawable.RADIAL_GRADIENT);
        amber.setGradientCenter(0.90f, 0.88f);
        amber.setGradientRadius(dp(context, 270));
        amber.setColors(new int[]{AURORA_AMBER, 0x000c1114});

        return new LayerDrawable(new Drawable[]{base, teal, cyan, amber});
    }

    private static Drawable badgeHalo(Context context) {
        GradientDrawable outer = new GradientDrawable();
        outer.setShape(GradientDrawable.OVAL);
        outer.setGradientType(GradientDrawable.RADIAL_GRADIENT);
        outer.setGradientCenter(0.35f, 0.28f);
        outer.setGradientRadius(dp(context, 28));
        outer.setColors(new int[]{0x327ed4c0, 0x98172125});
        outer.setStroke(dp(context, 1), 0x3cbaf4e6);

        GradientDrawable sheen = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                new int[]{0x26e2fff8, 0x00e2fff8});
        sheen.setShape(GradientDrawable.OVAL);

        LayerDrawable layers = new LayerDrawable(new Drawable[]{outer, sheen});
        int one = Math.max(1, dp(context, 1));
        layers.setLayerInset(1, one, one, one, one);
        return layers;
    }

    private Drawable capsuleSurface(Context context, boolean ready) {
        int radius = dp(context, 100);
        int one = Math.max(1, dp(context, 1));

        GradientDrawable halo = new GradientDrawable();
        halo.setColor(ready ? HALO_MINT : 0x00000000);
        halo.setCornerRadius(radius);

        GradientDrawable body = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                light ? new int[]{0xfaffffff, 0xe6f3faf9} : new int[]{0xd40f191e, 0xc2091014});
        body.setCornerRadius(radius);
        body.setStroke(one, ready ? ACCENT_EDGE : edge);

        GradientDrawable sheen = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                new int[]{GLASS_GLAZE, 0x00ffffff});
        sheen.setCornerRadius(radius);

        LayerDrawable layers = new LayerDrawable(new Drawable[]{halo, body, sheen});
        int glow = dp(context, 2);
        layers.setLayerInset(1, glow, glow, glow, glow);
        layers.setLayerInset(2, glow + one, glow + one, glow + one, glow + one);
        return layers;
    }

    private Drawable glassCard(Context context) {
        int radius = dp(context, 20);
        int one = Math.max(1, dp(context, 1));

        GradientDrawable body = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                light ? new int[]{0xe0ffffff, 0xc8fcffff} : new int[]{GLASS_TOP, GLASS_BOTTOM});
        body.setCornerRadius(radius);
        body.setStroke(one, edge);

        GradientDrawable glaze = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                new int[]{GLASS_GLAZE, 0x04e2fff8, 0x00ffffff});
        glaze.setCornerRadius(Math.max(1, radius - one));

        GradientDrawable topRim = new GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT,
                new int[]{0x00e2fff8, SPECULAR_RIM, 0x00e2fff8});
        topRim.setCornerRadius(one);

        LayerDrawable layers = new LayerDrawable(new Drawable[]{body, glaze, topRim});
        layers.setLayerInset(1, one, one, one, one);
        layers.setLayerHeight(2, one);
        layers.setLayerGravity(2, Gravity.TOP | Gravity.FILL_HORIZONTAL);
        int side = dp(context, 18);
        layers.setLayerInset(2, side, one, side, 0);
        return layers;
    }

    private static GradientDrawable pill(Context context, int color, int stroke) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(context, 100));
        shape.setStroke(Math.max(1, dp(context, 1)), stroke);
        return shape;
    }

    static void dot(TextView view, int color) {
        Context context = view.getContext();
        int outerSide = dp(context, 12);
        int innerSide = dp(context, 7);
        int inset = (outerSide - innerSide) / 2;

        GradientDrawable ring = new GradientDrawable();
        ring.setShape(GradientDrawable.OVAL);
        ring.setColor(color == MINT ? 0x387ed4c0 : 0x18abc0bf);
        ring.setSize(outerSide, outerSide);

        GradientDrawable core = new GradientDrawable();
        core.setShape(GradientDrawable.OVAL);
        core.setColor(color);
        core.setSize(innerSide, innerSide);

        LayerDrawable orb = new LayerDrawable(new Drawable[]{ring, core});
        orb.setLayerInset(1, inset, inset, inset, inset);
        orb.setBounds(0, 0, outerSide, outerSide);
        view.setCompoundDrawablesRelative(orb, null, null, null);
        view.setCompoundDrawablePadding(dp(context, 8));
    }

    private boolean canAnimate(View view) {
        return isLaidOut() && view.isShown() && getWindowVisibility() == VISIBLE
                && ValueAnimator.areAnimatorsEnabled() && (!view.isLaidOut() || view.getLocalVisibleRect(visible));
    }

    private void settle(View view) {
        if (view.isLaidOut()) view.animate().cancel();
        view.setAlpha(view.isEnabled() ? 1f : .65f);
        view.setScaleX(1f);
        view.setScaleY(1f);
        view.setTranslationY(0f);
    }

    private void fade(View view) {
        if (!canAnimate(view)) {
            settle(view);
            return;
        }
        float alpha = view.isEnabled() ? 1f : .65f;
        if (view.getAlpha() == 1f && alpha == 1f) view.setAlpha(.68f);
        view.animate().alpha(alpha).setInterpolator(EASE).setDuration(CHANGE);
    }

    void caption(TextView view, CharSequence title) {
        if (TextUtils.equals(view.getText(), title)) return;
        view.setText(title);
        fade(view);
    }

    // Follow a change in the preceding content, without easing a window resize or scroll.
    private void follow(View child) {
        child.addOnLayoutChangeListener((view, l, t, r, b, oldL, oldT, oldR, oldB) -> {
            if (!view.isLaidOut()) {
                if (isLaidOut()) fade(view);
                return;
            }
            if (oldT == t) return;
            if (r - l != oldR - oldL || !canAnimate(view)) {
                if (view.getTranslationY() != 0f) settle(view);
                return;
            }
            int limit = dp(6);
            float delta = view.getTranslationY() + oldT - t;
            view.setTranslationY(Math.max(-limit, Math.min(limit, delta)));
            view.animate().translationY(0f).setInterpolator(EASE).setDuration(MOVE);
        });
    }

    void connection(String state, String endpoint, boolean ready) {
        String title = endpoint.isEmpty() ? state : state + "  " + endpoint;
        if (endpoint.isEmpty()) caption(capsule, state);
        else if (!title.contentEquals(capsule.getText())) {
            SpannableStringBuilder line = new SpannableStringBuilder(title);
            line.setSpan(new TypefaceSpan("monospace"),
                    title.length() - endpoint.length(), title.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            caption(capsule, line);
        }
        if (capsule.getBackground() != null && capsule.isActivated() == ready) return;
        capsule.setActivated(ready);
        capsule.setBackground(capsuleSurface(getContext(), ready));
        capsule.setPadding(dp(16), dp(8), dp(16), dp(8));
        dot(capsule, ready ? accent : muted);
    }

    LinearLayout section(String title) {
        card = new LinearLayout(getContext());
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(glassCard(getContext()));
        card.setPadding(dp(18), dp(14), dp(18), dp(18));
        LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        layout.topMargin = dp(12);
        page.addView(card, layout);
        follow(card);
        card.setTag(title);
        heading = new LinearLayout(getContext());
        heading.setGravity(Gravity.CENTER_VERTICAL);
        heading.addView(text(title, 18, true), new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        card.addView(heading);
        return card;
    }

    TextView badge() {
        TextView badge = text("", 12, false);
        badge.setPadding(dp(10), dp(4), dp(10), dp(4));
        badge.setGravity(Gravity.CENTER);
        heading.addView(badge);
        return badge;
    }

    void updateBadge(TextView badge, String title, boolean ready) {
        caption(badge, title);
        if (badge.getBackground() != null && badge.isActivated() == ready) return;
        badge.setActivated(ready);
        badge.setTextColor(ready ? accent : muted);
        int tint = ready ? 0x1c7ed4c0 : light ? 0x0c163236 : 0x10e2fff8;
        badge.setBackground(pill(getContext(), tint, ready ? ACCENT_EDGE : edge));
    }

    private TextView text(String title, int size, boolean heading) {
        TextView text = new TextView(getContext());
        text.setText(title);
        text.setTextSize(size);
        text.setTextColor(heading ? ink : muted);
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
        view.setTextColor(ink);
        view.setTextSize(14);
        view.setMinHeight(dp(48));
        view.setButtonTintList(ColorStateList.valueOf(accent));
        view.setFilterTouchesWhenObscured(true);
        view.setSaveEnabled(false);
        card.addView(view);
        return view;
    }

    Button button(String title) {
        Button button = new Button(getContext()) {
            @Override public void setEnabled(boolean enabled) {
                if (enabled == isEnabled()) return;
                super.setEnabled(enabled);
                fade(this);
            }

            @Override public void setPressed(boolean pressed) {
                if (pressed == isPressed()) return;
                super.setPressed(pressed);
                if (!canAnimate(this)) {
                    settle(this);
                    return;
                }
                float scale = pressed && getWidth() > 0 ? Math.max(.985f, 1f - dp(4) / (float) getWidth()) : 1f;
                animate().scaleX(scale).scaleY(scale).setInterpolator(EASE).setDuration(pressed ? PRESS : CHANGE);
            }
        };
        button.setAllCaps(false);
        button.setText(title);
        button.setTextSize(15);
        button.setTypeface(Typeface.DEFAULT_BOLD);
        LinearLayout.LayoutParams layout = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        layout.topMargin = dp(9);
        card.addView(button, layout);
        follow(button);
        primary(button, false);
        return button;
    }

    void projection(Button button, boolean running) {
        if (running && light) style(button, 0xfffbe6e6, 0xff902523, 0x40902523);
        else if (running) style(button, 0xd440292c, 0xffffb6b6, 0x66ffb6b6);
        else primary(button, true);
    }

    void primary(Button button, boolean primary) {
        if (primary) style(button, MINT, ON_MINT, ACCENT_EDGE);
        else style(button, light ? 0x0d163236 : 0x14e2fff8, ink, edge);
    }

    static void style(Button button, int background, int foreground, int stroke) {
        Object tone = button.getTag();
        if (tone instanceof Integer && (int) tone == background) return;
        Context context = button.getContext();
        int radius = dp(context, 100);
        int one = Math.max(1, dp(context, 1));
        button.setFilterTouchesWhenObscured(true);
        if (tone == null) {
            button.setStateListAnimator(null);
            button.setSingleLine(false);
            button.setMinHeight(dp(context, 48));
            button.setBackgroundTintList(null);
        }
        button.setTag(background);

        GradientDrawable fill = pill(context, background, stroke);
        GradientDrawable sheen = new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                new int[]{background == MINT ? 0x36ffffff : 0x18e2fff8, 0x00ffffff});
        sheen.setCornerRadius(radius);
        LayerDrawable content = new LayerDrawable(new Drawable[]{fill, sheen});
        content.setLayerInset(1, one, one, one, one);

        int rippleColor = background == MINT ? 0x2a081312 : background == 0xfffbe6e6 ? 0x20902523
                : background == 0xd440292c ? 0x30ffb6b6 : 0x367ed4c0;
        // A separate opaque mask keeps the ripple visible on translucent glass.
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(rippleColor),
                content, pill(context, 0xffffffff, 0xffffffff)));
        button.setPadding(dp(context, 14), dp(context, 9), dp(context, 14), dp(context, 9));
        int disabled = background == MINT ? ON_MINT : lightMode(context) ? 0xff506869 : MUTED;
        button.setTextColor(new ColorStateList(new int[][]{
                {-android.R.attr.state_enabled}, {}}, new int[]{disabled, foreground}));
    }

    void reveal(View child) {
        post(() -> {
            if (!child.isShown()) return;
            int y = Math.max(0, child.getTop() - dp(8));
            if (canAnimate(this)) smoothScrollTo(0, y);
            else scrollTo(0, y);
            if (child.getTag() instanceof String) child.announceForAccessibility((String) child.getTag());
        });
    }
}
