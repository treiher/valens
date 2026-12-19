//! Reactive in-memory cache that is the single source of truth for all data displayed in the app.
//!
//! [`Cache`] is a Dioxus context that holds all domain entities the UI needs. Components never
//! fetch data themselves; they read from the cache and call the appropriate `refresh_*` method
//! after a mutation, which re-fetches the affected data from the local database via the domain
//! service.
//!
//! The cache is provided once at the session root via [`Cache::provide`]. After the synchronization
//! layer has pulled remote changes into the local database, it triggers cache refreshes to keep
//! the view up-to-date (see [`crate::synchronization`]).

use dioxus::prelude::*;
use valens_domain::{
    self as domain, BodyFatService, BodyWeightService, ExerciseService, PeriodService,
    RoutineService, ScheduleService, TrainingSessionService,
};

use crate::{DOMAIN_SERVICE, diagnostics::log_failure};

// The spawned task is tied to the scope of the current component and is cancelled if the
// component is unmounted before completion. Await the corresponding `load_*` method where
// completion must be guaranteed.
macro_rules! refresh {
    ($self:ident, $field:ident, $method:ident, $label:literal) => {{
        let this = *$self;
        spawn(async move {
            load!(this, $field, $method, $label);
        });
    }};
}

macro_rules! load {
    ($self:ident, $field:ident, $method:ident, $label:literal) => {{
        let mut signal = $self.$field;
        match DOMAIN_SERVICE().$method().await {
            Ok(values) => {
                // An unchanged value is not written, so the pages reading it do not re-render.
                if !matches!(&*signal.peek(), CacheState::Ready(current) if *current == values) {
                    signal.set(CacheState::Ready(values));
                }
            }
            Err(err) => {
                log_failure($label, &err);
                signal.set(CacheState::Error(err));
            }
        }
    }};
}

macro_rules! call {
    ($self: ident, $($method:ident),*) => {{
        $($self.$method());*
    }};
}

#[derive(Clone, Copy)]
pub struct Cache {
    pub body_weight: Signal<CacheState<Vec<domain::BodyWeight>>>,
    pub body_fat: Signal<CacheState<Vec<domain::BodyFat>>>,
    pub period: Signal<CacheState<Vec<domain::Period>>>,
    pub exercises: Signal<CacheState<Vec<domain::Exercise>>>,
    pub routines: Signal<CacheState<Vec<domain::Routine>>>,
    pub schedule: Signal<CacheState<domain::Schedule>>,
    pub training_sessions: Signal<CacheState<Vec<domain::TrainingSession>>>,
}

impl Cache {
    pub fn provide() {
        let body_weight = use_signal(|| CacheState::Loading);
        let body_fat = use_signal(|| CacheState::Loading);
        let period = use_signal(|| CacheState::Loading);
        let exercises = use_signal(|| CacheState::Loading);
        let routines = use_signal(|| CacheState::Loading);
        let schedule = use_signal(|| CacheState::Loading);
        let training_sessions = use_signal(|| CacheState::Loading);
        use_context_provider(move || Self {
            body_weight,
            body_fat,
            period,
            exercises,
            routines,
            schedule,
            training_sessions,
        });
    }

    pub fn refresh(&self) {
        call!(
            self,
            refresh_body_weight,
            refresh_body_fat,
            refresh_period,
            refresh_exercises,
            refresh_routines,
            refresh_schedule,
            refresh_training_sessions
        );
    }

    pub fn refresh_body_weight(&self) {
        refresh!(self, body_weight, get_body_weight, "load body weight");
    }

    pub fn refresh_body_fat(&self) {
        refresh!(self, body_fat, get_body_fat, "load body fat");
    }

    pub fn refresh_period(&self) {
        refresh!(self, period, get_period, "load period");
    }

    pub fn refresh_exercises(&self) {
        refresh!(self, exercises, get_exercises, "load exercises");
    }

    pub fn refresh_routines(&self) {
        refresh!(self, routines, get_routines, "load routines");
    }

    pub fn refresh_schedule(&self) {
        refresh!(self, schedule, get_schedule, "load schedule");
    }

    pub fn refresh_training_sessions(&self) {
        refresh!(
            self,
            training_sessions,
            get_training_sessions,
            "load training sessions"
        );
    }

