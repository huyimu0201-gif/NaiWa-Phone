// SPDX-License-Identifier: Apache-2.0
//! Windows-only, in-process WebView2 smoke test. Run desktop/launch.ps1 -VerifyWebView.
//! This entire module is absent from the application binary, including debug builds.
use super::*;
use serde_json::Value;
use std::{
    env,
    ffi::OsString,
    path::PathBuf,
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};
use tauri::WebviewWindow;

pub struct Profile(pub PathBuf);
static CLOSE_VERIFIED: AtomicBool = AtomicBool::new(false);

pub fn verify_shutdown(window: &WebviewWindow) {
    let (send, recv) = mpsc::channel();
    let query = r#"(() => {
        const c = document.querySelector('canvas[data-testid=mirror]');
        const m = c.performanceCounters;
        const pixels = c.getContext("2d").getImageData(0,0,c.width,c.height).data;
        return c.width===1 && c.height===1 && m.sourceWidth===0 && m.sourceHeight===0 &&
            m.outstanding === 0 && m.decoded === m.released &&
            pixels.every((v,i) => i % 4 === 3 || v === 0);
    })()"#;
    let _ = window.eval_with_callback(query, move |v| {
        let _ = send.send(v == "true");
    });
    let clean = recv.recv_timeout(Duration::from_secs(2)).unwrap_or(false);
    CLOSE_VERIFIED.store(clean, Ordering::Release);
}

// Count faults without collecting page text, video tickets or any console arguments.
pub const OBSERVE: &str = r#"
    window.nativeTestFaults = {error:0, promise:0, console:0, csp:0};
    window.nativeFrames = {requested:0, callbacks:0};
    const scheduleFrame = requestAnimationFrame.bind(window);
    window.requestAnimationFrame = fn => {
        nativeFrames.requested++;
        return scheduleFrame(t => { nativeFrames.callbacks++; fn(t); });
    };
    addEventListener("error", () => nativeTestFaults.error++);
    addEventListener("unhandledrejection", () => nativeTestFaults.promise++);
    addEventListener("securitypolicyviolation", () => nativeTestFaults.csp++);
    document.addEventListener("load", e => {
        if (e.target?.tagName === "IFRAME") window.auditFrameLoaded = true;
    }, true);
    const original = console.error;
    console.error = (...args) => {
        nativeTestFaults.console++;
        original.apply(console, args);
    };
"#;

fn read(window: &WebviewWindow, js: &str) -> Value {
    let (tx, rx) = mpsc::channel();
    window
        .eval_with_callback(js.to_owned(), move |value| {
            let _ = tx.send(value);
        })
        .unwrap();
    let value = rx
        .recv_timeout(Duration::from_secs(4))
        .expect("WebView2 callback timed out");
    serde_json::from_str(&value).expect("WebView2 did not return JSON")
}

// Inspect the controller directly. Executing more JS to measure a suspended
// renderer can itself wake that renderer up.
fn verify_memory_state(window: &WebviewWindow, minimized: bool) {
    use webview2_com::Microsoft::Web::WebView2::Win32::{
        ICoreWebView2_19, ICoreWebView2_3, COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_LOW,
        COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_NORMAL,
    };
    use windows::core::{Interface, BOOL};
    let deadline = Instant::now() + Duration::from_secs(4);
    loop {
        let (send, recv) = mpsc::channel();
        window
            .with_webview(move |view| unsafe {
                let controller = view.controller();
                let Ok(core) = controller.CoreWebView2() else {
                    return;
                };
                let Ok(energy) = core.cast::<ICoreWebView2_19>() else {
                    return;
                };
                let Ok(state) = core.cast::<ICoreWebView2_3>() else {
                    return;
                };
                let mut level = COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_NORMAL;
                let mut suspended = BOOL::default();
                let mut visible = BOOL::default();
                if energy.MemoryUsageTargetLevel(&mut level).is_ok()
                    && state.IsSuspended(&mut suspended).is_ok()
                    && controller.IsVisible(&mut visible).is_ok()
                {
                    let _ = send.send((level.0, suspended.as_bool(), visible.as_bool()));
                }
            })
            .unwrap();
        let (level, suspended, visible) = recv
            .recv_timeout(Duration::from_secs(2))
            .expect("WebView2 memory state unavailable");
        let target = if minimized {
            COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_LOW
        } else {
            COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_NORMAL
        };
        if level == target.0 && suspended == minimized && visible != minimized {
            println!("WebView2 minimized={minimized} memory-target={level} suspended={suspended} visible={visible}");
            break;
        }
        assert!(
            Instant::now() < deadline,
            "WebView2 memory state: level={level} suspended={suspended} visible={visible}"
        );
        thread::sleep(Duration::from_millis(50));
    }
}

