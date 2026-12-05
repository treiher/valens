#![allow(clippy::missing_errors_doc)]

use std::collections::BTreeMap;

use chrono::NaiveDate;
use indexed_db_futures::{
    DeserialiseFromJs, KeyPath, SerialiseToJs, database::Database, error::OpenDbError, prelude::*,
    primitive::TryToJs, transaction::TransactionMode,
};
use log::{debug, warn};
use strum::AsRefStr;
use thiserror;
use uuid::Uuid;
use valens_domain as domain;

#[derive(Clone)]
pub struct IndexedDB;

/// A database connection which is closed when it goes out of scope.
///
/// An open connection blocks the upgrade and the deletion of the database.
struct Connection(Database);

impl std::ops::Deref for Connection {
    type Target = Database;

    fn deref(&self) -> &Self::Target {
        &self.0
    }
}

impl Drop for Connection {
    fn drop(&mut self) {
        self.0.clone().close();
    }
}

impl IndexedDB {
    async fn open(&self) -> Result<Connection, OpenDbError> {
        Database::open("valens")
            .with_version(5u8)
            .with_on_blocked(|event| {
                debug!("upgrade of database blocked: {event:?}");
                Ok(())
            })
            .with_on_upgrade_needed(|event, db| {
                if event.old_version() < 1.0 {
                    db.create_object_store(Store::App).build()?;
                    db.create_object_store(Store::BodyWeight)
                        .with_key_path(KeyPath::One("date"))
                        .build()?;
                    db.create_object_store(Store::BodyFat)
                        .with_key_path(KeyPath::One("date"))
                        .build()?;
                    db.create_object_store(Store::Period)
                        .with_key_path(KeyPath::One("date"))
                        .build()?;
                    db.create_object_store(Store::Exercises)
                        .with_key_path(KeyPath::One("id"))
                        .build()?;
                    db.create_object_store(Store::Routines)
                        .with_key_path(KeyPath::One("id"))
                        .build()?;
                    db.create_object_store(Store::TrainingSessions)
                        .with_key_path(KeyPath::One("id"))
                        .build()?;
                }
                if event.old_version() < 2.0 {
                    db.create_object_store(Store::Schedule).build()?;
                }
                if event.old_version() < 3.0 {
                    db.create_object_store(Store::ETags).build()?;
                }
                if event.old_version() >= 3.0 && event.old_version() < 5.0 {
                    // Discard the ETags, so that the next sync returns the full data instead of a
                    // 304 for data whose format has changed.
                    db.delete_object_store(Store::ETags.as_ref())?;
                    db.create_object_store(Store::ETags).build()?;
                }
                if event.old_version() >= 1.0 && event.old_version() < 5.0 {
                    // Discard the routines and training sessions, whose format has changed.
                    db.delete_object_store(Store::Routines.as_ref())?;
                    db.create_object_store(Store::Routines)
                        .with_key_path(KeyPath::One("id"))
                        .build()?;
                    db.delete_object_store(Store::TrainingSessions.as_ref())?;
                    db.create_object_store(Store::TrainingSessions)
                        .with_key_path(KeyPath::One("id"))
                        .build()?;
                }
                Ok(())
            })
            .await
            .map(Connection)
    }

    pub async fn get<K, R, V>(&self, object_store: Store, key: &K) -> Result<R, String>
    where
        K: serde::Serialize + TryToJs,
        R: TryFrom<V>,
        V: for<'de> serde::Deserialize<'de>,
        <R as TryFrom<V>>::Error: std::error::Error,
    {
        async {
            let db = IndexedDB.open().await?;
            let transaction = db
                .transaction(object_store.as_ref())
                .with_mode(TransactionMode::Readonly)
                .build()?;
            let store = transaction.object_store(object_store.as_ref())?;
            Ok(R::try_from(
                store
                    .get(key)
                    .serde()?
                    .await?
                    .ok_or(IndexedDBError::ObjectNotFound)?,
            )?)
        }
        .await
        .map_err(|err: Box<dyn std::error::Error>| err.to_string())
    }

    pub async fn get_all<R, V>(
        &self,
        object_store: Store,
    ) -> Result<Vec<R>, Box<dyn std::error::Error>>
    where
        R: TryFrom<V>,
        V: DeserialiseFromJs,
        <R as TryFrom<V>>::Error: std::error::Error + 'static,
    {
        async {
            let db = IndexedDB.open().await?;
            let transaction = db
                .transaction(object_store.as_ref())
                .with_mode(TransactionMode::Readonly)
                .build()?;
            let store = transaction.object_store(object_store.as_ref())?;
            let mut r = vec![];
            for e in store.get_all().serde()?.await? {
                r.push(R::try_from(e?)?);
            }
            Ok(r)
        }
        .await
    }

    pub async fn add<V: serde::Serialize, R>(
        &self,
        object_store: Store,
        value: V,
        result: R,
    ) -> Result<R, Box<dyn std::error::Error>> {
        async {
            let db = self.open().await?;
            let transaction = db
                .transaction(object_store.as_ref())
                .with_mode(TransactionMode::Readwrite)
                .build()?;
            let store = transaction.object_store(object_store.as_ref())?;
            store.add(value).serde()?.await?;
            transaction.commit().await?;
            Ok(result)
        }
        .await
    }

    pub async fn put<V: serde::Serialize, R>(
        &self,
        object_store: Store,
        value: V,
        result: R,
    ) -> Result<R, Box<dyn std::error::Error>> {
        async {
            let db = self.open().await?;
            let transaction = db
                .transaction(object_store.as_ref())
                .with_mode(TransactionMode::Readwrite)
                .build()?;
            let store = transaction.object_store(object_store.as_ref())?;
            store.put(value).serde()?.await?;
            transaction.commit().await?;
            Ok(result)
        }
        .await
    }

    pub async fn replace_all<'a, V: 'a, T: From<&'a V> + serde::Serialize, R>(
        &self,
        object_store: Store,
        values: &'a [V],
        result: R,
    ) -> Result<R, String> {
        async {
            let db = self.open().await?;
            let transaction = db
                .transaction(object_store.as_ref())
                .with_mode(TransactionMode::Readwrite)
                .build()?;
            let store = transaction.object_store(object_store.as_ref())?;
            store.clear()?;
            for value in values {
                store.put(T::from(value)).serde()?.await?;
            }
            transaction.commit().await?;
            Ok(result)
        }
        .await
        .map_err(|err: Box<dyn std::error::Error>| err.to_string())
    }

    pub async fn delete<K: serde::Serialize + SerialiseToJs + TryToJs>(
        &self,
        object_store: Store,
        key: K,
    ) -> Result<(), Box<dyn std::error::Error>> {
        async {
            let db = self.open().await?;
            let transaction = db
                .transaction(object_store.as_ref())
                .with_mode(TransactionMode::Readwrite)
                .build()?;
            let store = transaction.object_store(object_store.as_ref())?;
            store.delete(key).serde()?.await?;
            transaction.commit().await?;
            Ok(())
        }
        .await
    }

    pub async fn clear_app_data(&self) -> Result<(), String> {
        async {
            let db = IndexedDB.open().await?;
            for os in [Store::App] {
                let transaction = db
                    .transaction(os.as_ref())
                    .with_mode(TransactionMode::Readwrite)
                    .build()?;
                let store = transaction.object_store(os.as_ref())?;
                store.clear()?.await?;
                transaction.commit().await?;
            }
            Ok(())
        }
        .await
        .map_err(|err: Box<dyn std::error::Error>| err.to_string())
    }

    pub async fn clear_session_dependent_data(&self) -> Result<(), Box<dyn std::error::Error>> {
        async {
            let db = IndexedDB.open().await?;
            // Clear the ETags first so a failure partway through leaves data without an ETag
            // (triggering a full re-download) rather than an ETag without data (a stale 304).
            for os in [
                Store::ETags,
                Store::BodyWeight,
                Store::BodyFat,
                Store::Period,
                Store::Exercises,
                Store::Routines,
                Store::Schedule,
                Store::TrainingSessions,
            ] {
                let transaction = db
                    .transaction(os.as_ref())
                    .with_mode(TransactionMode::Readwrite)
                    .build()?;
                let store = transaction.object_store(os.as_ref())?;
                store.clear()?.await?;
                transaction.commit().await?;
            }
            Ok(())
        }
        .await
    }

    pub async fn write_session(&self, user: &domain::User) -> Result<(), String> {
        async {
            let db = self.open().await?;
            let transaction = db
                .transaction(Store::App.as_ref())
                .with_mode(TransactionMode::Readwrite)
                .build()?;
            let store = transaction.object_store(Store::App.as_ref())?;
            store
                .put(User::from(user))
                .with_key("session".to_string())
                .serde()?
                .await?;
            transaction.commit().await?;
            Ok(())
        }
        .await
        .map_err(|err: Box<dyn std::error::Error>| err.to_string())
    }

    pub async fn read_etag(&self, collection: &str) -> Result<Option<String>, String> {
        async {
            let db = self.open().await?;
            let transaction = db
                .transaction(Store::ETags.as_ref())
                .with_mode(TransactionMode::Readonly)
                .build()?;
            let store = transaction.object_store(Store::ETags.as_ref())?;
            let etag: Option<String> = store.get(collection).serde()?.await?;
            Ok(etag)
        }
        .await
        .map_err(|err: Box<dyn std::error::Error>| err.to_string())
    }

    pub async fn write_etag(&self, collection: &str, etag: &str) -> Result<(), String> {
        async {
            let db = self.open().await?;
            let transaction = db
                .transaction(Store::ETags.as_ref())
                .with_mode(TransactionMode::Readwrite)
                .build()?;
            let store = transaction.object_store(Store::ETags.as_ref())?;
            store
                .put(etag.to_string())
                .with_key(collection.to_string())
                .serde()?
                .await?;
            transaction.commit().await?;
            Ok(())
        }
        .await
        .map_err(|err: Box<dyn std::error::Error>| err.to_string())
    }

    pub async fn write_body_weight(
        &self,
        body_weight: &[domain::BodyWeight],
    ) -> Result<(), String> {
        IndexedDB
            .replace_all::<_, BodyWeight, _>(Store::BodyWeight, body_weight, ())
            .await
    }

    pub async fn write_body_fat(&self, body_fat: &[domain::BodyFat]) -> Result<(), String> {
        IndexedDB
            .replace_all::<_, BodyFat, _>(Store::BodyFat, body_fat, ())
            .await
    }

    pub async fn write_period(&self, period: &[domain::Period]) -> Result<(), String> {
        IndexedDB
            .replace_all::<_, Period, _>(Store::Period, period, ())
            .await
    }

    pub async fn write_exercises(&self, exercises: &[domain::Exercise]) -> Result<(), String> {
        IndexedDB
            .replace_all::<_, Exercise, _>(Store::Exercises, exercises, ())
            .await
    }

    pub async fn write_routines(&self, routines: &[domain::Routine]) -> Result<(), String> {
        IndexedDB
            .replace_all::<_, Routine, _>(Store::Routines, routines, ())
            .await
    }

    pub async fn write_schedule(&self, schedule: &domain::Schedule) -> Result<(), String> {
        async {
            let db = self.open().await?;
            let transaction = db
                .transaction(Store::Schedule.as_ref())
                .with_mode(TransactionMode::Readwrite)
                .build()?;
            let store = transaction.object_store(Store::Schedule.as_ref())?;
            store
                .put(Schedule::from(schedule))
                .with_key("schedule".to_string())
                .serde()?
                .await?;
            transaction.commit().await?;
            Ok(())
        }
        .await
        .map_err(|err: Box<dyn std::error::Error>| err.to_string())
    }

    pub async fn write_training_sessions(
        &self,
        training_sessions: &[domain::TrainingSession],
    ) -> Result<(), String> {
        IndexedDB
            .replace_all::<_, TrainingSession, _>(Store::TrainingSessions, training_sessions, ())
            .await
    }

    pub async fn write_routine(&self, routine: &domain::Routine) -> Result<(), String> {
        self.put(Store::Routines, Routine::from(routine), ())
            .await
            .map_err(|err| err.to_string())
    }

    pub async fn write_training_session(
        &self,
        training_session: &domain::TrainingSession,
    ) -> Result<(), String> {
        self.put(
            Store::TrainingSessions,
            TrainingSession::from(training_session),
            (),
        )
        .await
        .map_err(|err| err.to_string())
    }
}

