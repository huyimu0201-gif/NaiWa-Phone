// SPDX-License-Identifier: Apache-2.0
//! Stable video geometry in physical pixels. The transparent shell is in logical pixels.
use serde_json::{json, Value};
use std::{sync::mpsc, time::Duration};
use tauri::{utils::config::Color, PhysicalPosition, PhysicalSize, WebviewWindow};
use tauri_runtime::ResizeDirection;

use crate::{
    commands::{Edge, StudioTheme, WindowAction},
    platform, HostResult,
};

// Opaque only during expansion. Restore transparency on Painted or timeout.
fn studio_backdrop(theme: StudioTheme) -> Color {
    match theme {
        StudioTheme::Obsidian => Color(0x0c, 0x11, 0x14, 255),
        StudioTheme::Clay => Color(0x16, 0x13, 0x10, 255),
        StudioTheme::Crystal => Color(0xec, 0xf2, 0xfc, 255),
        StudioTheme::Parchment => Color(0xf2, 0xf1, 0xe8, 255),
    }
}

pub const DEFAULT_ASPECT: f64 = 9.0 / 16.0;
const BORDER_X: f64 = 72.;
const BORDER_Y: f64 = 82.;
// Retain at least one logical pixel for DPI rounding at the outer edge of the
// drawer hit area. Only transparent padding may extend past the work area.
const OVERHANG: f64 = 7.;
const MIN_SHORT_EDGE: f64 = 238.;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Rect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl Rect {
    fn centered(self, w: i32, h: i32) -> Self {
        Self {
            x: self.x + (self.w - w) / 2,
            y: self.y + (self.h - h) / 2,
            w,
            h,
        }
    }

    fn within(mut self, area: Self, inset: i32) -> Self {
        self.x = self
            .x
            .clamp(area.x - inset, area.x + area.w - self.w + inset);
        self.y = self.y.clamp(area.y, area.y + area.h - self.h);
        self
    }

    fn beside(self, area: Self, w: i32, h: i32, dpi: f64) -> Self {
        let left = self.x - area.x;
        let right = area.x + area.w - self.x - self.w;
        let gap = (8. * dpi).round() as i32;
        Self {
            x: if left >= right {
                self.x - w - gap
            } else {
                self.x + self.w + gap
            },
            y: self.y + (self.h - h) / 2,
            w,
            h,
        }
        .within(area, 0)
    }

    pub fn snap(mut self, area: Self, dpi: f64) -> Self {
        let extra = (OVERHANG * dpi).round() as i32;
        let radius = (18. * dpi).round() as i32;
        let left = area.x - extra;
        let right = area.x + area.w - self.w + extra;
        if self.x.abs_diff(left) <= radius as u32 {
            self.x = left
        }
        if self.x.abs_diff(right) <= radius as u32 {
            self.x = right
        }
        self
    }
}

fn compact_size(video_height: f64, aspect: f64, dpi: f64, area: Rect) -> (i32, i32) {
    let x = BORDER_X * dpi;
    let y = BORDER_Y * dpi;
    let max = ((f64::from(area.w) - x) / aspect)
        .min(f64::from(area.h) - y)
        .max(1.);
    let min = (MIN_SHORT_EDGE * dpi / aspect.min(1.)).min(max);
    let h = video_height.clamp(min, max);
    (
        ((h * aspect + x).round() as i32).clamp(1, area.w),
        ((h + y).round() as i32).clamp(1, area.h),
    )
}

#[cfg(any(windows, test))]
pub fn resize(mut rect: Rect, edge: Edge, aspect: f64, dpi: f64, area: Rect) -> Rect {
    let (sx, sy) = match edge {
        Edge::N => (0, -1),
        Edge::S => (0, 1),
        Edge::W => (-1, 0),
        Edge::E => (1, 0),
        Edge::Ne => (1, -1),
        Edge::Nw => (-1, -1),
        Edge::Se => (1, 1),
        Edge::Sw => (-1, 1),
    };
    let dx = f64::from(rect.w) - BORDER_X * dpi;
    let dy = f64::from(rect.h) - BORDER_Y * dpi;
    let h = match (sx, sy) {
        (0, _) => dy,
        (_, 0) => dx / aspect,
        _ => (dx * aspect + dy) / (1. + aspect * aspect),
    };
    let (w, h) = compact_size(h, aspect, dpi, area);
    if sx <= 0 {
        rect.x += (rect.w - w) / (if sx == 0 { 2 } else { 1 });
    }
    if sy <= 0 {
        rect.y += (rect.h - h) / (if sy == 0 { 2 } else { 1 });
    }
    rect.w = w;
    rect.h = h;
    rect.within(area, (OVERHANG * dpi).round() as i32)
}