fn wait_for(window: &WebviewWindow, condition: &str) {
    let end = Instant::now() + Duration::from_secs(12);
    let query = format!("!!({condition})");
    while read(window, &query) != true {
        if Instant::now() >= end {
            let details = read(
                window,
                r#"({
                state:document.readyState, faults:window.nativeTestFaults,
                engine:document.querySelector('main')?.dataset?.engine,
                shell:document.querySelector('main')?.className,
                page:document.querySelector('main')?.dataset?.page,
                hidden:document.hidden,
                dock:document.querySelector('.pet-dock')?.className,
                pets:[...document.querySelectorAll('.pet')].map(el=>el.className),
                active:!!document.querySelector('.agent-bar'),
                auditLoaded:!!window.auditFrameLoaded,
                auditLength:document.querySelector('.journal iframe')?.srcdoc.length,
                status:document.querySelector('[role="status"]')?.textContent?.slice(0,50),
                codec:typeof VideoDecoder, size:[innerWidth,innerHeight]
            })"#,
            );
            panic!("Condition timed out: {condition} {details}");
        }
        thread::sleep(Duration::from_millis(70));
    }
}

// A transparent window may extend outside the monitor without DOM overflow.
// Compare the actual controls with the Windows work area in physical pixels.
fn compact_inside_work_area(window: &WebviewWindow, stage: &str) -> bool {
    let monitor = window.current_monitor().unwrap().unwrap();
    let work = monitor.work_area();
    let origin = window.inner_position().unwrap();
    let metrics = read(
        window,
        r#"(() => {
        const d = devicePixelRatio;
        const edges = s => {
            const r = document.querySelector(s).getBoundingClientRect();
            return [r.left*d, r.right*d, r.top*d, r.bottom*d];
        };
        return [edges('.edge-tab'), edges('.pet-dock')];
    })()"#,
    );
    let clearance = |row: &Value| {
        let x = f64::from(origin.x - work.position.x);
        let y = f64::from(origin.y - work.position.y);
        [
            x + row[0].as_f64().unwrap(),
            f64::from(work.size.width) - x - row[1].as_f64().unwrap(),
            y + row[2].as_f64().unwrap(),
            f64::from(work.size.height) - y - row[3].as_f64().unwrap(),
        ]
        .into_iter()
        .fold(f64::INFINITY, f64::min)
    };
    let tab = clearance(&metrics[0]);
    let dock = clearance(&metrics[1]);
    println!("WebView2 {stage} work-area clearance: drawer={tab:.2}px dock={dock:.2}px");
    tab >= 0. && dock >= 0.
}

// Capture only test-created HWNDs. This is optional for machines without the
// screenshot probe dependencies; the native assertions below always run.
fn capture(stage: &str) {
    if env::var_os("NAIWA_SMOKE_SCREENSHOTS").as_deref() != Some(std::ffi::OsStr::new("1")) {
        return;
    }
    use std::os::windows::process::CommandExt;
    let script =
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tools/probe_release_window.py");
    let status = std::process::Command::new(env::var_os("NAIWA_PYTHON").unwrap())
        .args(["-B", "-X", "utf8"])
        .arg(script)
        .args(["--smoke", stage])
        .creation_flags(0x0800_0000)
        .status()
        .unwrap();
    assert!(status.success(), "PrintWindow failed");
}

#[track_caller]
fn eventually(mut condition: impl FnMut() -> bool) {
    let end = Instant::now() + Duration::from_secs(12);
    while !condition() {
        assert!(Instant::now() < end, "desktop state did not settle");
        thread::sleep(Duration::from_millis(80));
    }
}

