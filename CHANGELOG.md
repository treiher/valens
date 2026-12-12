# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Counting of a left or right set as half a set in the load, the set volume and the time under tension, and of the time and reps of an alternating set as half in the time under tension, the time under stretch, the volume load with a weight, the reps of the reps chart of the exercise page, the estimated maximum reps and the estimated 1RM
- Saving of dialogs by pressing Enter
- Closing of dialogs and menus by pressing Escape
- Automatic synchronization when returning to the app or when the connection is restored
- Training sessions page:
    - Stretch sets and time under stretch of a session in charts of their own, replacing the volume metrics for exercises that only stretch and counting their sets as one towards the load, whatever their RPE
    - Charts of a single muscle, including its stretch sets and time under stretch
- Training session page:
    - Left and right set of an activity prescribed per side and "L+R" set of an activity prescribed alternating, with the side shown next to the marker of the set and changed by tapping it
    - Left and right column of the sets, a left and a right set directly following each other sharing one row
    - Pause before the second set of a pair
    - Stretch sets and time under stretch per muscle
    - Measurement of an exercise, per side for an exercise performed per side or alternating
    - Updating of an exercise from the catalog through its options in the exercise list
    - Marker on a set that sets a personal record, all-time or of the last 6 months
    - Value needed for a personal record of the last 6 months, shown below the empty fields of a set
    - Automatic start of the tempo bar of a set with input fields
    - Countdown of a set with repetitions started by a tap
    - Tempo bar and input fields of a hold that is not counted down
    - Up and down buttons around a focused reps, time, weight or RPE field, stepping its value by one repetition, by 1 s for a set with repetitions or 5 s for a hold, by a weight step depending on the equipment of the exercise, or by 0.5 for the RPE
- Schedule page:
    - Showing and copying of the schedule with its routines as text
    - Importing of the schedule and its routines from text, with a preview of the week, of the routines replaced or copied under a new name and of the unknown exercises
- Routines page:
    - Importing of routines from text, with a preview of the routines replaced or copied under a new name and of the unknown exercises
    - Starting of a training session through the options of a routine
- Routine page:
    - Starting of a training session through the options of the routine
    - Sides of an activity, which prescribe an exercise per side or alternating, with both sides in one set
    - Stretch sets and time under stretch per muscle
    - Stretch sets and time under stretch of a session in charts of their own, replacing the volume metrics for exercises that only stretch and counting their sets as one towards the load, whatever their RPE
    - Updating of an exercise from the catalog through its options in the exercise list
    - Choice between a countdown and input fields for an activity that prescribes a tempo
    - Marker of an activity that is counted down
    - Description of the behavior of an activity in the training session, shown in the activity dialog
- Exercises page:
    - Stretched muscles of an exercise, edited next to the worked muscles
    - Filtering of exercises by their stretched muscles
    - Flexibility and skill categories
    - Hip flexors, hip rotators and serratus anterior
    - Stretches and mobility drills of the catalog
    - Calisthenics skills, their progressions and bodyweight exercises of the catalog
    - Front, overhead and Zercher squats, close-grip bench press, sumo and trap bar deadlifts, dumbbell single-leg Romanian deadlift, barbell and one-arm dumbbell rows, triceps pushdowns, front raises, upright rows, landmine press, reverse lunge, archer, diamond and pike push ups, serratus punches, chin up, straight-arm pulldown, sit up, reverse and bicycle crunches, hollow body hold, L-sit, Copenhagen plank, Pallof presses, wall sit and farmer's walks of the catalog
    - Updating of custom exercises from catalog exercises known under another name, such as "bench press", spelled with hyphens, such as "pull-up", in the plural, such as "push ups", or without an apostrophe, such as "farmers walk", which the search also finds
    - Finding of catalog exercises by another name, such as "overhead press", shown next to the name
    - Choosing of the catalog exercise a custom exercise is updated from, also for exercises whose name matches no catalog exercise
    - Updating of an exercise from the catalog through its options
