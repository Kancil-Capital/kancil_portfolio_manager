-- Keyword search over stored articles (GET /api/sentiment/search).
--
-- A stored full-text vector on articles: title words weigh more (A) than body
-- words (B). Adding a STORED generated column rewrites the articles table under an
-- ACCESS EXCLUSIVE lock, and the index build blocks writes, so deploy this when the
-- sentiment pipeline isn't running.
ALTER TABLE public.articles
    ADD COLUMN search_tsv tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(body, '')), 'B')
    ) STORED;

CREATE INDEX articles_search_tsv_idx ON public.articles USING gin (search_tsv);


-- ── search_sentiment: the theme view ──────────────────────────────────────────
--
-- Everything the theme view needs for articles matching q in [start_ts, end_ts],
-- aggregated here so the backend gets one small JSON value back, whatever the
-- number of matches (no paging, no row cap).
--
-- q uses web-search syntax: "quoted phrases", -exclude, OR. A q with no lexemes
-- (empty, or only stopwords) matches nothing. A q made only of exclusions
-- ("-recall", "-recall OR chip") would match almost every article and can't use
-- the index, so it raises SQLSTATE 22023 (invalid_parameter_value).
--
-- An article matches if its title or body matches q and it has at least one
-- sentiment row. min_conf filters the sentiment rows behind per_affected,
-- baseline and each article's tags, never which articles match: total_matches,
-- daily and top_articles cover every matching article.
--
-- Returns:
--   total_matches  distinct matching articles
--   daily          [{date 'YYYY-MM-DD', count}] for every UTC day from start_ts's
--                  date to end_ts's, oldest first, 0 where nothing matched (the
--                  backend starts the window at midnight UTC, so N days give N bars)
--   per_affected   [{affected, match_count, mean_score, avg_conf}] over the
--                  matching articles' rows with confidence >= min_conf
--   baseline       [{affected, mean, count}] for each tracked ticker (status not
--                  'untracked') in per_affected: its rows with confidence >= min_conf
--                  on articles in the window that do NOT match q
--   top_articles   up to article_limit matching articles, title matches first, then
--                  by rank, newest, id: [{id, title, url, source, timestamp,
--                  title_match, rank, tags: [{affected, score, confidence}]}], tags
--                  being the rows with confidence >= min_conf, most confident first
-- Means are computed in numeric, so they are exact for the stored scores.
CREATE OR REPLACE FUNCTION public.search_sentiment(
    q text,
    start_ts timestamptz,
    end_ts timestamptz,
    min_conf real,
    article_limit integer
)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    tsq tsquery := websearch_to_tsquery('english', q);
BEGIN
    IF numnode(tsq) > 0 AND querytree(tsq) = 'T' THEN
        RAISE EXCEPTION 'Add a word to search for: a search made only of exclusions matches almost every article'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    RETURN (
        WITH matched AS MATERIALIZED (
            -- rank to 6 significant digits (real -> numeric): equally relevant
            -- articles can differ in the 7th from float rounding; those are ties,
            -- broken newest first
            SELECT a.id, a.title, a.url, a.source, a.timestamp,
                   ts_rank(a.search_tsv, tsq)::numeric AS rank,
                   to_tsvector('english', a.title) @@ tsq AS title_match
            FROM articles a
            WHERE numnode(tsq) > 0
              AND a.search_tsv @@ tsq
              AND a.timestamp >= start_ts
              AND a.timestamp <= end_ts
              AND EXISTS (SELECT 1 FROM sentiments s WHERE s.article_id = a.id)
        ),
        hits AS MATERIALIZED (
            SELECT s.article_id, s.affected, s.score, s.confidence
            FROM matched m
            JOIN sentiments s ON s.article_id = m.id
            WHERE s.confidence >= min_conf
        ),
        per_affected AS (
            SELECT h.affected,
                   count(*) AS match_count,
                   avg(h.score::numeric) AS mean_score,
                   avg(h.confidence::numeric) AS avg_conf
            FROM hits h
            GROUP BY h.affected
        ),
        baseline AS (
            SELECT s.affected, avg(s.score::numeric) AS mean, count(*) AS count
            FROM sentiments s
            JOIN articles a ON a.id = s.article_id
            WHERE s.affected IN (
                    SELECT p.affected
                    FROM per_affected p
                    JOIN tracked_tickers t ON t.ticker = p.affected AND t.status <> 'untracked')
              AND s.confidence >= min_conf
              AND a.timestamp >= start_ts
              AND a.timestamp <= end_ts
              AND NOT EXISTS (SELECT 1 FROM matched m WHERE m.id = s.article_id)
            GROUP BY s.affected
        ),
        daily AS (
            SELECT d.day, count(m.id) AS n
            FROM generate_series((start_ts AT TIME ZONE 'UTC')::date,
                                 (end_ts AT TIME ZONE 'UTC')::date,
                                 interval '1 day') AS d(day)
            LEFT JOIN matched m ON (m.timestamp AT TIME ZONE 'UTC')::date = d.day::date
            GROUP BY d.day
        ),
        top AS (
            SELECT m.*
            FROM matched m
            ORDER BY m.title_match DESC, m.rank DESC, m.timestamp DESC, m.id DESC
            LIMIT article_limit
        )
        SELECT jsonb_build_object(
            'total_matches', (SELECT count(*) FROM matched),
            'daily', (
                SELECT coalesce(jsonb_agg(jsonb_build_object(
                           'date', to_char(d.day, 'YYYY-MM-DD'), 'count', d.n) ORDER BY d.day),
                       '[]'::jsonb)
                FROM daily d),
            'per_affected', (
                SELECT coalesce(jsonb_agg(jsonb_build_object(
                           'affected', p.affected, 'match_count', p.match_count,
                           'mean_score', p.mean_score, 'avg_conf', p.avg_conf) ORDER BY p.affected),
                       '[]'::jsonb)
                FROM per_affected p),
            'baseline', (
                SELECT coalesce(jsonb_agg(jsonb_build_object(
                           'affected', b.affected, 'mean', b.mean, 'count', b.count) ORDER BY b.affected),
                       '[]'::jsonb)
                FROM baseline b),
            'top_articles', (
                SELECT coalesce(jsonb_agg(jsonb_build_object(
                           'id', t.id, 'title', t.title, 'url', t.url, 'source', t.source,
                           'timestamp', t.timestamp, 'title_match', t.title_match, 'rank', t.rank,
                           'tags', (
                               SELECT coalesce(jsonb_agg(jsonb_build_object(
                                          'affected', h.affected, 'score', h.score,
                                          'confidence', h.confidence)
                                          ORDER BY h.confidence DESC, h.affected),
                                      '[]'::jsonb)
                               FROM hits h
                               WHERE h.article_id = t.id))
                           ORDER BY t.title_match DESC, t.rank DESC, t.timestamp DESC, t.id DESC),
                       '[]'::jsonb)
                FROM top t)
        )
    );
