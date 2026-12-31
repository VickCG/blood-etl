# Security policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.1.0-alpha.3 | Yes, until the next alpha |
| Earlier releases and commits | No |

This is alpha software. Fixes go to the `main` branch and ship in the next release. They are not backported.

## Reporting a problem

Use **Report a vulnerability** on the repository's Security tab to report privately. If that option is missing, open an issue that asks for a private contact and leave out all details.

Include the version or commit, platform, steps to reproduce and the effect. Use synthetic data only. Never attach customer files, credentials or connection strings.

## Handling your data

Reject files hold row numbers and error codes, not row contents. Output, state and staging directories hold your data: keep them private and remove them when you no longer need them. Database credentials belong in the client's own configuration, such as `PGPASSFILE`, not in plans or arguments.