- Exercise page:
    - Left and right column in the set history, showing the two sets of a pair side by side, and an "L+R" row of an alternating set
    - Stretched muscles of the exercise, shown in a row of their own
    - Stretch sets of an exercise that only stretches, replacing its volume metrics, with the time of its sets shown even if the time under tension is hidden
    - Measurement in the set history and a chart of the measurements
    - Updating of the exercise from the catalog through its options
    - Changing of the properties and the muscles of the exercise by tapping them
    - Routines containing the exercise on a tab of their own, the archived ones listed separately
    - Personal records of the exercise, all-time and of the last 6 months, with a marker on the record sets of the set history
- Catalog exercise page:
    - Stretched muscles of the exercise, shown in a row of their own
    - Other names of the exercise

### Changed

- Rests in the example data of the demo command, which all move on automatically instead of waiting for a tap after a long rest
- Navigation bar: Page title that scrolls sideways if it is too long for the screen
- Home page:
    - Training load, counting the sets of exercises that only stretch as one, whatever their RPE
    - Training sessions of the current day with their progress next to the planned routines, a started routine staying with its progress and continued at its first open set
- Training sessions page:
    - Charts on a tab of their own, next to the calendar and the list of sessions
    - List of sessions with their load and set volume, replacing the table of sessions
- Training session page:
    - Notes for this session of an exercise, removed with the exercise and moved to its replacement
    - Name of the session-specific notes of an exercise, which reads "Session notes"
    - Date of the session and name of the routine, linking to the routine, in the navigation bar, replacing the title of the page
- Routines page: Text of a routine, with a first line naming the routine, the RPE regardless of the RPE setting, the start and the countdown of an activity where they differ from the default and the time per repetition with its unit
- Routine page:
    - Label of the time of an activity without repetitions, which reads "Time"
    - Automatic start of an activity without a tempo, which is disabled and explained in the activity dialog instead of rejected with an error
    - Text of a routine, with a first line naming the routine, the RPE regardless of the RPE setting, the start and the countdown of an activity where they differ from the default and the time per repetition with its unit
    - Sets per muscle, leaving out muscles without sets
    - Routine, its training sessions and their charts on a tab each
    - List of sessions with their load and set volume, replacing the table of sessions
    - Name of the routine in the navigation bar, replacing the title of the page
    - Automatic start of an activity that prescribes repetitions, which no longer implies a countdown
    - Label of the start of an activity, which reads "Start"
    - Marker of the start of a rest, shown for a rest that waits for a tap instead of one that moves on
- Exercises page:
    - Legend of the primary and secondary muscles in the add, filter and properties dialogs, shown as the order in which tapping a muscle changes its level in a tooltip of a help icon next to the worked and the stretched muscles
    - Labels of the muscles and properties in the add, filter and properties dialogs, styled like the labels of other input fields
    - Name of the kettlebell single-leg deadlift in the catalog, which reads "Kettlebell Single-Leg Romanian Deadlift"
    - Cable crossover in the catalog, merged into the cable fly as another name of it
- Exercise page:
    - Legend of the primary and secondary muscles in the properties dialog, shown as the order in which tapping a muscle changes its level in a tooltip of a help icon next to the worked and the stretched muscles
    - Labels of the muscles and properties in the properties dialog, styled like the labels of other input fields
    - Properties, muscles and notes of the exercise, each group under a caption of its own, its training sessions and their charts on a tab each
    - Name of the exercise in the navigation bar, replacing the title of the page
    - Shading of the days in the calendar by the set volume instead of the volume load, or by the stretch sets for an exercise that only stretches
    - Set history as a list of sessions with a delete icon each, its sets shown as on the training session page
- Catalog exercise page:
    - Stretched muscles of the catalog exercises that stretch a muscle under load
    - Hip flexors as a worked muscle and compound mechanic of the leg raises
    - Serratus anterior as a worked muscle of the push ups, the shoulder presses and the handstand push up
    - Name of the exercise in the navigation bar, replacing the title of the page
    - Muscles and properties of the exercise, each group under a caption of its own
    - Name of the kneeling barbell ab rollout, which reads "Barbell Kneeling Ab Rollout"
    - Name of the kettlebell single-leg deadlift, which reads "Kettlebell Single-Leg Romanian Deadlift"
    - Cable crossover, merged into the cable fly as another name of it
