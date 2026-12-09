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


-- Every (article, affected) pair for articles matching q in [start_ts, end_ts].
-- q uses web-search syntax: "quoted phrases", -exclude, OR. A q with no lexemes
-- (empty, or only stopwords) returns no rows rather than an error.
-- Ordered by (article_id, affected) so callers can page through it with LIMIT/OFFSET.
CREATE OR REPLACE FUNCTION public.search_articles(
    q text,
    start_ts timestamptz,
    end_ts timestamptz
)
RETURNS TABLE (
    article_id bigint,
    title text,
    url text,
    source text,
    a_timestamp timestamptz,
    affected text,
    score real,
    confidence real,
    rank real,
    title_match boolean
)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public
AS $$
    WITH query AS (
        SELECT websearch_to_tsquery('english', q) AS tsq
    )
    SELECT
        a.id,
        a.title,
        a.url,
        a.source,
        a.timestamp,
        s.affected,
        s.score,
        s.confidence,
        ts_rank(a.search_tsv, query.tsq),
        to_tsvector('english', a.title) @@ query.tsq
    FROM query
    JOIN public.articles a ON a.search_tsv @@ query.tsq
    JOIN public.sentiments s ON s.article_id = a.id
    WHERE numnode(query.tsq) > 0
      AND a.timestamp >= start_ts
      AND a.timestamp <= end_ts
    ORDER BY a.id, s.affected;
$$;

-- Only the backend (service_role) calls this. New functions are executable by
-- PUBLIC by default, and Supabase's default privileges also grant anon and
-- authenticated, so all three are revoked.
REVOKE EXECUTE ON FUNCTION public.search_articles(text, timestamptz, timestamptz)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.search_articles(text, timestamptz, timestamptz)
    TO service_role;
