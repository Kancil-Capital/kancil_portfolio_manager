-- Keyword search functions (GET /api/sentiment/search): public.search_sentiment
-- (theme view) and public.sector_sentiment (sector view). Who may call them, how
-- they're pinned, and their edge cases, on a few articles inserted here and rolled
-- back. The data is in January 2001 and matches only made-up words, so the local
-- database's own articles never fall in a window.

begin;

create extension if not exists pgtap with schema extensions;

select * from no_plan();

-- ── Grants and settings ────────────────────────────────────────────────────────

create temp table fns (sig regprocedure) on commit drop;
insert into fns values
  ('public.search_sentiment(text, timestamptz, timestamptz, real, integer)'),
  ('public.sector_sentiment(text[], timestamptz, timestamptz, real)');

select ok(has_function_privilege('service_role', sig, 'EXECUTE'), sig::text || ': service_role can execute')
  from fns;
select ok(not has_function_privilege(r, sig, 'EXECUTE'), sig::text || ': ' || r || ' cannot execute')
  from fns cross join (values ('anon'), ('authenticated'), ('public')) as roles(r);
select is(
  (select proconfig from pg_proc where oid = sig),
  array['search_path=public, pg_temp'],
  sig::text || ': search_path is pinned'
) from fns;
select ok(not (select prosecdef from pg_proc where oid = sig), sig::text || ': runs as the caller (SECURITY INVOKER)')
  from fns;

set local role authenticated;
select throws_ok(
  $$ select public.search_sentiment('zqvortex', now(), now(), 0.25, 5) $$,
  '42501', null, 'authenticated gets permission denied for search_sentiment');
select throws_ok(
  $$ select public.sector_sentiment(array['ZZKA'], now(), now(), 0.25) $$,
  '42501', null, 'authenticated gets permission denied for sector_sentiment');
reset role;

-- ── Data ───────────────────────────────────────────────────────────────────────
--   a1  2001-01-20  title match      ZZKA .6/.9, ZZKB -.4/.8
--   a2  2001-01-21  body match only  ZZKB .5/.6
--   a3  2000-12-15  title match      ZZKA 1.0/.9   (before the window)
--   o1  2001-01-28  no match         ZZKA .5/.9
-- Window: [2001-01-02, 2001-01-31 12:00]

create temp table ids (name text primary key, id bigint) on commit drop;

with inserted as (
  insert into public.articles (timestamp, title, body, author, source, url) values
    ('2001-01-20 10:00+00', 'Zqvortex shakes chip makers', 'Suppliers react.', 'T', 'T', 'test://pgtap/a1'),
    ('2001-01-21 10:00+00', 'Markets wrap', 'Traders weighed the zqvortex rules.', 'T', 'T', 'test://pgtap/a2'),
    ('2000-12-15 10:00+00', 'Zqvortex long ago', 'Old news.', 'T', 'T', 'test://pgtap/a3'),
    ('2001-01-28 10:00+00', 'Late update', 'Quiet day.', 'T', 'T', 'test://pgtap/o1')
  returning id, url
)
insert into ids select replace(url, 'test://pgtap/', ''), id from inserted;

insert into public.sentiments (article_id, affected, score, confidence)
select i.id, s.affected, s.score, s.confidence
from (values ('a1', 'ZZKA', 0.6, 0.9), ('a1', 'ZZKB', -0.4, 0.8),
             ('a2', 'ZZKB', 0.5, 0.6), ('a3', 'ZZKA', 1.0, 0.9),
             ('o1', 'ZZKA', 0.5, 0.9)) as s(article, affected, score, confidence)
join ids i on i.name = s.article;

insert into public.tracked_tickers (ticker, name, status, sentiment_ready)
values ('ZZKA', 'Zz Alpha Test', 'tracking', true), ('ZZKB', 'Zz Beta Test', 'tracking', true);

create function pg_temp.search(q text) returns jsonb language sql as $$
  select public.search_sentiment(q, '2001-01-02 00:00+00', '2001-01-31 12:00+00', 0.25, 20)
