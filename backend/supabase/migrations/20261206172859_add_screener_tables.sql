-- Stock Screener storage.
--
--   screener_universe  the active universe for a cycle: one row per company
--                      listing the universe builder kept (yf.screen, after the
--                      exchange allow-list and one-listing-per-company rule)
--   screener_snapshot  what the cycle scrape pulled for a listing: company info
--                      and annual statements; re-scraped after it reports
--   price_cache        price history fetched on demand, for tickers and FX pairs
--
-- Only the backend reads and writes these (service_role, which bypasses RLS).
-- RLS is on with no policies and anon/authenticated get no grants, so the Data
-- API cannot reach them with the publishable key.

create table public.screener_universe (
  cycle              text not null,
  ticker             text not null,
  name               text,
  exchange           text,
  region             text not null,     -- yf.screen region: 'us', 'gb'
  country            text,
  sector             text,
  industry           text,
  currency           text,              -- trading currency as Yahoo reports it; 'GBp' is pence
  financial_currency text,              -- currency the statements are reported in
  market_cap         double precision,  -- major unit of the trading currency (GBP for GBp), not USD
  price              double precision,  -- in `currency` (pence for GBp)
  avg_volume_3m      double precision,  -- shares per day
  first_trade_date   date,
  listing_status     text not null default 'active',
  added_at           timestamptz not null default now(),
  constraint screener_universe_pkey primary key (cycle, ticker),
  constraint screener_universe_listing_status_check
    check (listing_status in ('active', 'inactive', 'unknown'))
);

create table public.screener_snapshot (
  cycle              text not null,
  ticker             text not null,
  info               jsonb not null default '{}'::jsonb,  -- yfinance .info fields the metrics use
  -- {"income" | "balance" | "cashflow": {"<fiscal year end>": {"<line>": value}}},
  -- values in financial_currency
  statements         jsonb not null default '{}'::jsonb,
  reporting_periods  integer,           -- annual periods with usable data
  next_earnings_date date,              -- statements are re-scraped once this has passed
  scraped_at         timestamptz not null default now(),
  constraint screener_snapshot_pkey primary key (cycle, ticker),
  constraint screener_snapshot_universe_fkey foreign key (cycle, ticker)
    references public.screener_universe (cycle, ticker) on delete cascade
);

create table public.price_cache (
  ticker     text not null,             -- also FX pairs, e.g. 'GBPUSD=X'
  currency   text,
  series     jsonb not null,            -- [{"date": "YYYY-MM-DD", "close": n, "volume": n}], oldest first
  fetched_at timestamptz not null default now(),
  constraint price_cache_pkey primary key (ticker)
);

alter table public.screener_universe enable row level security;
alter table public.screener_snapshot enable row level security;
alter table public.price_cache enable row level security;

-- New public tables get no grants by default since the least-privilege policy
-- (20261108173541); these revokes only make that explicit for these tables.
revoke all on table public.screener_universe from anon, authenticated;
revoke all on table public.screener_snapshot from anon, authenticated;
revoke all on table public.price_cache from anon, authenticated;

-- Building a cycle's universe (POST /api/screener/cycle) scrapes Yahoo for
-- hundreds of companies, so only admins (CTO, CIO) may start it.
insert into authz.permissions (key, scope, description) values
  ('screener.manage', 'global', 'Build the screener''s universe for a cycle');

insert into authz.role_permissions (role, permission) values
  ('admin', 'screener.manage');