impl From<Edge> for ResizeDirection {
    fn from(value: Edge) -> Self {
        match value {
            Edge::N => Self::North,
            Edge::S => Self::South,
            Edge::W => Self::West,
            Edge::E => Self::East,
            Edge::Ne => Self::NorthEast,
            Edge::Nw => Self::NorthWest,
            Edge::Se => Self::SouthEast,
            Edge::Sw => Self::SouthWest,
        }
    }
}

pub struct Layout {
    studio: bool,
    pinned: bool,
    aspect: f64,
    compact_rect: Option<Rect>,
    studio_rect: Option<Rect>,
    backdrop: Option<mpsc::Sender<()>>,
}

impl Default for Layout {
    fn default() -> Self {
        Self {
            studio: false,
            pinned: false,
            aspect: DEFAULT_ASPECT,
            compact_rect: None,
            studio_rect: None,
            backdrop: None,
        }
    }
}

fn from_physical(p: PhysicalPosition<i32>, s: PhysicalSize<u32>) -> Rect {
    Rect {
        x: p.x,
        y: p.y,
        w: s.width.max(1) as i32,
        h: s.height.max(1) as i32,
    }
}

impl Layout {
    pub fn state(&self, demo: bool) -> Value {
        json!({"studio": self.studio, "pinned": self.pinned, "demo": demo})
    }

    pub fn beside(&mut self, parent: &WebviewWindow, child: &WebviewWindow) -> HostResult<()> {
        let fail = |_: tauri::Error| "bad_window".to_owned();
        let monitor = parent
            .current_monitor()
            .map_err(fail)?
            .ok_or("bad_window")?;
        let work = monitor.work_area();
        let area = from_physical(work.position, work.size);
        let rect = from_physical(
            parent.outer_position().map_err(fail)?,
            parent.outer_size().map_err(fail)?,
        );
        let dpi = parent.scale_factor().map_err(fail)?;
        let (w, h) = compact_size(640. * dpi, self.aspect, dpi, area);
        let target = rect.beside(area, w, h, dpi);
        let (min_w, min_h) = compact_size(0., self.aspect, dpi, area);
        child
            .set_min_size(Some(PhysicalSize::new(min_w as u32, min_h as u32)))
            .map_err(fail)?;
        self.compact_rect = Some(target);
        platform::place(child, target)
    }

    fn transparent(window: &WebviewWindow) {
        // None by itself means an opaque white webview on Windows. The native
        // window and its webview therefore need different reset values.
        let _ = window.as_ref().window().set_background_color(None);
        let _ = window
            .as_ref()
            .set_background_color(Some(Color(0, 0, 0, 0)));
    }

    fn painted(&mut self, window: &WebviewWindow) {
        if let Some(tx) = self.backdrop.take() {
            let _ = tx.send(());
            Self::transparent(window);
        }
    }

    fn cover(&mut self, window: &WebviewWindow, theme: StudioTheme) -> HostResult<()> {
        self.painted(window);
        let frame = window.clone();
        let (tx, rx) = mpsc::channel();
        std::thread::Builder::new()
            .name("studio-paint".into())
            .spawn(move || {
                if let Err(mpsc::RecvTimeoutError::Timeout) =
                    rx.recv_timeout(Duration::from_millis(1800))
                {
                    Self::transparent(&frame);
                }
            })
            .map_err(|_| "bad_window")?;
        self.backdrop = Some(tx);
        window
            .set_background_color(Some(studio_backdrop(theme)))
            .map_err(|_| "bad_window".into())
    }

