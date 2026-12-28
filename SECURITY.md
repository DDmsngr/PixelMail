# Security policy

PixelMail is local-first. The local version is supported on Windows; it binds to loopback and protects the browser API with per-process authentication, Host/Origin checks and bounded request bodies. Treat the local operating-system account as the trust boundary. Drafts and cached mail headers are stored locally in SQLite; app passwords are protected by Windows DPAPI. Enable disk encryption and do not expose the database, port, or MCP server to other users.

The Cloudflare Worker is an experimental, single-user deployment, not a public multi-tenant inbox. Before connecting any real mailbox, configure separate app credentials, a high-entropy access key, Cloudflare Access and the required send ledger. Do not copy secrets to Git or chat.

## Report a security issue

Use GitHub's private vulnerability reporting for this repository if available. Do not open a public issue containing credentials, email bodies or proof-of-concept details that could affect real accounts.

## Automated checks

- Python static analysis with Bandit.
- Dependency advisory checks with pip-audit.
- Gitleaks scans of tracked history.
- Local and cloud security regression tests using synthetic mail only.

These checks reduce known risks, but cannot certify that the application is free of vulnerabilities. Real cloud deployments, provider-side behavior and multi-user access are not validated by these tests.