- Metronome dialog:
    - Captions of the metronome, the stopwatch and the timer, styled like the captions in the settings dialog
    - Tempo of the metronome, shown without a label
- Settings dialog:
    - Labels of the settings, styled like the labels of other input fields
    - Settings, grouped under captions, each with a description and its control next to its label
    - On/off settings, shown as switches
    - Beep volume, renamed to "Volume" and shown as a percentage
- Profile dialog: Caption of the passkeys, styled like the captions in the settings dialog
- Administration dialog: Caption of the users, styled like the captions in the settings dialog
- About dialog:
    - Captions of the version and the log, styled like the captions in the settings dialog
    - Note on an empty log

### Removed

- Muscles page, replaced by the charts of a single muscle on the training sessions page
- Support for Python 3.10
- Training sessions page: RPE, volume load, time under tension, reps, reps+RIR, weight and time of a session
- Routine page: RPE, volume load, time under tension, reps, reps+RIR, weight and time of a session
- Exercise page: Table of training sessions, whose sessions the set history lists, with the load, set volume, RPE, volume load, time under tension, reps, reps+RIR, weight, time, stretch sets and stretch time of a session

### Fixed

- Primary muscles and muscles with more than ten sets hardly distinguishable from other muscles in the dark theme
- Training session page:
    - Ongoing training session continuing at another set or rest after a set or an exercise is added, moved or removed
    - Progress bar of a set or rest briefly showing the time of the preceding set or rest
    - Unconfirmed set values discarded when the session notes of an exercise are saved
    - Set values recorded by a countdown discarded when the session notes of an exercise, opened before, are saved
    - Recorded value of a set cleared when another change is saved while the input of the value is invalid
- Routines page: Error shown when opening the dialog for adding a routine
- Exercises page:
    - Error shown when opening the dialog for adding an exercise
    - Missing or wrong equipment of the hanging leg raise, the band-assisted dip, the step up and the inverted row in the catalog
    - Wrong force of the good mornings and the reverse Nordic curl and wrong mechanic of the lateral raises in the catalog
    - Wrong laterality of the dumbbell walking lunge and wrong muscles of the reverse plank, the Romanian and stiff-legged deadlifts, the lat pulldown, the hammer curls, the glute bridges, the Cossack squat, the squats without a barbell and the box, lunge, squat and tuck jumps in the catalog
    - Catalog exercise with other equipment offered for updating a custom exercise whose name adds a common equipment name after a catalog name, such as "hip thrust machine", instead of the choice of the catalog exercise
- Catalog exercise page:
    - Missing or wrong equipment of the hanging leg raise, the band-assisted dip, the step up and the inverted row
    - Wrong force of the good mornings and the reverse Nordic curl and wrong mechanic of the lateral raises
    - Wrong laterality of the dumbbell walking lunge and wrong muscles of the reverse plank, the Romanian and stiff-legged deadlifts, the lat pulldown, the hammer curls, the glute bridges, the Cossack squat, the squats without a barbell and the box, lunge, squat and tuck jumps

## [0.9.0] - 2026-09-26

### Added

- Error message and reset option shown when the app fails to start
- Training session page:
    - Notes of an exercise
    - Sets of the recent sessions of an exercise, shown on demand below the values of a set
    - Filling of the sets of an exercise from the drop set calculator
    - Target tempo of a set
    - Visualization of the running phase of the tempo under a set, which is started and held by tapping it
    - Visualization of the elapsed time of a rest
- Routines page: Editing of the notes of a routine
- Routine page:
    - Notes of a routine
    - Tempo of an activity
    - Automatic start of the timer for an activity that prescribes repetitions
- Exercises page:
    - Properties of custom exercises, copied from the catalog when an exercise is added from it
    - Editing of force, mechanic, laterality, assistance, equipment and category of an exercise
    - Filtering of custom exercises by their properties, including a "Not Set" option
    - Filling of properties and muscles of custom exercises from catalog exercises with a matching name, filling only missing values or replacing all values
    - Editing of muscles, force, mechanic, laterality, assistance, equipment and category while an exercise is added, prefilled with the values selected in the filter
    - Editing of the notes of an exercise
