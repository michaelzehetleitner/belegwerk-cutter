# Belegwerk cutter

**Public alpha component.** The first supported Belegwerk application stack targets
macOS on Apple Silicon. This supported-installation scope applies to the integrated
stack; cutter itself is a pure Python library. See the shared
[release notes](https://github.com/michaelzehetleitner/belegwerk-door/blob/v0.1.0-alpha.6.1/RELEASE-NOTES.md) for the compatible components,
completed checks and known limitations.

A pure, deterministic library that divides scholarly text into chunks with locators: `cut(CutInput) -> chunks + receipt`. It uses the ordinary [Contract C](CONTRACT-C.md) included here and reads no files, databases, PDFs or networks. Belegwerk search supplies the text and structure through an adapter.

Cutter has no service of its own. It is installed together with the other five Belegwerk repositories, side by side, as described in the shared [installation guide](https://github.com/michaelzehetleitner/belegwerk-door/blob/v0.1.0-alpha.6.1/INSTALL.md). Python 3.12 or newer is required; exact dependency versions are in `uv.lock`.

For development, install the declared development group and run `pytest`, `ruff check src tests scripts` and `python scripts/loc.py`. Tests use invented `CutInput` fixtures.

Original application code: Copyright 2026 Michael Zehetleitner, GNU Affero General Public License version 3 only. See [LICENSE](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md). Feedback: [GitHub Issues](https://github.com/michaelzehetleitner/belegwerk-cutter/issues).

This is release `v0.1.0-alpha.6.1` of 29 November 2026, the first public release of the six Belegwerk repositories (belegwerk-pdf2multiview, belegwerk-cutter, belegwerk-search, belegwerk-door, beleg-viewer and aussagewerk). For this release, an installation of all six from fresh clones passed on 29 November 2026 (details in the installation guide), and the 172 automated tests of cutter passed. The unresolved regex licence question is documented and accepted for this source alpha in [the third-party notices](THIRD_PARTY_NOTICES.md).

## For maintainers

Before a push, set `git config core.hooksPath .githooks` and run `python3 scripts/check_public_release_files.py --history --data "$BELEGWERK_DATA"` with your private data folder outside the checkout. The check displays finding locations and categories without matched values.