    /// The laterality of an exercise, `None` if it is unset or the exercises are not loaded.
    pub fn laterality(&self, exercise_id: domain::ExerciseID) -> Option<domain::Laterality> {
        match &*self.exercises.read() {
            CacheState::Ready(exercises) => laterality(exercises, exercise_id),
            CacheState::Loading | CacheState::Error(_) => None,
        }
    }

    /// Reloads the exercises from the local database and awaits completion.
    pub async fn load_exercises(&self) {
        load!(self, exercises, get_exercises, "load exercises");
    }

    /// Reloads the routines from the local database and awaits completion.
    pub async fn load_routines(&self) {
        load!(self, routines, get_routines, "load routines");
    }

    /// Reloads the schedule from the local database and awaits completion.
    pub async fn load_schedule(&self) {
        load!(self, schedule, get_schedule, "load schedule");
    }

    /// Reloads the training sessions from the local database and awaits completion.
    pub async fn load_training_sessions(&self) {
        load!(
            self,
            training_sessions,
            get_training_sessions,
            "load training sessions"
        );
    }
}

#[derive(Debug)]
pub enum CacheState<T> {
    Loading,
    Error(domain::ReadError),
    Ready(T),
}

impl<T> CacheState<T> {
    /// The data or the error of reading it, `None` while it is loading.
    pub fn loaded(&self) -> Option<Result<&T, &domain::ReadError>> {
        match self {
            CacheState::Loading => None,
            CacheState::Error(err) => Some(Err(err)),
            CacheState::Ready(data) => Some(Ok(data)),
        }
    }
}

/// The laterality of an exercise, `None` if it is unset or the exercise is unknown.
pub fn laterality(
    exercises: &[domain::Exercise],
    exercise_id: domain::ExerciseID,
) -> Option<domain::Laterality> {
    exercises
        .iter()
        .find(|e| e.id == exercise_id)
        .and_then(|e| e.laterality)
}

#[cfg(test)]
mod tests {
    use pretty_assertions::assert_eq;
    use valens_domain::tests::{Call, FakeRepository};

    use crate::test_render::{render, render_settled, seed_domain_service};

    use super::*;

    /// The state of every field of the cache, in the order of the `call!` list of `refresh`.
    fn states(cache: &Cache) -> Vec<String> {
        vec![
            state(&cache.body_weight.read()),
            state(&cache.body_fat.read()),
            state(&cache.period.read()),
            state(&cache.exercises.read()),
            state(&cache.routines.read()),
            state(&cache.schedule.read()),
            state(&cache.training_sessions.read()),
        ]
    }

    fn state<T>(state: &CacheState<T>) -> String {
        match state {
            CacheState::Loading => "loading",
            CacheState::Error(_) => "error",
            CacheState::Ready(_) => "ready",
        }
        .to_string()
    }

    fn seeded() -> FakeRepository {
        FakeRepository::default()
            .with_body_weight(vec![domain::BodyWeight {
                date: chrono::NaiveDate::default(),
                weight: 70.0,
            }])
            .with_exercises(vec![])
    }

    /// Renders `body` with the cache provided, reporting the state of its fields.
    fn render_cache(
        repository: FakeRepository,
        settle: bool,
        body: impl Fn(Cache) + Clone + 'static,
    ) -> Vec<String> {
        let reported = std::rc::Rc::new(std::cell::RefCell::new(vec![]));
        let started = std::rc::Rc::new(std::cell::Cell::new(false));
        let target = {
            let reported = reported.clone();
            move || {
                seed_domain_service(repository.clone());
                Cache::provide();
                let cache = consume_context::<Cache>();
                if !started.replace(true) {
                    body(cache);
                }
                *reported.borrow_mut() = states(&cache);
                rsx! { div { "data-testid": "cache", "rendered" } }
            }
        };
        if settle {
            render_settled(target);
        } else {
            render(target);
        }
        reported.borrow().clone()
    }

    #[test]
    fn test_a_provided_cache_holds_no_data_yet() {
        let states = render_cache(FakeRepository::default(), false, |_| {});

        assert_eq!(states, vec!["loading"; 7]);
    }

