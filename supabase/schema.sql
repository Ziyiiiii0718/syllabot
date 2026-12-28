-- Supabase / pgvector schema. Safe to run more than once.
-- Either paste it into the Supabase SQL editor, or run `python -m syllabot init-db`.
create extension if not exists vector;

create table if not exists documents (
  doc_id      text primary key,
  course      text,
  title       text,
  num_pages   int,
  created_at  timestamptz default now()
);

-- One row per chunk per embedding model. `embedder` lets the baseline and the fine-tuned
-- model live side by side, which is exactly what the stage-2 comparison needs.
--
-- `embedding` has no fixed dimension on purpose: bge-small is 384-d, the offline hashing
-- embedder is 1024-d, and a later model may differ again. Every query filters on
-- `embedder` first, so vectors of different sizes are never compared.
create table if not exists chunks (
  chunk_id    text  not null,
  embedder    text  not null,
  doc_id      text  not null references documents(doc_id) on delete cascade,
  page        int   not null,
  content     text  not null,
  metadata    jsonb not null default '{}'::jsonb,
  dim         int   not null,
  embedding   vector not null,
  primary key (chunk_id, embedder)
);

create index if not exists chunks_doc_idx on chunks (doc_id, embedder);
create index if not exists chunks_embedder_idx on chunks (embedder);

-- No approximate (HNSW) index: one course is a few thousand chunks, and exact search over
-- that takes milliseconds and never misses a result. If one model ever has tens of
-- thousands of chunks, add a partial index for it, for example:
--
--   create index chunks_bge_small_hnsw on chunks
--     using hnsw ((embedding::vector(384)) vector_cosine_ops)
--     where embedder = 'BAAI/bge-small-en-v1.5';
--
-- Postgres only uses it for queries written with the same cast and the same filter.

-- Quest mode (backend/syllabot/quest/pgstore.py), used when SYLLABOT_QUEST_STORE=supabase (or
-- "auto" with the chunks in Supabase). Each row is one JSON document in the same shape as the
-- files under data/quest/ and data/rooms/. Upload banks with `python -m syllabot quest-upload`.
create table if not exists quest_banks (
  bank_key    text primary key,              -- 'main' (the /quest page) or 'room/<room_id>/<sub_id>'
  course      text not null default '',
  bank        jsonb not null,                -- {"course": ..., "levels": [...]}, see quest/bank.py
  updated_at  timestamptz not null default now()
);

create table if not exists quest_progress (
  progress_key text primary key,             -- 'main' or 'room/<room_id>'
  progress     jsonb not null default '{}'::jsonb,
  updated_at   timestamptz not null default now()
);

create table if not exists quest_rooms (
  room_id     text primary key,
  room        jsonb not null,                -- name, created, sub-rooms in order
  updated_at  timestamptz not null default now()
);

-- Keep course content private. Supabase also serves every table in `public` through its REST
-- API to anyone holding the project's anon key (which is meant to be public). Row level
-- security with no policies blocks that API completely. Syllabot itself connects as the
-- `postgres` role through SUPABASE_DB_URL, which owns the tables and isn't affected.
alter table documents enable row level security;
alter table chunks    enable row level security;
-- Question banks are course content too, and progress is yours: same treatment.
alter table quest_banks    enable row level security;
alter table quest_progress enable row level security;
alter table quest_rooms    enable row level security;
