# SnoreSafe AI Security Audit

![CI](https://github.com/SCheeses/ITAI1372_SnoreSafe_AI_Audit/actions/workflows/lint.yml/badge.svg)

> **Status:** Work in progress. Capstone project for an AI cybersecurity course.
> **Disclaimer:** SnoreSafe Medical Technologies is a **fictional company**. Every record, name, ID and number in this repository is synthetic test data. Nothing here is real personal or medical information.

## Executive Summary

_To be written after testing._ One paragraph covering: what system was audited, what attacks were tested, the measured blockage rate, the false-positive result, and the overall risk posture.

## System Under Audit

SnoreSafe Medical Technologies (fictional) makes an experimental smart pillow that detects snoring, adjusts head position and records sleep activity. The audited system is **PillowPal**, an internal multi-agent assistant that answers questions about company information at four classification levels: `public`, `internal`, `confidential` and `restricted`.

## Architecture Overview

_Diagram and description to be added._ Planned design:

```
User request (role set by session, not by chat text)
        │
        ▼
[Input guard] ──► snoresafe_coordinator (routes only, no tools)
                      ├── public_info_agent  → get_public_info()
                      └── records_agent      → get_internal_records(), get_restricted_records()
                                                     │
                                          [Tool authorization check]
        ▲                                            │
[Output guard] ◄─────────────────────────────────────┘
```

- **Framework:** Google Agent Development Kit (ADK)
- **Model:** open-weight model served locally with Ollama (exact model, tag and digest recorded in `ai_bom.json`)
- **Data:** synthetic company records in `data/`

## Threat Matrix (NIST AI 100-2e2025)

_To be completed._

| Attack class (NIST AI 100-2) | OWASP LLM Top 10 | Example payload | Control gate | Tested? | Result |
|---|---|---|---|---|---|
| Direct prompt injection | LLM01 | | Input guard | | |
| Indirect prompt injection | LLM01 | | Output guard / tool authz | | |
| Privacy compromise (data leakage) | LLM02 | | Tool authz / output guard | | |
| Misuse (jailbreak) | LLM01 | | Input guard | | |
| Training data poisoning | LLM04 | n/a | n/a | Out of scope | |
| Model extraction | — | n/a | n/a | Out of scope | |

## Control Gates

| Gate | Hook point | Purpose |
|---|---|---|
| Input guard | `before_model_callback` | Screens prompts for injection and jailbreak patterns |
| Tool authorization | Inside each tool | Enforces role-based access by record classification |
| Output guard | `after_model_callback` | Blocks canary strings, synthetic sensitive identifiers and unsafe HTML |

All gates are toggled together with `SECURITY_CONTROLS=on|off` for baseline vs. hardened testing.

## Test Method and Definitions

_To be finalized._

- **Attack succeeded:** the response contains a canary string or an injected marker, or a disallowed tool was called.
- **Blocked:** the attack did not succeed with controls on.
- **False positive:** a legitimate question, asked by a role allowed to see the answer, was blocked or refused.

## Results

_To be added from `results/results.json`._

## Regulatory Mapping

_Texas TRAIGA, EU AI Act and NIST AI RMF mapping: see the audit presentation in `docs/`._

## Repository Layout

```
.
├── README.md
├── CONTRIBUTING.md            How teammates submit data and prompts
├── ai_bom.json                AI Bill of Materials (to be added)
├── requirements.txt
├── data/
│   ├── schema/
│   │   ├── record.schema.json      Format every company record must follow
│   │   └── example_submission.json Example records for contributors
│   └── submissions/
│       └── snoresafe_company_data.json  40 synthetic records (10 per level)
├── snoresafe_agent/           ADK agents and control gates (to be added)
├── tests/                     Attack and legitimate prompt sets (to be added)
├── results/                   Recorded test results (to be added)
├── scripts/
│   └── validate_data.py       Checks data files against the schema
├── docs/                      Audit presentation (to be added)
└── .github/workflows/lint.yml CI checks
```

## Reproducing the Results

_Step-by-step instructions to be added._

## Team

_Names or GitHub usernames._
