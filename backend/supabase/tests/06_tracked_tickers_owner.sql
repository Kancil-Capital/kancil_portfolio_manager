-- tracked_tickers.added_by_user_id (issue #6): the owner by user id, which the
-- backend's ownership check uses instead of the email in added_by.

begin;

create extension if not exists pgtap with schema extensions;

select * from no_plan();

select has_column('public', 'tracked_tickers', 'added_by_user_id', 'tracked_tickers has an owner id');
select col_type_is('public', 'tracked_tickers', 'added_by_user_id', 'uuid', 'the owner id is a uuid');
select col_is_null('public', 'tracked_tickers', 'added_by_user_id', 'the owner id is optional');
select fk_ok('public', 'tracked_tickers', 'added_by_user_id', 'auth', 'users', 'id',
  'the owner id references auth.users');

select is(
  (select added_by_user_id from public.tracked_tickers where ticker = 'NVDA'),
  '22222222-2222-2222-2222-222222222222'::uuid,
  'seed: analyst@ owns NVDA'
);

-- Deleting the account keeps the ticker and clears its owner
delete from auth.users where id = '22222222-2222-2222-2222-222222222222';
select is(
  (select count(*)::int from public.tracked_tickers
    where ticker = 'NVDA' and added_by_user_id is null),
  1,
  'deleting the owner''s account keeps the ticker with no owner'
);

-- Authenticated users read the column like the rest of the table, and still can't write
set local role authenticated;
select lives_ok(
  $$ select added_by_user_id from public.tracked_tickers $$,
  'authenticated can read the owner id'
);
select throws_ok(
  $$ update public.tracked_tickers set added_by_user_id = null $$,
  '42501', null,
  'authenticated can''t change the owner id'
);
reset role;

select * from finish();
rollback;
