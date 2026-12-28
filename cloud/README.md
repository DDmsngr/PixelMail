# Optional Cloudflare Worker (experimental)

Single-user, single-mailbox preview. Do not host this as a shared multi-tenant service. The local implementation remains the tested reference.

1. Build with python cloud/build.py from the repository root.
2. Review worker.js and the two source modules. Deploy within your own Cloudflare account with Wrangler; run commands from cloud/.
3. Generate an independent random access key (at least 32 characters). Set APP_TOKEN, MAIL_USER and MAIL_PASSWORD as encrypted Worker secrets, directly in your own Cloudflare dashboard or Wrangler secrets prompt. Use a new dedicated Mail.ru app password. Never commit secrets; do not copy credentials from your local app.
4. For sending, create a private D1 database, bind it as MAIL_DB in wrangler.toml, and apply schema.sql. Sending is disabled unless this binding is configured. Use the interface to review a signed draft; never retry an uncertain SMTP transaction.
5. Restrict access to your own account, preferably with Cloudflare Access in addition to the Worker access key. Do not log message bodies, passwords, user mail addresses or attachments.

Without mailbox secrets the Worker is a configuration-only login demo. Sending is disabled without the D1 ledger. Limits: 10 MB per retrieved email, 5 MB combined attachments for cloud send. The Worker confirms SMTP acceptance, not delivery, and does not guarantee a Sent-folder copy. Provider behavior and free-tier CPU/size limits need real testing. Cloud connection credentials have not been tested with a live mailbox.

Tests: node cloud/test.mjs (offline mock; no sockets). Build is deterministic with python cloud/build.py.

## Safe live demo
Set DEMO_MODE=1 with no MAIL_USER or MAIL_PASSWORD. The demo exposes synthetic mail only and simulates sending through the D1 ledger, never opens an SMTP connection, and rejects duplicate submissions. Remove DEMO_MODE and rotate the temporary APP_TOKEN before introducing real mailbox secrets. Enable Cloudflare Access for all traffic.
