//! Background synchronization from the remote backend into the local database.
//!
//! [`Synchronization`] is a Dioxus context that triggers the domain service to pull remote
//! changes from the backend into the local database, and then triggers [`crate::cache::Cache`]
//! refreshes so the UI reflects the latest state.

use std::rc::Rc;

use chrono::{DateTime, Duration, Utc};
use dioxus::{
    core::{Runtime, ScopeId, current_scope_id},
    prelude::*,
};
use log::warn;
use web_sys::wasm_bindgen::{JsCast, closure::Closure};

use valens_domain as domain;

use valens_domain::{SessionService, Unreachable};

use crate::{
    DOMAIN_SERVICE, cache::Cache, notification::notify,
    ongoing_training_session::OngoingTrainingSession, session::SessionRefresh, window,
};

macro_rules! sync {
    ($sync_method: ident, $refresh_method: ident) => {{
        let cache = consume_context::<Cache>();
        let mut synchronization = consume_context::<Synchronization>();
        synchronization
            .pending_sync_count
            .with_mut(|count| *count += 1);
        spawn(async move {
            if let Err(err) = DOMAIN_SERVICE().$sync_method().await {
                handle_sync_error(&mut synchronization, &err);
            }
            cache.$refresh_method();
            synchronization.finish_sync();
        });
    }};
}

#[derive(Clone, Copy)]
pub struct Synchronization {
    unreachable_reported: Signal<bool>,
    error_reported: Signal<bool>,
    in_progress: Signal<bool>,
    pending_sync_count: Signal<u8>,
    last_start: Signal<Option<DateTime<Utc>>>,
    /// The scope in which another run starts once the current one has finished, set when the
    /// connection is restored during the run. A run started on a weak connection can wait for the
    /// request timeout and fail although the connection is back. The scope is the listener's, as
    /// the scope of the task that finishes a run can be unmounted earlier and cancel the next run.
    rerun_scope: Signal<Option<ScopeId>>,
}

impl Synchronization {
    pub fn provide() {
        let unreachable_reported = use_signal(|| false);
        let error_reported = use_signal(|| false);
        let in_progress = use_signal(|| false);
        let pending_sync_count = use_signal(|| 0);
        let last_start = use_signal(|| None);
        let rerun_scope = use_signal(|| None);
        use_context_provider(move || Self {
            unreachable_reported,
            error_reported,
            in_progress,
            pending_sync_count,
            last_start,
            rerun_scope,
        });
    }

    pub fn sync(&mut self) {
        if !*self.in_progress.peek() {
            self.unreachable_reported.set(false);
            self.error_reported.set(false);
            self.in_progress.set(true);
            self.last_start.set(Some(Utc::now()));
            self.sync_session();
            sync!(sync_exercises, refresh_exercises);
            sync!(sync_routines, refresh_routines);
            sync!(sync_schedule, refresh_schedule);
            sync!(sync_training_sessions, refresh_training_sessions);
            sync!(sync_body_weight, refresh_body_weight);
            sync!(sync_body_fat, refresh_body_fat);
            sync!(sync_period, refresh_period);
        }
    }

    fn sync_on_foreground(&mut self, now: DateTime<Utc>) {
        if foreground_sync_due(*self.last_start.peek(), now) {
            self.sync();
        }
    }

    fn sync_on_reconnect(&mut self) {
        if *self.in_progress.peek() {
            self.rerun_scope.set(Some(current_scope_id()));
        } else {
            self.sync();
        }
    }

    /// Update the session user from the server and re-read the session if the user has been
    /// changed or signed out.
    fn sync_session(&self) {
        let session_refresh = consume_context::<SessionRefresh>();
        let mut synchronization = *self;
        synchronization
            .pending_sync_count
            .with_mut(|count| *count += 1);
        spawn(async move {
            let previous_user = DOMAIN_SERVICE().get_session().await.ok();
            match DOMAIN_SERVICE().sync_session().await {
                Err(err) => handle_sync_error(&mut synchronization, &err),
                Ok(user) => {
                    if user != previous_user {
                        session_refresh.refresh();
                    }
                }
            }
            synchronization.finish_sync();
        });
    }

    fn finish_sync(&mut self) {
        let finished = self.pending_sync_count.with_mut(|count| {
            *count = count.saturating_sub(1);
            *count == 0
        });
        if finished {
            self.in_progress.set(false);
            let rerun_scope = *self.rerun_scope.peek();
            if let Some(scope) = rerun_scope {
                self.rerun_scope.set(None);
                Runtime::current().in_scope(scope, || self.sync());
            }
        }
    }

    pub fn in_progress(&self) -> bool {
        self.in_progress.cloned()
    }
}

/// Synchronizes when the app returns to the foreground or the connection is restored, for as long
/// as the calling component is mounted.
pub fn use_automatic_synchronization() {
    let listeners = use_hook(|| Rc::new(Listeners::register()));
    use_drop(move || {
        if let Some(listeners) = &*listeners {
            listeners.remove();
        }
    });
}

struct Listeners {
    window: web_sys::Window,
    document: web_sys::Document,
    visibility_change: Closure<dyn FnMut()>,
    online: Closure<dyn FnMut()>,
}

