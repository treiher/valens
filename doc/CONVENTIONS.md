# Conventions

Cross-cutting decisions for changes to Valens that are not enforced by tooling. For a description of the system itself, see the [Architecture](ARCHITECTURE.md) document.

## Code layout

- Functions are ordered caller before callee (stepdown rule): high-level functions first, followed by the helpers they call.

## Terminology

- UI text uses "training session", never "workout". The REST API and the database schema predate this decision and keep `workout` in routes and model names. The two vocabularies coexist deliberately; new user-facing text always uses "training session".
- A muscle of an exercise is *worked*, *stretched* or both, and an exercise whose muscles are all stretched and none worked is *stretch-only*. Statistics distinguish the kinds by the muscles, never by the category of an exercise. In code, the level at which a muscle is worked is named `stimulus` and the level at which it is stretched `stretch`.
- A *measurement* is a signed, unitless value taken once per exercise, side and training session, such as a reach, a jump height or a distance. It is not called "result" or "range".
- The *sides* of a routine activity state whether it is performed with both sides at once, *per side* or *alternating*. A per-side activity is prescribed once and recorded as a *pair*, a left and a right set of the same exercise directly following each other in either order, each carrying its *side*. An alternating activity is performed with both sides in one set, one after the other, and recorded as one set of the alternating side, whose reps are those of both sides added up, or its time if it has no reps, and whose weight is that of both sides at once.

## User interface

- Colors come from the theme, never from fixed shades, so that text stays legible in both the light and the dark theme. Muted and emphasized text use the weak and strong text colors of the theme.
- A dialog with several parts divides them into sections headed by captions. An action that applies to a section, such as adding an item, sits at the right end of its caption. Pages head their sections with titles, and group content within a section under captions. A page that shows a single compact block of information, such as the details of an exercise, groups it under captions without titles.
- A setting that takes effect immediately and is either on or off is a switch. A choice between named options, or a value that is saved with a form, is a set of side-by-side buttons, so that changed values can be highlighted until they are saved.

## Error messages

