-- Every group with its members, for the admin's fund overview (issue #10).
--
-- service_role only, like the other public.authz_* functions: the backend calls
-- it after checking dashboard.firm. Members are listed Lead Analysts (pm) first,
-- then by email.

create function public.authz_list_groups()
returns jsonb
language sql stable security definer
set search_path = ''
as $$
  select coalesce(jsonb_agg(jsonb_build_object(
           'id', g.id,
           'slug', g.slug,
           'name', g.name,
           'members', coalesce((
             select jsonb_agg(jsonb_build_object('user_id', gm.user_id, 'email', u.email, 'role', gm.role)
                              order by (gm.role = 'pm') desc, u.email)
               from authz.group_members gm
               join auth.users u on u.id = gm.user_id
              where gm.group_id = g.id
           ), '[]'::jsonb)
         ) order by g.name), '[]'::jsonb)
    from authz.groups g
$$;

revoke all on function public.authz_list_groups() from public, anon, authenticated;
grant execute on function public.authz_list_groups() to service_role;