fn independent_application(window: &WebviewWindow) {
    let handle = window.app_handle();
    let owner = handle.state::<Arc<Host>>();
    let snapshot = || {
        owner
            .daemon
            .post(&serde_json::json!({"op":"status"}))
            .unwrap()
    };
    let before = snapshot();
    assert_eq!(before["panes"].as_array().unwrap().len(), 1);
    let video = &before["surfaces"][0]["video"];
    assert_eq!(
        before["surfaces"][0]["demo_view"]["package"],
        "org.example.notes"
    );
    window
        .eval("document.querySelector('.edge-tab').click()")
        .unwrap();
    let button = "document.querySelector('.open-separate[aria-label$=计算器]:not(:disabled)')";
    wait_for(window, button);
    window.eval(format!("{button}.click()")).unwrap();
    let find = || {
        handle
            .webview_windows()
            .into_values()
            .find(|w| w.label().starts_with("app-"))
    };
    eventually(|| find().is_some());
    let child = find().unwrap();
    assert_ne!(child.hwnd().unwrap(), window.hwnd().unwrap());
    wait_for(
        &child,
        "document.querySelector('main.child[data-playing=true] .demo-readout')?.textContent==='0'",
    );
    wait_for(window, "!document.querySelector('.drawer')");
    assert_eq!(snapshot()["panes"].as_array().unwrap().len(), 2);
    // Exercise the actual IPC route on the independent renderer, without
    // controlling the desktop cursor or forwarding an operating-system click.
    child.eval(r#"(async()=>{
        const invoke=request=>window.__TAURI_INTERNALS__.invoke("desktop",{request});
        const status=await invoke({op:"status"});
        const s=status.surfaces[0], v=s.video;
        if(status.panes.length!==1||status.surfaces.length!==1||!s.virtual||s.demo_view.package!=="org.example.calculator")throw Error("child scope");
        await invoke({op:"input",device:s.device,virtual:s.virtual,epoch:s.epoch,stream:v.stream,
           generation:v.generation,action:"tap",arguments:{width:v.width,height:v.height,
           x:Math.round(57*v.width/360),y:Math.round(340*v.height/640),ms:35}});
    })()"#).unwrap();
    wait_for(
        &child,
        "document.querySelector('.demo-readout')?.textContent==='7'",
    );
    let verify_main = || {
        let current = snapshot();
        let main = current["surfaces"]
            .as_array()
            .unwrap()
            .iter()
            .find(|r| r["virtual"] == false)
            .unwrap();
        assert_eq!(main["demo_view"]["package"], "org.example.notes");
        assert_eq!(video["stream"], main["video"]["stream"]);
        assert_eq!(video["generation"], main["video"]["generation"]);
        assert_eq!(main["video"]["subscribers"], 1);
        assert!(!window.is_minimized().unwrap());
    };
    verify_main();
    child.minimize().unwrap();
    wait_for(&child,"document.querySelector('main[data-playing=false]') && document.querySelector('canvas').width===1 && document.querySelector('canvas').height===1");
    verify_main();
    child.unminimize().unwrap();
    wait_for(
        &child,
        "document.querySelector('main.child[data-playing=true] .demo-readout')?.textContent==='7'",
    );
    wait_for(window, "!document.querySelector('.toast')");
    thread::sleep(Duration::from_millis(2400));
    let parent_box = window.outer_position().unwrap();
    let child_box = child.outer_position().unwrap();
    let gap = (child_box.x - parent_box.x).unsigned_abs();
    let monitor = window.current_monitor().unwrap().unwrap();
    let width = window.outer_size().unwrap().width;
    if monitor.work_area().size.width >= 2 * width {
        assert!(gap >= width - 16, "two windows overlap");
    }
    capture("pair");
    assert_eq!(
        read(&child, "window.nativeTestFaults"),
        serde_json::json!({"error":0,"promise":0,"console":0,"csp":0})
    );
    child.close().unwrap();
    eventually(|| find().is_none() && snapshot()["panes"].as_array().unwrap().len() == 1);
    verify_main();
    println!("WebView2 HWNDs=2 main=Notes stable-stream=true calculator=7 child-minimize/restore/close=true remaining-panes=1");
}

