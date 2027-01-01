-- public.authz_list_groups (issue #10): what it returns, and who may call it.
-- Uses the users and groups from seed.sql.

begin;

create extension if not exists pgtap with schema extensions;

select * from no_plan();

select is(
  public.authz_list_groups(),
  jsonb_build_array(
    jsonb_build_object(
      'id', 'a1a1a1a1-0000-0000-0000-000000000001'::uuid, 'slug', 'alpha', 'name', 'Alpha',
      'members', jsonb_build_array(
        jsonb_build_object('user_id', '44444444-4444-4444-4444-444444444444'::uuid,
                           'email', 'pm@kancil.test', 'role', 'pm'),
        jsonb_build_object('user_id', '22222222-2222-2222-2222-222222222222'::uuid,
                           'email', 'analyst@kancil.test', 'role', 'analyst'))),
    jsonb_build_object(
      'id', 'b2b2b2b2-0000-0000-0000-000000000002'::uuid, 'slug', 'beta', 'name', 'Beta',
      'members', jsonb_build_array(
        jsonb_build_object('user_id', '55555555-5555-5555-5555-555555555555'::uuid,
                           'email', 'analyst2@kancil.test', 'role', 'analyst')))),
  'every group, by name, with its Lead Analyst first'
);

insert into authz.groups (slug, name) values ('gamma', 'Gamma');
select is(
  (select g -> 'members' from jsonb_array_elements(public.authz_list_groups()) g where g ->> 'slug' = 'gamma'),
  '[]'::jsonb,
  'a group with no members has an empty member list'
);

select ok(has_function_privilege('service_role', 'public.authz_list_groups()', 'EXECUTE'),
  'service_role can call it');
select ok(not has_function_privilege('authenticated', 'public.authz_list_groups()', 'EXECUTE'),
  'authenticated cannot');
select ok(not has_function_privilege('anon', 'public.authz_list_groups()', 'EXECUTE'),
  'anon cannot');

set local role authenticated;
select throws_ok('select public.authz_list_groups()', '42501', null,
  'a logged-in user calling it directly is refused');
reset role;

select * from finish();

rollback;
