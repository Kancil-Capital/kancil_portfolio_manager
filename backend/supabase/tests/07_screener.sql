-- Screener: its tables are backend-only, and building a cycle's universe is
-- limited to admins (screener.manage).

begin;

create extension if not exists pgtap with schema extensions;

select * from no_plan();

select has_table('public', 'screener_universe', 'screener_universe exists');
select has_table('public', 'screener_snapshot', 'screener_snapshot exists');
select has_table('public', 'price_cache', 'price_cache exists');

select is(
  (select scope from authz.permissions where key = 'screener.manage'),
  'global',
  'screener.manage is a global permission'
);

select set_eq(
  $$ select role::text from authz.role_permissions where permission = 'screener.manage' $$,
  array['admin'],
  'only admins can build a cycle''s universe'
);

select * from finish();

rollback;