fn independent_review(window: &WebviewWindow) {
    let handle = window.app_handle();
    let owner = handle.state::<Arc<Host>>();
    let post = |body: Value| owner.daemon.post(&body).unwrap();
    let status = || post(serde_json::json!({"op":"status"}));
    let stop = || post(serde_json::json!({"op":"rehearse","scenario":"stop"}));
    stop();
    wait_for(window, "!document.querySelector('.agent-bar')");
    window
        .eval("document.querySelector('.edge-tab').click()")
        .unwrap();
    let button = "document.querySelector('.open-separate[aria-label$=Reader]:not(:disabled)')";
    wait_for(window, button);
    window.eval(format!("{button}.click()")).unwrap();
    let find = || {
        handle
            .webview_windows()
            .into_values()
            .find(|w| w.label().starts_with("app-"))
    };
    eventually(|| find().is_some());
    let child = find().unwrap();
    wait_for(
        &child,
        "document.querySelector('canvas[data-app=\"org.example.reader\"]')",
    );
    child.minimize().unwrap();
    verify_memory_state(&child, true);
    assert!(child.is_minimized().unwrap());
    window.close().unwrap();
    verify_memory_state(window, true);
    assert!(!window.is_visible().unwrap());
    post(serde_json::json!({"op":"rehearse","scenario":"review","device":"demo-1","virtual":true}));
    eventually(|| status()["pending"].as_array().unwrap().len() == 1);
    eventually(|| window.is_visible().unwrap());
    verify_memory_state(window, false);
    wait_for(
        window,
        "document.querySelector('.approval-island-bar') && document.querySelector('.review-actions .primary')?.textContent==='前往独立窗口'",
    );
    println!("WebView2 pending approval woke tray window without granting authority");
    // These direct bridge requests are confined to the synthetic test windows.
    // There is no extra approval entry point in a production build.
    window
        .eval(
            r#"(async()=>{
        const invoke=request=>window.__TAURI_INTERNALS__.invoke("desktop",{request});
        const {id,device}= (await invoke({op:"status"})).pending[0];
        try {await invoke({op:"decide",id,device,allow:true});window.outsideBlocked=false}
        catch(e){window.outsideBlocked=e==='display_unavailable'}
        document.querySelector('.review-actions .primary').click()
    })()"#,
        )
        .unwrap();
    wait_for(window, "window.outsideBlocked===true");
    eventually(|| !child.is_minimized().unwrap());
    verify_memory_state(&child, false);
    wait_for(&child,"document.querySelector('.approval dd:nth-of-type(2)')?.textContent==='org.example.reader' && document.querySelector('.review-actions .primary:enabled')?.textContent==='复核并允许'");
    assert_eq!(status()["pending"].as_array().unwrap().len(), 1);
    child
        .eval(
            r#"(async()=>{
        const invoke=request=>window.__TAURI_INTERNALS__.invoke("desktop",{request});
        const {device,id}= (await invoke({op:"status"})).pending[0];
        window.reviewedHere=(await invoke({op:"decide",device,id,allow:true})).accepted;
    })()"#,
        )
        .unwrap();
    wait_for(
        &child,
        "window.reviewedHere && !document.querySelector('dialog')",
    );
    wait_for(window, "!document.querySelector('dialog')");
    assert!(status()["pending"].as_array().unwrap().is_empty());
    wait_for(
        window,
        "document.querySelector('canvas[data-app=\"org.example.notes\"]')",
    );
    stop();
    child.close().unwrap();
    eventually(|| find().is_none() && status()["panes"].as_array().unwrap().len() == 1);
    println!("WebView2 child approval: main allow blocked, Reader restored, child IPC accepted, Notes unchanged");
}