impl crate::cached_rest::Cache for IndexedDB {
    async fn read_etag(&self, collection: &str) -> Result<Option<String>, String> {
        IndexedDB::read_etag(self, collection).await
    }

    async fn write_etag(&self, collection: &str, etag: &str) -> Result<(), String> {
        IndexedDB::write_etag(self, collection, etag).await
    }

    async fn write_session(&self, user: &domain::User) -> Result<(), String> {
        IndexedDB::write_session(self, user).await
    }

    async fn clear_session_dependent_data(&self) -> Result<(), Box<dyn std::error::Error>> {
        IndexedDB::clear_session_dependent_data(self).await
    }

    async fn write_body_weight(&self, body_weight: &[domain::BodyWeight]) -> Result<(), String> {
        IndexedDB::write_body_weight(self, body_weight).await
    }

    async fn write_body_fat(&self, body_fat: &[domain::BodyFat]) -> Result<(), String> {
        IndexedDB::write_body_fat(self, body_fat).await
    }

    async fn write_period(&self, period: &[domain::Period]) -> Result<(), String> {
        IndexedDB::write_period(self, period).await
    }

    async fn write_exercises(&self, exercises: &[domain::Exercise]) -> Result<(), String> {
        IndexedDB::write_exercises(self, exercises).await
    }

    async fn write_routines(&self, routines: &[domain::Routine]) -> Result<(), String> {
        IndexedDB::write_routines(self, routines).await
    }

    async fn write_schedule(&self, schedule: &domain::Schedule) -> Result<(), String> {
        IndexedDB::write_schedule(self, schedule).await
    }

    async fn write_training_sessions(
        &self,
        training_sessions: &[domain::TrainingSession],
    ) -> Result<(), String> {
        IndexedDB::write_training_sessions(self, training_sessions).await
    }

    async fn write_routine(&self, routine: &domain::Routine) -> Result<(), String> {
        IndexedDB::write_routine(self, routine).await
    }

    async fn write_training_session(
        &self,
        training_session: &domain::TrainingSession,
    ) -> Result<(), String> {
        IndexedDB::write_training_session(self, training_session).await
    }
}

#[expect(clippy::unused_async_trait_impl)]
impl domain::SessionRepository for IndexedDB {
    async fn request_session(&self, _: domain::Name) -> Result<domain::User, domain::ReadError> {
        panic!("unsupported")
    }

    async fn initialize_session(&self) -> Result<domain::User, domain::ReadError> {
        let user = async {
            let db = IndexedDB.open().await?;
            let transaction = db
                .transaction(Store::App.as_ref())
                .with_mode(TransactionMode::Readwrite)
                .build()?;
            let store = transaction.object_store(Store::App.as_ref())?;
            let user: Option<User> = store.get("session").serde()?.await?;
            Ok::<Option<User>, Box<dyn std::error::Error>>(user)
        }
        .await?;

        Ok(user
            .ok_or(domain::ReadError::Storage(domain::StorageError::NoSession))?
            .try_into()
            .map_err(Box::from)?)
    }

    async fn sync_session(&self) -> Result<Option<domain::User>, domain::SyncError> {
        panic!("unsupported")
    }

    async fn delete_session(&self) -> Result<domain::SignOut, domain::DeleteError> {
        async {
            let db = IndexedDB.open().await?;
            let transaction = db
                .transaction(Store::App.as_ref())
                .with_mode(TransactionMode::Readwrite)
                .build()?;
            let store = transaction.object_store(Store::App.as_ref())?;
            store.delete("session").serde()?.await?;
            transaction.commit().await?;
            Ok(domain::SignOut::Complete)
        }
        .await
        .map_err(domain::DeleteError::Other)
    }
}

#[expect(clippy::unused_async_trait_impl)]
impl domain::UserRepository for IndexedDB {
    async fn read_users(&self) -> Result<Vec<domain::User>, domain::ReadError> {
        panic!("unsupported")
    }

    async fn create_user(
        &self,
        _name: domain::Name,
        _sex: domain::Sex,
        _height: Option<u8>,
        _role: domain::Role,
    ) -> Result<domain::User, domain::CreateError> {
        panic!("unsupported")
    }

    async fn replace_user(&self, _: domain::User) -> Result<domain::User, domain::UpdateError> {
        panic!("unsupported")
    }

    async fn update_user(
        &self,
        _: domain::UserID,
        _: domain::Name,
        _: domain::Sex,
        _: Option<u8>,
    ) -> Result<domain::User, domain::UpdateError> {
        panic!("unsupported")
    }

    async fn delete_user(&self, _: domain::UserID) -> Result<(), domain::DeleteError> {
        panic!("unsupported")
    }
}

#[expect(clippy::unused_async_trait_impl)]
impl domain::BodyWeightRepository for IndexedDB {
    async fn sync_body_weight(&self) -> Result<Vec<domain::BodyWeight>, domain::SyncError> {
        panic!("unsupported")
    }

    async fn read_body_weight(&self) -> Result<Vec<domain::BodyWeight>, domain::ReadError> {
        Ok(IndexedDB
            .get_all::<domain::BodyWeight, BodyWeight>(Store::BodyWeight)
            .await?)
    }

    async fn create_body_weight(
        &self,
        body_weight: domain::BodyWeight,
    ) -> Result<domain::BodyWeight, domain::CreateError> {
        Ok(IndexedDB
            .add(
                Store::BodyWeight,
                BodyWeight::from(&body_weight),
                body_weight,
            )
            .await?)
    }

    async fn replace_body_weight(
        &self,
        body_weight: domain::BodyWeight,
    ) -> Result<domain::BodyWeight, domain::UpdateError> {
        Ok(IndexedDB
            .put(
                Store::BodyWeight,
                BodyWeight::from(&body_weight),
                body_weight,
            )
            .await?)
    }

    async fn delete_body_weight(&self, date: NaiveDate) -> Result<(), domain::DeleteError> {
        Ok(IndexedDB
            .delete(Store::BodyWeight, date.to_string())
            .await?)
    }
}

#[expect(clippy::unused_async_trait_impl)]
impl domain::BodyFatRepository for IndexedDB {
    async fn sync_body_fat(&self) -> Result<Vec<domain::BodyFat>, domain::SyncError> {
        panic!("unsupported")
    }

    async fn read_body_fat(&self) -> Result<Vec<domain::BodyFat>, domain::ReadError> {
        Ok(IndexedDB
            .get_all::<domain::BodyFat, BodyFat>(Store::BodyFat)
            .await?)
    }

    async fn create_body_fat(
        &self,
        body_fat: domain::BodyFat,
    ) -> Result<domain::BodyFat, domain::CreateError> {
        Ok(IndexedDB
            .add(Store::BodyFat, BodyFat::from(&body_fat), body_fat)
            .await?)
    }

    async fn replace_body_fat(
        &self,
        body_fat: domain::BodyFat,
    ) -> Result<domain::BodyFat, domain::UpdateError> {
        Ok(IndexedDB
            .put(Store::BodyFat, BodyFat::from(&body_fat), body_fat)
            .await?)
    }

    async fn delete_body_fat(&self, date: NaiveDate) -> Result<(), domain::DeleteError> {
        Ok(IndexedDB.delete(Store::BodyFat, date.to_string()).await?)
    }
}

#[expect(clippy::unused_async_trait_impl)]
impl domain::PeriodRepository for IndexedDB {
    async fn sync_period(&self) -> Result<Vec<domain::Period>, domain::SyncError> {
        panic!("unsupported")
    }

    async fn read_period(&self) -> Result<Vec<domain::Period>, domain::ReadError> {
        Ok(IndexedDB
            .get_all::<domain::Period, Period>(Store::Period)
            .await?)
    }

    async fn create_period(
        &self,
        period: domain::Period,
    ) -> Result<domain::Period, domain::CreateError> {
        Ok(IndexedDB
            .add(Store::Period, Period::from(&period), period)
            .await?)
    }

    async fn replace_period(
        &self,
        period: domain::Period,
    ) -> Result<domain::Period, domain::UpdateError> {
        Ok(IndexedDB
            .put(Store::Period, Period::from(&period), period)
            .await?)
    }

    async fn delete_period(&self, date: NaiveDate) -> Result<(), domain::DeleteError> {
        Ok(IndexedDB.delete(Store::Period, date.to_string()).await?)
    }
}

#[expect(clippy::unused_async_trait_impl)]
impl domain::ExerciseRepository for IndexedDB {
    async fn sync_exercises(&self) -> Result<Vec<domain::Exercise>, domain::SyncError> {
        panic!("unsupported")
    }

    async fn read_exercises(&self) -> Result<Vec<domain::Exercise>, domain::ReadError> {
        Ok(IndexedDB
            .get_all::<domain::Exercise, Exercise>(Store::Exercises)
            .await?)
    }

    async fn create_exercise(
        &self,
        _name: domain::Name,
        _notes: String,
        _muscles: Vec<domain::ExerciseMuscle>,
        _force: Option<domain::Force>,
        _mechanic: Option<domain::Mechanic>,
        _laterality: Option<domain::Laterality>,
        _assistance: Option<domain::Assistance>,
        _equipment: Vec<domain::Equipment>,
        _category: Option<domain::Category>,
    ) -> Result<domain::Exercise, domain::CreateError> {
        panic!("unsupported")
    }

    async fn replace_exercise(
        &self,
        exercise: domain::Exercise,
    ) -> Result<domain::Exercise, domain::UpdateError> {
        Ok(IndexedDB
            .put(Store::Exercises, Exercise::from(&exercise), exercise)
            .await?)
    }

    async fn delete_exercise(&self, id: domain::ExerciseID) -> Result<(), domain::DeleteError> {
        Ok(IndexedDB.delete(Store::Exercises, id.to_string()).await?)
    }
}

#[expect(clippy::unused_async_trait_impl)]
impl domain::RoutineRepository for IndexedDB {
    async fn sync_routines(&self) -> Result<Vec<domain::Routine>, domain::SyncError> {
        panic!("unsupported")
    }

    async fn read_routines(&self) -> Result<Vec<domain::Routine>, domain::ReadError> {
        Ok(IndexedDB
            .get_all::<domain::Routine, Routine>(Store::Routines)
            .await?)
    }

    async fn create_routine(
        &self,
        _name: domain::Name,
        _notes: String,
        _sections: Vec<domain::RoutinePart>,
    ) -> Result<domain::Routine, domain::CreateError> {
        panic!("unsupported")
    }

    async fn modify_routine(
        &self,
        id: domain::RoutineID,
        name: Option<domain::Name>,
        notes: Option<String>,
        archived: Option<bool>,
        sections: Option<Vec<domain::RoutinePart>>,
    ) -> Result<domain::Routine, domain::UpdateError> {
        let mut routine = IndexedDB
            .get::<String, domain::Routine, Routine>(Store::Routines, &id.to_string())
            .await
            .map_err(Box::from)?;

        if let Some(name) = name {
            routine.name = name;
        }
        if let Some(notes) = notes {
            routine.notes = notes;
        }
        if let Some(archived) = archived {
            routine.archived = archived;
        }
        if let Some(sections) = sections {
            routine.sections = sections;
        }

        Ok(IndexedDB
            .put(Store::Routines, Routine::from(&routine), routine)
            .await?)
    }

    async fn delete_routine(&self, id: domain::RoutineID) -> Result<(), domain::DeleteError> {
        Ok(IndexedDB.delete(Store::Routines, id.to_string()).await?)
    }
}

#[expect(clippy::unused_async_trait_impl)]
impl domain::ScheduleRepository for IndexedDB {
    async fn sync_schedule(&self) -> Result<domain::Schedule, domain::SyncError> {
        panic!("unsupported")
    }

    async fn read_schedule(&self) -> Result<domain::Schedule, domain::ReadError> {
        let schedule = async {
            let db = IndexedDB.open().await?;
            let transaction = db
                .transaction(Store::Schedule.as_ref())
                .with_mode(TransactionMode::Readonly)
                .build()?;
            let store = transaction.object_store(Store::Schedule.as_ref())?;
            let schedule: Option<Schedule> = store.get("schedule").serde()?.await?;
            Ok::<Option<Schedule>, Box<dyn std::error::Error>>(schedule)
        }
        .await?;

        Ok(schedule
            .map(domain::Schedule::try_from)
            .transpose()
            .map_err(Box::from)?
            .unwrap_or_default())
    }