- Exercise page:
    - Tags showing the properties of the exercise
    - Editing of force, mechanic, laterality, assistance, equipment and category of an exercise
    - Notes of an exercise
- Settings dialog: Beep at the selected volume when the beep volume is changed
- Metronome dialog:
    - Visualization of the running phase of the tempo
    - Screen kept awake while the dialog is open and the metronome plays

### Changed

- Loading screen shown while the app is starting
- Amount of data transferred, which is reduced by compressing the responses of the server
- Training session page:
    - Input fields of a set, showing the units in a header line above the sets instead of inside the fields
    - Values of the previous session of an exercise, taken from the last session in which the exercise was performed
    - Notes preserving line breaks
    - Name of the session-specific notes of an exercise to "Notes for this session"
    - Names of the calculator options of an exercise to "Calculate 1RM" and "Calculate drop sets"
    - Option to calculate drop sets, only shown if at least two sets of the exercise are in the same series of sets without a rest
    - Exercise list shown when replacing an exercise, prefiltered by the primary muscles of the replaced exercise
    - Values of a set, showing the time after the other values
    - Values recorded when a set advances on its own or is confirmed by hand, which now include the repetitions and the weight its routine prescribes
    - Countdown of a set, which now starts after the same short delay as the first beep and no longer runs for a set that is already recorded
    - Blinking of the countdown of a paused set, which now dims it instead of hiding it
    - Time and RPE of a set, which are now also shown with their setting disabled if the set records such a value or its routine prescribes one
- Routine page:
    - Exercise list shown when replacing an exercise, prefiltered by the primary muscles of the replaced exercise
    - Time of an activity, which is now given as a tempo
    - RPE of an activity, which is now shown under the RPE setting and stays editable while it is set
    - Text export, showing the tempo of an activity after the other values
- Exercises page:
    - Filtering by muscles differentiating between primary and secondary muscles
    - Muscles of an exercise cycling through primary before secondary
    - Name of the filter option for exercises without muscles to "Not Set"
- Exercise page:
    - Muscles of an exercise cycling through primary before secondary
    - Values of a set, showing the time after the other values
- Catalog exercise page: Order of the properties of an exercise, showing the muscles first
- Metronome dialog: Metronome, which is now set as a tempo, beeps each phase of a repetition at a pitch of its own and is no longer set by a training session

### Removed

- Settings dialog: Automatic metronome setting

### Fixed

- App not starting when it is reloaded while offline
- App not starting after an update on some devices
- Example data of the demo command stating the time of a whole set instead of the time of a repetition
- Training session page:
    - Marker of the twenty-first and following exercises of a section
    - Other exercise being added, replaced or removed from the options of an exercise in a section containing an exercise several times
    - Sets being left out or wrongly included when replacing an exercise in a section with rests between its exercises
    - Rest being left over when removing an exercise from a section with rests between its exercises
- Exercises page:
    - Button for applying the filter overflowing the screen when its label is long
    - Selections in the filter being lost when the page is reloaded or navigated back to

## [0.8.0] - 2026-08-24

### Added

- Training session-specific exercise notes
- 1RM (one-repetition maximum) calculator accessible from the navigation menu
- Drop set calculator accessible from the navigation menu
- Activity bar at the bottom of the screen for returning to an in-progress training session, shown on every page except the matching training session page
- Prevention of the screen turning off while a timer is running
- Automatic focus of the first input field in dialogs, with its value selected
- FFMI (Fat-Free Mass Index) page with a chart and interval selection
- Recording of notifications in the log
- User roles (user and admin)
- One-time login links for signing in without a passkey, valid for 24 hours
- Display of chart values at the hovered or touched date
- Schedule page for planning routines on days of the week, including rotations of routines across training days
- CLI commands to list, create, update and delete users
- CLI command to create a one-time login link for a user
- CLI options for reproducing the example data of the demo command
- Output of the user names when starting the demo
- Configuration option for setting the public URL
- Configuration option for disabling the username login
- Alembic configuration file in the container for using the Alembic CLI
- Login page: Sign-in with a passkey
- Home page:
    - Most recent FFMI
    - Planned routines for the current day with buttons to start the corresponding training sessions
