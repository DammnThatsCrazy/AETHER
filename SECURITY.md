# Security

## Reporting a vulnerability

Email **team@olympuslabsml.com** with "Security" in the subject. Include what
you found, how to reproduce it, and what an attacker could do with it. Please
do not open a public issue for a vulnerability.

What to expect:

- We acknowledge your report within 3 business days.
- We tell you whether we can reproduce it and what we plan to do.
- We tell you when it is fixed and, if you want, credit you.

Please act in good faith: test only against your own account or a sandbox,
do not access or change other people's data, do not degrade the service, and
give us reasonable time to fix the issue before you disclose it. We will not
pursue legal action against research done in good faith within these limits.

In scope: the Aether API, the Aether web applications, the SDKs and the
`aether` CLI published from this repository. Out of scope: denial-of-service
testing, social engineering, physical attacks, and findings in third-party
services we use (report those to the provider).

The same contact appears in `/.well-known/security.txt` on the Aether sites.
`scripts/validate_privacy_processing.py` fails if either drifts from
`security_contact` in `config/privacy_processing.yaml`.

## Incidents and personal-data breaches

Customers report a suspected incident to the same address. How we assess and
notify is in `docs/operations/runbooks/BREACH-NOTIFICATION.md`.

## Documentation

- `docs/reference/security/privacy.md` — Privacy and data handling
- `docs/reference/security/tenant-isolation.md` — Tenant data isolation
- `docs/reference/security/credential-handling.md` — Credential management
- `docs/reference/security/data-retention.md` — Data retention policies
- `docs/reference/security/compliance-roadmap.md` — Compliance roadmap

## Current state

Aether is pre-production. Security controls are implemented and tested but not
formally audited or certified. Aether is not SOC 2 compliant. See
`docs/operations/SECURITY-READINESS.md` and the generated trust pack
(`npm run compliance:trust-pack`).