    async fn replace_schedule(
        &self,
        schedule: domain::Schedule,
    ) -> Result<domain::Schedule, domain::UpdateError> {
        IndexedDB
            .write_schedule(&schedule)
            .await
            .map_err(|err| domain::UpdateError::Other(err.into()))?;
        Ok(schedule)
    }
}

#[expect(clippy::unused_async_trait_impl)]
impl domain::TrainingSessionRepository for IndexedDB {
    async fn sync_training_sessions(
        &self,
    ) -> Result<Vec<domain::TrainingSession>, domain::SyncError> {
        panic!("unsupported")
    }

    async fn read_training_sessions(
        &self,
    ) -> Result<Vec<domain::TrainingSession>, domain::ReadError> {
        Ok(IndexedDB
            .get_all::<domain::TrainingSession, TrainingSession>(Store::TrainingSessions)
            .await?)
    }

    async fn create_training_session(
        &self,
        _routine_id: domain::RoutineID,
        _date: NaiveDate,
        _notes: String,
        _elements: Vec<domain::TrainingSessionElement>,
    ) -> Result<domain::TrainingSession, domain::CreateError> {
        panic!("unsupported")
    }

    async fn modify_training_session(
        &self,
        id: domain::TrainingSessionID,
        notes: Option<String>,
        elements: Option<Vec<domain::TrainingSessionElement>>,
        exercise_notes: Option<BTreeMap<domain::ExerciseID, String>>,
        exercise_measurements: Option<
            BTreeMap<(domain::ExerciseID, domain::Side), domain::Measurement>,
        >,
    ) -> Result<domain::TrainingSession, domain::UpdateError> {
        let mut training_session = IndexedDB
            .get::<String, domain::TrainingSession, TrainingSession>(
                Store::TrainingSessions,
                &id.to_string(),
            )
            .await
            .map_err(Box::from)?;

        if let Some(notes) = notes {
            training_session.notes = notes;
        }
        if let Some(elements) = elements {
            training_session.elements = elements;
        }
        if let Some(exercise_notes) = exercise_notes {
            training_session.exercise_notes = exercise_notes;
        }
        if let Some(exercise_measurements) = exercise_measurements {
            training_session.exercise_measurements = exercise_measurements;
        }

        Ok(IndexedDB
            .put(
                Store::TrainingSessions,
                TrainingSession::from(&training_session),
                training_session,
            )
            .await?)
    }

    async fn delete_training_session(
        &self,
        id: domain::TrainingSessionID,
    ) -> Result<(), domain::DeleteError> {
        Ok(IndexedDB
            .delete(Store::TrainingSessions, id.to_string())
            .await?)
    }
}

#[derive(thiserror::Error, Debug)]
pub enum IndexedDBError {
    #[error("object not found")]
    ObjectNotFound,
    #[error(transparent)]
    IDBError(#[from] indexed_db_futures::error::Error),
    #[error(transparent)]
    IDBOpenDBError(#[from] indexed_db_futures::error::OpenDbError),
    #[error(transparent)]
    Other(#[from] anyhow::Error),
}

#[derive(AsRefStr)]
pub enum Store {
    #[strum(serialize = "app")]
    App,
    #[strum(serialize = "body_weight")]
    BodyWeight,
    #[strum(serialize = "body_fat")]
    BodyFat,
    #[strum(serialize = "period")]
    Period,
    #[strum(serialize = "exercises")]
    Exercises,
    #[strum(serialize = "routines")]
    Routines,
    #[strum(serialize = "schedule")]
    Schedule,
    #[strum(serialize = "training_sessions")]
    TrainingSessions,
    #[strum(serialize = "etags")]
    ETags,
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq, Eq)]
pub struct User {
    pub id: Uuid,
    pub name: String,
    pub sex: u8,
    #[serde(default)]
    pub height: Option<u8>,
    #[serde(default)]
    pub role: u8,
}

impl From<domain::User> for User {
    fn from(value: domain::User) -> Self {
        Self::from(&value)
    }
}

impl From<&domain::User> for User {
    fn from(value: &domain::User) -> Self {
        Self {
            id: *value.id,
            name: value.name.to_string(),
            sex: value.sex as u8,
            height: value.height,
            role: value.role as u8,
        }
    }
}

impl TryFrom<User> for domain::User {
    type Error = domain::NameError;

    fn try_from(value: User) -> Result<Self, Self::Error> {
        Ok(Self {
            id: value.id.into(),
            name: domain::Name::new(&value.name)?,
            sex: value.sex.into(),
            height: value.height,
            role: value.role.into(),
        })
    }
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
pub struct BodyWeight {
    pub date: NaiveDate,
    pub weight: f32,
}

impl From<domain::BodyWeight> for BodyWeight {
    fn from(value: domain::BodyWeight) -> Self {
        Self::from(&value)
    }
}

impl From<&domain::BodyWeight> for BodyWeight {
    fn from(value: &domain::BodyWeight) -> Self {
        Self {
            date: value.date,
            weight: value.weight,
        }
    }
}

impl From<BodyWeight> for domain::BodyWeight {
    fn from(value: BodyWeight) -> Self {
        Self {
            date: value.date,
            weight: value.weight,
        }
    }
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq, Eq)]
struct BodyFat {
    pub date: NaiveDate,
    pub chest: Option<u8>,
    pub abdominal: Option<u8>,
    pub thigh: Option<u8>,
    pub tricep: Option<u8>,
    pub subscapular: Option<u8>,
    pub suprailiac: Option<u8>,
    pub midaxillary: Option<u8>,
}

impl From<domain::BodyFat> for BodyFat {
    fn from(value: domain::BodyFat) -> Self {
        Self::from(&value)
    }
}

impl From<&domain::BodyFat> for BodyFat {
    fn from(value: &domain::BodyFat) -> Self {
        Self {
            date: value.date,
            chest: value.chest,
            abdominal: value.abdominal,
            thigh: value.thigh,
            tricep: value.tricep,
            subscapular: value.subscapular,
            suprailiac: value.suprailiac,
            midaxillary: value.midaxillary,
        }
    }
}

impl From<BodyFat> for domain::BodyFat {
    fn from(value: BodyFat) -> Self {
        Self {
            date: value.date,
            chest: value.chest,
            abdominal: value.abdominal,
            thigh: value.thigh,
            tricep: value.tricep,
            subscapular: value.subscapular,
            suprailiac: value.suprailiac,
            midaxillary: value.midaxillary,
        }
    }
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq, Eq)]
pub struct Period {
    pub date: NaiveDate,
    pub intensity: u8,
}

impl From<domain::Period> for Period {
    fn from(value: domain::Period) -> Self {
        Self::from(&value)
    }
}

impl From<&domain::Period> for Period {
    fn from(value: &domain::Period) -> Self {
        Self {
            date: value.date,
            intensity: value.intensity as u8,
        }
    }
}

impl TryFrom<Period> for domain::Period {
    type Error = domain::IntensityError;

    fn try_from(value: Period) -> Result<Self, Self::Error> {
        Ok(Self {
            date: value.date,
            intensity: domain::Intensity::try_from(value.intensity)?,
        })
    }
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq, Eq)]
pub struct Exercise {
    pub id: Uuid,
    pub name: String,
    #[serde(default)]
    pub notes: Option<String>,
    pub muscles: Vec<ExerciseMuscle>,
    #[serde(default)]
    pub force: Option<u8>,
    #[serde(default)]
    pub mechanic: Option<u8>,
    #[serde(default)]
    pub laterality: Option<u8>,
    #[serde(default)]
    pub assistance: Option<u8>,
    #[serde(default)]
    pub equipment: Vec<u8>,
    #[serde(default)]
    pub category: Option<u8>,
}

impl From<domain::Exercise> for Exercise {
    fn from(value: domain::Exercise) -> Self {
        Self {
            id: *value.id,
            name: value.name.to_string(),
            notes: Some(value.notes),
            muscles: value
                .muscles
                .into_iter()
                .map(ExerciseMuscle::from)
                .collect(),
            force: value.force.map(|v| v as u8),
            mechanic: value.mechanic.map(|v| v as u8),
            laterality: value.laterality.map(|v| v as u8),
            assistance: value.assistance.map(|v| v as u8),
            equipment: value.equipment.into_iter().map(|v| v as u8).collect(),
            category: value.category.map(|v| v as u8),
        }
    }
}

impl From<&domain::Exercise> for Exercise {
    fn from(value: &domain::Exercise) -> Self {
        Self {
            id: *value.id,
            name: value.name.to_string(),
            notes: Some(value.notes.clone()),
            muscles: value
                .muscles
                .iter()
                .cloned()
                .map(ExerciseMuscle::from)
                .collect(),
            force: value.force.map(|v| v as u8),
            mechanic: value.mechanic.map(|v| v as u8),
            laterality: value.laterality.map(|v| v as u8),
            assistance: value.assistance.map(|v| v as u8),
            equipment: value.equipment.iter().map(|v| *v as u8).collect(),
            category: value.category.map(|v| v as u8),
        }
    }
}

impl TryFrom<Exercise> for domain::Exercise {
    type Error = ExerciseError;

    fn try_from(value: Exercise) -> Result<Self, Self::Error> {
        Ok(Self {
            id: value.id.into(),
            name: domain::Name::new(&value.name)?,
            notes: value.notes.unwrap_or_default(),
            muscles: value
                .muscles
                .into_iter()
                .map(ExerciseMuscle::decode)
                .filter_map(Result::transpose)
                .collect::<Result<Vec<domain::ExerciseMuscle>, domain::MuscleIDError>>()?,
            force: decode_property(value.force)?,
            mechanic: decode_property(value.mechanic)?,
            laterality: decode_property(value.laterality)?,
            assistance: decode_property(value.assistance)?,
            equipment: value
                .equipment
                .into_iter()
                .map(|e| domain::Equipment::try_from(e).map_err(From::from))
                .collect::<Result<Vec<domain::Equipment>, ExerciseError>>()?,
            category: decode_property(value.category)?,
        })
    }
}