END;
$$;


-- ── sector_sentiment: the sector view ─────────────────────────────────────────
--
-- Per-value sentiment for the given affected values (a sector's tickers and its
-- model label), aggregated here like search_sentiment.
--
-- Returns:
--   total_matches  distinct articles in [start_ts, end_ts] with a row for any of
--                  the values, whatever its confidence
--   per_affected   [{affected, count, mean, avg_conf, last7_mean, prev7_mean}] for
--                  each value with a row (confidence >= min_conf) in the window or
--                  the trend's 14 days. count, mean and avg_conf cover the window
--                  (count 0, the others null, when it has none). The trend is in
--                  whole UTC days, whatever the window, so a 7-day window still gets
--                  one: last7_mean covers end_ts's UTC day and the 6 before it (up
--                  to end_ts), prev7_mean the 7 UTC days before those.
-- One row per (article, affected) (the primary key), so count is also the number
-- of distinct articles.
CREATE OR REPLACE FUNCTION public.sector_sentiment(
    affected text[],
    start_ts timestamptz,
    end_ts timestamptz,
    min_conf real
)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
    WITH week AS (
        -- Midnight UTC starting the last 7 days (end_ts's day included)
        SELECT date_trunc('day', end_ts, 'UTC') - interval '6 days' AS start
    ),
    candidates AS MATERIALIZED (
        SELECT s.affected, s.score, s.confidence, s.article_id, a.timestamp,
               a.timestamp >= start_ts AS in_window
        FROM week, sentiments s
        JOIN articles a ON a.id = s.article_id
        WHERE s.affected = ANY (sector_sentiment.affected)
          AND a.timestamp >= least(start_ts, week.start - interval '7 days')
          AND a.timestamp <= end_ts
    ),
    kept AS (
        SELECT * FROM candidates WHERE confidence >= min_conf
    ),
    per_affected AS (
        SELECT k.affected,
               count(*) FILTER (WHERE k.in_window) AS count,
               avg(k.score::numeric) FILTER (WHERE k.in_window) AS mean,
               avg(k.confidence::numeric) FILTER (WHERE k.in_window) AS avg_conf,
               avg(k.score::numeric) FILTER (WHERE k.timestamp >= week.start) AS last7_mean,
               avg(k.score::numeric) FILTER (
                   WHERE k.timestamp >= week.start - interval '7 days'
                     AND k.timestamp < week.start) AS prev7_mean
        FROM week, kept k
        GROUP BY k.affected
    )
    SELECT jsonb_build_object(
        'total_matches', (SELECT count(DISTINCT r.article_id) FROM candidates r WHERE r.in_window),
        'per_affected', (
            SELECT coalesce(jsonb_agg(jsonb_build_object(
                       'affected', p.affected, 'count', p.count, 'mean', p.mean,
                       'avg_conf', p.avg_conf, 'last7_mean', p.last7_mean,
                       'prev7_mean', p.prev7_mean) ORDER BY p.affected),
                   '[]'::jsonb)
            FROM per_affected p)
    );
$$;

-- Only the backend (service_role) calls these. The default privileges
-- (least_privilege_grants) already give PUBLIC, anon and authenticated nothing;
-- the revokes say so explicitly rather than relying on them.
REVOKE EXECUTE ON FUNCTION public.search_sentiment(text, timestamptz, timestamptz, real, integer)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.search_sentiment(text, timestamptz, timestamptz, real, integer)
    TO service_role;

REVOKE EXECUTE ON FUNCTION public.sector_sentiment(text[], timestamptz, timestamptz, real)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.sector_sentiment(text[], timestamptz, timestamptz, real)
    TO service_role;
