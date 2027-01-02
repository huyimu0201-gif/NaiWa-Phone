// SPDX-License-Identifier: Apache-2.0
package io.naiwa.companion;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.View;
import android.view.Window;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.List;

/** Every new projection, pairing and file grant originates in a visible user action. */
public final class MainActivity extends Activity {
    private static final int EXPORT = 1, IMPORT = 2, CAPTURE = 3, SEND_FILE = 4, NOTIFY = 5, TREE = 6;
    private static final int CAMERA = 7;
    private static final String FALLBACK = "相机不可用或未获授权。可在下方手工交换公开证书，或改用 USB。";
    private static final String POST = "android.permission.POST_NOTIFICATIONS";
    private static final String PENDING = "pendingCapture";
    private static final String EXPIRED = "投屏确认已失效，请核对本次操控选择后重新点「开始加密投屏」。";
    private static final String NO_NOTICE = "未获通知授权。请开启应用通知，若已有「加密投屏」类别也请开启，再重新确认投屏。";
    private final CaptureRequest capture = new CaptureRequest();
    private final List<View> inactive = new ArrayList<>(), active = new ArrayList<>();
    private ConsoleView console;
    private LinearLayout pairing, folders, single;
    private TextView status, identity, shared, captureHint, keyboardHint, accessHint;
    private TextView castBadge, keyboardBadge, accessBadge;
    private Button cast, paired, fileSharing, keyboard, access, notifications;
    private boolean pairedComputer;
    private ScanDialog scanner;
    private PairTask task;
    private Button recover, discard;
    private TextView pairHint;
    private CheckBox control;
    private Pairing pair;
    private MirrorService fileOwner;
    private final Runnable invalidate = this::refresh;

