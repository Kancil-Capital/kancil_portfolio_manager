-- Group watchlists (issue #9): who can read which group's tickers directly
-- through the Data API, and that nobody can write them that way.
-- Uses the users, groups and group_tickers from seed.sql.

begin;

create extension if not exists pgtap with schema extensions;

select * from no_plan();

create temp table ids (name text primary key, id uuid) on commit drop;
insert into ids values
  ('admin',    '11111111-1111-1111-1111-111111111111'),
  ('analyst',  '22222222-2222-2222-2222-222222222222'),
  ('cio',      '33333333-3333-3333-3333-333333333333'),
  ('pm',       '44444444-4444-4444-4444-444444444444'),
  ('analyst2', '55555555-5555-5555-5555-555555555555'),
  ('viewer',   '66666666-6666-6666-6666-666666666666'),
  ('alpha',    'a1a1a1a1-0000-0000-0000-000000000001'),
  ('beta',     'b2b2b2b2-0000-0000-0000-000000000002');
grant select on ids to authenticated;

create function pg_temp.id(p text) returns uuid language sql as
  $$ select id from ids where name = p $$;
create function pg_temp.login(p text) returns void language sql as $$
  select set_config('request.jwt.claims',
                    json_build_object('sub', (select id from ids where name = p), 'role', 'authenticated')::text,
                    true)
$$;
grant execute on function pg_temp.id(text), pg_temp.login(text) to authenticated;

-- What a user sees: 'group slug:ticker', sorted
create function pg_temp.visible() returns text language sql as $$
  select coalesce(string_agg(g.slug || ':' || gt.ticker, ',' order by g.slug, gt.ticker), '')
    from public.group_tickers gt
    join ids i on i.id = gt.group_id
    join (values ('alpha'), ('beta')) as g(slug) on g.slug = i.name
$$;
grant execute on function pg_temp.visible() to authenticated;

select policies_are('public', 'group_tickers',
  array['group members read their group''s tickers'],
  'group_tickers has only the read policy');

-- ── Reads, per seeded user ─────────────────────────────────────────────────────

set local role authenticated;

select pg_temp.login('pm');
select is(pg_temp.visible(), 'alpha:ASML,alpha:NVDA', 'Alpha PM sees only Alpha''s list');

select pg_temp.login('analyst');
select is(pg_temp.visible(), 'alpha:ASML,alpha:NVDA', 'Alpha analyst sees the same list as the PM');

select pg_temp.login('analyst2');
select is(pg_temp.visible(), 'beta:AAPL,beta:NVDA', 'Beta analyst sees only Beta''s list');
select is_empty(
  $$ select 1 from public.group_tickers where group_id = pg_temp.id('alpha') $$,
  'Beta analyst gets nothing when asking for Alpha directly');

select pg_temp.login('cio');
select is(pg_temp.visible(), 'alpha:ASML,alpha:NVDA,beta:AAPL,beta:NVDA', 'CIO reads every group');

select pg_temp.login('admin');
select is(pg_temp.visible(), '', 'admin (not in a group) sees no group lists');

select pg_temp.login('viewer');
select is(pg_temp.visible(), '', 'readonly sees no group lists');

select set_config('request.jwt.claims', '', true);
select is(pg_temp.visible(), '', 'no logged-in user sees nothing');

-- ── No direct writes, even for members ─────────────────────────────────────────

select pg_temp.login('analyst');
select throws_ok(
  $$ insert into public.group_tickers (group_id, ticker, added_by_user_id)
     values (pg_temp.id('alpha'), 'AAPL', pg_temp.id('analyst')) $$,
  '42501', null, 'an Alpha analyst cannot insert directly');
select throws_ok(
  $$ delete from public.group_tickers where group_id = pg_temp.id('alpha') $$,
  '42501', null, 'an Alpha analyst cannot delete directly');
select throws_ok(
  $$ update public.group_tickers set added_by = 'x' where group_id = pg_temp.id('alpha') $$,
  '42501', null, 'an Alpha analyst cannot update directly');

select pg_temp.login('cio');
select throws_ok(
  $$ insert into public.group_tickers (group_id, ticker) values (pg_temp.id('beta'), 'ASML') $$,
  '42501', null, 'the CIO cannot write directly either');

reset role;

set local role anon;
select throws_ok('select 1 from public.group_tickers', '42501', null, 'anon cannot read group_tickers');
reset role;

-- ── Shared market data ─────────────────────────────────────────────────────────

delete from public.group_tickers where group_id = pg_temp.id('alpha') and ticker = 'NVDA';
select ok(exists (select 1 from public.group_tickers where group_id = pg_temp.id('beta') and ticker = 'NVDA')
          and exists (select 1 from public.tracked_tickers where ticker = 'NVDA'),
  'removing a ticker from one group leaves the other group and the tracked ticker alone');

select throws_ok(
  $$ insert into public.group_tickers (group_id, ticker) values (pg_temp.id('alpha'), 'ZZZZ') $$,
  '23503', null, 'a group can only list a tracked ticker');

delete from authz.groups where id = pg_temp.id('beta');
select is_empty($$ select 1 from public.group_tickers where group_id = pg_temp.id('beta') $$,
  'deleting a group deletes its list');

select * from finish();

rollback;