$$;
create function pg_temp.id(p text) returns bigint language sql as
  $$ select id from ids where name = p $$;

-- ── search_sentiment ───────────────────────────────────────────────────────────

select is((pg_temp.search('the') -> 'total_matches')::int, 0,
  'a query of stopwords only (empty tsquery) matches nothing...');
select is(jsonb_array_length(pg_temp.search('the') -> 'top_articles'), 0,
  '...returns no articles...');
select is(jsonb_array_length(pg_temp.search('') -> 'daily'), 30,
  '...and still a zero-filled day for each of the 30 days');

select throws_ok($$ select pg_temp.search('-zqvortex') $$, '22023', null,
  'a query of only exclusions raises 22023');
select throws_ok($$ select pg_temp.search('-zqvortex OR rules') $$, '22023', null,
  '...also when an OR makes it match almost everything');
select lives_ok($$ select pg_temp.search('zqvortex -rules') $$,
  'an exclusion next to a word is fine');

select is((pg_temp.search('zqvortex') -> 'total_matches')::int, 2,
  'only articles inside the window match (a3 is older)');
select is(
  (select public.search_sentiment('zqvortex', '2000-12-01 00:00+00', '2001-01-31 12:00+00', 0.25, 20)
     -> 'total_matches')::int, 3,
  'a wider window takes a3 in');
select is(
  (select public.search_sentiment('zqvortex', '2001-01-20 10:00+00', '2001-01-20 10:00+00', 0.25, 20)
     -> 'total_matches')::int, 1,
  'both window bounds are inclusive');

select is(
  (select jsonb_agg(jsonb_build_array((a ->> 'id')::bigint, (a ->> 'title_match')::boolean))
     from jsonb_array_elements(pg_temp.search('zqvortex') -> 'top_articles') a),
  jsonb_build_array(jsonb_build_array(pg_temp.id('a1'), true), jsonb_build_array(pg_temp.id('a2'), false)),
  'title_match: a title match ranks above a body-only match'
);

select is(
  (select jsonb_object_agg(p ->> 'affected', (p ->> 'match_count')::int)
     from jsonb_array_elements(pg_temp.search('zqvortex') -> 'per_affected') p),
  '{"ZZKA": 1, "ZZKB": 2}'::jsonb,
  'an article naming two tickers counts for both'
);
select is(
  (select jsonb_object_agg(b ->> 'affected', (b ->> 'count')::int)
     from jsonb_array_elements(pg_temp.search('zqvortex') -> 'baseline') b),
  '{"ZZKA": 1}'::jsonb,
  'baseline: other news in the window only (o1), never a matching article'
);
select is(
  (select count(*)::int from jsonb_array_elements(pg_temp.search('zqvortex') -> 'daily') d
    where (d ->> 'count')::int > 0),
  2,
  'daily counts each matching article on its UTC day'
);

-- ── sector_sentiment ───────────────────────────────────────────────────────────

create function pg_temp.sector() returns jsonb language sql as $$
  select public.sector_sentiment(array['ZZKA', 'ZZKB'], '2001-01-02 00:00+00',
                                 '2001-01-31 12:00+00', 0.25)
$$;

select is((pg_temp.sector() -> 'total_matches')::int, 3,
  'sector: distinct articles in the window for the values (a1 a2 o1)');
select is(
  (select jsonb_object_agg(p ->> 'affected', jsonb_build_array((p ->> 'count')::int,
          (p ->> 'last7_mean')::numeric, (p ->> 'prev7_mean')::numeric))
     from jsonb_array_elements(pg_temp.sector() -> 'per_affected') p),
  '{"ZZKA": [2, 0.5, 0.6], "ZZKB": [2, null, 0.05]}'::jsonb,
  'sector: counts in the window; last 7 UTC days (from 01-25) vs the 7 before'
);
select is(
  (select public.sector_sentiment(array['ZZKA'], '2001-01-02 00:00+00', '2001-01-31 12:00+00', 0.95)
     -> 'total_matches')::int, 2,
  'sector: total_matches ignores min_conf'
);

select * from finish();
rollback;
