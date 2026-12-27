//! What macOS has and Windows has not: a menu at the top of the screen, a Dock, and folders that arrive as events. The window
//! keeps the title bar of macOS for now, so the page draws no buttons.

use std::sync::atomic::Ordering;
use std::sync::Mutex;
use std::time::Duration;

use serde_json::Value;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem, Submenu, WINDOW_SUBMENU_ID};
use tauri::{AppHandle, Manager, RunEvent, Window, Wry};

use crate::Shell;

/// Our starting page (web/index.html) draws the buttons of Windows where this mark is.
pub const TOLD_FIRST: &str = "delete document.documentElement.dataset.shell";

/// What was dropped on the icon of a program that had not started yet.
static EARLY: Mutex<Vec<String>> = Mutex::new(Vec::new());

pub fn early() -> Vec<String> {
    std::mem::take(&mut EARLY.lock().unwrap())
}

/// The menu at the top of the screen. The shortcuts for copying and pasting work only because they stand here. "Quit" is our
/// own, which asks first; the one of macOS would end the program at once.
pub fn menu(app: &AppHandle, words: &Value) -> tauri::Result<Menu<Wry>> {
    let say = |key: &str| words["words"][key].as_str().unwrap_or(key).to_string();
    let line = || PredefinedMenuItem::separator(app);
    Menu::with_items(app, &[
        &Submenu::with_items(app, "BrainSwat", true, &[
            &PredefinedMenuItem::about(app, Some(&say("about")), None)?,
            &line()?,
            &PredefinedMenuItem::hide(app, Some(&say("hide")))?,
            &PredefinedMenuItem::hide_others(app, Some(&say("hide_others")))?,
            &PredefinedMenuItem::show_all(app, Some(&say("show_all")))?,
            &line()?,
            &MenuItem::with_id(app, "quit", say("quit_app"), true, Some("Cmd+Q"))?,
        ])?,
        &Submenu::with_items(app, say("edit"), true, &[
            &PredefinedMenuItem::undo(app, Some(&say("undo")))?,
            &PredefinedMenuItem::redo(app, Some(&say("redo")))?,
            &line()?,
            &PredefinedMenuItem::cut(app, Some(&say("cut")))?,
            &PredefinedMenuItem::copy(app, Some(&say("copy")))?,
            &PredefinedMenuItem::paste(app, Some(&say("paste")))?,
            &PredefinedMenuItem::select_all(app, Some(&say("select_all")))?,
        ])?,
        &Submenu::with_id_and_items(app, WINDOW_SUBMENU_ID, say("window"), true, &[
            &PredefinedMenuItem::minimize(app, Some(&say("minimize")))?,
            &PredefinedMenuItem::maximize(app, Some(&say("zoom")))?,
            &PredefinedMenuItem::fullscreen(app, Some(&say("fullscreen")))?,
            &line()?,
            &PredefinedMenuItem::close_window(app, Some(&say("close")))?,
        ])?,
    ])
}

pub fn happened(app: &AppHandle, event: RunEvent) {
    match event {
        // A click on the icon in the Dock, or the program opened a second time.
        RunEvent::Reopen { .. } if app.try_state::<Shell>().is_some() => crate::arrive(app, None, Vec::new()),
        // Folders dropped on the icon.
        RunEvent::Opened { urls } => {
            let paths: Vec<String> = urls.iter().filter_map(|url| url.to_file_path().ok()).map(|path| path.to_string_lossy().into_owned()).collect();
            if app.try_state::<Shell>().is_some() {
                crate::arrive(app, None, paths);
            } else {
                EARLY.lock().unwrap().extend(paths);
            }
        }
        // "Quit" in the menu of the Dock, or the end of the session: macOS does not ask us.
        RunEvent::Exit if app.try_state::<Shell>().is_some_and(|shell| !shell.ending.swap(true, Ordering::SeqCst)) => {
            crate::ask("stop", None);
        }
        _ => {}
    }
}

/// A window that fills the screen has a desktop of its own, which would stay behind, empty.
pub fn hide(window: &Window) {
    if !window.is_fullscreen().unwrap_or(false) {
        let _ = window.hide();
        return;
    }
    let _ = window.set_fullscreen(false);
    let window = window.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(1)); // macOS moves it back first
        let _ = window.hide();
    });
}
