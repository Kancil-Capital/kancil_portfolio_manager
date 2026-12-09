-- Who added a tracked ticker, by user id (issue #6).
--
-- Ownership checks used to compare the caller's email with added_by, but an
-- email can change and isn't a key. added_by stays, for display, until a later
-- cleanup drops it. Purely additive: nothing is dropped or rewritten.

alter table public.tracked_tickers
  add column added_by_user_id uuid references auth.users (id) on delete set null;

comment on column public.tracked_tickers.added_by_user_id is
  'The user who started tracking this ticker. Null if unknown or the account was deleted; then only tickers.manage_any can change it.';

create index tracked_tickers_added_by_user_id_idx
  on public.tracked_tickers (added_by_user_id);

-- Backfill from the email recorded at the time. A row whose email matches no
-- account keeps a null owner.
--
-- This runs once, when the migration deploys. Until the new backend is live, the
-- old one still adds tickers with an email only, and those rows keep a null owner,
-- so their adders couldn't change or delete them. Deploy the backend right after
-- this migration, or run the update below again (it only touches null owners) once
-- the new backend is serving.
update public.tracked_tickers t
set added_by_user_id = u.id
from auth.users u
where t.added_by_user_id is null
  and t.added_by is not null
  and lower(u.email) = lower(t.added_by);