    #[test]
    fn test_a_refresh_reaches_every_field() {
        let states = render_cache(seeded(), true, |cache| cache.refresh());

        assert_eq!(states, vec!["ready"; 7]);
    }

    #[test]
    fn test_a_refresh_of_one_collection_leaves_the_others_untouched() {
        let states = render_cache(seeded(), true, |cache| cache.refresh_body_weight());

        assert_eq!(
            states,
            vec![
                "ready", "loading", "loading", "loading", "loading", "loading", "loading"
            ]
        );
    }

    #[test]
    fn test_a_failing_repository_leaves_the_fields_in_error() {
        let repository = FakeRepository::default()
            .failing(Call::ReadBodyWeight)
            .failing(Call::ReadBodyFat)
            .failing(Call::ReadPeriod)
            .failing(Call::ReadExercises)
            .failing(Call::ReadRoutines)
            .failing(Call::ReadSchedule)
            .failing(Call::ReadTrainingSessions);

        let states = render_cache(repository, true, |cache| cache.refresh());

        assert_eq!(states, vec!["error"; 7]);
    }

    #[test]
    fn test_a_refresh_with_an_equal_value_leaves_the_signal_unwritten() {
        let renders =
            renders_of_a_reader_after_loading_exercises(CacheState::Ready(vec![]), vec![]);

        assert_eq!(renders, 1);
    }

    #[test]
    fn test_a_refresh_with_a_different_value_replaces_it() {
        let renders = renders_of_a_reader_after_loading_exercises(
            CacheState::Ready(vec![]),
            vec![exercise()],
        );

        assert_eq!(renders, 2);
    }

    #[test]
    fn test_a_refresh_of_a_non_ready_state_replaces_it() {
        let renders = renders_of_a_reader_after_loading_exercises(CacheState::Loading, vec![]);

        assert_eq!(renders, 2);
    }

    /// The number of renders of a component reading the exercises, which start in `initial`,
    /// once the exercises have been loaded from a repository holding `stored`.
    fn renders_of_a_reader_after_loading_exercises(
        initial: CacheState<Vec<domain::Exercise>>,
        stored: Vec<domain::Exercise>,
    ) -> usize {
        let repository = FakeRepository::default().with_exercises(stored);
        let renders = std::rc::Rc::new(std::cell::Cell::new(0));
        let initial = std::rc::Rc::new(std::cell::RefCell::new(Some(initial)));
        let target = {
            let renders = renders.clone();
            move || {
                seed_domain_service(repository.clone());
                Cache::provide();
                let mut cache = consume_context::<Cache>();
                if let Some(initial) = initial.take() {
                    cache.exercises.set(initial);
                    provide_context(renders.clone());
                    spawn(async move { cache.load_exercises().await });
                }
                rsx! { ExercisesReader {} }
            }
        };
        render_settled(target);
        renders.get()
    }

    #[component]
    fn ExercisesReader() -> Element {
        let renders = consume_context::<std::rc::Rc<std::cell::Cell<usize>>>();
        renders.set(renders.get() + 1);
        let _ = consume_context::<Cache>().exercises.read();
        rsx! { div { "data-testid": "reader", "rendered" } }
    }

    fn exercise() -> domain::Exercise {
        domain::Exercise {
            id: 1.into(),
            name: domain::Name::new("A").unwrap(),
            notes: String::new(),
            muscles: vec![],
            force: None,
            mechanic: None,
            laterality: None,
            assistance: None,
            equipment: vec![],
            category: None,
        }
    }

    #[test]
    fn test_loading_a_collection_completes_without_settling_the_dom() {
        let repository = seeded();
        let reported = std::rc::Rc::new(std::cell::RefCell::new(String::new()));
        let started = std::rc::Rc::new(std::cell::Cell::new(false));
        let target = {
            let reported = reported.clone();
            move || {
                seed_domain_service(repository.clone());
                Cache::provide();
                let cache = consume_context::<Cache>();
                if !started.replace(true) {
                    let reported = reported.clone();
                    spawn(async move {
                        cache.load_exercises().await;
                        *reported.borrow_mut() = state(&cache.exercises.read());
                    });
                }
                rsx! { div { "data-testid": "cache", "rendered" } }
            }
        };
        render_settled(target);

        assert_eq!(*reported.borrow(), "ready");
    }
}