The mechanisms by which errors are surfaced are described in the [error handling](ARCHITECTURE.md#error-handling) section of the Architecture document.

Error messages are written as sentence fragments: lowercase unless the first word is an acronym, no leading article, no terminating period, so that they read naturally after a prefix, as in "failed to delete rotation: rotation is used in the schedule". This covers the `Display` strings of domain error enums, the `details` strings of backend responses and the conflict reasons of the domain service.

The same message is also shown on its own, as in a field error, and is capitalized where it is displayed. Messages printed by the CLI are the exception, since nothing capitalizes them: they are written capitalized.

When the same condition is checked in both the domain service and the backend, both sides use the byte-identical fragment so the surfaced message is the same regardless of which layer rejects the operation.

## Comments

- The default is no comment. One is added only when the *why* is non-obvious, such as a hidden constraint, a workaround, or an invariant. Comments do not restate *what* the code does.
- Comments in `domain` describe behavior and invariants. They never name UI callers, motivating scenarios, or other layers.
- Doc comments outside `domain` may describe how a module collaborates with its direct dependencies; module-level (`//!`) docs are the place for it. They do not enumerate the callers of an item, which goes stale as callers are added.
- Identifiers of other modules named in doc comments are written as intra-doc links, so a rename or removal is caught by `cargo doc`.
- A comment ends with a period only if it is a grammatically complete sentence. Short fragments and labels (`// Capture scroll position`, `// Brzycki`) take no terminating period.
- Identifiers in comments are wrapped in backticks: parameter names, local variables, function names, type names, and enum variants (`None`, `Some`, `Ok`, `Err`). Rule of thumb: backtick anything a reader could `grep` for. English nouns, math expressions, and numeric literals stay plain. Clippy's `doc_markdown` lint enforces this for Rust `///` comments; `//` comments, Python comments, and docstrings rely on convention.
- Prose in comments contains no em-dashes.

## Tests

- Coverage is a floor, not a goal: tests assert invariants and observable behavior. Tests that merely restate the implementation or exist only to satisfy coverage are not added.
- A claim about a value belongs to `domain` or to an extracted helper, a claim about what a component renders for a given state to a render test, and a claim that needs a browser to an end-to-end test.
- A claim needs a browser where it depends on real events, on the document as the browser builds it, or on a browser API, as in an interaction, router state, a reload, offline behavior, a backend round trip, layout, timing, or the clipboard.
- Where both a render test and an end-to-end test could hold an assertion, the render test wins, unless reaching the state needs more scaffolding than the state is worth.
- A feature a user reaches through the interface keeps end-to-end coverage of that path, however much render coverage it has. What moves out are the variations on the state so reached: the empty and error states, the filter combinations, the boundary data, and the variants of a user property such as the sex.
- Render tests render a component to HTML on the host with the helpers in [`test_render.rs`](../crates/web-app-dioxus/src/test_render.rs), and locate elements by test-id or by the text the user sees, never by class name or by structural position from the root. Each test asserts the part of the output it is about: a chart through the branch it renders and the controls and tables around it, never through the generated SVG.
- End-to-end tests locate elements by test-id, not by styling. Test-ids are never used in these tests directly; they are encapsulated in the page objects under [`tests/e2e/pages`](../tests/e2e/pages), which are introduced or extended as needed. Render tests use test-ids directly.
- Tests assert element state through data attributes, not through CSS classes. A state that tests need to observe, such as the selected theme, the drop state during a drag or the severity of a log entry, is rendered as a `data-*` attribute, so that restyling does not break the tests.
- End-to-end tests of drag & drop use `mouse.move` instead of `hover` during drags, and scroll the drag handle and the targets to the center of the viewport first, avoiding auto-scroll artifacts in Playwright. A drag is activated by a movement on the handle itself, so that a release without an intermediate hover drops on the source instead of on whatever element the pointer happens to be over.
- End-to-end tests run against each browser in the form factor its users have: Chromium and WebKit with a phone device profile, Firefox on the desktop, as Playwright does not support device emulation there (`make test-e2e DEVICE="Pixel 7"`, `make test-e2e BROWSER=firefox`, `make test-e2e BROWSER=webkit DEVICE="iPhone 15"`). Tests that depend on the Chrome DevTools Protocol, like touch input and the virtual authenticator, are marked `chromium_only` and skipped on other browsers. This set of browsers is what [the README](../README.md#features) states as supported, so extending or reducing it changes both.

## Intentional duplication

- The DTOs in [`rest.rs`](../crates/storage/src/rest.rs) and [`indexed_db.rs`](../crates/storage/src/indexed_db.rs) are kept separate even where they currently coincide. Each adapter owns its serialization format (wire format of the REST API, persisted browser data) and must be able to evolve it independently, so the duplication is intentional and must not be removed.
- The backend validates every constraint the domain validates, even though the frontend enforces them as well, so that clients bypassing the frontend cannot store invalid data. Where this requires mirrored constants or bounds, they are kept in sync by hand and carry a comment naming the domain definition they mirror. Where the backend is deliberately stricter than the domain, the comment states so. Changes to such domain definitions include the corresponding backend update.
- The mirrored values are collected in [`limits.py`](../valens/limits.py). The check constraints in [`models.py`](../valens/models.py) are the exception: they are versioned schema and keep their literals.
- The domain represents an unset numeric value as zero, the backend as `NULL`. Nullable columns therefore reject 0, while non-nullable columns store 0 as the unset value. This asymmetry follows from the column definition and needs no per-site comment.

## Commits

- The title states what the commit does to the codebase, not what the app does at runtime: "Add a property filter to the exercises page" rather than "Filter custom exercises by their properties". The verb states what happens to the code, the object names where the change lands, so that the log can be skimmed without opening the diffs.
- The title is capitalized, carries no scope prefix and no terminating period, and fits within 72 characters.
- The behavior a change produces for users is described in the changelog, not in the title.
- The body is added only where the *why* is not evident from the diff, such as a browser behavior or a constraint that ruled out the obvious approach. It gives the reason, not a summary of the changes.
- Trailers close the message: `Assisted-by: <assistant>` where an assistant contributed, as in `Assisted-by: Claude Opus 5`, followed by `Refs: #<issue>` for the issue a change belongs to.

## Changelog

- Entries are written for users: user-facing language ("screen" rather than "viewport") and one noun phrase per bullet that reads as the object of the section verb ("Added ...", "Changed ...").
- Changes affecting several pages get one bullet per page, even if the text repeats. A change to a shared element that behaves identically wherever it appears gets a single bullet naming that element instead, with a page-specific bullet added only where the behavior differs.
- A page or dialog with a single entry is written as `Page: Entry` on one line. Several entries are collected under a `Page:` bullet with one nested bullet each.
- Within a section, entries are ordered by scope: entries affecting the whole app, followed by the navigation bar, the pages, and the dialogs. The pages follow the order of the navigation menu, with the login and home page first and each list page before the page of a single entry, as in training sessions page before training session page. Changes to the exercises of the catalog are collected under an `Exercise catalog:` bullet after the pages and before the dialogs, instead of being repeated for each page that shows them.
- The entries affecting the whole app are ordered by audience: entries about the app, the CLI, and the configuration and deployment. A new page is an entry about the app and is listed there, not among the pages.
- Exercises, like other things of the app, are written in lowercase as common nouns, such as "the lat pulldown" or "the Romanian and stiff-legged deadlifts", keeping the capitals of proper names. Text exactly as the app shows it, such as a new name or label, is quoted in its own casing, as in "which reads "Kettlebell Single-Leg Romanian Deadlift"". Spellings a user might type, such as "push ups", are quoted as typed.
- The "Unreleased" section describes the net change since the last release. Intermediate states that are added and reworked within the same cycle are not mentioned.
