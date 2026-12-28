# Optional Cloudflare Worker (experimental)

Single-user, single-mailbox preview. Do not host this as a shared multi-tenant service. The local implementation remains the tested reference. A real Cloudflare deployment has successfully authenticated to a Mail.ru-family mailbox and loaded its folders and message headers. Synthetic sending and D1 ledger operation have been verified live; a real outbound message was accepted by SMTP. Recipient delivery and large-message behavior are still unverified.

## Dashboard deployment (no always-on PC)

1. Clone the repository. Review the source and build from the root with `python cloud/build.py` (or inspect the checked-in generated `cloud/worker.js`).
2. In your own Cloudflare account, create a dedicated Worker, choose its unique name, and deploy `cloud/worker.js`. Do not reuse another app's Worker.
3. Enable **Cloudflare Access for all traffic**, restricted to your own authorized account members. Turn off public preview URLs. Test unauthenticated access before introducing any real credentials.
4. Create a private D1 database (for example pixelmail-send-ledger), bind it to this Worker as `MAIL_DB` in Production only. The Worker initializes its send ledger on demand; alternatively apply `schema.sql` to a new database. Never reuse another mailbox's ledger.
5. In Worker Settings → Runtime variables and secrets, add a temporary random `APP_TOKEN` of at least 32 characters as an encrypted Secret in Production. Enable the plain variable `DEMO_MODE=1`. No MAIL_USER or MAIL_PASSWORD may exist during this test.
6. Open your Worker URL, pass Cloudflare Access sign-in, and use your test APP_TOKEN. Verify incorrect key rejection, synthetic inbox, review a draft to a .test address, confirm simulated send (no real SMTP), and verify D1 has a demo_sent row. Log out and verify API denies access.
7. For real mode, rotate APP_TOKEN to a new independent high-entropy key (32+ characters), turn DEMO_MODE off (0 or absent), and add encrypted Production-only secrets `MAIL_USER` and `MAIL_PASSWORD`. Generate a separate Mail.ru app password via the provider's [official guide](https://help.mail.ru/mail/login/mailer/), not your primary password. The owner must enter secrets themselves. Rotate any credentials that were exposed during testing.
8. Sign into your deployed Worker with the new APP_TOKEN. Test mailbox folders and headers first, then only with explicit approval send a harmless self-addressed test. Confirm delivery in the recipient inbox; the app reports SMTP acceptance, not delivery. Never automatically retry an uncertain SMTP transaction.

## Wrangler alternative

From cloud/ use `npx wrangler login`, review and edit `wrangler.toml` for your own Worker and D1 database. Create a D1 database with `npx wrangler d1 create pixelmail-send-ledger`, update the binding ID, then `npx wrangler deploy`. Set each secret with the interactive `npx wrangler secret put APP_TOKEN` (also MAIL_USER / MAIL_PASSWORD when ready). Do not place secrets in TOML, command arguments, or files committed to Git. Protect the Worker with Cloudflare Access in the dashboard and verify it before setting real mailbox credentials. Use the demo procedure above. Cloudflare plan limits may vary; check your account and do not purchase a plan for testing without permission.

## Limits and safety

Without mailbox secrets and with demo disabled, the Worker is configuration-only. Sending is disabled unless MAIL_DB is configured. Limits: 10 MB per retrieved email, 5 MB combined attachments for cloud send. The Worker confirms SMTP acceptance, not delivery, and then checks for the same Message-ID in the provider Sent folder (using the IMAP special-use flag or common folder names), appending the original MIME if absent. The send response distinguishes SMTP acceptance from whether the Sent copy was confirmed. Never resend merely because the copy is unconfirmed. Do not log message bodies, passwords, user mail addresses or attachments. Review provider/app-password rules before deployment.

Tests: `node cloud/test.mjs` (offline mock; no sockets). Build is deterministic with `python cloud/build.py`. For AI clients see [AI_CONNECT.md](../AI_CONNECT.md).