    pub fn apply(
        &mut self,
        window: &WebviewWindow,
        action: WindowAction,
        edge: Option<Edge>,
        aspect: Option<f64>,
        theme: Option<StudioTheme>,
    ) -> HostResult<()> {
        use WindowAction::*;
        let failed = |_: tauri::Error| "bad_window".to_string();
        match action {
            Drag => return window.start_dragging().map_err(failed),
            Resize => {
                return window
                    .as_ref()
                    .window()
                    .start_resize_dragging(edge.ok_or("invalid_arguments")?.into())
                    .map_err(failed)
            }
            Minimize => return window.minimize().map_err(failed),
            Close => return window.close().map_err(failed),
            Painted => {
                self.painted(window);
                return Ok(());
            }
            Studio if !self.studio => self.cover(window, theme.unwrap_or(StudioTheme::Obsidian))?,
            Compact if self.studio => self.painted(window),
            Pin => {
                window.set_always_on_top(!self.pinned).map_err(failed)?;
                self.pinned = !self.pinned;
                return Ok(());
            }
            _ => {}
        }
        let dpi = window.scale_factor().map_err(failed)?;
        let monitor = window
            .current_monitor()
            .map_err(failed)?
            .ok_or("bad_window")?;
        let work = monitor.work_area();
        let area = from_physical(work.position, work.size);
        let current = from_physical(
            window.outer_position().map_err(failed)?,
            window.outer_size().map_err(failed)?,
        );
        let first = self.compact_rect.is_none() && !self.studio;
        let old_aspect = self.aspect;
        if let Some(ratio) = aspect {
            self.aspect = ratio
        }
        let mut desired = current;
        match action {
            Studio if !self.studio => {
                self.compact_rect = Some(current);
                self.studio = true;
                desired = self.studio_rect.unwrap_or_else(|| {
                    area.centered((1320. * dpi).round() as i32, (852. * dpi).round() as i32)
                });
            }
            Compact if self.studio => {
                self.studio_rect = Some(current);
                self.studio = false;
                desired = self.compact_rect.unwrap_or(current);
            }
            Aspect if self.studio || old_aspect == self.aspect && !first => return Ok(()),
            _ => {}
        }
        let mut studio_min = None;
        let target = if self.studio {
            let min_w = ((900. * dpi).round() as i32).min(area.w);
            let min_h = ((600. * dpi).round() as i32).min(area.h);
            studio_min = Some(PhysicalSize::new(min_w as u32, min_h as u32));
            desired.w = desired.w.clamp(min_w, area.w);
            desired.h = desired.h.clamp(min_h, area.h);
            desired.within(area, 0)
        } else {
            let default_height = 640. * dpi / self.aspect.max(1.);
            let previous = f64::from(desired.h) - BORDER_Y * dpi;
            let video_height = match action {
                ZoomIn => previous * 1.09,
                ZoomOut => previous / 1.09,
                ZoomReset => default_height,
                _ if first || (self.aspect > 1.) != (old_aspect > 1.) => default_height,
                _ => previous,
            };
            let (w, h) = compact_size(video_height, self.aspect, dpi, area);
            let (min_w, min_h) = compact_size(0., self.aspect, dpi, area);
            window
                .set_min_size(Some(PhysicalSize::new(min_w as u32, min_h as u32)))
                .map_err(failed)?;
            let extra = (OVERHANG * dpi).round() as i32;
            let mut next = desired.centered(w, h);
            if matches!(action, DockLeft) {
                next.x = area.x - extra;
            } else if matches!(action, DockRight) || first {
                next.x = area.x + area.w - w + extra;
            }
            if first {
                next.y = area.y + (area.h - h) / 2;
            }
            let compact = next.within(area, extra).snap(area, dpi);
            self.compact_rect = Some(compact);
            compact
        };
        platform::set_aspect(window, if self.studio { 0. } else { self.aspect })?;
        platform::place(window, target)?;
        // Setting a larger minimum while still in Compact would produce an
        // intermediate window anchored at the old position for a frame.
        if let Some(minimum) = studio_min {
            window.set_min_size(Some(minimum)).map_err(failed)?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn expansion_matches_studio_css_base_colors() {
        let css = include_str!("../../src/base.css");
        for (name, theme) in [
            ("obsidian", StudioTheme::Obsidian),
            ("clay", StudioTheme::Clay),
            ("crystal", StudioTheme::Crystal),
            ("parchment", StudioTheme::Parchment),
        ] {
            let Color(r, g, b, a) = studio_backdrop(theme);
            assert_eq!(a, 255);
            let selector = format!(":root[data-theme={name}]{{");
            let block = css
                .split_once(&selector)
                .unwrap()
                .1
                .split('}')
                .next()
                .unwrap();
            assert!(block.contains(&format!("--base:#{r:02x}{g:02x}{b:02x};")));
        }
    }

    const AREA: Rect = Rect {
        x: 0,
        y: 0,
        w: 1920,
        h: 1080,
    };
    #[test]
    fn all_resize_edges_preserve_active_video_ratio() {
        for edge in [
            Edge::N,
            Edge::S,
            Edge::E,
            Edge::W,
            Edge::Nw,
            Edge::Ne,
            Edge::Sw,
            Edge::Se,
        ] {
            for aspect in [DEFAULT_ASPECT, 0.444, 2.166, 1.0] {
                for dpi in [1., 1.25, 1.5, 2.] {
                    let r = resize(
                        Rect {
                            x: 300,
                            y: 160,
                            w: 618,
                            h: 743,
                        },
                        edge,
                        aspect,
                        dpi,
                        AREA,
                    );
                    let diff = (f64::from(r.w) - BORDER_X * dpi)
                        - aspect * (f64::from(r.h) - BORDER_Y * dpi);
                    assert!(diff.abs() <= 0.5 * (1.0 + aspect) + 0.001);
                    assert!(r.h <= AREA.h && r.w <= AREA.w);
                }
            }
        }
    }
    #[test]
    fn both_snap_edges_keep_controls_in_the_work_area() {
        for dpi in [1., 1.25, 1.5, 1.75, 2., 2.5, 3.] {
            let (w, h) = compact_size(640. * dpi, DEFAULT_ASPECT, dpi, AREA);
            for x in [0, AREA.w - w] {
                let snapped = Rect { x, y: 0, w, h }.snap(AREA, dpi);
                let right = snapped.x + w;
                // phone.css places the 28px tab inside half the 72px border.
                // Even docked, its full hit area stays in the physical work area.
                let tab_inset = BORDER_X / 2. - 28.;
                assert_eq!(tab_inset, 8.);
                let inset = (tab_inset * dpi).floor() as i32;
                assert!(snapped.x + inset > AREA.x);
                assert!(right - inset < AREA.x + AREA.w);
                if x == 0 {
                    assert!(snapped.x < 0);
                } else {
                    assert!(right > AREA.w);
                }
            }
        }
    }

    #[test]
    fn default_and_hidpi_negative_monitor() {
        assert_eq!(compact_size(640., DEFAULT_ASPECT, 1., AREA), (432, 722));
        let area = Rect {
            x: -1920,
            y: -60,
            ..AREA
        };
        let r = Rect {
            x: -1936,
            y: 200,
            w: 540,
            h: 903,
        };
        assert_eq!(r.snap(area, 1.25).x, -1929);
        assert_eq!(r.within(area, 0).x, -1920);
        assert_eq!(r.within(area, 0).y, 117);
    }

    #[test]
    fn independent_screen_is_beside_the_parent_without_repositioning_it() {
        for scale in [1., 1.25, 1.5, 2.] {
            let area = Rect {
                x: -3200,
                y: -200,
                w: 3200,
                h: 1800,
            };
            let (w, h) = compact_size(640. * scale, DEFAULT_ASPECT, scale, area);
            for x in [area.x, area.x + area.w - w] {
                let parent = Rect { x, y: 0, w, h };
                let child = parent.beside(area, w, h, scale);
                assert!(child.x >= area.x && child.x + child.w <= area.x + area.w);
                assert!(child.x + child.w <= parent.x || parent.x + parent.w <= child.x);
                assert_eq!(parent, Rect { x, y: 0, w, h });
            }
        }
    }
}
