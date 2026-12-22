# About this build

This documentation was built on **2026-12-22 18:56 UTC** from commit 1c9e48e on branch main, for **enlace 0.1.96** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 1c9e48e2d116fe6bc33d5382820948e7ebb00a43 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/i2mint/enlace         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | i2mint/enlace                                                                 |
| Run          | 51141797994                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 1c9e48e2d116fe6bc33d5382820948e7ebb00a43 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                           |
|---------------|---------------------------|
| theme         | auto (Sphinx theme furo)  |
| accent        | #006786                   |
| api_generator | autosummary               |
| ignore        | tests/, scrap/, examples/ |
| agent_outputs | true                      |
| aggregates    | md                        |
| ai_artifacts  | true                      |

## Package on PyPI

Latest release: 0.1.96, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/i2mint/enlace && cd enlace
git checkout 1c9e48e2d116fe6bc33d5382820948e7ebb00a43
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
