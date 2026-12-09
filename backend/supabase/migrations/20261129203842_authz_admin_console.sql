-- Admin console (issue #8): what the backend needs to list users and the audit
-- log, rename and delete groups, record account actions, and lock out disabled
-- accounts. Every function is service_role only; the backend checks the
-- caller's permission first, and the write functions check it again here.

-- ── Disabled accounts lose access ──────────────────────────────────────────────
-- Disabling bans the user in Supabase Auth, which stops new logins but not an
-- access token that's already issued. get_principal now reports the ban and
-- returns no permissions or groups for it, so the backend refuses the user on
-- their next request (it caches principals for 30 s and is told to drop the
-- user's entry when they're disabled).

create function authz.is_disabled(p_user uuid)
returns boolean
language sql stable security definer
set search_path = ''
as $$
  select coalesce((select u.banned_until > now() from auth.users u where u.id = p_user), false)
$$;
revoke all on function authz.is_disabled(uuid) from public, anon, authenticated, service_role;

-- The permission helpers behind RLS and the authz_* functions treat a disabled
-- user as having nothing, so an access token issued before the ban stops working
-- for direct Data API reads too, not just for routes that load a principal.
create or replace function authz.user_has_permission(p_user uuid, p_permission text)
returns boolean
language sql stable security definer
set search_path = ''
as $$
  select p_user is not null and not authz.is_disabled(p_user) and exists (
    select 1 from authz.role_permissions rp
     where rp.role = authz.user_role(p_user) and rp.permission = p_permission
  )
$$;

create or replace function authz.user_has_group_permission(p_user uuid, p_group uuid, p_permission text)
returns boolean
language sql stable security definer
set search_path = ''
as $$
  select p_user is not null and not authz.is_disabled(p_user) and (
    exists (
      select 1
        from authz.group_members gm
        join authz.group_role_permissions grp on grp.role = gm.role
       where gm.user_id = p_user and gm.group_id = p_group and grp.permission = p_permission
    )
    or (p_permission = 'group.read'
        and exists (select 1 from authz.groups g where g.id = p_group)
        and authz.user_has_permission(p_user, 'groups.read_all'))
  )
$$;

create or replace function public.get_principal(p_user uuid)
returns jsonb
language sql stable security definer
set search_path = ''
as $$
  select case when authz.is_disabled(p_user) then
    jsonb_build_object('user_id', p_user, 'role', authz.user_role(p_user), 'disabled', true,
                       'permissions', '[]'::jsonb, 'groups', '[]'::jsonb)
  else jsonb_build_object(
    'user_id', p_user,
    'role', authz.user_role(p_user),
    'disabled', false,
    'permissions', coalesce((
      select jsonb_agg(rp.permission order by rp.permission)
        from authz.role_permissions rp
       where rp.role = authz.user_role(p_user)
    ), '[]'::jsonb),
    'groups', coalesce((
      select jsonb_agg(jsonb_build_object(
               'id', g.id,
               'slug', g.slug,
               'name', g.name,
               'role', gm.role,
               'permissions', (
                 select coalesce(jsonb_agg(grp.permission order by grp.permission), '[]'::jsonb)
                   from authz.group_role_permissions grp where grp.role = gm.role
               )
             ) order by g.name)
        from authz.group_members gm
        join authz.groups g on g.id = gm.group_id
       where gm.user_id = p_user
    ), '[]'::jsonb)
  ) end
$$;

-- ── Users ──────────────────────────────────────────────────────────────────────

create function public.authz_list_users()
returns jsonb
language sql stable security definer
set search_path = ''
as $$
  select coalesce(jsonb_agg(jsonb_build_object(
           'user_id', u.id,
           'email', u.email,
           'role', authz.user_role(u.id),
           'disabled', coalesce(u.banned_until > now(), false),
           'invited', u.email_confirmed_at is null,
           'created_at', u.created_at,
           'last_sign_in_at', u.last_sign_in_at,
           'groups', coalesce((
             select jsonb_agg(jsonb_build_object('id', g.id, 'slug', g.slug, 'name', g.name, 'role', gm.role)
                              order by g.name)
               from authz.group_members gm join authz.groups g on g.id = gm.group_id
              where gm.user_id = u.id
           ), '[]'::jsonb)
         ) order by u.email), '[]'::jsonb)
    from auth.users u
$$;

-- An account action that isn't an authz table change (invite, disable, enable),
-- so it lands in the same append-only audit log
create function public.authz_record(p_actor uuid, p_action text, p_target uuid, p_detail jsonb)
returns void
language plpgsql security definer
set search_path = ''
as $$
begin
  if p_action not in ('users.invite', 'users.disable', 'users.enable') then
    raise exception 'Unknown account action %', p_action using errcode = '22023';
  end if;
  if not (authz.user_has_permission(p_actor, 'users.manage')
          or (p_action = 'users.invite' and authz.user_has_permission(p_actor, 'users.invite'))) then
    raise exception 'You cannot manage accounts' using errcode = '42501';
  end if;
  insert into authz.audit_log (actor, action, target_user, after)
  values (p_actor, p_action, p_target, p_detail);
end
$$;

-- ── Groups ─────────────────────────────────────────────────────────────────────

create function public.authz_rename_group(p_actor uuid, p_group uuid, p_name text)
returns void
language plpgsql security definer
set search_path = ''
as $$
begin
  if not authz.user_has_permission(p_actor, 'groups.manage') then
    raise exception 'Renaming groups needs the groups.manage permission' using errcode = '42501';
  end if;
  perform set_config('authz.actor', p_actor::text, true);
  update authz.groups set name = trim(p_name) where id = p_group;
  if not found then
    raise exception 'Group not found' using errcode = 'P0002';
  end if;
end
$$;

-- Only an empty group can be deleted: no members and nothing on its watchlist,
-- so a delete never takes a team's work with it
create function public.authz_delete_group(p_actor uuid, p_group uuid)
returns void
language plpgsql security definer
set search_path = ''
as $$
begin
  if not authz.user_has_permission(p_actor, 'groups.manage') then
    raise exception 'Deleting groups needs the groups.manage permission' using errcode = '42501';
  end if;
  -- Lock the group first: adding a member or a ticker takes a share lock on this
  -- row, so one added just before waits here and is seen by the check below, and
  -- one added after waits for the delete (and then fails)
  perform 1 from authz.groups g where g.id = p_group for update;
  if not found then
    raise exception 'Group not found' using errcode = 'P0002';
  end if;
  if exists (select 1 from authz.group_members gm where gm.group_id = p_group)
     or exists (select 1 from public.group_tickers gt where gt.group_id = p_group) then
    raise exception 'Remove the group''s members and tickers before deleting it' using errcode = '55000';
  end if;
  perform set_config('authz.actor', p_actor::text, true);
  delete from authz.groups where id = p_group;
end
$$;

-- ── Audit log ──────────────────────────────────────────────────────────────────

create function public.authz_list_audit(p_limit integer default 100, p_before bigint default null)
returns jsonb
language sql stable security definer
set search_path = ''
as $$
  select coalesce(jsonb_agg(e order by (e ->> 'id')::bigint desc), '[]'::jsonb)
    from (
      select jsonb_build_object(
               'id', a.id,
               'at', a.at,
               'action', a.action,
               'actor_email', actor.email,
               'db_user', a.db_user,
               'target_email', target.email,
               -- a deleted group's name survives in its own audit rows
               'group_name', coalesce(
                 g.name, a.after ->> 'name', a.before ->> 'name',
                 (select d.before ->> 'name' from authz.audit_log d
                   where d.group_id = a.group_id and d.action = 'groups.delete'
                   order by d.id desc limit 1)),
               'before', a.before,
               'after', a.after
             ) as e
        from authz.audit_log a
        left join auth.users actor on actor.id = a.actor
        left join auth.users target on target.id = a.target_user
        left join authz.groups g on g.id = a.group_id
       where p_before is null or a.id < p_before
       order by a.id desc
       limit least(greatest(coalesce(p_limit, 100), 1), 500)
    ) rows
$$;

-- ── Grants ─────────────────────────────────────────────────────────────────────

revoke all on function public.authz_list_users() from public, anon, authenticated;
revoke all on function public.authz_record(uuid, text, uuid, jsonb) from public, anon, authenticated;
revoke all on function public.authz_rename_group(uuid, uuid, text) from public, anon, authenticated;
revoke all on function public.authz_delete_group(uuid, uuid) from public, anon, authenticated;
revoke all on function public.authz_list_audit(integer, bigint) from public, anon, authenticated;

grant execute on function public.authz_list_users() to service_role;
grant execute on function public.authz_record(uuid, text, uuid, jsonb) to service_role;
grant execute on function public.authz_rename_group(uuid, uuid, text) to service_role;
grant execute on function public.authz_delete_group(uuid, uuid) to service_role;
grant execute on function public.authz_list_audit(integer, bigint) to service_role;