impl Listeners {
    fn register() -> Option<Self> {
        let window = window()?;
        let Some(document) = window.document() else {
            warn!("failed to access document");
            return None;
        };
        let mut synchronization = consume_context::<Synchronization>();
        let ongoing = consume_context::<OngoingTrainingSession>();
        // `sync` consumes contexts and spawns tasks, which needs the scope that a browser callback
        // lacks and `Runtime::wrap_closure` does not restore.
        let runtime = Runtime::current();
        let scope = current_scope_id();
        let visibility_change = Closure::<dyn FnMut()>::new({
            let runtime = runtime.clone();
            move || {
                runtime.in_scope(scope, || {
                    on_visibility_change(&mut synchronization, ongoing);
                });
            }
        });
        let online = Closure::<dyn FnMut()>::new(move || {
            runtime.in_scope(scope, || synchronization.sync_on_reconnect());
        });
        if let Err(err) = document.add_event_listener_with_callback(
            "visibilitychange",
            visibility_change.as_ref().unchecked_ref(),
        ) {
            warn!("failed to listen for visibility changes: {err:?}");
        }
        if let Err(err) =
            window.add_event_listener_with_callback("online", online.as_ref().unchecked_ref())
        {
            warn!("failed to listen for connection changes: {err:?}");
        }
        Some(Self {
            window,
            document,
            visibility_change,
            online,
        })
    }

    fn remove(&self) {
        let _ = self.document.remove_event_listener_with_callback(
            "visibilitychange",
            self.visibility_change.as_ref().unchecked_ref(),
        );
        let _ = self
            .window
            .remove_event_listener_with_callback("online", self.online.as_ref().unchecked_ref());
    }
}

fn on_visibility_change(synchronization: &mut Synchronization, ongoing: OngoingTrainingSession) {
    let Some(window) = window() else {
        return;
    };
    if window.document().is_none_or(|document| document.hidden()) {
        return;
    }
    // A run started offline could only fail, and the `online` event starts one later.
    if !window.navigator().on_line() {
        return;
    }
    let now = Utc::now();
    // A recorded set makes the next run pull the whole training session history. A session that is
    // never ended would otherwise stop these runs for good, so only a recent element counts.
    if ongoing
        .get()
        .is_some_and(|ongoing| training_session_recent(ongoing.element_start_time, now))
    {
        return;
    }
    synchronization.sync_on_foreground(now);
}

/// Whether a foreground trigger may start a run, given the start of the previous run.
fn foreground_sync_due(last_start: Option<DateTime<Utc>>, now: DateTime<Utc>) -> bool {
    last_start.is_none_or(|last_start| {
        let elapsed = now - last_start;
        elapsed < Duration::zero() || elapsed >= Duration::minutes(1)
    })
}

/// Whether an ongoing training session whose current element started at `element_start_time` is
/// still being trained.
fn training_session_recent(element_start_time: DateTime<Utc>, now: DateTime<Utc>) -> bool {
    let elapsed = now - element_start_time;
    elapsed >= Duration::zero() && elapsed < Duration::hours(2)
}

/// Notify about a failed synchronization, reporting each kind of failure at most once per
/// synchronization run so that the parallel syncs of the individual collections do not raise the
/// same notification repeatedly.
fn handle_sync_error(synchronization: &mut Synchronization, err: &domain::SyncError) {
    // An unreachable server and other errors have separate flags, so that reporting one does not
    // suppress the other.
    let mut reported = if err.unreachable() {
        synchronization.unreachable_reported
    } else {
        synchronization.error_reported
    };
    if !*reported.peek() {
        reported.set(true);
        notify("synchronize", err);
    }
}

#[cfg(test)]
mod tests {
    use chrono::TimeZone;

    use super::*;

    fn now() -> DateTime<Utc> {
        Utc.with_ymd_and_hms(2026, 12, 5, 12, 0, 0).unwrap()
    }

    #[test]
    fn test_foreground_sync_without_previous_run_is_due() {
        assert!(foreground_sync_due(None, now()));
    }

    #[test]
    fn test_foreground_sync_just_below_one_minute_is_skipped() {
        let last_start = now() - Duration::minutes(1) + Duration::milliseconds(1);

        assert!(!foreground_sync_due(Some(last_start), now()));
    }

    #[test]
    fn test_foreground_sync_at_one_minute_is_due() {
        let last_start = now() - Duration::minutes(1);

        assert!(foreground_sync_due(Some(last_start), now()));
    }

    #[test]
    fn test_foreground_sync_after_a_previous_start_in_the_future_is_due() {
        let last_start = now() + Duration::seconds(1);

        assert!(foreground_sync_due(Some(last_start), now()));
    }

    #[test]
    fn test_element_started_just_under_two_hours_ago_is_recent() {
        let element_start_time = now() - Duration::hours(2) + Duration::milliseconds(1);

        assert!(training_session_recent(element_start_time, now()));
    }

    #[test]
    fn test_element_started_two_hours_ago_is_not_recent() {
        let element_start_time = now() - Duration::hours(2);

        assert!(!training_session_recent(element_start_time, now()));
    }

    #[test]
    fn test_element_started_in_the_future_is_not_recent() {
        let element_start_time = now() + Duration::seconds(1);

        assert!(!training_session_recent(element_start_time, now()));
    }
}