fn ui(window: &WebviewWindow) {
    use windows_sys::Win32::{
        Graphics::Gdi::{DeleteObject, GetObjectW, BITMAP},
        System::LibraryLoader::GetModuleHandleW,
        UI::WindowsAndMessaging::{
            GetIconInfo, GetSystemMetrics, LoadIconW, SendMessageW, ICONINFO, ICON_BIG, ICON_SMALL,
            SM_CXICON, WM_GETICON,
        },
    };
    let handle = window.app_handle();
    let hwnd = window.hwnd().unwrap().0;
    let registered = handle.tray_by_id(tray::ID).expect("missing native tray");
    let small = tray::small_icon().width() as i32;
    // The process becomes DPI aware during application setup. The cached
    // default image from before that change can be the logical 32px version.
    let large = unsafe { GetSystemMetrics(SM_CXICON) };
    for (kind, size) in [(ICON_SMALL, small), (ICON_BIG, large)] {
        // Inspect the live window's two icon surfaces. GetIconInfo returns two
        // caller-owned bitmap copies, not ownership of the window's HICON.
        unsafe {
            let icon = SendMessageW(hwnd, WM_GETICON, kind as usize, 0);
            assert_ne!(icon, 0);
            if kind == ICON_BIG {
                let module = GetModuleHandleW(std::ptr::null());
                let id = tauri::utils::platform::WINDOWS_APP_ICON_RESOURCE_ID;
                assert_eq!(icon, LoadIconW(module, id as *const u16) as isize);
            }
            let mut info = ICONINFO::default();
            assert_ne!(GetIconInfo(icon as _, &mut info), 0);
            let mut bitmap = BITMAP::default();
            let bytes = GetObjectW(
                info.hbmColor,
                std::mem::size_of::<BITMAP>() as i32,
                (&mut bitmap as *mut BITMAP).cast(),
            );
            DeleteObject(info.hbmColor);
            DeleteObject(info.hbmMask);
            assert_ne!(bytes, 0);
            assert_eq!(bitmap.bmWidth, size, "wrong width for icon {kind}");
            assert_eq!(bitmap.bmHeight, size, "wrong height for icon {kind}");
        }
    }
    println!(
        "WebView2 icons={small}+{large}px tray={small}px registered=true shell-rect={}",
        registered.rect().unwrap().is_some()
    );
    const PLAYING: &str = "document.querySelector('main[data-engine=demo][data-playing=true]')";
    const METRICS: &str =
        "document.querySelector('canvas[data-testid=mirror]').performanceCounters";
    const FITS:&str = "document.documentElement.scrollWidth <= innerWidth && document.documentElement.scrollHeight <= innerHeight";
    wait_for(window, PLAYING);
    wait_for(window, FITS);
    window
        .eval("window.__TAURI_INTERNALS__.invoke('desktop',{request:{op:'window',action:'close'}})")
        .unwrap();
    verify_memory_state(window, true);
    assert!(!window.is_visible().unwrap());
    assert!(window
        .state::<Arc<Host>>()
        .daemon
        .post(&serde_json::json!({"op":"status"}))
        .is_ok());
    let idle = read(window, "window.nativeFrames");
    thread::sleep(Duration::from_millis(1500));
    assert_eq!(read(window, "window.nativeFrames"), idle);
    tray::activate(handle, tray::OPEN).unwrap();
    wait_for(window, PLAYING);
    verify_memory_state(window, false);
    assert!(window.is_visible().unwrap());
    println!("WebView2 close-to-tray=true daemon-live=true hidden-idle-rAF=0 tray-restore=true");
    assert_eq!(read(window, "location.origin"), "https://tauri.localhost");
    assert_eq!(read(window, "isSecureContext"), true);
    assert_eq!(
        read(window, "!!document.querySelector('.compact .studio-link')"),
        true
    );
    let compact = read(window, "[innerWidth, innerHeight]");
    let dpr = read(window, "devicePixelRatio");
    wait_for(window, "document.querySelector('.pet-dock.collapsed .quick-label') && !document.querySelector('.pet-dock .naiwa,.agent-bar') && !document.getAnimations().length");
    let source = read(window, &format!("{METRICS}.sourceWidth"));
    assert_eq!(
        source,
        if dpr.as_f64().unwrap() > 1. {
            1080
        } else {
            360
        }
    );
    println!("WebView2 dpr={dpr} stream-width={source} idle-pets=0 idle-animations=0");
    // Record decoder startup separately so the steady-state sample can be compared
    // across cold and warm WebView2 profiles.
    thread::sleep(Duration::from_secs(2));
    let backing = read(
        window,
        "(()=>{const c=document.querySelector('canvas'); return [c.width,c.height]})()",
    );
    let backing_width = backing[0].as_u64().unwrap();
    assert!(backing_width > 0 && backing_width <= source.as_u64().unwrap());
    assert_eq!(backing_width * 16, backing[1].as_u64().unwrap() * 9);
    let grid = read(
        window,
        r#"(()=>{const r=document.querySelector('canvas').getBoundingClientRect();
            return [r.width*devicePixelRatio,r.height*devicePixelRatio]})()"#,
    );
    // Do not mistake a permanently full-size texture for a working observer.
    let w = grid[0].as_f64().unwrap();
    let h = grid[1].as_f64().unwrap();
    // Blink's DOMRect can differ by roughly 0.00005 px at 175% scaling.
    if (w - w.round()).abs() < 0.001
        && (h - h.round()).abs() < 0.001
        && w.round() * 16. == h.round() * 9.
    {
        assert_eq!(
            backing_width,
            (w.round() as u64).min(source.as_u64().unwrap())
        );
    } else {
        assert_eq!(backing[0], source);
    }
    println!("WebView2 source-width={source} backing={backing} physical={grid}");
    let sample = format!("({{clock:performance.now(), ...{METRICS}}})");
    let idle_visible = compact_inside_work_area(window, "idle");
    let first = read(window, &sample);
    println!("WebView2 warmup={first}");
    let interval = if env::var("NAIWA_SMOKE_STEADY").as_deref() == Ok("1") {
        30
    } else {
        5
    };
    thread::sleep(Duration::from_secs(interval));
    let last = read(window, &sample);
    let delta = |key: &str| last[key].as_f64().unwrap() - first[key].as_f64().unwrap();
    let elapsed = delta("clock") / 1000.0;
    println!(
        "WebView2 compact={compact} decoded={:.2}fps painted={:.2}fps sample={elapsed:.3}s {last}",
        delta("decoded") / elapsed,
        delta("painted") / elapsed
    );
    assert!(delta("painted") / elapsed >= 58.);
    for name in ["transportDropped", "replaced", "resyncs"] {
        assert_eq!(last[name], 0);
    }
    assert_eq!(delta("decoded"), delta("painted"));
    assert_eq!(last["outstanding"], 0);
    assert_eq!(last["released"], last["decoded"]);
    independent_application(window);
    window.eval(r#"(() => {
        window.probeExpand={samples:0,covered:0,ready:false};
        const initial=innerWidth, canvas=document.querySelector('canvas');
        const probe=()=>{
            const p=window.probeExpand;
            if(innerWidth>initial){
                p.samples++;
                const studio=document.querySelector('main.studio');
                const fill=e=>e&&!['transparent','rgba(0, 0, 0, 0)'].includes(getComputedStyle(e).backgroundColor);
                if(fill(document.documentElement)||fill(studio))p.covered++;
                if(p.samples>=12){
                    p.ready=canvas===document.querySelector('canvas');
                    return;
                }
            }
            requestAnimationFrame(probe)
        };
        requestAnimationFrame(probe);
        document.querySelector('.studio-link').click();
    })()"#).unwrap();
    wait_for(window, "document.querySelector('main.studio') && document.querySelectorAll('.device').length === 4 && document.querySelectorAll('.check-grid button').length === 6");
    wait_for(window, FITS);
    let studio = read(window, "[innerWidth, innerHeight]");
    wait_for(
        window,
        "window.probeExpand.ready && !document.documentElement.dataset.resize",
    );
    let coverage = read(window, "window.probeExpand");
    assert_eq!(coverage["covered"], 12);
    println!("WebView2 studio={studio} devices=4 checks=6 resize={coverage}");
    assert!(studio[0].as_u64().unwrap() > compact[0].as_u64().unwrap());
    wait_for(window, "document.querySelector('.guide-art')?.width > 0");
    window
        .eval("document.querySelector('.guide-skip').click()")
        .unwrap();
    wait_for(
        window,
        "!document.querySelector('.guide-dialog,.guide-art')",
    );
    window
        .eval("document.querySelector('.demos .demo-controls button').click()")
        .unwrap();
    wait_for(
        window,
        "document.querySelectorAll('.lanes .lane').length === 4",
    );
    wait_for(
        window,
        "document.querySelectorAll('.pet.working .pet-signal').length === 4",
    );
    wait_for(
        window,
        r#"(() => {
            const perch = document.querySelector('.studio-pet-perch');
            const images = [...perch.querySelectorAll('.pet-figure')];
            return images.length === 6 && !perch.querySelector('.dragon-pearl')
                && images.every(i => i.naturalWidth === 192 && i.naturalHeight === 192);
        })()"#,
    );
    let species = read(
        window,
        "[...document.querySelectorAll('.pet .naiwa')].map(e=>e.dataset.species).join(',')",
    );
    assert_eq!(species, "dragon,clawd,whale,cat,fox,rabbit");
    wait_for(
        window,
        "!document.querySelector('.studio-pet-perch').getAnimations({subtree:true}).some(a => a instanceof CSSTransition)",
    );
    let animated = read(
        window,
        "document.querySelector('.studio-pet-perch').getAnimations({subtree:true}).length",
    );
    assert_eq!(animated, 0);
    thread::sleep(Duration::from_secs(1));
    // Record state transitions in the isolated demo only. Never log pointer
    // coordinates, key values, user text or a target application identifier.
    window.eval(r#"(() => {
        const root = document.querySelector('main');
        const log = window.probeStates = [];
        function record(event) {
            if(log.length > 64)return;
            log.push([Math.round(performance.now()), event, document.hidden,
                root.className, root.dataset.page, root.dataset.live, root.dataset.playing,
                document.querySelectorAll('.pet.working').length,
                document.querySelector('canvas')?.performanceCounters?.painted]);
        }
        for (const name of ['blur','focus','visibilitychange','naiwa-visibility','pointerdown','keydown'])
            window.addEventListener(name,e=>record(name+(e.isTrusted?'':'*')),true);
        new MutationObserver(()=>record('state')).observe(root, {
            attributes:true,attributeFilter:['class','data-live','data-playing','data-page']});
        record('start');
    })()"#).unwrap();
    let start = read(window, &sample);
    thread::sleep(Duration::from_secs(interval));
    let end = read(window, &sample);
    println!(
        "WebView2 steady state history {}",
        read(window, "window.probeStates")
    );
    let elapsed = (end["clock"].as_f64().unwrap() - start["clock"].as_f64().unwrap()) / 1000.;
    let frames = end["painted"]
        .as_u64()
        .unwrap()
        .checked_sub(start["painted"].as_u64().unwrap())
        .unwrap_or_else(|| panic!("Video session changed during sampling {start} -> {end}"));
    println!(
        "WebView2 active-pets={species} animations={animated} sample={elapsed:.3}s painted={:.2}fps {end}",
        frames as f64 / elapsed
    );
    assert!(frames as f64 / elapsed >= 58.);
    for name in ["transportDropped", "replaced", "resyncs"] {
        assert_eq!(end[name], 0);
    }
    assert_eq!(
        read(
            window,
            "document.querySelectorAll('.studio .pet.working').length"
        ),
        4
    );
    capture("studio");
    assert_eq!(end["decoded"], end["painted"]);
    assert_eq!(end["decoded"], end["released"]);
    assert_eq!(end["outstanding"], 0);
    window
        .eval("document.querySelector('.lanes .lane').click()")
        .unwrap();
    wait_for(window, "document.querySelector('.timeline .selected')");
    window
        .eval("document.querySelector('.replay-head button').click()")
        .unwrap();
    let export = handle.state::<Profile>().0.join("NaiWa-replay.gif");
    wait_for(
        window,
        "document.querySelector('.toast')?.textContent.includes('已保存操作复盘 GIF')",
    );
    let bytes = std::fs::read(&export).unwrap();
    assert!(bytes.starts_with(b"GIF89a") && bytes.ends_with(b"\x3b"));
    println!(
        "WebView2 audit-worker to native GIF89a bytes={}",
        bytes.len()
    );
    window
        .eval("document.querySelectorAll('.journal .choices button')[1].click()")
        .unwrap();
    wait_for(window, "window.auditFrameLoaded && document.querySelector('.journal iframe[sandbox]')?.srcdoc.length > 100");
    assert_eq!(
        read(
            window,
            "document.querySelector('.journal iframe').sandbox.length"
        ),
        0
    );
    wait_for(window, FITS);
    println!("WebView2 agent-lanes=4 audit-frame-loaded=true sandbox-permissions=0");
    window
        .eval("document.querySelector('.sidebar nav [data-guide=config]').click()")
        .unwrap();
    wait_for(
        window,
        "document.querySelector('.config pre')?.textContent.includes('naiwa_phone')",
    );
    wait_for(window, FITS);
    wait_for(window, "document.querySelector('main[data-playing=false]')");
    let detached = read(window, METRICS);
    assert_eq!(detached["sourceWidth"], 0);
    assert_eq!(detached["sourceHeight"], 0);
    assert_eq!(
        read(window, "document.querySelector('canvas').width===1 && document.querySelector('canvas').height===1"),
        true
    );
    assert_eq!(detached["outstanding"], 0);
    assert_eq!(detached["released"], detached["decoded"]);
    window
        .eval("document.querySelector('.to-compact').click()")
        .unwrap();
    wait_for(window, PLAYING);
    wait_for(window, FITS);
    assert_eq!(read(window, "[innerWidth, innerHeight]"), compact);
    println!(
        "WebView2 returned from tools {}",
        read(
            window,
            "({shell:document.querySelector('main').className,dock:document.querySelector('.pet-dock')?.className,pets:[...document.querySelectorAll('.pet')].map(el=>el.className)})",
        )
    );
    wait_for(
        window,
        "document.querySelectorAll('.compact .pet.working').length === 4",
    );
    wait_for(
        window,
        "!document.querySelector('.handset').getAnimations().some(a => a.playState === 'running')",
    );
    let working_visible = compact_inside_work_area(window, "four-pets");
    assert!(
        idle_visible && working_visible,
        "snapped control extends beyond work area"
    );
    window.minimize().unwrap();
    verify_memory_state(window, true);
    wait_for(
        window,
        "document.querySelector('main[data-playing=false][data-live=false]')",
    );
    wait_for(window,"document.querySelector('canvas').width===1 && document.querySelector('canvas').height===1 && !document.getAnimations().length");
    let paused = read(window, METRICS);
    assert_eq!(paused["sourceWidth"], 0);
    assert_eq!(paused["sourceHeight"], 0);
    assert_eq!(paused["outstanding"], 0);
    assert_eq!(paused["released"], paused["decoded"]);
    tray::activate(handle, tray::OPEN).unwrap();
    wait_for(window, PLAYING);
    verify_memory_state(window, false);
    assert!(window.is_visible().unwrap());
    assert!(!window.is_minimized().unwrap());
    println!("WebView2 minimize=true tray-restore=true");
    independent_review(window);
    let faults = read(window, "window.nativeTestFaults");
    println!("WebView2 config=preview compact-restored=true minimized-outstanding=0 resumed=true faults={faults}");
    assert_eq!(
        faults,
        serde_json::json!({"error":0,"promise":0,"console":0,"csp":0})
    );
}

