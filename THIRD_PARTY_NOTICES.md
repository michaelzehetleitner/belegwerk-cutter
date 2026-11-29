# Third-party notices

Original belegwerk-cutter application code and documentation: Copyright 2026 Michael Zehetleitner. Licensed under GNU Affero General Public License version 3 only (SPDX: AGPL-3.0-only); see LICENSE. Third-party components retain their own terms. Company use is allowed; input documents and ordinary user data remain private and are not relicensed as application source. Project contact: GitHub Issues.

This source copy contains no Python environment, dependency wheels, executable tools, model weights or private corpus. Install independently downloaded components intact with their upstream license files. Any future binary/container redistribution needs the licenses, notices and corresponding-source material for the exact files shipped; this inventory does not clear such a distribution.

## Dependency licensing status

The source-release review found compatible declared routes for MIT, BSD, Apache-2.0, Python Software Foundation and applicable Mozilla/lesser-license components. PyMuPDF/MuPDF uses its AGPL route; an alternative commercial license is optional. Keep all upstream notices. The inherited Secret Labs permissions in regex remain unresolved: [the upstream clarification question](https://github.com/mrabarnett/mrab-regex/issues/622). The maintainer accepts the documented uncertainty for this public source alpha while continuing clarification; an authoritative resolution is not a prerequisite for this source release. Compatibility remains unresolved. This acceptance does not clear redistribution of a bundled binary or container environment.

Docling's Heron model is Apache-2.0; the pinned TableFormer v2.3.0 model uses Community Data License Agreement Permissive 2.0. Neither model is bundled. OCR tools, Git, Dolt, uv and optional GROBID are installed separately and retain their own licenses. Development dependencies are included in the lock inventory; they are not needed for end-user runtime.

## Exact locked external package versions

The table includes platform-conditional and development entries; it does not claim every entry is installed on macOS. See uv.lock for markers, artifact URLs and hashes. Preserve each downloaded distribution's complete license tree.

| Package | Version |
|---|---|
| certifi | 2026.11.20 |
| charset-normalizer | 3.5.1 |
| colorama | 0.4.6 |
| idna | 3.19 |
| iniconfig | 2.3.0 |
| packaging | 26.3 |
| pluggy | 1.6.0 |
| pygments | 2.21.0 |
| pytest | 9.1.1 |
| regex | 2026.7.19 |
| requests | 2.34.2 |
| ruff | 0.16.4 |
| tiktoken | 0.14.0 |
| urllib3 | 2.8.0 |
