# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.16.1] - 2026-12-28

### Added

- Shared dual-format contract indexer (`skills/change/scripts/ic_index.py`) and regenerated-delta change activation plus recursive trivial-command detection in `skills/change/scripts/rule_engine.py`.
- `verification-pack` UX seed schema (`skills/verification-pack/references/experience-seed.schema.json`) and exercised write-walk generators and validators (`skills/verification-pack/scripts/vp_ux_seed.py` and `skills/verification-pack/scripts/vp_ux_walks.py`), emitting shared four-state goals, ordered exit assertions, persisted save-and-reload outcome proofs, per-feature single-stage funnels, and write-operation coverage checks.
- Metadata-driven `Strictness` column and structural conventions `CV-11` through `CV-13` in `skills/coding-guidelines/references/conventions.md`, language-neutral mechanical rule templates in `skills/coding-guidelines/references/rule-templates.json`, and record rule `CG.R13` enforcing zero-waiver mechanical checks and monotonic `CV-12` burn-down limits across `check` and `apply`.
- Required Day-0 contract and pack digest pins plus capability-scoped `handoff_contract` in `skills/slice-plans/references/slice-plans.schema.json`, record rule `SP.R8` for Day-0 freeze and `SL.0` DAG reachability under `--require-upstream`, cohesive `skills/slice-plans/scripts/sp_markdown.py` with `SP.R9` markdown parity, and `SP.*` root `merge_targets` in `skills/change/stages.json`.

### Changed

- `verification-pack` enforces leading-slash UI paths (`^/(?!/)\S*$`), supports `required_label` on UI test bindings, refuses UI-page features with zero interactive handles across `build`, `export`, `apply`, and `VP.R4`, omits empty trace arrays on passive UX states, and requires full page-and-step handle exercise for claimed trace IDs in `VP.R9`.
- `coding-guidelines` pins `skills/coding-guidelines/references/conventions.md` in `StageSpec.schema_files` so convention strictness edits invalidate stage `check_id` digests.

## [0.16.0] - 2026-12-26

### Added

- JSON-first stage 1 and stage 2 canonical models (`context-model.json` and `use-case-model.json`) for `context-diagram` and `use-cases`, with deterministic diagram rendering in `scripts/model-to-ofk.py`.
- Unified scope vocabulary and `UcRef` record handling in `skills/change/scripts/prd_scope_model.py`.
- Clean Code `StageSpec` and `skills/change/scripts/rule_engine.py` shared validation architecture across stage owners.
- `scripts/clean_code_gate.py` static gate (`RC11`) and public Python import-closure verification (`RC12`) in `scripts/release-check.py`.
- `verification-pack` four-state UX review seeds (`VP.R9`) for `front-end-agent` with upstream use-case trace checks.
- `scripts/onboard.py --doctor` diagnostics for runtime dependencies and parent-directory `prd-settings.json` discovery.
- Community and governance files (`CHANGELOG.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, GitHub issue templates, and pull request template) plus `https://c1v.ai` metadata links in `pyproject.toml`, `.claude-plugin/plugin.json`, and `.claude-plugin/marketplace.json`.

### Changed

- `Gate.measure` verifies copy-matched visual drawing digests and bindings against canonical stage data before allowing a fold.
- `skills/change/scripts/fold.py` prints a one-line `https://c1v.ai` hint on interactive TTY runs after a successful fold, suppressed on non-TTY output or when `PRD_NO_PROMO` is set.

## [0.15.0]

### Added

- Initial public open-source release of 28 systems-engineering Agent Skills with 23 implemented stage owners.
- Offline design-bundle verification and stage gates across `interface-contract`, `verification-pack`, and `slice-plans`.
- Neutral diagram viewer adapters (`openflowkit`, `mermaid`, `plantuml`, `drawio`, `excalidraw`, `custom`, and `none`).
- End-to-end Parcel 24-stage worked example (`skills/change/examples/parcel/run_example.py`) covering baseline, impact, delta, check, and fold.
