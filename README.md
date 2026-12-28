# PixelMail

A self-hosted, local-first email workspace for people and AI assistants. No intermediate mail SaaS is needed. The current supported provider is Mail.ru / BK.ru (also inbox.ru, list.ru and internet.ru).

**Version 0.2.1 (preview)** · [Русская версия](README.ru.md)

## Features

- Search folders and messages, read plain-text email, download attachments.
- Draft new messages and replies with attachments (20 MB total in local mode).
- Separate explicit draft confirmation and duplicate-send safeguards.
- Windows DPAPI for local app-password storage; SQLite for local drafts.
- Localhost-only browser UI, CLI, and read-only stdio MCP server.
- Russian, English, Spanish and German UI with automatic browser-language detection, English fallback and a persisted manual override.
- Experimental optional Cloudflare Worker: serverless single-mailbox gateway using TLS sockets and access-key authentication. It is not a production-ready public multi-tenant mail service.

## Quick start (Windows)

Requires Python 3.11+ and pip.

    python -m venv .venv
    .venv\Scripts\activate
    python -m pip install -r requirements.txt
    python -m pixelmail --demo serve --port 8766

Open http://127.0.0.1:8766 to try synthetic mail. For real mail:

    python -m pixelmail serve --port 8765

Visit http://127.0.0.1:8765 and add a supported mailbox using a **separate app password**, generated in your provider's security settings. Enter it only in the local app, not in chat or source code. The local browser stores the language choice, not mailbox credentials.

## AI assistant setup

Copy the ready-to-use bilingual prompt and MCP configuration from [AI_CONNECT.md](AI_CONNECT.md).

## CLI and integration

    python -m pixelmail accounts
    python -m pixelmail search ACCOUNT "from:example@bk.ru"
    python -m pixelmail read ACCOUNT FOLDER UIDVALIDITY UID
    python -m pixelmail draft ACCOUNT --to recipient@example.test --subject "Hello" --body-file note.txt
    python -m pixelmail show DRAFT
    python -m pixelmail send DRAFT --confirm EXACT_CONFIRMATION

Send only after the user has reviewed and approved the exact draft. Never automatically repeat an uncertain delivery. The optional read-only MCP server runs with python -m pixelmail.mcp_server; users must configure their own client.

## Cloud preview

See [cloud/README.md](cloud/README.md). Local mode is the tested reference. The Worker has passed live protected login and real Mail.ru-family IMAP folder/header retrieval, plus a synthetic send recorded in D1. A real outbound message was also accepted by the SMTP server. Recipient delivery and large-message performance remain unverified. Do not rely on cloud preview for production or expose a real mailbox without reviewing the code/configuration.

## Development

    python -m pytest -q -p no:cacheprovider
    node tests/locale.mjs
    python cloud/build.py
    node cloud/test.mjs

Add locales in pixelmail/i18n.js. UI strings use data-i18n / data-i18n-placeholder or PixelI18n.t. Mail bodies, senders and subject text are never translated automatically.

## Privacy and security

Do not publish databases, app passwords, .env files, mail contents, logs, attachments or access tokens. The local server intentionally listens only on loopback; never expose it with port forwarding. Cloud deployment must be per user, with new separate secrets and no public mailbox access. Review provider/app-password rules before deployment.

[Security policy](SECURITY.md). MIT license.