- Training sessions page: 7-day min./max. RPE to RPE chart
- Training session page:
    - Option to open the 1RM calculator from the exercise options
    - Option to open the drop set calculator from the exercise options
    - Automatic scrolling that brings the active element into view when it changes
    - Optional scroll snapping that centers and enlarges the current element on the screen and restricts scrolling to one element at a time
    - Buttons for target and previous values for time-based sets
    - Activity bar at the bottom of the screen showing the elapsed time with a button to end the current training session
    - Automatic start of an in-progress training session when a session without recorded sets is opened
    - Automatic end of the in-progress training session when all sets are recorded or the end of the session is reached
- Routines page: Option to show and copy routine as text
- Routine page:
    - Option to show and copy routine as text
    - Rearrangement and removal of exercises, rests and sections by drag and drop
- Exercise page:
    - Estimated maximum reps to reps chart
    - Estimated 1RM to weight chart
- Profile dialog, accessible from the navigation menu:
    - Editing of the user's own data
    - Management of the user's own passkeys (registration, renaming, deletion)
- Administration dialog:
    - Body height of users
    - Role of users
    - Warning when demoting or deleting the last admin
    - Creation of one-time login links for users
    - Deletion of passkeys of users
    - Notice about unavailable passkey login and login links when no public URL is configured

### Changed

- Administration from a page to a dialog, allowing user management without leaving the current page
- Version information and the log from the administration page to the About dialog, accessible from the navigation menu
- Synchronization to include the data of the signed-in user, applying changes made outside the app without signing in again and signing out if the session was ended on the server
- Expiry of a sign-in to one year after signing in instead of one year after the last use
- Presentation of error messages from a dialog to a notification below the navigation bar, showing the reason with the affected action below it
- Severity of recoverable notifications from error to warning
- Wording of the message for a server that cannot be reached to "Server unreachable"
- Rounding of the timer countdown up to the next full second, so that each number is shown for a whole second
- Reporting of a server that does not answer in time as unreachable instead of as an unspecific error
- Server response times to be shorter
- Synchronization to skip the download of unchanged data
- Default theme to follow the theme of the system
- Example data of the demo mode to two realistic training logs
- Navigation bar:
    - "Log out" to "Sign out"
    - Opening of the menu via the menu button on all screen widths, keeping all menu entries reachable on wide screens
    - "Sign out" as the last menu entry
    - Reporting of a missing connection to the server from an indicator to a notification
    - Reporting of a failed synchronization from an indicator to a notification
- Login page: Sign-in flow to require entering the username instead of selecting a user
- Training sessions page:
    - RPE chart to average per-set RPE values instead of per-session averages
    - Wording of chart legend labels for set volume to be consistent with other pages
- Training session page:
    - Weight input resolution from 0.1 to 0.01 kg
    - Preservation of an in-progress training session when editing a different one
    - Dimming of inactive exercise sections to occur only while a training session is in progress
- Routines page: Prevention of the deletion of routines that are used in the schedule
- Routine page:
    - Weight input resolution from 0.1 to 0.01 kg
    - Order and wording of chart legend labels
- Exercise page:
    - Order of charts to show performance metrics before volume metrics
    - Order and wording of chart legend labels
- Muscles page: Wording of chart legend labels for set volume to be consistent with other pages
- Body weight page: Order of chart legend labels
- Body fat page: Order of chart legend labels
- Administration dialog: Restriction to admin users

### Fixed