#[derive(thiserror::Error, Debug, PartialEq)]
pub enum ExerciseError {
    #[error(transparent)]
    InvalidName(#[from] domain::NameError),
    #[error(transparent)]
    InvalidMuscle(#[from] domain::MuscleIDError),
    #[error(transparent)]
    InvalidForce(#[from] domain::ForceError),
    #[error(transparent)]
    InvalidMechanic(#[from] domain::MechanicError),
    #[error(transparent)]
    InvalidLaterality(#[from] domain::LateralityError),
    #[error(transparent)]
    InvalidAssistance(#[from] domain::AssistanceError),
    #[error(transparent)]
    InvalidEquipment(#[from] domain::EquipmentError),
    #[error(transparent)]
    InvalidCategory(#[from] domain::CategoryError),
}

fn decode_property<T: TryFrom<u8>>(value: Option<u8>) -> Result<Option<T>, T::Error> {
    value.map(T::try_from).transpose()
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq, Eq)]
pub struct ExerciseMuscle {
    pub muscle_id: u8,
    pub stimulus: u32,
    #[serde(default)]
    pub stretch: u32,
}

impl From<domain::ExerciseMuscle> for ExerciseMuscle {
    fn from(value: domain::ExerciseMuscle) -> Self {
        Self {
            muscle_id: value.muscle_id as u8,
            stimulus: *value.stimulus,
            stretch: *value.stretch,
        }
    }
}

impl ExerciseMuscle {
    /// Read a value out of range as zero and drop an entry left with neither value.
    fn decode(self) -> Result<Option<domain::ExerciseMuscle>, domain::MuscleIDError> {
        let muscle_id = domain::MuscleID::try_from(self.muscle_id)?;
        let stimulus = decode_stimulus(self.stimulus, "invalid stimulus in stored muscle");
        let stretch = decode_stimulus(self.stretch, "invalid stretch in stored muscle");
        if stimulus == domain::Stimulus::NONE && stretch == domain::Stimulus::NONE {
            warn!("muscle without stimulus and stretch in stored exercise");
            return Ok(None);
        }
        Ok(Some(domain::ExerciseMuscle {
            muscle_id,
            stimulus,
            stretch,
        }))
    }
}

fn decode_stimulus(value: u32, context: &str) -> domain::Stimulus {
    domain::Stimulus::new(value).unwrap_or_else(|e| {
        warn!("{context}: {e}");
        domain::Stimulus::NONE
    })
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
pub struct Routine {
    pub id: Uuid,
    pub name: String,
    pub notes: String,
    pub archived: bool,
    pub sections: Vec<RoutinePart>,
}

impl From<domain::Routine> for Routine {
    fn from(value: domain::Routine) -> Self {
        Self {
            id: *value.id,
            name: value.name.to_string(),
            notes: value.notes,
            archived: value.archived,
            sections: value.sections.into_iter().map(RoutinePart::from).collect(),
        }
    }
}

impl From<&domain::Routine> for Routine {
    fn from(value: &domain::Routine) -> Self {
        Self {
            id: *value.id,
            name: value.name.to_string(),
            notes: value.notes.clone(),
            archived: value.archived,
            sections: value
                .sections
                .iter()
                .cloned()
                .map(RoutinePart::from)
                .collect(),
        }
    }
}

impl TryFrom<Routine> for domain::Routine {
    type Error = domain::NameError;

    fn try_from(value: Routine) -> Result<Self, Self::Error> {
        Ok(Self {
            id: value.id.into(),
            name: domain::Name::new(&value.name)?,
            notes: value.notes,
            archived: value.archived,
            sections: value
                .sections
                .into_iter()
                .map(domain::RoutinePart::from)
                .collect(),
        })
    }
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
#[serde(untagged)]
pub enum RoutinePart {
    RoutineSection {
        rounds: u32,
        parts: Vec<RoutinePart>,
    },
    RoutineActivity {
        exercise_id: Option<Uuid>,
        reps: u32,
        tempo: Vec<u32>,
        weight: f32,
        rpe: f32,
        automatic: bool,
        /// Missing in records stored before the flag existed.
        #[serde(default)]
        countdown: Option<bool>,
        #[serde(default = "combined")]
        sides: u8,
    },
}

fn combined() -> u8 {
    domain::Sides::Combined as u8
}

impl From<domain::RoutinePart> for RoutinePart {
    fn from(value: domain::RoutinePart) -> Self {
        match value {
            domain::RoutinePart::RoutineSection { rounds, parts } => RoutinePart::RoutineSection {
                rounds: u32::from(rounds),
                parts: parts.into_iter().map(RoutinePart::from).collect(),
            },
            domain::RoutinePart::RoutineActivity {
                exercise_id,
                reps,
                tempo,
                weight,
                rpe,
                automatic,
                countdown,
                sides,
            } => RoutinePart::RoutineActivity {
                #[allow(clippy::cast_possible_truncation)]
                exercise_id: if exercise_id.is_nil() {
                    None
                } else {
                    Some(*exercise_id)
                },
                reps: u32::from(reps),
                tempo: tempo.phases().iter().copied().map(u32::from).collect(),
                weight: f32::from(weight),
                rpe: f32::from(rpe),
                automatic,
                countdown: Some(countdown),
                sides: sides as u8,
            },
        }
    }
}

impl From<RoutinePart> for domain::RoutinePart {
    fn from(value: RoutinePart) -> Self {
        match value {
            RoutinePart::RoutineSection { rounds, parts } => domain::RoutinePart::RoutineSection {
                rounds: unwrap_or_default_warn(
                    domain::Rounds::new(rounds),
                    "invalid rounds in stored routine",
                ),
                parts: parts.into_iter().map(domain::RoutinePart::from).collect(),
            },
            RoutinePart::RoutineActivity {
                exercise_id,
                reps,
                tempo,
                weight,
                rpe,
                automatic,
                countdown,
                sides,
            } => {
                let reps = unwrap_or_default_warn(
                    domain::Reps::new(reps),
                    "invalid reps in stored routine",
                );
                let tempo = to_tempo(&tempo, "invalid tempo in stored routine");
                domain::RoutinePart::RoutineActivity {
                    countdown: countdown.unwrap_or_else(|| {
                        exercise_id.is_some() && derived_countdown(reps, tempo, automatic)
                    }),
                    exercise_id: exercise_id.map_or_default(domain::ExerciseID::from),
                    reps,
                    tempo,
                    weight: unwrap_or_default_warn(
                        domain::Weight::new(weight),
                        "invalid weight in stored routine",
                    ),
                    rpe: unwrap_or_default_warn(
                        domain::RPE::new(rpe),
                        "invalid RPE in stored routine",
                    ),
                    automatic,
                    sides: unwrap_or_default_warn(
                        domain::Sides::try_from(sides),
                        "invalid sides in stored routine",
                    ),
                }
            }
        }
    }
}

/// The flag of a record without one, which is set for a hold and for an automatic set with reps
/// and a tempo, as both were counted down.
fn derived_countdown(reps: domain::Reps, tempo: domain::Tempo, automatic: bool) -> bool {
    domain::SetPacing::countdown_applies(tempo) && (automatic || reps.non_zero().is_none())
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
pub struct Schedule {
    pub rotations: Vec<Rotation>,
    pub entries: Vec<ScheduleEntry>,
}

impl From<&domain::Schedule> for Schedule {
    fn from(value: &domain::Schedule) -> Self {
        Self {
            rotations: value
                .rotations()
                .iter()
                .map(|(id, rotation)| Rotation {
                    id: **id,
                    name: rotation.name.to_string(),
                    routines: rotation.routines().iter().map(|r| **r).collect(),
                })
                .collect(),
            entries: value
                .entries()
                .iter()
                .map(|(weekday, slots)| ScheduleEntry {
                    weekday: u8::from(*weekday),
                    slots: slots.iter().copied().map(ScheduleSlot::from).collect(),
                })
                .collect(),
        }
    }
}

impl TryFrom<Schedule> for domain::Schedule {
    type Error = ScheduleError;

    fn try_from(value: Schedule) -> Result<Self, Self::Error> {
        let mut rotations = BTreeMap::new();
        for rotation in value.rotations {
            let previous = rotations.insert(
                domain::RotationID::from(rotation.id),
                domain::Rotation::new(
                    domain::Name::new(&rotation.name)?,
                    rotation
                        .routines
                        .into_iter()
                        .map(domain::RoutineID::from)
                        .collect(),
                )?,
            );
            if previous.is_some() {
                return Err(ScheduleError::DuplicateRotation);
            }
        }
        let mut entries = BTreeMap::new();
        for entry in value.entries {
            let previous = entries.insert(
                domain::Weekday::try_from(entry.weekday)?,
                entry
                    .slots
                    .into_iter()
                    .map(domain::ScheduleSlot::from)
                    .collect(),
            );
            if previous.is_some() {
                return Err(ScheduleError::DuplicateWeekday);
            }
        }
        Ok(domain::Schedule::new(rotations, entries)?)
    }
}

#[derive(thiserror::Error, Debug, PartialEq)]
pub enum ScheduleError {
    #[error("schedule must not contain duplicate rotations")]
    DuplicateRotation,
    #[error("schedule must not contain duplicate weekdays")]
    DuplicateWeekday,
    #[error(transparent)]
    InvalidName(#[from] domain::NameError),
    #[error(transparent)]
    InvalidRotation(#[from] domain::RotationError),
    #[error(transparent)]
    InvalidWeekday(#[from] domain::WeekdayError),
    #[error(transparent)]
    InvalidSchedule(#[from] domain::ScheduleError),
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
pub struct Rotation {
    pub id: Uuid,
    pub name: String,
    pub routines: Vec<Uuid>,
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
pub struct ScheduleEntry {
    pub weekday: u8,
    pub slots: Vec<ScheduleSlot>,
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, Copy, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum ScheduleSlot {
    Routine(Uuid),
    Rotation(Uuid),
}

impl From<domain::ScheduleSlot> for ScheduleSlot {
    fn from(value: domain::ScheduleSlot) -> Self {
        match value {
            domain::ScheduleSlot::Routine(id) => ScheduleSlot::Routine(*id),
            domain::ScheduleSlot::Rotation(id) => ScheduleSlot::Rotation(*id),
        }
    }
}

impl From<ScheduleSlot> for domain::ScheduleSlot {
    fn from(value: ScheduleSlot) -> Self {
        match value {
            ScheduleSlot::Routine(id) => domain::ScheduleSlot::Routine(id.into()),
            ScheduleSlot::Rotation(id) => domain::ScheduleSlot::Rotation(id.into()),
        }
    }
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
pub struct TrainingSessions(Vec<TrainingSession>);

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
pub struct TrainingSession {
    pub id: Uuid,
    pub routine_id: Uuid,
    pub date: NaiveDate,
    pub notes: String,
    pub elements: Vec<TrainingSessionElement>,
    #[serde(default)]
    pub exercise_notes: BTreeMap<Uuid, String>,
    #[serde(default)]
    pub exercise_measurements: Vec<ExerciseMeasurement>,
}

/// The measurement of an exercise and side, the unset side encoded as zero.
#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
pub struct ExerciseMeasurement {
    pub exercise_id: Uuid,
    pub side: u8,
    pub value: f64,
}

impl From<domain::TrainingSession> for TrainingSession {
    fn from(value: domain::TrainingSession) -> Self {
        Self {
            id: *value.id,
            routine_id: *value.routine_id,
            date: value.date,
            notes: value.notes,
            elements: value
                .elements
                .into_iter()
                .map(TrainingSessionElement::from)
                .collect(),
            exercise_notes: value
                .exercise_notes
                .into_iter()
                .map(|(k, v)| (*k, v))
                .collect(),
            exercise_measurements: encode_measurements(&value.exercise_measurements),
        }
    }
}

impl From<&domain::TrainingSession> for TrainingSession {
    fn from(value: &domain::TrainingSession) -> Self {
        Self {
            id: *value.id,
            routine_id: *value.routine_id,
            date: value.date,
            notes: value.notes.clone(),
            elements: value
                .elements
                .iter()
                .cloned()
                .map(TrainingSessionElement::from)
                .collect(),
            exercise_notes: value
                .exercise_notes
                .iter()
                .map(|(k, v)| (**k, v.clone()))
                .collect(),
            exercise_measurements: encode_measurements(&value.exercise_measurements),
        }
    }
}

impl From<TrainingSession> for domain::TrainingSession {
    fn from(value: TrainingSession) -> Self {
        Self {
            id: value.id.into(),
            routine_id: value.routine_id.into(),
            date: value.date,
            notes: value.notes,
            elements: value
                .elements
                .into_iter()
                .map(domain::TrainingSessionElement::from)
                .collect(),
            exercise_notes: value
                .exercise_notes
                .into_iter()
                .map(|(k, v)| (k.into(), v))
                .collect(),
            exercise_measurements: decode_measurements(value.exercise_measurements),
        }
    }
}

/// Decode the measurements, dropping one the domain rejects.
fn decode_measurements(
    measurements: Vec<ExerciseMeasurement>,
) -> BTreeMap<(domain::ExerciseID, domain::Side), domain::Measurement> {
    measurements
        .into_iter()
        .filter_map(|m| {
            let side = if m.side == domain::Side::Unset as u8 {
                domain::Side::Unset
            } else {
                // A measurement is never taken for the alternating side.
                domain::Side::try_from(m.side)
                    .and_then(|side| match side {
                        domain::Side::Alternating => Err(domain::SideError::Invalid),
                        side => Ok(side),
                    })
                    .inspect_err(|e| warn!("invalid side in stored measurement: {e}"))
                    .ok()?
            };
            let value = domain::Measurement::new(m.value)
                .inspect_err(|e| warn!("invalid value in stored measurement: {e}"))
                .ok()?;
            Some(((m.exercise_id.into(), side), value))
        })
        .collect()
}

fn encode_measurements(
    measurements: &BTreeMap<(domain::ExerciseID, domain::Side), domain::Measurement>,
) -> Vec<ExerciseMeasurement> {
    measurements
        .iter()
        .map(|((exercise_id, side), value)| ExerciseMeasurement {
            exercise_id: **exercise_id,
            side: *side as u8,
            value: f64::from(*value),
        })
        .collect()
}

#[derive(serde::Serialize, serde::Deserialize, Debug, Clone, PartialEq)]
#[serde(untagged)]
pub enum TrainingSessionElement {
    Set {
        exercise_id: Uuid,
        #[serde(default)]
        side: Option<u8>,
        reps: Option<u32>,
        time: Option<u32>,
        weight: Option<f32>,
        rpe: Option<f32>,
        target_reps: Option<u32>,
        target_tempo: Option<Vec<u32>>,
        target_weight: Option<f32>,
        target_rpe: Option<f32>,
        automatic: bool,
        /// Missing in records stored before the flag existed.
        #[serde(default)]
        countdown: Option<bool>,
    },
    Rest {
        target_time: Option<u32>,
        automatic: bool,
    },
}

impl From<domain::TrainingSessionElement> for TrainingSessionElement {
    fn from(value: domain::TrainingSessionElement) -> Self {
        match value {
            domain::TrainingSessionElement::Set {
                exercise_id,
                side,
                reps,
                time,
                weight,
                rpe,
                target_reps,
                target_tempo,
                target_weight,
                target_rpe,
                automatic,
                countdown,
            } => TrainingSessionElement::Set {
                #[allow(clippy::cast_possible_truncation)]
                exercise_id: *exercise_id,
                side: side.non_zero().map(|side| side as u8),
                reps: reps.non_zero().map(From::from),
                time: time.non_zero().map(From::from),
                weight: weight.non_zero().map(From::from),
                rpe: rpe.non_zero().map(From::from),
                target_reps: target_reps.non_zero().map(From::from),
                target_tempo: target_tempo
                    .non_zero()
                    .map(|tempo| tempo.phases().iter().copied().map(u32::from).collect()),
                target_weight: target_weight.non_zero().map(From::from),
                target_rpe: target_rpe.non_zero().map(From::from),
                automatic,
                countdown: Some(countdown),
            },
            domain::TrainingSessionElement::Rest {
                target_time,
                automatic,
            } => TrainingSessionElement::Rest {
                target_time: target_time.non_zero().map(From::from),
                automatic,
            },
        }
    }
}

impl From<TrainingSessionElement> for domain::TrainingSessionElement {
    fn from(value: TrainingSessionElement) -> Self {
        match value {
            TrainingSessionElement::Set {
                exercise_id,
                side,
                reps,
                time,
                weight,
                rpe,
                target_reps,
                target_tempo,
                target_weight,
                target_rpe,
                automatic,
                countdown,
            } => {
                let target_reps = target_reps
                    .and_then(|r| {
                        ok_warn(domain::Reps::new(r), "invalid target reps in stored set")
                    })
                    .unwrap_or_default();
                let target_tempo = target_tempo
                    .map_or_default(|tempo| to_tempo(&tempo, "invalid target tempo in stored set"));
                domain::TrainingSessionElement::Set {
                    exercise_id: exercise_id.into(),
                    side: side
                        .and_then(|s| {
                            ok_warn(domain::Side::try_from(s), "invalid side in stored set")
                        })
                        .unwrap_or_default(),
                    reps: reps
                        .and_then(|r| ok_warn(domain::Reps::new(r), "invalid reps in stored set"))
                        .unwrap_or_default(),
                    time: time
                        .and_then(|t| ok_warn(domain::Time::new(t), "invalid time in stored set"))
                        .unwrap_or_default(),
                    weight: weight
                        .and_then(|w| {
                            ok_warn(domain::Weight::new(w), "invalid weight in stored set")
                        })
                        .unwrap_or_default(),
                    rpe: rpe
                        .and_then(|rpe| ok_warn(domain::RPE::new(rpe), "invalid RPE in stored set"))
                        .unwrap_or_default(),
                    target_reps,
                    target_tempo,
                    target_weight: target_weight
                        .and_then(|w| {
                            ok_warn(
                                domain::Weight::new(w),
                                "invalid target weight in stored set",
                            )
                        })
                        .unwrap_or_default(),
                    target_rpe: target_rpe
                        .and_then(|rpe| {
                            ok_warn(domain::RPE::new(rpe), "invalid target RPE in stored set")
                        })
                        .unwrap_or_default(),
                    automatic,
                    countdown: countdown
                        .unwrap_or_else(|| derived_countdown(target_reps, target_tempo, automatic)),
                }
            }
            TrainingSessionElement::Rest {
                target_time,
                automatic,
            } => domain::TrainingSessionElement::Rest {
                target_time: target_time
                    .and_then(|t| {
                        ok_warn(
                            domain::Time::new(t),
                            "invalid target time in stored rest element",
                        )
                    })
                    .unwrap_or_default(),
                automatic,
            },
        }
    }
}

fn unwrap_or_default_warn<T, E>(result: Result<T, E>, context: &str) -> T
where
    T: Default,
    E: std::fmt::Display,
{
    result.unwrap_or_else(|e| {
        warn!("{context}: {e}");
        T::default()
    })
}

fn ok_warn<T, E>(result: Result<T, E>, context: &str) -> Option<T>
where
    E: std::fmt::Display,
{
    match result {
        Ok(v) => Some(v),
        Err(e) => {
            warn!("{context}: {e}");
            None
        }
    }
}

/// Converts the stored phases into a `Tempo`, replacing a phase out of range by the default and a
/// rejected list by the empty tempo.
fn to_tempo(phases: &[u32], message: &str) -> domain::Tempo {
    let phases = phases
        .iter()
        .map(|phase| u32::from(unwrap_or_default_warn(domain::Time::new(*phase), message)))
        .collect::<Vec<_>>();
    unwrap_or_default_warn(domain::Tempo::new(&phases), message)
}

#[cfg(test)]
mod tests {
    use chrono::NaiveDate;
    use pretty_assertions::assert_eq;
    use rstest::rstest;
    use serde_json::json;

    use crate::tests::data::{
        BODY_FAT, BODY_FATS, BODY_WEIGHT, BODY_WEIGHTS, EXERCISE, EXERCISES, PERIOD, PERIODS,
        ROUTINE, ROUTINES, SCHEDULE, TRAINING_SESSION, TRAINING_SESSIONS, USER,
    };

    use super::*;

    #[test]
    fn test_schedule_try_from() {
        assert_eq!(
            domain::Schedule::try_from(Schedule::from(&*SCHEDULE)),
            Ok(SCHEDULE.clone())
        );
    }

    #[test]
    fn test_schedule_try_from_duplicate_rotation() {
        assert_eq!(
            domain::Schedule::try_from(Schedule {
                rotations: vec![
                    Rotation {
                        id: Uuid::from_u128(1),
                        name: "A/B".to_string(),
                        routines: vec![Uuid::from_u128(1)],
                    },
                    Rotation {
                        id: Uuid::from_u128(1),
                        name: "C/D".to_string(),
                        routines: vec![Uuid::from_u128(2)],
                    },
                ],
                entries: vec![],
            }),
            Err(ScheduleError::DuplicateRotation)
        );
    }

    #[test]
    fn test_schedule_try_from_duplicate_weekday() {
        assert_eq!(
            domain::Schedule::try_from(Schedule {
                rotations: vec![],
                entries: vec![
                    ScheduleEntry {
                        weekday: 1,
                        slots: vec![ScheduleSlot::Routine(Uuid::from_u128(1))],
                    },
                    ScheduleEntry {
                        weekday: 1,
                        slots: vec![ScheduleSlot::Routine(Uuid::from_u128(2))],
                    },
                ],
            }),
            Err(ScheduleError::DuplicateWeekday)
        );
    }

    #[test]
    fn test_schedule_serde() {
        let obj = Schedule::from(&*SCHEDULE);
        let serialized = json!(obj);
        let deserialized: Schedule = serde_json::from_value(serialized).unwrap();
        assert_eq!(deserialized, obj);
    }

    #[test]
    fn test_user_try_from() {
        assert_eq!(
            domain::User::try_from(User::from(USER.clone())),
            Ok(USER.clone())
        );
    }

    #[rstest]
    #[case(domain::Sex::FEMALE, domain::Role::USER)]
    #[case(domain::Sex::MALE, domain::Role::ADMIN)]
    fn test_user_serde(#[case] sex: domain::Sex, #[case] role: domain::Role) {
        let obj: User = domain::User {
            id: (2u128.pow(64) - 1).into(),
            name: domain::Name::new("A").unwrap(),
            sex,
            height: Some(180),
            role,
        }
        .into();
        let serialized = json!(obj);
        let deserialized: User = serde_json::from_value(serialized).unwrap();
        assert_eq!(deserialized, obj);
    }

    #[test]
    fn test_user_deserialization_without_role() {
        let deserialized: User = serde_json::from_value(
            json!({"id": "00000000-0000-0000-0000-000000000001", "name": "A", "sex": 0}),
        )
        .unwrap();
        assert_eq!(domain::Role::from(deserialized.role), domain::Role::USER);
    }

    #[test]
    fn test_body_weight_from() {
        assert_eq!(
            domain::BodyWeight::from(BodyWeight::from(BODY_WEIGHT.clone())),
            BODY_WEIGHT.clone()
        );
    }

    #[test]
    fn test_body_weight_serde() {
        let obj: BodyWeight = domain::BodyWeight {
            date: NaiveDate::from_ymd_opt(2020, 2, 2).unwrap(),
            weight: 80.0,
        }
        .into();
        let serialized = json!(obj);
        let deserialized: BodyWeight = serde_json::from_value(serialized).unwrap();
        assert_eq!(deserialized, obj);
    }

    #[test]
    fn test_body_fat_from() {
        let body_fat = domain::BodyFat {
            date: NaiveDate::from_ymd_opt(2020, 2, 2).unwrap(),
            chest: Some(1),
            abdominal: Some(2),
            thigh: Some(3),
            tricep: Some(4),
            subscapular: Some(5),
            suprailiac: Some(6),
            midaxillary: Some(7),
        };
        assert_eq!(
            domain::BodyFat::from(BodyFat::from(body_fat.clone())),
            body_fat
        );
    }

    #[test]
    fn test_body_fat_serde() {
        let obj = domain::BodyFat {
            date: NaiveDate::from_ymd_opt(2020, 2, 2).unwrap(),
            chest: Some(1),
            abdominal: Some(2),
            thigh: Some(3),
            tricep: Some(4),
            subscapular: Some(5),
            suprailiac: Some(6),
            midaxillary: Some(7),
        }
        .into();
        let serialized = json!(obj);
        let deserialized: BodyFat = serde_json::from_value(serialized).unwrap();
        assert_eq!(deserialized, obj);
    }

    #[test]
    fn test_period_try_from() {
        assert_eq!(domain::Period::try_from(Period::from(PERIOD)), Ok(PERIOD));
    }

    #[test]
    fn test_period_serde() {
        let obj = domain::Period {
            date: NaiveDate::from_ymd_opt(2020, 2, 2).unwrap(),
            intensity: domain::Intensity::Light,
        }
        .into();
        let serialized = json!(obj);
        let deserialized: Period = serde_json::from_value(serialized).unwrap();
        assert_eq!(deserialized, obj);
    }

    #[test]
    fn test_exercise_try_from() {
        assert_eq!(
            domain::Exercise::try_from(Exercise::from(EXERCISE.clone())),
            Ok(EXERCISE.clone())
        );
    }

    #[rstest]
    #[case::force(
        Exercise { force: Some(0), ..Exercise::from(EXERCISE.clone()) },
        ExerciseError::InvalidForce(domain::ForceError::Invalid)
    )]
    #[case::mechanic(
        Exercise { mechanic: Some(0), ..Exercise::from(EXERCISE.clone()) },
        ExerciseError::InvalidMechanic(domain::MechanicError::Invalid)
    )]
    #[case::laterality(
        Exercise { laterality: Some(0), ..Exercise::from(EXERCISE.clone()) },
        ExerciseError::InvalidLaterality(domain::LateralityError::Invalid)
    )]
    #[case::assistance(
        Exercise { assistance: Some(0), ..Exercise::from(EXERCISE.clone()) },
        ExerciseError::InvalidAssistance(domain::AssistanceError::Invalid)
    )]
    #[case::equipment(
        Exercise { equipment: vec![0], ..Exercise::from(EXERCISE.clone()) },
        ExerciseError::InvalidEquipment(domain::EquipmentError::Invalid)
    )]
    #[case::category(
        Exercise { category: Some(0), ..Exercise::from(EXERCISE.clone()) },
        ExerciseError::InvalidCategory(domain::CategoryError::Invalid)
    )]
    #[case::muscle(
        Exercise {
            muscles: vec![ExerciseMuscle { muscle_id: 0, stimulus: 100, stretch: 0 }],
            ..Exercise::from(EXERCISE.clone())
        },
        ExerciseError::InvalidMuscle(domain::MuscleIDError::Invalid)
    )]
    fn test_exercise_try_from_invalid_property(
        #[case] exercise: Exercise,
        #[case] expected: ExerciseError,
    ) {
        assert_eq!(domain::Exercise::try_from(exercise), Err(expected));
    }

    #[rstest]
    #[case::stimulus_out_of_range(101, 50, Some((0, 50)))]
    #[case::stretch_out_of_range(50, 101, Some((50, 0)))]
    #[case::neither_value(0, 0, None)]
    #[case::neither_value_in_range(101, 101, None)]
    fn test_exercise_try_from_invalid_muscle_values(
        #[case] stimulus: u32,
        #[case] stretch: u32,
        #[case] expected: Option<(u32, u32)>,
    ) {
        let exercise = Exercise {
            muscles: vec![
                ExerciseMuscle {
                    muscle_id: domain::MuscleID::Pecs as u8,
                    stimulus,
                    stretch,
                },
                ExerciseMuscle {
                    muscle_id: domain::MuscleID::Abs as u8,
                    stimulus: 100,
                    stretch: 0,
                },
            ],
            ..Exercise::from(EXERCISE.clone())
        };

        assert_eq!(
            domain::Exercise::try_from(exercise).map(|e| e.muscles),
            Ok(expected
                .map(|(stimulus, stretch)| domain::ExerciseMuscle {
                    muscle_id: domain::MuscleID::Pecs,
                    stimulus: domain::Stimulus::new(stimulus).unwrap(),
                    stretch: domain::Stimulus::new(stretch).unwrap(),
                })
                .into_iter()
                .chain([domain::ExerciseMuscle {
                    muscle_id: domain::MuscleID::Abs,
                    stimulus: domain::Stimulus::PRIMARY,
                    stretch: domain::Stimulus::NONE,
                }])
                .collect())
        );
    }

    #[test]
    fn test_exercise_muscle_without_stretch() {
        assert_eq!(
            serde_json::from_value::<ExerciseMuscle>(json!({"muscle_id": 61, "stimulus": 100}))
                .unwrap(),
            ExerciseMuscle {
                muscle_id: 61,
                stimulus: 100,
                stretch: 0,
            }
        );
    }

    #[test]
    fn test_exercise_serde() {
        let obj = Exercise::from(EXERCISE.clone());
        let serialized = json!(obj);
        let deserialized: Exercise = serde_json::from_value(serialized).unwrap();
        assert_eq!(deserialized, obj);
    }

    #[rstest]
    #[case::empty(vec![], &[][..])]
    #[case::single_phase(vec![4], &[4][..])]
    #[case::several_phases(vec![3, 1, 1, 0], &[3, 1, 1, 0][..])]
    #[case::phase_out_of_range(vec![1000, 1], &[0, 1][..])]
    #[case::rejected_by_the_domain(vec![1, 1, 1, 1, 1], &[][..])]
    fn test_routine_activity_tempo_from(#[case] tempo: Vec<u32>, #[case] expected: &[u32]) {
        let domain::RoutinePart::RoutineActivity { tempo, .. } =
            domain::RoutinePart::from(RoutinePart::RoutineActivity {
                exercise_id: Some(Uuid::from_u128(1)),
                reps: 0,
                tempo,
                weight: 0.0,
                rpe: 0.0,
                automatic: false,
                countdown: Some(false),
                sides: 1,
            })
        else {
            unreachable!()
        };

        assert_eq!(
            tempo
                .phases()
                .iter()
                .copied()
                .map(u32::from)
                .collect::<Vec<_>>(),
            expected
        );
    }

    #[rstest]
    #[case::combined(1, domain::Sides::Combined)]
    #[case::per_side(2, domain::Sides::PerSide)]
    #[case::alternating(3, domain::Sides::Alternating)]
    #[case::rejected_by_the_domain(4, domain::Sides::Combined)]
    fn test_routine_activity_sides_from(#[case] sides: u8, #[case] expected: domain::Sides) {
        let domain::RoutinePart::RoutineActivity { sides, .. } =
            domain::RoutinePart::from(RoutinePart::RoutineActivity {
                exercise_id: Some(Uuid::from_u128(1)),
                reps: 0,
                tempo: vec![],
                weight: 0.0,
                rpe: 0.0,
                automatic: false,
                countdown: Some(false),
                sides,
            })
        else {
            unreachable!()
        };

        assert_eq!(sides, expected);
    }

    #[test]
    fn test_routine_try_from() {
        assert_eq!(
            domain::Routine::try_from(Routine::from(ROUTINE.clone())),
            Ok(ROUTINE.clone())
        );
    }

    #[test]
    fn test_routine_serde() {
        let obj = Routine::from(ROUTINE.clone());
        let serialized = json!(obj);
        let deserialized: Routine = serde_json::from_value(serialized).unwrap();
        assert_eq!(deserialized, obj);
    }

    #[test]
    fn test_routine_part_stored_without_sides() {
        let stored = json!({
            "exercise_id": Uuid::from_u128(1),
            "reps": 0,
            "tempo": [],
            "weight": 0.0,
            "rpe": 0.0,
            "automatic": false,
        });

        assert!(matches!(
            domain::RoutinePart::from(serde_json::from_value::<RoutinePart>(stored).unwrap()),
            domain::RoutinePart::RoutineActivity {
                sides: domain::Sides::Combined,
                ..
            }
        ));
    }

    #[test]
    fn test_training_session_element_alternating_side_round_trip() {
        let element = domain::TrainingSessionElement::Set {
            exercise_id: 1.into(),
            side: domain::Side::Alternating,
            reps: domain::Reps::new(10).unwrap(),
            time: domain::Time::default(),
            weight: domain::Weight::default(),
            rpe: domain::RPE::default(),
            target_reps: domain::Reps::default(),
            target_tempo: domain::Tempo::default(),
            target_weight: domain::Weight::default(),
            target_rpe: domain::RPE::default(),
            automatic: false,
            countdown: false,
        };

        assert_eq!(
            domain::TrainingSessionElement::from(TrainingSessionElement::from(element.clone())),
            element
        );
    }

    #[test]
    fn test_training_session_element_stored_without_side() {
        let stored = json!({
            "exercise_id": Uuid::from_u128(1),
            "reps": 5,
            "time": null,
            "weight": null,
            "rpe": null,
            "target_reps": null,
            "target_tempo": null,
            "target_weight": null,
            "target_rpe": null,
            "automatic": false,
        });

        assert!(matches!(
            domain::TrainingSessionElement::from(
                serde_json::from_value::<TrainingSessionElement>(stored).unwrap()
            ),
            domain::TrainingSessionElement::Set {
                side: domain::Side::Unset,
                ..
            }
        ));
    }

    #[rstest]
    #[case::automatic_with_reps_and_tempo(Some(1), 10, vec![3], true, true)]
    #[case::manual_with_reps_and_tempo(Some(1), 10, vec![3], false, false)]
    #[case::automatic_with_reps_without_tempo(Some(1), 10, vec![], true, false)]
    #[case::automatic_hold(Some(1), 0, vec![30], true, true)]
    #[case::manual_hold(Some(1), 0, vec![30], false, true)]
    #[case::manual_without_reps_and_tempo(Some(1), 0, vec![], false, false)]
    #[case::rest(None, 10, vec![60], true, false)]
    fn test_routine_part_stored_without_countdown(
        #[case] exercise_id: Option<u128>,
        #[case] reps: u32,
        #[case] tempo: Vec<u32>,
        #[case] automatic: bool,
        #[case] expected: bool,
    ) {
        let stored = json!({
            "exercise_id": exercise_id.map(Uuid::from_u128),
            "reps": reps,
            "tempo": tempo,
            "weight": 0.0,
            "rpe": 0.0,
            "automatic": automatic,
        });

        let domain::RoutinePart::RoutineActivity { countdown, .. } =
            domain::RoutinePart::from(serde_json::from_value::<RoutinePart>(stored).unwrap())
        else {
            unreachable!()
        };
        assert_eq!(countdown, expected);
    }

    #[rstest]
    #[case::automatic_with_reps_and_tempo(Some(10), Some(vec![3]), true, true)]
    #[case::manual_with_reps_and_tempo(Some(10), Some(vec![3]), false, false)]
    #[case::automatic_with_reps_without_tempo(Some(10), None, true, false)]
    #[case::automatic_hold(None, Some(vec![30]), true, true)]
    #[case::manual_hold(None, Some(vec![30]), false, true)]
    #[case::manual_without_reps_and_tempo(None, None, false, false)]
    fn test_training_session_element_stored_without_countdown(
        #[case] target_reps: Option<u32>,
        #[case] target_tempo: Option<Vec<u32>>,
        #[case] automatic: bool,
        #[case] expected: bool,
    ) {
        let stored = json!({
            "exercise_id": Uuid::from_u128(1),
            "reps": null,
            "time": null,
            "weight": null,
            "rpe": null,
            "target_reps": target_reps,
            "target_tempo": target_tempo,
            "target_weight": null,
            "target_rpe": null,
            "automatic": automatic,
        });

        let domain::TrainingSessionElement::Set { countdown, .. } =
            domain::TrainingSessionElement::from(
                serde_json::from_value::<TrainingSessionElement>(stored).unwrap(),
            )
        else {
            unreachable!()
        };
        assert_eq!(countdown, expected);
    }

    #[test]
    fn test_training_session_from() {
        assert_eq!(
            domain::TrainingSession::from(TrainingSession::from(TRAINING_SESSION.clone())),
            TRAINING_SESSION.clone()
        );
    }

    #[test]
    fn test_training_session_from_drops_measurements_the_domain_rejects() {
        let measurement = |side: u8, value: f64| ExerciseMeasurement {
            exercise_id: Uuid::from_u128(1),
            side,
            value,
        };
        let training_session = TrainingSession {
            exercise_measurements: vec![
                measurement(0, 1.5),
                measurement(1, -2.0),
                measurement(3, 1.0),
                measurement(4, 1.0),
                measurement(2, 1.005),
                measurement(2, 10_000.0),
            ],
            ..TrainingSession::from(TRAINING_SESSION.clone())
        };

        assert_eq!(
            domain::TrainingSession::from(training_session).exercise_measurements,
            BTreeMap::from([
                (
                    (1.into(), domain::Side::Unset),
                    domain::Measurement::new(1.5).unwrap()
                ),
                (
                    (1.into(), domain::Side::Left),
                    domain::Measurement::new(-2.0).unwrap()
                ),
            ])
        );
    }

    #[test]
    fn test_training_session_stored_without_measurements() {
        let mut stored = json!(TrainingSession::from(TRAINING_SESSION.clone()));
        stored
            .as_object_mut()
            .unwrap()
            .remove("exercise_measurements");

        assert_eq!(
            domain::TrainingSession::from(
                serde_json::from_value::<TrainingSession>(stored).unwrap()
            )
            .exercise_measurements,
            BTreeMap::new()
        );
    }

    #[test]
    fn test_training_session_element_from_default_values() {
        assert_eq!(
            TrainingSessionElement::from(domain::TrainingSessionElement::Set {
                exercise_id: 1.into(),
                side: domain::Side::Unset,
                reps: domain::Reps::default(),
                time: domain::Time::default(),
                weight: domain::Weight::default(),
                rpe: domain::RPE::default(),
                target_reps: domain::Reps::default(),
                target_tempo: domain::Tempo::default(),
                target_weight: domain::Weight::default(),
                target_rpe: domain::RPE::default(),
                automatic: false,
                countdown: false,
            }),
            TrainingSessionElement::Set {
                exercise_id: Uuid::from_u128(1),
                side: None,
                reps: None,
                time: None,
                weight: None,
                rpe: None,
                target_reps: None,
                target_tempo: None,
                target_weight: None,
                target_rpe: None,
                automatic: false,
                countdown: Some(false),
            }
        );
        assert_eq!(
            TrainingSessionElement::from(domain::TrainingSessionElement::Rest {
                target_time: domain::Time::default(),
                automatic: true,
            }),
            TrainingSessionElement::Rest {
                target_time: None,
                automatic: true,
            }
        );
    }

    #[test]
    fn test_training_session_element_from_missing_values() {
        assert_eq!(
            domain::TrainingSessionElement::from(TrainingSessionElement::Set {
                exercise_id: Uuid::from_u128(1),
                side: None,
                reps: None,
                time: None,
                weight: None,
                rpe: None,
                target_reps: None,
                target_tempo: None,
                target_weight: None,
                target_rpe: None,
                automatic: false,
                countdown: Some(false),
            }),
            domain::TrainingSessionElement::Set {
                exercise_id: 1.into(),
                side: domain::Side::Unset,
                reps: domain::Reps::default(),
                time: domain::Time::default(),
                weight: domain::Weight::default(),
                rpe: domain::RPE::default(),
                target_reps: domain::Reps::default(),
                target_tempo: domain::Tempo::default(),
                target_weight: domain::Weight::default(),
                target_rpe: domain::RPE::default(),
                automatic: false,
                countdown: false,
            }
        );
        assert_eq!(
            domain::TrainingSessionElement::from(TrainingSessionElement::Rest {
                target_time: None,
                automatic: true,
            }),
            domain::TrainingSessionElement::Rest {
                target_time: domain::Time::default(),
                automatic: true,
            }
        );
    }

    #[test]
    fn test_training_session_element_from_out_of_range_values() {
        assert_eq!(
            domain::TrainingSessionElement::from(TrainingSessionElement::Set {
                exercise_id: Uuid::from_u128(1),
                side: Some(4),
                reps: Some(1000),
                time: Some(1000),
                weight: Some(1000.0),
                rpe: Some(10.5),
                target_reps: Some(1000),
                target_tempo: Some(vec![1000]),
                target_weight: Some(1000.0),
                target_rpe: Some(10.5),
                automatic: false,
                countdown: Some(false),
            }),
            domain::TrainingSessionElement::Set {
                exercise_id: 1.into(),
                side: domain::Side::Unset,
                reps: domain::Reps::default(),
                time: domain::Time::default(),
                weight: domain::Weight::default(),
                rpe: domain::RPE::default(),
                target_reps: domain::Reps::default(),
                target_tempo: domain::Tempo::default(),
                target_weight: domain::Weight::default(),
                target_rpe: domain::RPE::default(),
                automatic: false,
                countdown: false,
            }
        );
        assert_eq!(
            domain::TrainingSessionElement::from(TrainingSessionElement::Rest {
                target_time: Some(1000),
                automatic: true,
            }),
            domain::TrainingSessionElement::Rest {
                target_time: domain::Time::default(),
                automatic: true,
            }
        );
    }

    #[test]
    fn test_training_session_serde() {
        let obj = TrainingSession::from(TRAINING_SESSION.clone());
        let serialized = json!(obj);
        let deserialized: TrainingSession = serde_json::from_value(serialized).unwrap();
        assert_eq!(deserialized, obj);
    }

    #[cfg_attr(not(target_arch = "wasm32"), allow(dead_code))]
    mod wasm {
        use pretty_assertions::assert_eq;
        use valens_domain::{
            BodyFatRepository, BodyWeightRepository, ExerciseRepository, PeriodRepository,
            RoutineRepository, ScheduleRepository, SessionRepository, TrainingSessionRepository,
            UserRepository,
        };
        use wasm_bindgen_test::wasm_bindgen_test;

        use super::*;

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_sync_schedule() {
            let _ = IndexedDB.sync_schedule().await;
        }

        #[wasm_bindgen_test]
        async fn test_read_schedule() {
            reset().await;
            init_session().await;

            assert_eq!(
                IndexedDB.read_schedule().await.unwrap(),
                domain::Schedule::default()
            );

            IndexedDB.write_schedule(&SCHEDULE).await.unwrap();

            assert_eq!(IndexedDB.read_schedule().await.unwrap(), SCHEDULE.clone());
        }

        #[wasm_bindgen_test]
        async fn test_replace_schedule() {
            reset().await;
            init_session().await;

            IndexedDB.write_schedule(&SCHEDULE).await.unwrap();

            assert_eq!(
                IndexedDB
                    .replace_schedule(domain::Schedule::default())
                    .await
                    .unwrap(),
                domain::Schedule::default()
            );

            assert_eq!(
                IndexedDB.read_schedule().await.unwrap(),
                domain::Schedule::default()
            );
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_request_session() {
            let _ = IndexedDB.request_session(USER.name.clone()).await;
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_sync_session() {
            let _ = IndexedDB.sync_session().await;
        }

        #[wasm_bindgen_test]
        async fn test_initialize_session() {
            reset().await;

            assert!(matches!(
                IndexedDB.initialize_session().await,
                Err(domain::ReadError::Storage(domain::StorageError::NoSession))
            ));

            IndexedDB.write_session(&USER).await.unwrap();

            assert_eq!(IndexedDB.initialize_session().await.unwrap(), USER.clone());
        }

        #[wasm_bindgen_test]
        async fn test_delete_session() {
            reset().await;

            IndexedDB.write_session(&USER).await.unwrap();

            assert_eq!(
                IndexedDB.delete_session().await.unwrap(),
                domain::SignOut::Complete
            );

            assert!(matches!(
                IndexedDB.initialize_session().await,
                Err(domain::ReadError::Storage(domain::StorageError::NoSession))
            ));
        }

        #[wasm_bindgen_test]
        async fn test_delete_session_non_existing() {
            reset().await;

            assert_eq!(
                IndexedDB.delete_session().await.unwrap(),
                domain::SignOut::Complete
            );
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_read_users() {
            let _ = IndexedDB.read_users().await;
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_create_user() {
            let _ = IndexedDB
                .create_user(USER.name.clone(), USER.sex, USER.height, USER.role)
                .await;
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_replace_user() {
            let _ = IndexedDB.replace_user(USER.clone()).await;
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_update_user() {
            let _ = IndexedDB
                .update_user(USER.id, USER.name.clone(), USER.sex, USER.height)
                .await;
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_delete_user() {
            let _ = IndexedDB.delete_user(USER.id).await;
        }

        #[wasm_bindgen_test]
        async fn test_read_body_weight() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_body_weight().await.unwrap(), vec![]);

            IndexedDB.write_body_weight(BODY_WEIGHTS).await.unwrap();

            assert_eq!(
                IndexedDB.read_body_weight().await.unwrap(),
                BODY_WEIGHTS.to_vec()
            );
        }

        #[wasm_bindgen_test]
        async fn test_create_body_weight() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_body_weight().await.unwrap(), vec![]);

            assert_eq!(
                IndexedDB.create_body_weight(BODY_WEIGHT).await.unwrap(),
                BODY_WEIGHT
            );

            assert_eq!(
                IndexedDB.read_body_weight().await.unwrap(),
                vec![BODY_WEIGHT]
            );
        }

        #[wasm_bindgen_test]
        async fn test_create_body_weight_conflict() {
            reset().await;
            init_session().await;

            IndexedDB.write_body_weight(&[BODY_WEIGHT]).await.unwrap();

            assert_eq!(
                IndexedDB.read_body_weight().await.unwrap(),
                vec![BODY_WEIGHT]
            );

            let mut body_weight = BODY_WEIGHT;
            body_weight.weight += 1.0;

            assert!(
                IndexedDB
                    .create_body_weight(body_weight.clone())
                    .await
                    .unwrap_err()
                    .to_string()
                    .starts_with("ConstraintError: ")
            );

            assert_eq!(
                IndexedDB.read_body_weight().await.unwrap(),
                vec![BODY_WEIGHT]
            );
        }

        #[wasm_bindgen_test]
        async fn test_replace_body_weight() {
            reset().await;
            init_session().await;

            IndexedDB.write_body_weight(&[BODY_WEIGHT]).await.unwrap();

            assert_eq!(
                IndexedDB.read_body_weight().await.unwrap(),
                vec![BODY_WEIGHT]
            );

            let mut body_weight = BODY_WEIGHT;
            body_weight.weight += 1.0;

            assert_eq!(
                IndexedDB
                    .replace_body_weight(body_weight.clone())
                    .await
                    .unwrap(),
                body_weight.clone()
            );

            assert_eq!(
                IndexedDB.read_body_weight().await.unwrap(),
                vec![body_weight]
            );
        }

        #[wasm_bindgen_test]
        async fn test_delete_body_weight() {
            reset().await;
            init_session().await;

            IndexedDB.write_body_weight(&[BODY_WEIGHT]).await.unwrap();

            assert_eq!(
                IndexedDB.read_body_weight().await.unwrap(),
                vec![BODY_WEIGHT]
            );

            assert_eq!(
                IndexedDB
                    .delete_body_weight(BODY_WEIGHT.date)
                    .await
                    .unwrap(),
                ()
            );

            assert_eq!(IndexedDB.read_body_weight().await.unwrap(), vec![]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_body_weight_non_existing() {
            reset().await;
            init_session().await;

            assert_eq!(
                IndexedDB
                    .delete_body_weight(BODY_WEIGHT.date)
                    .await
                    .unwrap(),
                ()
            );
        }

        #[wasm_bindgen_test]
        async fn test_read_body_fat() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), vec![]);

            IndexedDB.write_body_fat(BODY_FATS).await.unwrap();

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), BODY_FATS.to_vec());
        }

        #[wasm_bindgen_test]
        async fn test_create_body_fat() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), vec![]);

            assert_eq!(IndexedDB.create_body_fat(BODY_FAT).await.unwrap(), BODY_FAT);

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), vec![BODY_FAT]);
        }

