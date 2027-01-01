-- Admin console functions (issue #8): listing users and the audit log, account
-- actions in the audit log, renaming and deleting groups, and disabled accounts
-- losing access. Uses the users and groups from seed.sql.

begin;

create extension if not exists pgtap with schema extensions;

select * from no_plan();

create temp table ids (name text primary key, id uuid) on commit drop;
insert into ids values
  ('admin',    '11111111-1111-1111-1111-111111111111'),
  ('analyst',  '22222222-2222-2222-2222-222222222222'),
  ('pm',       '44444444-4444-4444-4444-444444444444'),
  ('analyst2', '55555555-5555-5555-5555-555555555555'),
  ('viewer',   '66666666-6666-6666-6666-666666666666'),
  ('alpha',    'a1a1a1a1-0000-0000-0000-000000000001'),
  ('beta',     'b2b2b2b2-0000-0000-0000-000000000002');
create function pg_temp.id(p text) returns uuid language sql as $$ select id from ids where name = p $$;

-- ── Only the backend can call them ─────────────────────────────────────────────

select is_empty(
  $$ select p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace
      where n.nspname = 'public'
        and p.proname in ('authz_list_users', 'authz_record', 'authz_rename_group',
                          'authz_delete_group', 'authz_list_audit')
        and (has_function_privilege('authenticated', p.oid, 'EXECUTE')
             or has_function_privilege('anon', p.oid, 'EXECUTE')
             or not has_function_privilege('service_role', p.oid, 'EXECUTE')) $$,
  'every admin console function is service_role only'
);

-- ── authz_list_users ───────────────────────────────────────────────────────────

select is(
  (select jsonb_agg(jsonb_build_array(u ->> 'email', u ->> 'role', u -> 'groups' -> 0 ->> 'slug',
                                      u -> 'groups' -> 0 ->> 'role', u ->> 'disabled') order by n)
     from jsonb_array_elements(public.authz_list_users()) with ordinality as x(u, n)),
  '[["admin@kancil.test", "admin", null, null, "false"],
    ["analyst@kancil.test", "member", "alpha", "analyst", "false"],
    ["analyst2@kancil.test", "member", "beta", "analyst", "false"],
    ["pm@kancil.test", "member", "alpha", "pm", "false"],
    ["viewer@kancil.test", "readonly", null, null, "false"]]'::jsonb,
  'lists every user by email with role, teams and status'
);

-- ── Disabled accounts ──────────────────────────────────────────────────────────

update auth.users set banned_until = now() + interval '100 years' where id = pg_temp.id('pm');
select is(public.get_principal(pg_temp.id('pm')) - 'user_id',
  '{"role": "member", "disabled": true, "permissions": [], "groups": []}'::jsonb,
  'a disabled user gets no permissions and no groups');
select ok((select (u ->> 'disabled')::boolean from jsonb_array_elements(public.authz_list_users()) u
            where u ->> 'email' = 'pm@kancil.test'), '...and shows as disabled');

-- ...and the permission helpers behind RLS agree, so an access token issued before
-- the ban gets nothing from the Data API either
create function pg_temp.login(p text) returns void language sql as $$
  select set_config('request.jwt.claims',
                    json_build_object('sub', (select id from ids where name = p), 'role', 'authenticated')::text,
                    true)
$$;
grant execute on function pg_temp.login(text), pg_temp.id(text) to authenticated;
grant select on ids to authenticated;
set local role authenticated;
select pg_temp.login('pm');
select ok(not authz.has_permission('research.read'), 'a disabled user has no permission (RLS helper)');
select ok(not authz.has_group_permission(pg_temp.id('alpha'), 'group.read'),
  '...and cannot read their team');
select pg_temp.login('analyst');
select ok(authz.has_permission('research.read')
          and authz.has_group_permission(pg_temp.id('alpha'), 'group.read'),
  'an account that is not disabled is unaffected');
reset role;
update auth.users set banned_until = now() - interval '1 minute' where id = pg_temp.id('pm');
select is(public.get_principal(pg_temp.id('pm')) ->> 'disabled', 'false', 'an expired ban no longer counts');
select ok(jsonb_array_length(public.get_principal(pg_temp.id('pm')) -> 'groups') = 1, '...and the groups are back');

-- ── authz_record ───────────────────────────────────────────────────────────────

select lives_ok($$ select public.authz_record(pg_temp.id('admin'), 'users.disable', pg_temp.id('viewer'), '{"reason": "left"}') $$,
  'admin records an account action');