#[test]
fn native_demo() {
    let python = env::var_os("NAIWA_PYTHON").expect("Use desktop/launch.ps1 -VerifyWebView");
    let entry = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .join("run.py");
    let settings = Launch::read(
        [
            OsString::from("--python"),
            python,
            OsString::from("--source"),
            entry.into_os_string(),
            OsString::from("--demo"),
        ]
        .into_iter(),
    )
    .unwrap();
    assert!(settings.demo);
    let host = Arc::new(Host::new(Daemon::start(settings).unwrap()));
    let runtime = host.daemon.demo_runtime();
    let app = make_app(host.clone()).unwrap();
    let profile =
        tempfile::tempdir_in(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("target")).unwrap();
    app.manage(Profile(profile.path().to_owned()));
    let process = platform::BrowserProcess::default();
    let observer = process.clone();
    let (tx, rx) = mpsc::channel();
    let exit = app.run_return(move |handle, event| match event {
        RunEvent::Ready => {
            let window = handle.get_webview_window("main").unwrap();
            observer.observe(&window);
            let tx = tx.clone();
            thread::spawn(move || {
                let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| ui(&window)));
                let _ = tx.send(result);
                if tray::activate(window.app_handle(), tray::EXIT).is_err() {
                    window.app_handle().exit(1);
                }
            });
        }
        RunEvent::Exit => host.stop(),
        _ => {}
    });
    assert_eq!(exit, 0);
    process.wait();
    close_profile(profile).unwrap();
    assert!(!runtime.exists(), "demo directory retained after exit");
    println!("WebView2 exit={exit} demo-runtime-removed=true profile-removed=true");
    if let Err(panic) = rx
        .recv_timeout(Duration::from_secs(2))
        .expect("test window closed early")
    {
        std::panic::resume_unwind(panic);
    }
    assert!(
        CLOSE_VERIFIED.load(Ordering::Acquire),
        "renderer retained a frame on tray Quit"
    );
    println!("WebView2 tray-Quit close-outstanding=0 canvas-cleared=true");
}
