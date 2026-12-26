# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/).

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