select results_eq(
  $$ select actor, action, target_user, after from authz.audit_log where action = 'users.disable' $$,
  $$ values (pg_temp.id('admin'), 'users.disable'::text, pg_temp.id('viewer'), '{"reason": "left"}'::jsonb) $$,
  '...and it is in the audit log');
select throws_ok($$ select public.authz_record(pg_temp.id('pm'), 'users.disable', pg_temp.id('viewer'), null) $$,
  '42501', null, 'a member cannot record account actions');
select throws_ok($$ select public.authz_record(pg_temp.id('admin'), 'users.drop_table', pg_temp.id('viewer'), null) $$,
  '22023', null, 'only known account actions are accepted');

-- ── Groups ─────────────────────────────────────────────────────────────────────

select lives_ok($$ select public.authz_rename_group(pg_temp.id('admin'), pg_temp.id('beta'), '  Beta Fund ') $$,
  'admin renames a group (trimmed)');
select is((select name from authz.groups where id = pg_temp.id('beta')), 'Beta Fund', '...and it is renamed');
select ok(exists (select 1 from authz.audit_log where action = 'groups.update' and actor = pg_temp.id('admin')),
  '...and the rename is audited');
select throws_ok($$ select public.authz_rename_group(pg_temp.id('pm'), pg_temp.id('alpha'), 'Mine') $$,
  '42501', null, 'a PM cannot rename groups');
select throws_ok($$ select public.authz_rename_group(pg_temp.id('admin'), pg_temp.id('alpha'), '   ') $$,
  '23514', null, 'a blank name is rejected');
select throws_ok($$ select public.authz_rename_group(pg_temp.id('admin'), '00000000-0000-0000-0000-000000000000', 'X') $$,
  'P0002', 'Group not found', 'renaming an unknown group');

select throws_ok($$ select public.authz_delete_group(pg_temp.id('admin'), pg_temp.id('alpha')) $$,
  '55000', null, 'a group with members and tickers cannot be deleted');
select lives_ok($$ select public.authz_create_group(pg_temp.id('admin'), 'gamma', 'Gamma') $$, 'create an empty group');
select lives_ok($$ select public.authz_set_membership(pg_temp.id('admin'), (select id from authz.groups where slug = 'gamma'), pg_temp.id('viewer'), 'analyst') $$, 'add a member');
select lives_ok($$ select public.authz_set_membership(pg_temp.id('admin'), (select id from authz.groups where slug = 'gamma'), pg_temp.id('viewer'), null) $$, 'and remove them again');
select lives_ok($$ select public.authz_delete_group(pg_temp.id('admin'), (select id from authz.groups where slug = 'gamma')) $$,
  'an empty group can be deleted');
select ok(exists (select 1 from authz.audit_log where action = 'groups.delete' and actor = pg_temp.id('admin')),
  '...and the delete is audited');
select is(
  (select e ->> 'group_name' from jsonb_array_elements(public.authz_list_audit(5)) e where e ->> 'action' = 'groups.delete'),
  'Gamma', 'a deleted group keeps its name in the audit log');
select is(
  (select e ->> 'group_name' from jsonb_array_elements(public.authz_list_audit(10)) e
    where e ->> 'action' = 'group_members.insert' and e ->> 'target_email' = 'viewer@kancil.test'),
  'Gamma', '...and so do its membership changes');
select throws_ok($$ select public.authz_delete_group(pg_temp.id('analyst'), pg_temp.id('beta')) $$,
  '42501', null, 'an analyst cannot delete groups');

-- ── authz_list_audit ───────────────────────────────────────────────────────────

select is(
  (select e ->> 'action' from jsonb_array_elements(public.authz_list_audit(1)) e),
  'groups.delete', 'newest entry first, limited');
select is(
  (select jsonb_build_array(e ->> 'actor_email', e ->> 'target_email')
     from jsonb_array_elements(public.authz_list_audit(50)) e where e ->> 'action' = 'users.disable'),
  '["admin@kancil.test", "viewer@kancil.test"]'::jsonb,
  'entries carry actor and target emails');
select ok(
  (select bool_and((e ->> 'id')::bigint < (select max(id) from authz.audit_log))
     from jsonb_array_elements(public.authz_list_audit(500, (select max(id) from authz.audit_log))) e),
  'p_before pages back through older entries');
select is(jsonb_array_length(public.authz_list_audit(100000)),
  least((select count(*) from authz.audit_log), 500)::integer, 'at most 500 per page');

select * from finish();

rollback;
