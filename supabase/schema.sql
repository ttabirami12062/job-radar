-- Job Radar tables. Paste into Supabase → SQL Editor → Run (once).
-- The GitHub run writes with the secret key (bypasses these rules); the phone page can only
-- read and set statuses, and only when signed in. Sign-ups are turned off, so only Abi can sign in.

create table if not exists public.shown_jobs (
  key text primary key,
  job jsonb not null,
  run_started text not null
);

create table if not exists public.runs (
  started text primary key,
  finished text, boards int, failed int, jobs_read int, kept int
);

create table if not exists public.job_status (
  key text primary key,
  status text not null check (status in ('new', 'applied', 'hidden', 'saved')),
  job jsonb,
  updated_at timestamptz not null default now()
);

alter table public.shown_jobs enable row level security;
alter table public.runs enable row level security;
alter table public.job_status enable row level security;

drop policy if exists "signed in can read" on public.shown_jobs;
create policy "signed in can read" on public.shown_jobs for select to authenticated using (true);
drop policy if exists "signed in can read" on public.runs;
create policy "signed in can read" on public.runs for select to authenticated using (true);
drop policy if exists "signed in owns statuses" on public.job_status;
create policy "signed in owns statuses" on public.job_status for all to authenticated using (true) with check (true);
