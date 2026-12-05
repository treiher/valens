#![warn(clippy::pedantic)]
#![allow(clippy::too_many_lines)]

use std::sync::{Arc, Mutex};

use dioxus::prelude::*;
use gloo_timers::future::TimeoutFuture;
use log::{error, warn};
use web_sys::wasm_bindgen::{JsCast, closure::Closure};

use valens_domain as domain;
use valens_storage as storage;
use valens_web_app as web_app;

use dialog::{drop_set::DropSetCalculatorState, one_rep_max::OneRepMaxCalculatorState};
use notification::NotificationBar;
use routing::Route;
use settings::Settings;
use unsaved_changes::router_config;
use update::UpdateNotification;

mod audio;
mod cache;
mod chart;
mod current_date;
mod diagnostics;
mod dialog;
mod loading;
mod muscle;
mod navbar;
mod notification;
mod ongoing_training_session;
mod page;
mod routing;
mod session;
mod settings;
mod synchronization;
mod tempo;
#[cfg(test)]
mod test_render;
mod ui;
mod unsaved_changes;
mod update;
mod wake_lock;

/// Duration of the splash screen fade-out, matching the transition defined in `main.scss`.
const SPLASH_SCREEN_FADE_OUT_MS: u32 = 200;

#[cfg(not(test))]
type ServiceRepository = storage::cached_rest::DefaultCachedREST;
#[cfg(test)]
type ServiceRepository = domain::tests::FakeRepository;

#[cfg(not(test))]
fn service_repository() -> ServiceRepository {
    storage::cached_rest::DefaultCachedREST::new()
}
#[cfg(test)]
fn service_repository() -> ServiceRepository {
    domain::tests::FakeRepository::default()
}

static DOMAIN_SERVICE: GlobalSignal<domain::Service<ServiceRepository>> =
    Signal::global(|| domain::Service::new(service_repository()));
#[cfg(not(test))]
type WebAppRepository = storage::local_storage::LocalStorage;
#[cfg(test)]
type WebAppRepository = web_app::tests::FakeRepository;

#[cfg(not(test))]
fn web_app_repository() -> WebAppRepository {
    storage::local_storage::LocalStorage
}
#[cfg(test)]
fn web_app_repository() -> WebAppRepository {
    web_app::tests::FakeRepository::default()
}

static WEB_APP_SERVICE: GlobalSignal<web_app::Service<WebAppRepository>> =
    Signal::global(|| web_app::Service::new(web_app_repository()));
/// Counter incremented after every mutation. Components that must reflect fresh data read it
/// first in the closure of a `use_resource`, so the resource re-runs on every data change.
static DATA_CHANGED: GlobalSignal<usize> = Signal::global(|| 0);
// Captured from the URL fragment before the router strips it (see `init_login_link_token`).
// A plain `Mutex` is used instead of a signal because it is written in `main` before the
// Dioxus runtime, which backs global signals, exists.
static LOGIN_LINK_TOKEN: Mutex<Option<String>> = Mutex::new(None);
static ONE_REP_MAX_CALCULATOR: GlobalSignal<OneRepMaxCalculatorState> =
    Signal::global(|| OneRepMaxCalculatorState::new(5, 100.0));
static DROP_SET_CALCULATOR: GlobalSignal<DropSetCalculatorState> =
    Signal::global(|| DropSetCalculatorState::new(100.0, 20.0, 2.0));

fn main() {
    init_logging();
    init_service_worker();
    init_login_link_token();
    listen_for_escape();
    dioxus::launch(App);
}

/// Capture the login link token from the URL fragment (`#recover=<token>`).
///
/// This runs before the router initializes, which strips the fragment. The token is passed
/// in the fragment as fragments never reach the server or proxy logs.
fn init_login_link_token() {
    if let Some(token) = login_link_token() {
        *LOGIN_LINK_TOKEN.lock().unwrap() = Some(token);
        // `replaceState` removes the fragment without leaving a dangling `#` or keeping a
        // history entry containing the consumed token
        if let Some(window) = web_sys::window()
            && let Ok(history) = window.history()
            && let Ok(pathname) = window.location().pathname()
        {
            let _ = history.replace_state_with_url(
                &web_sys::wasm_bindgen::JsValue::NULL,
                "",
                Some(&pathname),
            );
        }
    }
    listen_for_login_link();
}

fn login_link_token() -> Option<String> {
    web_sys::window()
        .and_then(|window| window.location().hash().ok())
        .and_then(|hash| hash.strip_prefix("#recover=").map(str::to_string))
        .filter(|token| !token.is_empty())
}

/// Reload the app when a login link is opened while it is already running.
///
/// Opening a login link on the route it points to changes only the URL fragment. The document
/// is not loaded again in that case, so the token is picked up by reloading it explicitly.
fn listen_for_login_link() {
    let Some(window) = web_sys::window() else {
        warn!("failed to access window");
        return;
    };
    let closure = Closure::wrap(Box::new(move |_: web_sys::Event| {
        if login_link_token().is_none() {
            return;
        }
        if let Some(window) = web_sys::window()
            && let Err(err) = window.location().reload()
        {
            warn!("failed to reload app: {err:?}");
        }
    }) as Box<dyn FnMut(web_sys::Event)>);
    if let Err(err) =
        window.add_event_listener_with_callback("hashchange", closure.as_ref().unchecked_ref())
    {
        warn!("failed to listen for login links: {err:?}");
    }
    closure.forget();
}