- Outdated information related to the current date being shown when the app remains open past midnight
- Acceptance of invalid values by the server that could make the affected pages permanently unusable
- Error being reported for a change that was successfully saved on the server when storing the change on the device failed
- Sign-out being aborted instead of completed when the data on the device could not be removed
- Sign-in and sign-out being undone by requests of the previous session that were still in progress
- Incorrect background color in calendars
- Missing and distorted beeps of the timer
- Distorted beeps of the metronome
- Repetition of metronome beeps after the app was in the background
- Settings not being accessible in browsers without support for notifications
- Enlarged text in some places on iOS devices
- Unnecessary symbols on the on-screen keyboard of some devices for the timer
- App not starting after an update was confirmed
- Home page: Incorrect load value when the oldest training session was not the first one added
- Training sessions page:
    - Incorrect chart legend label
    - Ordering of training sessions in the table by creation instead of by date
    - Incorrect load chart when the oldest training session was not the first one added
- Training session page:
    - Missing numbering of exercises within compound sets for time-based sets
    - Manual metronome adjustments being reset immediately instead of persisting until the current element changes
    - Loading indicator staying visible after leaving the page while a change is being saved
    - Missing decimal separator on the on-screen keyboard of some devices for weight and RPE, and unnecessary symbols for reps and time
- Routine page:
    - Loading indicator staying visible after leaving the page while a change is being saved
    - Ordering of training sessions in the table by creation instead of by date
    - Ordering of previously used exercises by creation instead of by name
    - Missing decimal separator on the on-screen keyboard of some devices for weight and RPE
- Exercise page:
    - Changed muscles not being shown until the next synchronization
    - Ordering of training sessions in the table by creation instead of by date
    - Ordering of recorded sets by training session creation instead of by date
- Body weight page: Missing decimal separator on the on-screen keyboard of some devices for the weight
- Body fat page: Missing and incorrect chart legend labels for body weight

## [0.7.0] - 2026-05-10

### Added

- Home page: Direct access to routines, exercises and muscles
- Training session page: Numbering of exercises within compound sets
- Routines page:
    - Option to copy routine
    - Keeping of filter settings in browser history
    - Name pre-filled from search term when adding
- Routine page:
    - Option to archive routine
    - Option to copy routine
    - Option to delete routine
- Exercises page:
    - Option to copy exercise
    - Option to change exercise properties
    - Keeping of filter settings in browser history
    - Name pre-filled from search term when adding
- Exercise page:
    - Option to copy exercise
    - Option to delete exercise
- Interval controls: NOW button to show the interval from the first entry to today
- Error messages on input fields
- Error page for unexpected errors
- Synchronization indicator in navigation bar
- CLI argument for database path when creating config
- Support for Python 3.14

### Changed

- Home page: Separate sections for training and health
- Training page: Renamed to training sessions page
- Training session page:
    - View mode:
        - Horizontal alignment of reps, time, weight and RPE
    - Edit mode:
        - Compact layout
        - Possibility to select any exercise set as the next one
- Routines page: Always display archive
- Routine page: Editing via action buttons and clickable properties instead of edit mode
- Exercise page: Colors of property tags
- Charts on training-related pages: Unified labels
- Interval controls: Reordered predefined interval buttons and moved navigation buttons next to the interval bounds
- Action buttons in lists: Use menu for multiple actions
- Metronome, timer and stopwatch available on all pages

### Fixed

- Exercises page: Loss of muscle associations when renaming exercise
- Exercise page: Missing interval controls when selecting interval with no data
- Indefinite waiting when server request receives no response

### Removed

- **BREAKING**: Possibility to serve app from subdirectory
- Training session page: Links to routines, exercises and muscles pages

## [0.6.0] - 2025-09-14

### Added

- Exercise catalog
- Log view
- Limited offline mode: Access to cached data when offline
- Support for Python 3.13

### Changed

- Omit calendar and tables that contain no data on exercise page

### Removed

- Support for Python 3.9

### Fixed

- Caching of app

## [0.5.0] - 2025-01-26

### Added

- Tracking of trained muscles
- Dark mode
- Descriptions of measuring points on body fat page
- Archiving of routines
- Button for saving changes during guided training session
- Settings for hiding UI elements related to RPE and TUT
- Option to prefer exercise in training session
- Option to add same exercise in training session
- Shortcut for inserting values of previous set into current set
- Suggestion of exercises that train similar muscles when replacing exercise in training session
- Splash screen

