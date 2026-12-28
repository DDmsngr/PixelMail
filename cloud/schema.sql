CREATE TABLE IF NOT EXISTS sent_jobs (
 id TEXT PRIMARY KEY,
 status TEXT NOT NULL CHECK(status IN ('sending','sent','unknown')),
 message_id TEXT,
 created TEXT NOT NULL
);
