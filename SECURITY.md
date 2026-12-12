# Security and operational limits

All snapshots are experimental. Use an unprivileged account with trusted commands in an isolated lab. The launcher is not a sandbox. Descendants may inherit descriptors and send events. Unexpected input, blocked logs, early exits and signals can interrupt supervision or leave descendants. Use an independent job supervisor and resource limits.

Do not publish credentials, prompts, private traces, customer data, host identifiers or unredacted stderr. For a sensitive issue use a private maintainer channel if available. Otherwise request a contact without disclosing sensitive details. No production support or response SLA is offered.