        #[wasm_bindgen_test]
        async fn test_create_body_fat_conflict() {
            reset().await;
            init_session().await;

            IndexedDB.write_body_fat(&[BODY_FAT]).await.unwrap();

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), vec![BODY_FAT]);

            let mut body_fat = BODY_FAT;
            body_fat.chest = body_fat.chest.map(|v| v + 1);

            assert!(
                IndexedDB
                    .create_body_fat(body_fat.clone())
                    .await
                    .unwrap_err()
                    .to_string()
                    .starts_with("ConstraintError: ")
            );

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), vec![BODY_FAT]);
        }

        #[wasm_bindgen_test]
        async fn test_replace_body_fat() {
            reset().await;
            init_session().await;

            IndexedDB.write_body_fat(&[BODY_FAT]).await.unwrap();

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), vec![BODY_FAT]);

            let mut body_fat = BODY_FAT;
            body_fat.chest = body_fat.chest.map(|v| v + 1);

            assert_eq!(
                IndexedDB.replace_body_fat(body_fat.clone()).await.unwrap(),
                body_fat.clone()
            );

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), vec![body_fat]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_body_fat() {
            reset().await;
            init_session().await;

            IndexedDB.write_body_fat(&[BODY_FAT]).await.unwrap();

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), vec![BODY_FAT]);

            assert_eq!(IndexedDB.delete_body_fat(BODY_FAT.date).await.unwrap(), ());

            assert_eq!(IndexedDB.read_body_fat().await.unwrap(), vec![]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_body_fat_non_existing() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.delete_body_fat(BODY_FAT.date).await.unwrap(), ());
        }

        #[wasm_bindgen_test]
        async fn test_read_period() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_period().await.unwrap(), vec![]);

            IndexedDB.write_period(PERIODS).await.unwrap();

            assert_eq!(IndexedDB.read_period().await.unwrap(), PERIODS.to_vec());
        }

        #[wasm_bindgen_test]
        async fn test_create_period() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_period().await.unwrap(), vec![]);

            assert_eq!(IndexedDB.create_period(PERIOD).await.unwrap(), PERIOD);

            assert_eq!(IndexedDB.read_period().await.unwrap(), vec![PERIOD]);
        }

        #[wasm_bindgen_test]
        async fn test_create_period_conflict() {
            reset().await;
            init_session().await;

            IndexedDB.write_period(&[PERIOD]).await.unwrap();

            assert_eq!(IndexedDB.read_period().await.unwrap(), vec![PERIOD]);

            let mut period = PERIOD;
            period.intensity = domain::Intensity::Heavy;

            assert!(
                IndexedDB
                    .create_period(period.clone())
                    .await
                    .unwrap_err()
                    .to_string()
                    .starts_with("ConstraintError: ")
            );

            assert_eq!(IndexedDB.read_period().await.unwrap(), vec![PERIOD]);
        }

        #[wasm_bindgen_test]
        async fn test_replace_period() {
            reset().await;
            init_session().await;

            IndexedDB.write_period(&[PERIOD]).await.unwrap();

            assert_eq!(IndexedDB.read_period().await.unwrap(), vec![PERIOD]);

            let mut period = PERIOD;
            period.intensity = domain::Intensity::Heavy;

            assert_eq!(
                IndexedDB.replace_period(period.clone()).await.unwrap(),
                period.clone()
            );

            assert_eq!(IndexedDB.read_period().await.unwrap(), vec![period]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_period() {
            reset().await;
            init_session().await;

            IndexedDB.write_period(&[PERIOD]).await.unwrap();

            assert_eq!(IndexedDB.read_period().await.unwrap(), vec![PERIOD]);

            assert_eq!(IndexedDB.delete_period(PERIOD.date).await.unwrap(), ());

            assert_eq!(IndexedDB.read_period().await.unwrap(), vec![]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_period_non_existing() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.delete_period(PERIOD.date).await.unwrap(), ());
        }

        #[wasm_bindgen_test]
        async fn test_read_exercises() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_exercises().await.unwrap(), vec![]);

            IndexedDB.write_exercises(&EXERCISES.clone()).await.unwrap();

            assert_eq!(IndexedDB.read_exercises().await.unwrap(), EXERCISES.clone());
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_create_exercise() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_exercises().await.unwrap(), vec![]);

            assert_eq!(
                IndexedDB
                    .create_exercise(
                        EXERCISE.name.clone(),
                        EXERCISE.notes.clone(),
                        EXERCISE.muscles.clone(),
                        EXERCISE.force,
                        EXERCISE.mechanic,
                        EXERCISE.laterality,
                        EXERCISE.assistance,
                        EXERCISE.equipment.clone(),
                        EXERCISE.category,
                    )
                    .await
                    .unwrap(),
                EXERCISE.clone()
            );

            assert_eq!(
                IndexedDB.read_exercises().await.unwrap(),
                vec![EXERCISE.clone()]
            );
        }

        #[wasm_bindgen_test]
        async fn test_replace_exercise() {
            reset().await;
            init_session().await;

            IndexedDB
                .write_exercises(std::slice::from_ref(&EXERCISE))
                .await
                .unwrap();

            assert_eq!(
                IndexedDB.read_exercises().await.unwrap(),
                vec![EXERCISE.clone()]
            );

            let mut exercise = EXERCISE.clone();
            exercise.name = domain::Name::new("C").unwrap();

            assert_eq!(
                IndexedDB.replace_exercise(exercise.clone()).await.unwrap(),
                exercise.clone()
            );

            assert_eq!(IndexedDB.read_exercises().await.unwrap(), vec![exercise]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_exercise() {
            reset().await;
            init_session().await;

            IndexedDB
                .write_exercises(std::slice::from_ref(&EXERCISE))
                .await
                .unwrap();

            assert_eq!(
                IndexedDB.read_exercises().await.unwrap(),
                vec![EXERCISE.clone()]
            );

            assert_eq!(IndexedDB.delete_exercise(EXERCISE.id).await.unwrap(), ());

            assert_eq!(IndexedDB.read_exercises().await.unwrap(), vec![]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_exercise_non_existing() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.delete_exercise(EXERCISE.id).await.unwrap(), ());
        }

        #[wasm_bindgen_test]
        async fn test_read_routines() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_routines().await.unwrap(), vec![]);

            IndexedDB.write_routines(&ROUTINES.clone()).await.unwrap();

            assert_eq!(IndexedDB.read_routines().await.unwrap(), ROUTINES.clone());
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_create_routine() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_routines().await.unwrap(), vec![]);

            assert_eq!(
                IndexedDB
                    .create_routine(
                        ROUTINE.name.clone(),
                        ROUTINE.notes.clone(),
                        ROUTINE.sections.clone(),
                    )
                    .await
                    .unwrap(),
                ROUTINE.clone()
            );

            assert_eq!(
                IndexedDB.read_routines().await.unwrap(),
                vec![ROUTINE.clone()]
            );
        }

        #[wasm_bindgen_test]
        async fn test_modify_routine() {
            reset().await;
            init_session().await;

            IndexedDB
                .write_routines(std::slice::from_ref(&ROUTINE))
                .await
                .unwrap();

            assert_eq!(
                IndexedDB.read_routines().await.unwrap(),
                vec![ROUTINE.clone()]
            );

            let mut routine = ROUTINE.clone();
            routine.name = domain::Name::new("C").unwrap();
            routine.notes = String::from("D");
            routine.archived = true;
            routine.sections = vec![];

            assert_eq!(
                IndexedDB
                    .modify_routine(
                        routine.id,
                        Some(routine.name.clone()),
                        Some(routine.notes.clone()),
                        Some(routine.archived),
                        Some(routine.sections.clone())
                    )
                    .await
                    .unwrap(),
                routine.clone()
            );

            assert_eq!(IndexedDB.read_routines().await.unwrap(), vec![routine]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_routine() {
            reset().await;
            init_session().await;

            IndexedDB
                .write_routines(std::slice::from_ref(&ROUTINE))
                .await
                .unwrap();

            assert_eq!(
                IndexedDB.read_routines().await.unwrap(),
                vec![ROUTINE.clone()]
            );

            assert_eq!(IndexedDB.delete_routine(ROUTINE.id).await.unwrap(), ());

            assert_eq!(IndexedDB.read_routines().await.unwrap(), vec![]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_routine_non_existing() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.delete_routine(ROUTINE.id).await.unwrap(), ());
        }

        #[wasm_bindgen_test]
        async fn test_read_training_sessions() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_training_sessions().await.unwrap(), vec![]);

            IndexedDB
                .write_training_sessions(&TRAINING_SESSIONS.clone())
                .await
                .unwrap();

            assert_eq!(
                IndexedDB.read_training_sessions().await.unwrap(),
                TRAINING_SESSIONS.clone()
            );
        }

        #[wasm_bindgen_test]
        #[should_panic]
        async fn test_create_training_session() {
            reset().await;
            init_session().await;

            assert_eq!(IndexedDB.read_training_sessions().await.unwrap(), vec![]);

            assert_eq!(
                IndexedDB
                    .create_training_session(
                        TRAINING_SESSION.routine_id,
                        TRAINING_SESSION.date,
                        TRAINING_SESSION.notes.clone(),
                        TRAINING_SESSION.elements.clone()
                    )
                    .await
                    .unwrap(),
                TRAINING_SESSION.clone()
            );

            assert_eq!(
                IndexedDB.read_training_sessions().await.unwrap(),
                vec![TRAINING_SESSION.clone()]
            );
        }

        #[wasm_bindgen_test]
        async fn test_modify_training_session() {
            reset().await;
            init_session().await;

            IndexedDB
                .write_training_sessions(std::slice::from_ref(&TRAINING_SESSION))
                .await
                .unwrap();

            assert_eq!(
                IndexedDB.read_training_sessions().await.unwrap(),
                vec![TRAINING_SESSION.clone()]
            );

            let mut training_session = TRAINING_SESSION.clone();
            training_session.notes = "C".to_string();
            training_session.elements = vec![];

            assert_eq!(
                IndexedDB
                    .modify_training_session(
                        training_session.id,
                        Some(training_session.notes.clone()),
                        Some(training_session.elements.clone()),
                        None,
                        Some(training_session.exercise_measurements.clone()),
                    )
                    .await
                    .unwrap(),
                training_session.clone()
            );

            assert_eq!(
                IndexedDB.read_training_sessions().await.unwrap(),
                vec![training_session]
            );
        }

        #[wasm_bindgen_test]
        async fn test_delete_training_session() {
            reset().await;
            init_session().await;

            IndexedDB
                .write_training_sessions(std::slice::from_ref(&TRAINING_SESSION))
                .await
                .unwrap();

            assert_eq!(
                IndexedDB.read_training_sessions().await.unwrap(),
                vec![TRAINING_SESSION.clone()]
            );

            assert_eq!(
                IndexedDB
                    .delete_training_session(TRAINING_SESSION.id)
                    .await
                    .unwrap(),
                ()
            );

            assert_eq!(IndexedDB.read_training_sessions().await.unwrap(), vec![]);
        }

        #[wasm_bindgen_test]
        async fn test_delete_training_session_non_existing() {
            reset().await;
            init_session().await;

            assert_eq!(
                IndexedDB
                    .delete_training_session(TRAINING_SESSION.id)
                    .await
                    .unwrap(),
                ()
            );
        }

        /// Create a database as version 4 created it, with an `ETag`, an exercise, a routine and
        /// a training session in it.
        ///
        /// Deleting the database blocks while another connection to it is open, so a second test
        /// creating one of its own would never run.
        async fn create_database_version_4() {
            Database::delete_by_name("valens").unwrap().await.unwrap();

            let db = Database::open("valens")
                .with_version(4u8)
                .with_on_upgrade_needed(|_, db| {
                    db.create_object_store(Store::App).build()?;
                    for store in [Store::BodyWeight, Store::BodyFat, Store::Period] {
                        db.create_object_store(store)
                            .with_key_path(KeyPath::One("date"))
                            .build()?;
                    }
                    for store in [Store::Exercises, Store::Routines, Store::TrainingSessions] {
                        db.create_object_store(store)
                            .with_key_path(KeyPath::One("id"))
                            .build()?;
                    }
                    db.create_object_store(Store::Schedule).build()?;
                    db.create_object_store(Store::ETags).build()?;
                    Ok(())
                })
                .await
                .unwrap();

            let transaction = db
                .transaction(
                    [
                        Store::ETags.as_ref(),
                        Store::Exercises.as_ref(),
                        Store::Routines.as_ref(),
                        Store::TrainingSessions.as_ref(),
                    ]
                    .as_slice(),
                )
                .with_mode(TransactionMode::Readwrite)
                .build()
                .unwrap();
            transaction
                .object_store(Store::ETags.as_ref())
                .unwrap()
                .put("42".to_string())
                .with_key("exercises".to_string())
                .serde()
                .unwrap()
                .await
                .unwrap();
            transaction
                .object_store(Store::Exercises.as_ref())
                .unwrap()
                .put(Exercise::from(&*EXERCISE))
                .serde()
                .unwrap()
                .await
                .unwrap();
            transaction
                .object_store(Store::Routines.as_ref())
                .unwrap()
                .put(Routine::from(ROUTINE.clone()))
                .serde()
                .unwrap()
                .await
                .unwrap();
            transaction
                .object_store(Store::TrainingSessions.as_ref())
                .unwrap()
                .put(TrainingSession::from(TRAINING_SESSION.clone()))
                .serde()
                .unwrap()
                .await
                .unwrap();
            transaction.commit().await.unwrap();
            db.close();
        }

        #[wasm_bindgen_test]
        async fn test_upgrade_discards_etags_routines_and_training_sessions() {
            create_database_version_4().await;

            assert_eq!(IndexedDB.read_etag("exercises").await.unwrap(), None);
            assert_eq!(
                IndexedDB.read_exercises().await.unwrap(),
                vec![EXERCISE.clone()]
            );
            assert_eq!(IndexedDB.read_routines().await.unwrap(), vec![]);
            assert_eq!(IndexedDB.read_training_sessions().await.unwrap(), vec![]);
        }

        async fn init_session() {
            IndexedDB.write_session(&USER).await.unwrap();
        }

        async fn reset() {
            IndexedDB.clear_app_data().await.unwrap();
            IndexedDB.clear_session_dependent_data().await.unwrap();
        }
    }
}