    @Override public void onCreate(Bundle state) {
        boolean light = ConsoleView.lightMode(this);
        if (light) setTheme(android.R.style.Theme_Material_Light_NoActionBar);
        super.onCreate(state);
        if (getLastNonConfigurationInstance() instanceof MirrorService) {
            fileOwner = (MirrorService) getLastNonConfigurationInstance();
        }
        Window window = getWindow();
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE
                | WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
        window.setStatusBarColor(Color.TRANSPARENT);
        window.setNavigationBarColor(Color.TRANSPARENT);
        window.setNavigationBarDividerColor(Color.TRANSPARENT);
        window.setStatusBarContrastEnforced(false);
        window.setNavigationBarContrastEnforced(false);
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false);
        } else {
            int flags = View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION;
            if (light) flags |= View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            window.getDecorView().setSystemUiVisibility(flags);
        }
        pair = new Pairing(this);
        console = new ConsoleView(this);
        setContentView(console);
        // On Huawei API 31, PhoneWindow dereferences its decor before returning the controller.
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController bars = window.getInsetsController();
            if (bars != null) {
                int icons = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                bars.setSystemBarsAppearance(light ? icons : 0, icons);
            }
        }

        console.section("局域网投屏");
        castBadge = console.badge();
        status = console.label("", 15, false);
        paired = button("已导入电脑证书  ·  管理证书", inactive, v -> console.reveal(pairing));
        control = console.control();
        inactive.add(control);
        captureHint = console.label("", 14, false);
        captureHint.setVisibility(View.GONE);
        if (state != null && state.getBoolean(PENDING)) captureMessage(EXPIRED);
        notifications = button("打开通知设置", inactive, v -> startActivity(
                new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName())));
        cast = button("", null, v -> {
            MirrorService service = MirrorService.running;
            if (service != null) service.stopSharing();
            else if (pairedComputer) startCapture();
            else console.reveal(pairing);
        });
        cast.setTextSize(17);
        cast.setMinHeight(ConsoleView.dp(this, 54));
        fileSharing = button("文件互传与授权", active, v -> console.reveal(folders));
        fileSharing.setVisibility(View.GONE);

        console.section("电脑键盘");
        keyboardBadge = console.badge();
        keyboardHint = console.label("", 14, false);
        keyboard = button("", null, v -> {
            if (keyboardEnabled()) getSystemService(InputMethodManager.class).showInputMethodPicker();
            else startActivity(new Intent(Settings.ACTION_INPUT_METHOD_SETTINGS));
        });

        console.section("无障碍操控");
        accessBadge = console.badge();
        accessHint = console.label("", 14, false);
        access = button("", null, v -> startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
                .putExtra(Intent.EXTRA_COMPONENT_NAME, new ComponentName(this, SafeAccess.class))));

        pairing = console.section("配对电脑");
        console.label("在电脑「无线配对 → Companion」生成 90 秒邀请。只配对，不授予操控。", 14, false);
        button("扫电脑上的 Companion 码", inactive, v -> {
            if (pair.pending()) {
                notice("请先恢复或取消待完成的配对。");
            } else if (checkSelfPermission(android.Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                scan();
            } else requestPermissions(new String[]{android.Manifest.permission.CAMERA}, CAMERA);
        });
        pairHint = console.label("请勿使用系统无线调试码。相机仅在扫码时使用。", 14, false);
        console.label("离线扫码 · ZXing Core 3.5.3 · Apache-2.0", 12, false);
        recover = button("恢复双向回执", inactive, v -> beginPair(null));
        discard = button("取消待完成的配对", inactive, v -> confirm("取消本次事务？",
                "只清除本机暂存，请在电脑也取消待完成的配对。旧证书仍保留。", () -> {
                    pair.discard();
                    refresh();
                }));
        console.label("手工交换公开证书", 15, true);
        console.label("1. 从电脑传来 desktop.crt，选择后逐位核对电脑显示的 SHA-256 指纹。只传公开证书，私钥留在电脑。", 14, false);
        button("选择电脑公开证书", inactive, v -> choose(IMPORT));
        console.label("2. 把导出的 phone.crt 传回电脑，核对下方手机指纹。两端证书都核对后再开始投屏。", 14, false);
        button("导出手机公开证书", inactive, v -> startActivityForResult(
                new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("application/x-x509-ca-cert").putExtra(Intent.EXTRA_TITLE, "phone.crt"), EXPORT));
        identity = console.label("", 13, false);
        identity.setTypeface(Typeface.MONOSPACE);
        button("解除配对并轮换手机证书", null, v -> confirm("解除本机配对？",
                "立即停止投屏和输入。电脑离线时仅解除手机端，请另行移除电脑上的配对。", () -> {
                    MirrorService old = MirrorService.running;
                    if (old != null) old.stopSharing();
                    capture.cancel();
                    if (task != null) task.stop(PairProtocol.CANCEL);
                    pair.forget();
                    control.setChecked(false);
                    console.caption(pairHint, "已在本机解除配对。");
                    refresh();
                }));
        console.label("只读投屏也可由配对电脑结束。停止后保留配对，目录与单次文件授权随即失效。", 14, false);

        folders = console.section("本次投屏共享目录");
        console.label("从内部存储选择 Download、Pictures、DCIM、Documents 或其子目录。"
                + "已配对电脑可以浏览、传入与取回文件。单个文件最大 256 MiB。", 14, false);
        shared = console.label("", 15, false);
        button("选择授权目录", active, v -> chooseFileGrant(TREE));
        console.label("无法选择整个 Download 时，可选子目录，或仅共享本应用存入下载根目录的文件。", 14, false);
        button("允许本应用的下载项互传", active, v -> {
            MirrorService service = MirrorService.running;
            if (service != null) confirm("共享本应用的下载项？",
                    "投屏期间，已配对电脑可以浏览、取回本应用在 Download 根目录创建的文件，也可新增文件。", () -> {
                        if (service != MirrorService.running) return;
                        service.files.folders.allowDownloads();
                        refresh();
                    });
        });
        button("撤销目录和待用文件授权", active, v -> {
            MirrorService service = MirrorService.running;
            if (service != null) service.files.cancel();
            refresh();
            notice("目录和待用授权已撤销");
        });
        single = console.section("单次文件共享");
        console.label("一次授权限一个 32 MiB 以内的文件，有效 90 秒。取回请从上述四个目录选择。传入文件保存在 Download/NaiWa。", 14, false);
        button("允许电脑传入一个文件", active, v -> {
            MirrorService service = MirrorService.running;
            if (service != null) {
                service.files.arm();
                notice("已允许接收一次");
            }
        });
        button("选择发往电脑的文件", active, v -> chooseFileGrant(SEND_FILE));
    }

    private Button button(String title, List<View> group, View.OnClickListener action) {
        Button button = console.button(title);
        button.setOnClickListener(v -> {
            try { action.onClick(v); }
            catch (RuntimeException unavailable) { notice("无法打开系统入口，请在系统设置中检查。"); }
        });
        if (group != null) group.add(button);
        return button;
    }

    private boolean keyboardEnabled() {
        ComponentName ime = new ComponentName(this, DesktopKeyboard.class);
        try {
            InputMethodManager manager = getSystemService(InputMethodManager.class);
            for (InputMethodInfo item : manager.getEnabledInputMethodList()) {
                if (ime.equals(item.getComponent())) return true;
            }
        } catch (RuntimeException restricted) { /* Offer the system settings screen. */ }
        return false;
    }

    private void refreshShortcuts() {
        // Returning from the picker may only restore window focus, without calling onResume.
        boolean enabled = false, chosen = false;
        try {
            enabled = keyboardEnabled();
            String current = Settings.Secure.getString(getContentResolver(), Settings.Secure.DEFAULT_INPUT_METHOD);
            chosen = enabled && current != null && new ComponentName(this, DesktopKeyboard.class)
                    .equals(ComponentName.unflattenFromString(current));
        } catch (RuntimeException restricted) { /* Some OEMs limit settings queries. */ }
        console.updateBadge(keyboardBadge, chosen ? "已选中" : enabled ? "待切换" : "未启用", chosen);
        console.primary(keyboard, !chosen);
        console.caption(keyboard, enabled ? "切换输入法" : "启用 NaiWa 电脑键盘");
        console.caption(keyboardHint, chosen ? "已选中。点按手机输入框后，在电脑选词。轻触底部键盘条可切回。"
                : enabled ? "已启用。在输入法列表选择「NaiWa 电脑键盘」即可输入中文。"
                : "先在系统键盘列表启用「NaiWa 电脑键盘」，再回来切换。");
        boolean ready = SafeAccess.ready();
        console.updateBadge(accessBadge, ready ? "已连接" : "未连接", ready);
        console.primary(access, !ready);
        console.caption(access, ready ? "管理无障碍权限" : "开启无障碍权限");
        console.caption(accessHint, ready ? "服务已连接。开始投屏前勾选本次操控，再选择共享整个屏幕。"
                : "要从电脑点击和输入，请在系统设置开启「NaiWa · 已配对电脑操控」。");
        boolean denied = NO_NOTICE.contentEquals(captureHint.getText()) || (!needsNotificationPermission()
                && !MirrorService.notificationsEnabled(this));
        notifications.setVisibility(MirrorService.running == null && denied ? View.VISIBLE : View.GONE);
    }

    private void notice(String text) {
        Toast.makeText(this, text, Toast.LENGTH_LONG).show();
    }

    private interface Change { void run() throws Exception; }

    private void confirm(String title, String body, Change change) {
        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle(title).setMessage(body)
                .setNegativeButton("取消", null)
                .setPositiveButton("确认", (d, which) -> {
                    try { change.run(); }
                    catch (PairingChecks.Issue issue) { notice(issue.getMessage()); }
                    catch (Exception error) { notice("操作未完成，请检查当前投屏状态。"); }
                }).create();
        dialog.show();
        dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setFilterTouchesWhenObscured(true);
    }

    private void choose(int purpose) {
        startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
                .setType("*/*"), purpose);
    }

    private void chooseFileGrant(int purpose) {
        fileOwner = MirrorService.running;
        if (fileOwner == null) return;
        fileOwner.selectingFile = true;
        SafeAccess.changed();
        try {
            if (purpose == TREE) {
                startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
                        .putExtra(Intent.EXTRA_LOCAL_ONLY, true), TREE);
            } else choose(purpose);
        } catch (RuntimeException unavailable) {
            clearSelection();
            throw unavailable;
        }
    }

    private void clearSelection() {
        if (fileOwner != null) {
            fileOwner.selectingFile = false;
            fileOwner = null;
            SafeAccess.changed();
        }
    }

    @Override public Object onRetainNonConfigurationInstance() { return fileOwner; }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        // Only restore an explanation. Never transfer a grant to another Activity.
        state.putBoolean(PENDING, capture.pending());
    }

    @Override public void onDestroy() {
        capture.cancel();
        if (!isChangingConfigurations()) clearSelection();
        super.onDestroy();
    }

    private void captureMessage(String text) {
        captureHint.setVisibility(text.isEmpty() ? View.GONE : View.VISIBLE);
        console.caption(captureHint, text);
    }

    private void stopRequest(String reason) {
        capture.cancel();
        control.setChecked(false);
        captureMessage(reason);
        refreshButtons();
        refreshShortcuts();
        notice(reason);
    }

    private boolean needsNotificationPermission() {
        return Build.VERSION.SDK_INT >= 33 && checkSelfPermission(POST) != PackageManager.PERMISSION_GRANTED;
    }

    private boolean prepared(boolean withControl, boolean needsPermission) {
        if (isFinishing() || isDestroyed() || MirrorService.running != null) {
            stopRequest(EXPIRED);
            return false;
        }
        try { Pairing.identity(); }
        catch (Exception error) {
            stopRequest("手机证书不可用于加密投屏，请解除配对并重新核对两端证书。");
            return false;
        }
        try { pair.client(); Pairing.lan(this); }
        catch (PairingChecks.Issue issue) {
            stopRequest(issue.getMessage());
            refresh();
            return false;
        }
        if (withControl && !SafeAccess.ready()) {
            stopRequest("请先由本人在系统设置中开启无障碍，再重新勾选本次操控。");
            return false;
        }
        if (!needsPermission && (needsNotificationPermission() || !MirrorService.notificationsEnabled(this))) {
            stopRequest(NO_NOTICE);
            return false;
        }
        return true;
    }

    private void scan() {
        if (task != null || MirrorService.running != null || capture.pending() || pair.pending()) return;
        scanner = new ScanDialog(this, text -> {
            scanner = null;
            if (text == null) console.caption(pairHint, FALLBACK);
            else beginPair(text);
        });
    }

    private void beginPair(String text) {
        if (task != null || MirrorService.running != null || capture.pending()) return;
        control.setChecked(false);
        try {
            task = new PairTask(this, pair, text, message -> {
                task = null;
                if (!isDestroyed() && !isFinishing()) {
                    console.caption(pairHint, message);
                    refresh();
                    console.reveal(pair.verified() && pairedComputer ? cast : pairing);
                    notice(message);
                }
            });
            task.start();
            refreshButtons();
        } catch (PairingChecks.Issue issue) { console.caption(pairHint, issue.getMessage()); }
        catch (Exception invalid) { console.caption(pairHint, PairProtocol.BAD_CODE); }
    }

    private void startCapture() {
        if (capture.pending() || MirrorService.running != null) return;
        boolean withControl = control.isChecked();
        boolean ask = needsNotificationPermission();
        if (!prepared(withControl, ask)) return;
        capture.begin(withControl, ask);
        control.setChecked(false);
        captureMessage("");
        refreshButtons();
        if (ask) {
            try { requestPermissions(new String[]{POST}, NOTIFY); }
            catch (RuntimeException unavailable) { stopRequest(NO_NOTICE); }
        } else requestProjection();
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] grants) {
        super.onRequestPermissionsResult(request, permissions, grants);
        if (request == CAMERA) {
            if (permissions.length == 1 && android.Manifest.permission.CAMERA.equals(permissions[0])
                    && grants.length == 1 && grants[0] == PackageManager.PERMISSION_GRANTED) scan();
            else console.caption(pairHint, FALLBACK);
            return;
        }
        if (request != NOTIFY) return;
        if (!capture.awaitingNotifications()) {
            stopRequest(EXPIRED);
            return;
        }
        boolean granted = permissions.length == 1 && POST.equals(permissions[0])
                && grants.length == 1 && grants[0] == PackageManager.PERMISSION_GRANTED;
        if (!capture.allowNotifications(granted)) {
            stopRequest(NO_NOTICE);
            return;
        }
        if (prepared(capture.projection() == CaptureRequest.Mode.CONTROL, false)) requestProjection();
    }

    private void requestProjection() {
        MediaProjectionManager manager = getSystemService(MediaProjectionManager.class);
        try {
            Intent request;
            if (capture.projection() == CaptureRequest.Mode.CONTROL && Build.VERSION.SDK_INT >= 34) {
                // Public API 34 overload, late-bound for compilation with the API 31 SDK.
                // A generic chooser can grant only an app, even one with full-screen bounds.
                Class<?> config = Class.forName("android.media.projection.MediaProjectionConfig");
                Object full = config.getMethod("createConfigForDefaultDisplay").invoke(null);
                request = (Intent) MediaProjectionManager.class
                        .getMethod("createScreenCaptureIntent", config).invoke(manager, full);
            } else {
                request = manager.createScreenCaptureIntent();
            }
            if (request == null) throw new IllegalStateException();
            startActivityForResult(request, CAPTURE);
        } catch (ReflectiveOperationException | RuntimeException unavailable) {
            stopRequest("系统无法确认录屏授权。请检查系统录屏设置，或不勾选操控重新尝试只读投屏。");
        }
    }

    @Override public void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == CAPTURE) {
            if (capture.projection() == CaptureRequest.Mode.NONE) {
                stopRequest(EXPIRED);
                return;
            }
            CaptureRequest.Mode mode = capture.finish(result == RESULT_OK && data != null);
            if (mode == CaptureRequest.Mode.NONE) {
                stopRequest("未获得录屏许可，投屏未启动。请重新确认本次操控选择和录屏许可。");
                return;
            }
            boolean withControl = mode == CaptureRequest.Mode.CONTROL;
            if (!prepared(withControl, false)) return;
            try {
                startForegroundService(new Intent(this, MirrorService.class)
                        .putExtra("consent", data).putExtra("control", withControl));
            } catch (RuntimeException unavailable) {
                stopRequest("未能启动投屏服务，请检查系统通知和录屏设置后重新确认。");
            }
            return;
        }
        if (result != RESULT_OK || data == null) {
            if (request == SEND_FILE || request == TREE) clearSelection();
            return;
        }
        try {
            Uri uri = data.getData();
            if (uri == null || !"content".equals(uri.getScheme())) return;
            if (request == EXPORT) {
                try (OutputStream output = getContentResolver().openOutputStream(uri, "wt")) {
                    output.write(Pairing.phonePem().getBytes(StandardCharsets.US_ASCII));
                }
                notice("已导出手机公开证书。请把 phone.crt 传回电脑，核对手机指纹。");
            } else if (request == IMPORT) {
                X509Certificate client;
                try (InputStream input = getContentResolver().openInputStream(uri)) {
                    client = PairingChecks.parseClient(Wire.bounded(input, 16_384));
                }
                confirm("核对电脑证书", "只有与电脑显示的 SHA-256 完全一致时才确认。\n\n"
                        + Pairing.fingerprint(client), () -> {
                            pair.confirm(client);
                            control.setChecked(false);
                            captureMessage("");
                            refresh();
                            notice("已导入电脑证书。请导出 phone.crt，传回电脑核对手机指纹。");
                        });
            } else if (request == SEND_FILE && fileOwner != null && fileOwner == MirrorService.running) {
                fileOwner.files.offer(uri);
                notice("允许电脑读取所选文件一次");
            } else if (request == TREE && fileOwner != null && fileOwner == MirrorService.running) {
                fileOwner.files.folders.grant(uri, data.getFlags());
                refresh();
                notice("已共享所选目录，停止投屏后自动撤销");
            }
        } catch (PairingChecks.Issue issue) {
            notice(issue.getMessage());
        } catch (Exception error) {
            notice(request == TREE || request == SEND_FILE
                    ? "请从内部存储的四个允许目录中选择。Download 根目录受限时请选择子目录。"
                    : request == IMPORT ? "无法读取电脑证书。请先将 desktop.crt 保存到手机，再重新选择。"
                    : "无法导出 phone.crt。请检查手机证书状态，并选择可写入的本地目录。");
        } finally {
            if (request == SEND_FILE || request == TREE) clearSelection();
        }
    }

    @Override public void onResume() {
        super.onResume();
        MirrorService.listener = invalidate;
        refresh();
    }

    @Override public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus && keyboard != null) refreshShortcuts();
    }

    @Override public void onPause() {
        if (scanner != null) { scanner.close(); scanner = null; }
        if (task != null) task.stop(PairProtocol.CANCEL);
        if (MirrorService.listener == invalidate) MirrorService.listener = null;
        super.onPause();
    }

    private void refreshButtons() {
        MirrorService current = MirrorService.running;
        boolean running = current != null;
        boolean pending = capture.pending();
        String endpoint = running ? current.endpoint() : "";
        boolean listening = !endpoint.isEmpty();
        boolean streaming = listening && current.receivedFrame();
        boolean verified = pairedComputer && pair.verified();
        String state = running ? (streaming ? "投屏中" : listening ? current.waitState() : "启动中")
                : pending ? "待授权" : pair.pending() ? "待完成" : verified ? "已配对"
                : pairedComputer ? "证书已导入" : "待配对";
        boolean ready = running ? streaming : verified && !pending;
        console.connection(state, endpoint, ready);
        recover.setVisibility(verified || pair.pending() ? View.VISIBLE : View.GONE);
        discard.setVisibility(pair.pending() ? View.VISIBLE : View.GONE);
        console.updateBadge(castBadge, state, ready);
        for (View view : inactive) view.setEnabled(!running && !pending && task == null);
        for (View view : active) view.setEnabled(running);
        control.setVisibility(running || !pairedComputer ? View.GONE : View.VISIBLE);
        if (!pairedComputer) control.setChecked(false);
        paired.setVisibility(running || !pairedComputer ? View.GONE : View.VISIBLE);
        pairing.setVisibility(View.VISIBLE);
        fileSharing.setVisibility(running ? View.VISIBLE : View.GONE);
        folders.setVisibility(running ? View.VISIBLE : View.GONE);
        single.setVisibility(running ? View.VISIBLE : View.GONE);
        cast.setEnabled(running || (!pending && task == null));
        console.caption(cast, running ? "停止投屏与操控" : pending ? "等待系统授权…"
                : pairedComputer ? "开始加密投屏" : "先配对电脑");
        console.projection(cast, running);
    }

    private void refresh() {
        MirrorService current = MirrorService.running;
        console.caption(shared, current == null ? "尚未共享目录" : current.files.folders.summary());
        String phone, desktop;
        long renewal = System.currentTimeMillis() + 30L * 86_400_000L;
        boolean renew = false;
        try {
            X509Certificate certificate = Pairing.identity();
            phone = Pairing.fingerprint(certificate);
            renew = certificate.getNotAfter().getTime() < renewal;
        }
        catch (Exception error) { phone = "不可用，请解除配对后重新生成"; }
        try {
            X509Certificate certificate = pair.client();
            desktop = Pairing.fingerprint(certificate);
            pairedComputer = true;
            renew |= certificate.getNotAfter().getTime() < renewal;
        }
        catch (PairingChecks.Issue issue) { desktop = issue.getMessage(); pairedComputer = false; }
        catch (Exception error) { desktop = PairingChecks.INVALID; pairedComputer = false; }
        if (phone.startsWith("不可用")) pairedComputer = false;
        String guidance = pair.verified() ? "等待手机录屏授权。默认仅观看，操控还需无障碍和整屏共享。"
                : "仅导入电脑证书。请在电脑核对手机证书并保存，再由本人授权录屏。";
        console.caption(status, current != null ? current.streamStatus() : !pairedComputer ? desktop
                : MirrorService.status.equals("未投屏") ? guidance : MirrorService.status);
        console.caption(identity, "手机 · " + phone + "\n\n电脑 · " + desktop
                + (renew ? "\n证书将在 30 天内到期。请在两端解除后用新编号重新配对。" : ""));
        refreshButtons();
        refreshShortcuts();
    }
}
