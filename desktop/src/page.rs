//! Our own page (web/index.html), shown while the workbench is not there: that it is being started, why it could not be,
//! and the question where it should run. `ma_core.desktop` says what stands on it; what is chosen there comes back as an
//! address (`/do/<action>`) that is caught here and never loaded. No page gets a way to call this program.

use std::sync::atomic::Ordering;

use serde_json::{json, Value};
use tauri::{AppHandle, Manager, Url, WebviewWindow};

use crate::{ask, bring, project_of, quit, start, text, Shell};

pub fn is_ours(url: &Url) -> bool {
    url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost")
}

/// Put this on it, in every window: the workbench is not there. `only`: a question, in this window.
pub fn show(app: &AppHandle, said: Value, only: Option<&str>) {
    let shell = app.state::<Shell>();
    let same = shell.said.lock().unwrap().replace(said.clone()).is_some_and(|before| before == said);
    for (label, window) in app.webview_windows() {
        if only.is_some_and(|only| only != label) {
            continue;
        }
        if window.url().is_ok_and(|now| is_ours(&now)) {
            if !same {
                tell(&window);
            }
            continue;
        }
        let mut to: Url = if cfg!(windows) { "http://tauri.localhost/" } else { "tauri://localhost/" }.parse().unwrap();
        if let Some(project) = project_of(app, &window) {
            to.query_pairs_mut().append_pair("project", &project); // to come back to it
        }
        let _ = window.navigate(to);
    }
    if only.is_none() {
        shell.page.lock().unwrap().take(); // every window goes to the workbench again once it is there
    }
}

/// The page is loaded, or there is something new to say.
pub fn tell(window: &WebviewWindow) {
    if let Some(said) = window.state::<Shell>().said.lock().unwrap().as_ref() {
        let _ = window.eval(format!("window.bswatShow?.({said})"));
    }
}

/// It could not be started, or has to ask first.
pub fn stopped(app: &AppHandle, answer: &Value) {
    let shell = app.state::<Shell>();
    let said = if answer["page"].is_object() {
        answer["page"].clone()
    } else {
        json!({"title": shell.say("failed"), "text": text(answer, "message"), "buttons": [["retry", shell.say("retry")], ["quit", shell.say("quit")]]})
    };
    show(app, said, None);
    if app.webview_windows().is_empty() {
        bring(app, None); // it was started without a window
    }
}

/// From the menu: the question where it should run. The workbench goes on in the other windows.
pub fn ask_where(app: AppHandle) {
    std::thread::spawn(move || {
        let label = bring(&app, None);
        show(&app, json!({"progress": ""}), Some(&label));
        show(&app, ask("where-page", None)["page"].clone(), Some(&label));
    });
}

/// Whether this address, asked for in this window, is an answer given on our page.
pub fn answered(app: &AppHandle, url: &Url, label: &str) -> bool {
    let Some(action) = url.path().strip_prefix("/do/").filter(|_| is_ours(url)).map(String::from) else { return false };
    let value = url.query_pairs().next().map(|(_, value)| value.into_owned());
    let (app, label) = (app.clone(), label.to_string());
    std::thread::spawn(move || {
        // Only our page may ask for anything, whatever else a window shows.
        if !app.get_webview_window(&label).and_then(|window| window.url().ok()).is_some_and(|now| is_ours(&now)) {
            return;
        }
        match action.as_str() {
            "where" => {
                show(&app, json!({"progress": app.state::<Shell>().say("starting")}), None);
                let answer = ask("where", value.as_deref());
                if answer["ok"] != true {
                    return stopped(&app, &answer);
                }
            }
            "remedy" => {
                ask("remedy", None);
            }
            "quit" => return quit(app),
            _ => {} // try again, or back to the workbench
        }
        while app.state::<Shell>().starting.load(Ordering::SeqCst) {
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        start(app);
    });
    true
}
