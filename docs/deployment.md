# Deployment

Production is one small server running three containers (`compose.yaml`): the backend, the frontend, and Caddy in front for HTTPS and routing. The database stays on Supabase.

## Branches and releases

```
your branch  --PR-->  dev  --one PR at the end of the cycle-->  main  --approve-->  live dashboard
```

- **`dev`** collects a cycle's work. Nothing on `dev` reaches production.
- **`main`** is production. Merging into it applies new migrations (`db-deploy.yml`) and updates the server (`deploy.yml`) after the checks pass.

### During the cycle

1. Branch off an up-to-date `dev`, e.g. `feat/peer-table` or `fix/eps-dates`.
2. Open a PR into `dev`, which GitHub picks by default.
3. Get the checks passing and one approval from someone else, then merge. Squashing is fine.

Keep PRs small and review them promptly, so work doesn't pile up at the end of the cycle.

### Releasing at the end of the cycle

1. After the presentation and clean-up, open one PR from `dev` to `main` (set the base to `main`). Read its migrations: they all run at once, before the new code is live.
2. Get one approval, then merge with a **merge commit, not a squash**, so the branches don't drift apart. Avoid 06:00 and 22:00 UTC, when the scheduled jobs run.
3. Approve the deploy in the Actions tab. If the release has migrations, approve those first.
4. Tag the merge commit, e.g. `cycle-3`.

### Urgent fixes mid-cycle

Don't send these through `dev`, which would release everyone's unfinished work too. Branch off `main` as `hotfix/<name>`, open a PR with the base set to `main`, and deploy it. Then open a PR from `main` back into `dev` and merge it with a merge commit.

Dropping a column takes two releases: stop using it in one, drop it in the next. Otherwise the old code is still running when the column disappears.

### What GitHub enforces

| | `dev` | `main` |
| --- | --- | --- |
| Direct pushes | Blocked, PR only | Blocked, PR only |
| PRs can come from | Any branch | `dev` or `hotfix/*` |
| Approvals | 1 | 1 |
| Checks | Must pass to merge | Must pass to merge |
| Merge method | Any | Merge commit |
| Deleting or force-pushing | Blocked | Blocked |
| Migrations | Tested, and a dry run on PRs shows what production would get | Applied to production |
| Server | Never deployed | Deployed |

Admins can merge a PR without the approval or checks, but can't push directly.

Applying migrations and deploying both wait for a reviewer to approve them in the Actions tab (the `production` environment). Approve the migrations first.

## How a deploy works

`deploy/deploy.sh <sha>` on the server checks out the commit, builds both images, restarts what changed and waits for `/api/health`. It only accepts commits that are on `main`.

- **Automatic:** after Checks pass on `main`, when the repository variable `DEPLOY_ENABLED` is `true`. It waits if a scheduled job is due.
- **By hand or to roll back:** Actions → Deploy → Run workflow, with the SHA to deploy. Rolling back does not undo migrations.

A backend change means a short outage while the models load.

## Server setup

Ubuntu 24.04 with Docker, at least 4 GB RAM plus 4 GB swap, a firewall that allows only ports 22, 80 and 443, and a `deploy` user in the `docker` group. (That group is as powerful as root, so guard the key.)

As `deploy`:

```bash
git clone https://github.com/Kancil-Capital/kancil_portfolio_manager.git /opt/kancil
cd /opt/kancil
mkdir -p models/finbert && cd models/finbert
for f in config.json pytorch_model.bin special_tokens_map.json tokenizer_config.json vocab.txt; do
  curl -fsSLO https://huggingface.co/ProsusAI/finbert/resolve/main/$f
done
cd ../.. && cp deploy/env.example .env
```

Then fill in `.env`, and put the production values in `backend/.env` (see `backend/.env.example`; `CORS_ORIGINS` and `APP_URL` come from the root `.env` instead). Never copy a `.env.local`: it points at a laptop's database.

### Before there is a domain

Caddy listens only on the server itself, so logins never cross the internet unencrypted. Open a tunnel and go to <http://localhost:8080>:

```bash
ssh -N -L 8080:localhost:80 root@SERVER_IP
```

Invites are refused in this state, because their links would point at localhost.

### Adding the domain

1. Point an `A` record at the server.
2. In `.env`, switch to the domain values shown in `deploy/env.example`.
3. In Supabase, under Authentication → URL Configuration, set the site URL and add `https://<domain>/set-password` to the redirect URLs.
4. Deploy again. The frontend has to be rebuilt, because the address is built into it.

### Automatic deploys

1. Create an SSH key for GitHub only. In `/home/deploy/.ssh/authorized_keys`, lock it to the deploy script:
   `command="/opt/kancil/deploy/deploy.sh",restrict ssh-ed25519 AAAA… github-deploy`
2. Add secrets to the `production` environment, not the repository, so workflows on other branches can't read them: `DEPLOY_SSH_KEY` (the private key), `DEPLOY_HOST` (the IP) and `DEPLOY_HOST_KEY` (the server's key, `ssh-ed25519 AAAA…`, from `/etc/ssh/ssh_host_ed25519_key.pub`).
3. Set the repository variable `DEPLOY_ENABLED` to `true`.

## Looking after it

On the server, in `/opt/kancil`:

| Command | What it does |
| --- | --- |
| `docker compose ps` | What's running and whether it's healthy |
| `docker compose logs -f backend` | Backend logs, including the scheduled jobs |
| `docker stats --no-stream` | Memory use per container |
| `docker compose restart backend` | Restart the backend |

Don't run a backend against production from a laptop at 06:00 or 22:00 UTC: both copies would run the scheduled jobs.
