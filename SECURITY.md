# Security Policy

## Reporting a vulnerability

dgbit is pre-launch. Security findings are tracked in **public issues** on purpose, so that fixes and discussion stay visible.

1. **Default:** open an issue with the `security` label: https://github.com/cryptuon/dgbit/issues/new
2. **If a finding must stay private** (for example, it affects a deployment someone else runs, or would expose someone's API keys), use **[Report a vulnerability](https://github.com/cryptuon/dgbit/security/advisories/new)** instead, or email **contact@cryptuon.com** with "dgbit security" in the subject.

Expect an initial acknowledgement within a few working days.

dgbit handles exchange API keys and can place orders, so we are especially interested in: API-key leakage (logs, images, error messages), unauthenticated access to order or position endpoints, and anything that could cause unintended orders.

When reporting, please include:

- A description of the vulnerability and its potential impact
- Steps to reproduce, or a proof-of-concept where possible
- The affected version (or commit) of the project
- Any mitigations or workarounds you've identified

## Coordinated disclosure

We'll work with you to understand the issue, assess severity, and prepare a fix. We ask that you:

- If you reported privately, give a reasonable window for a fix to land before disclosing it publicly
- Avoid testing against shared infrastructure, third-party services, or other users' data
- Don't use the vulnerability beyond what's needed to demonstrate it

Once a fix is shipped, we're happy to credit the reporter in release notes unless they prefer to remain anonymous.

## Scope

This policy covers the source code in this repository. It does not cover:

- Third-party dependencies (please report those upstream first)
- Issues in user infrastructure caused by misconfiguration
- Vulnerabilities that require physical access to the system

## Supported versions

This project is under active development. Security fixes are typically applied to the `main` branch and the most recent tagged release. Older versions may not receive backports unless specifically requested.

## Out-of-scope research

We don't operate a bug bounty program. Reports are appreciated, and credit is given for valid findings, but we don't offer monetary rewards at this time.
