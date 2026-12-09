-- Group watchlists (issue #9): the first content that differs by group.
--
-- One row per (group, ticker). Market data stays shared: the ticker itself is
-- tracked once in tracked_tickers however many groups watch it, and removing it
-- from a group leaves the other groups' lists and the data alone.
--
-- No status column. The CTO decided (2026-11-22) that analysts don't need
-- held/watching: held positions are already public on the website. A conviction
-- level may be added later as a new column.
--
-- Access:
--   authenticated  SELECT, filtered by RLS to the groups the user may read
--                  (members, plus groups.read_all for an admin's read-only View-as)
--   service_role   the backend writes, after checking group.watchlist.edit
-- Clients get no write grants, following the least-privilege grant policy.

create table public.group_tickers (
  group_id         uuid not null references authz.groups (id) on delete cascade,
  ticker           text not null references public.tracked_tickers (ticker) on delete cascade,
  added_by_user_id uuid references auth.users (id) on delete set null,
  added_by         text,  -- email at the time, for display only; access uses the user id
  added_at         timestamptz not null default now(),
  primary key (group_id, ticker)
);
create index group_tickers_ticker_idx on public.group_tickers (ticker);

alter table public.group_tickers enable row level security;

create policy "group members read their group's tickers"
  on public.group_tickers for select to authenticated
  using (authz.has_group_permission(group_id, 'group.read'));

revoke all on public.group_tickers from public, anon, authenticated;
grant select on public.group_tickers to authenticated;
grant all on public.group_tickers to service_role;
