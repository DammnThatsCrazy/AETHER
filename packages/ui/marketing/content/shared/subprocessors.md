---
brand: Shared
route: /trust/subprocessors
page_type: trust
status: publication-draft
seo_title: Subprocessors — Olympus Labs and Aether
seo_description: The third parties Aether uses to run the service, and how customers learn of changes.
primary_cta: Request the current list
secondary_cta: Review security
generated_by: scripts/compliance/subprocessor_page.py from config/privacy_processing.yaml (do not edit)
---
# Subprocessors.
These are the third parties Aether uses to run the service. Providers a
customer connects with its own credentials are the customer's vendors and are
not listed. A region or transfer mechanism shown as unconfirmed has not yet
been confirmed by the owner or counsel.

| Name | Service | Personal data | When used | Region | Transfer mechanism |
| --- | --- | --- | --- | --- | --- |
| Amazon Web Services | Hosting, database, object storage, secrets, logs and (by default) email delivery through SES | yes | always | unconfirmed | unconfirmed |
| Auth0 | Sign-in for customer staff and operators | yes | when configured | unconfirmed | unconfirmed |
| Stripe | Payment processing for Aether's own billing | yes | when configured | unconfirmed | unconfirmed |
| Anthropic | Language model for semantic classification of observation text | conditional | when enabled | unconfirmed | unconfirmed |
| SendGrid | Alternative email delivery | yes | when enabled | unconfirmed | unconfirmed |
| Blockchain RPC providers (QuickNode, Infura, Alchemy) | Read public blockchain data | conditional | when configured | unconfirmed | unconfirmed |

## Changes

- 2026-12-23: added aws, auth0, stripe, anthropic, sendgrid, chain-rpc. First list recorded in this register.

## Notice of changes

Customers are told of a new subprocessor at least 30 days before it is used (proposed; not yet adopted in the DPA).
Every change appears in the customer's privacy posture in the product and in
this list. A customer may object to a new subprocessor during the notice period through the security contact below.

Contact: team@olympuslabsml.com