### Changed

- Background color of sections on routine page and training session page
- Default interval on exercise, body weight, body fat and menstrual cycle page to three months
- Use term RPE instead of intensity
- Improve display of charts when all values are zero
- Omit charts that contain no data
- Hide empty columns in training tables
- Consider sets without RPE value to be hard sets
- Calculate average body weight even with less than nine values
- Use 7 day centered moving total for set volume chart on training page
- Use 7 day centered moving average for RPE chart on training page
- Improve appearance of charts on training page
- Unify fonts in charts
- Allow option to add exercise at any position in training session
- Keep search term on exercises and routines pages when going back in history
- Display recent and previous exercises separately
- Improve delete dialog by adding name or date

### Fixed

- Order of training sessions on training page
- Caching to improve startup time
- Set volume of training sessions by ignoring empty entries
- Reject trainings, body weight, body fat and period entries in the future

## [0.4.1] - 2024-05-20

### Fixed

- Search box in dialogs for adding and appending exercise to training session
- Missing rest when deferring penultimate exercise in training session
- Broken timer when returning to guided training session
- Fallacious summary when editing routine
- Error handling during database upgrade

## [0.4.0] - 2024-04-22

### Added

- Option to replace exercise in training session
- Option to defer exercise in training session
- Option to add set in training session
- Option to add exercise in training session
- Option to remove set in training session
- Option to remove exercise in training session
- Option to append exercise in training session
- Possibility to create empty training session
- Blinking of time when timer in training session is paused
- Sections when editing training session
- Calculation of average weekly change in body weight
- Display of estimated duration and total number of sets on routine page
- List of sets on exercise page
- Possibility to copy existing routines when creating new ones
- Support for notifications in Chrome for Android
- Possibility to disable notifications in settings
- Description on how to allow notifications in browser
- Caching to improve startup time
- Update mechanism
- Double beep 10 seconds before timer expires

### Changed

- **BREAKING**: Location must include trailing slash if app is being served from subdirectory (see README for sample configuration)
- Design of training session page
- Design of routine page
- List routines sorted by last use
- Disable automatic metronome by default
- Skip rests with automatic flag and no duration

## [0.3.0] - 2024-01-02

### Added

- Training sections
- Definition of targets in routines
- Prediction of next menstrual cycle
- Calculation of average and variation of menstrual cycle length
- Search box to exercises and routines page
- Renaming on exercise and routine page
- Warning about unsaved changes before leaving page
- Possibility to create exercises while editing routines
- Loading indicator to all pages
- Charts for load and set volume
- Calendar
- Interval button for showing all values
- Display of interval bounds
- Beeps when timer expires
- Automatic metronome
- Notifications when going to next section of training session (not supported by Chrome Android)
- Compact overview of recorded training sets
- Adjustable beep volume
- Automatic upgrade of database
- Support for Python 3.11 and 3.12

### Changed

- Improve performance by reducing network usage
- Improve workout page
- Display weekly totals/averages in charts on workouts page
- Limit minimum interval to one week
- Limit possible intervals by first value entry and current day
- Go to workout page after adding workout
- Rename workouts to training
- Rename workout to training session
- Move links to routines and exercises pages to training page

### Removed

- Support for Python 3.8
- Body weight from period chart

### Fixed

- Adding workout on same date as existing workout
- Missing last bar in bar chart
- Disabled save button on workout page in case of error

## [0.2.0] - 2022-11-04

### Changed

- Use client-side rendering (CSR) instead of server-side rendering (SSR)
- Enable changing port number when running local server using CLI

## [0.1.0] - 2021-10-16

### Added

- Initial version of web app

[Unreleased]: https://github.com/treiher/valens/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/treiher/valens/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/treiher/valens/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/treiher/valens/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/treiher/valens/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/treiher/valens/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/treiher/valens/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/treiher/valens/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/treiher/valens/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/treiher/valens/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/treiher/valens/compare/1b1733763a5f904886da9d49ea545a527f11e17f...v0.1.0