/// Close the topmost dialog or options menu when Escape is pressed.
///
/// Overlays later in the document are shown on top. Clicking the background of the last one closes
/// it in the same way as a click by the user.
fn listen_for_escape() {
    let Some(document) = web_sys::window().and_then(|window| window.document()) else {
        warn!("failed to access document");
        return;
    };
    let closure = Closure::wrap(Box::new({
        let document = document.clone();
        move |event: web_sys::KeyboardEvent| {
            // While composing, Escape discards the unfinished text of the input method
            if event.key() != "Escape" || event.is_composing() {
                return;
            }
            if let Ok(backgrounds) =
                document.query_selector_all(".modal.is-active > .modal-background")
                && let Some(background) = backgrounds
                    .length()
                    .checked_sub(1)
                    .and_then(|index| backgrounds.item(index))
                && let Some(background) = background.dyn_ref::<web_sys::HtmlElement>()
            {
                background.click();
            }
        }
    }) as Box<dyn FnMut(web_sys::KeyboardEvent)>);
    if let Err(err) =
        document.add_event_listener_with_callback("keydown", closure.as_ref().unchecked_ref())
    {
        warn!("failed to listen for Escape key: {err:?}");
    }
    closure.forget();
}

fn init_logging() {
    let _ = web_app::log::init(Arc::new(Mutex::new(storage::local_storage::LocalStorage)));
}

fn init_service_worker() {
    web_app::service_worker::listen_for_controller_change();
}

/// The window, or `None` off wasm, where accessing the browser APIs panics.
fn window() -> Option<web_sys::Window> {
    if cfg!(target_arch = "wasm32") {
        web_sys::window()
    } else {
        None
    }
}

#[component]
fn App() -> Element {
    std::panic::set_hook(Box::new(|info| {
        error!("panic: {info}");
        remove_splash_screen();
        web_sys::window()
            .and_then(|w| w.document())
            .and_then(|d| d.get_element_by_id("main"))
            .map(|el| {
                el.set_inner_html(&format!("
                    <section class=\"section\">
                        <div class=\"container\">
                            <div class=\"message is-danger\">
                                <div class=\"message-header\">
                                    <p>Something went wrong</p>
                                </div>
                                <div class=\"message-body\">
                                    <div class=\"block\">
                                        An unexpected error occurred and the application cannot continue.
                                    </div>
                                    <div class=\"block\">
                                        <pre>{info}</pre>
                                    </div>
                                    <div class=\"block field is-grouped is-grouped-centered\">
                                        <button class=\"button\" onclick=\"location.reload()\">
                                            <span class=\"icon\">
                                                <i class=\"fa fa-arrow-rotate-right\"></i>
                                            </span>
                                            <span>Restart</span>
                                        </button>
                                        <a class=\"button\" href=\"https://github.com/treiher/valens/issues\" target=\"_blank\">
                                            <span class=\"icon\">
                                                <i class=\"fa fa-flag\"></i>
                                            </span>
                                            <span>Report issue</span>
                                        </a>
                                    </div>
                                </div>
                            </div>
                        </div>
                    </section>
                "));
                Some(())
            });
    }));

    use_hook(hide_splash_screen);

    Settings::provide();

    use_future(current_date::update_at_midnight);

    rsx! {
        Router::<Route> {
            config: router_config
        }
        UpdateNotification {}
        NotificationBar {}
    }
}

/// Fade out the splash screen shown while the app is starting and remove it afterwards.
fn hide_splash_screen() {
    let Some(element) = splash_screen() else {
        return;
    };
    if let Err(err) = element.class_list().add_1("is-fading-out") {
        warn!("failed to hide splash screen: {err:?}");
        element.remove();
        return;
    }
    spawn(async move {
        TimeoutFuture::new(SPLASH_SCREEN_FADE_OUT_MS).await;
        element.remove();
    });
}

/// Remove the splash screen shown while the app is starting, so that it does not cover the
/// content of the app.
fn remove_splash_screen() {
    if let Some(element) = splash_screen() {
        element.remove();
    }
}

fn splash_screen() -> Option<web_sys::Element> {
    web_sys::window()
        .and_then(|w| w.document())
        .and_then(|d| d.get_element_by_id("loading"))
}

fn signal_changed_data() {
    *DATA_CHANGED.write() += 1;
}

#[macro_export]
macro_rules! eh {
    ($($closure:ident),+; $expr:expr) => {{
        $(let $closure = $closure.clone();)+
            move |_| {
                $(let $closure = $closure.clone();)+
                $expr
            }
    }};
    (mut $($mut_closure:ident),*; $expr:expr) => {{
        $(let $mut_closure = $mut_closure.clone();)+
            move |_| {
                $(let mut $mut_closure = $mut_closure.clone();)*
                $expr
            }
    }};
    (mut $($mut_closure:ident),*; $($closure:ident),+; $expr:expr) => {{
        $(let $mut_closure = $mut_closure.clone();)+
        $(let $closure = $closure.clone();)+
            move |_| {
                $(let mut $mut_closure = $mut_closure.clone();)*
                $(let $closure = $closure.clone();)*
                $expr
            }
    }};
}
