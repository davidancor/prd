# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.16.x | Yes |
| < 0.16.0 | No |

## Reporting a vulnerability

Do not open a public GitHub issue for security vulnerabilities.

Report vulnerabilities using either channel:

- Email `david@c1v.ai` with a clear description, affected file or script paths, reproduction steps, and impact.
- Submit a private vulnerability report at <https://github.com/davidancor/prd/security/advisories/new>.

## Response timeline

- Initial acknowledgment within 3 business days.
- Status update or remediation plan within 10 business days.
- Coordinated public disclosure after a fix is released.

## Scope

This policy covers the local Python scripts, schema checks, offline design-bundle importers, and diagram adapters shipped in this repository.

- Stage checks run locally without network calls.
- Offline bundle verification in `interface-contract` inspects archive paths and digests without executing imported command strings.
- Third-party coding agents, external diagram viewers, and hosted services are outside the security boundary of this repository.
