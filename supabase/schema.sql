-- Supabase / pgvector schema (stage 1). Run in the Supabase SQL editor.
create extension if not exists vector;

create table if not exists documents (
  doc_id      text primary key,
  course      text,
  title       text,
  num_pages   int,
  created_at  timestamptz default now()
);

-- One row per chunk. `embedder` lets the baseline and fine-tuned models live side by side,
-- which is exactly what the stage-2 comparison needs.
create table if not exists chunks (
  chunk_id    text not null,
  embedder    text not null,
  doc_id      text not null references documents(doc_id) on delete cascade,
  page        int  not null,
  content     text not null,
  embedding   vector(384) not null,  -- bge-small-en-v1.5 is 384-d; change if you switch models
  primary key (chunk_id, embedder)
);

create index if not exists chunks_embedding_idx
  on chunks using hnsw (embedding vector_cosine_ops);
create index if not exists chunks_doc_idx on chunks (doc_id);
