# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| Latest `main` | Yes |

## Reporting a vulnerability

**Do not open a public GitHub issue for a security vulnerability.**

Report it privately by email to **mrvempiree@gmail.com** with:

- A description of the vulnerability and its impact
- Steps to reproduce (with a synthetic or non-private sample if possible)
- The affected file / version
- Any suggested fix (optional)

You will receive an acknowledgement, and the issue will be triaged. Please
allow reasonable time for a fix before any public disclosure, and do not
publish exploit details for unpatched issues.

## What this project handles — and what it must never contain

Blanc is a personal AI agent that can call model APIs and, where the owner
configures them, connectors and local tools. It must never contain:

- Hardcoded credentials, API keys, tokens, or passwords — keys belong only
  in the owner's local `.env` file, never in code, chat, or commits
- Private conversations, memory files, or other personal data
- Absolute paths to a developer's machine
- Unsafe subprocess usage (`shell=True`, string-concatenated commands)

## Safe use

- Run Blanc only against systems and accounts you own or are authorised
  to test. Authorised testing only.
- Review connector and tool permissions before enabling them; keep the
  least privilege that still does the job.
- Treat model output as untrusted until verified, especially before it
  triggers file, shell, or network actions.
