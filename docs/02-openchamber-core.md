# Stage 2 — OpenChamber core

Goal: the control surface up and reachable on loopback, **pinned by digest**, with its state in
volumes that survive a restart and an upgrade.

> **Status.** This stage is the implementation plan with an acceptance fixture, not a verified run on
> the reference machine yet. The compose file it uses is the one in `deploy/`; stage 1 is what has
> been measured so far.

## 2.1 Pin the image by digest, not by tag

A tag can move under you; a digest cannot. Pull the release you intend to run, then read the digest
the engine recorded:

```bash
docker pull ghcr.io/openchamber/openchamber:latest
docker image inspect ghcr.io/openchamber/openchamber:latest \
  --format '{{index .RepoDigests 0}}'
```

Put that `ghcr.io/...@sha256:...` line in `.env` as `OPENCHAMBER_IMAGE`. The compose file refuses to
start without it (`:?`), which is deliberate: an unpinned image is an unreproducible workstation.

When you move to a new release, record the old digest in `CHANGELOG-deploy.md` **before** replacing
it. The record is what makes a rollback a one-line edit instead of an archaeology exercise.

## 2.2 Four lifetimes, not one volume

The container writes to four different places and they do not age the same way. Mixing them is how
people lose their sessions while "just upgrading the image".

| Volume | Mount | Holds | Safe to lose? |
|---|---|---|---|
| `oc_config` | `/home/openchamber/.config` | settings, model providers, agent config | No — you would re-enter keys and providers |
| `oc_data` | `/home/openchamber/.local` | sessions, history, prompt records | **Never** — this is the work |
| `oc_ssh` | `/home/openchamber/.ssh` | keys for private git remotes | No |
| `workspaces` | `/home/openchamber/workspaces` | the projects themselves | No — it is the code |

Back up `oc_data` and `workspaces` together; one without the other is a transcript of code you no
longer have.

## 2.3 The password is mandatory

The container listens on `0.0.0.0:3000` inside its own namespace; the host mapping is what keeps it
on loopback (`127.0.0.1:3000:3000`). That mapping is not authentication — anything that can reach
the port reaches the UI. So `OPENCHAMBER_UI_PASSWORD` is required by the compose file, must be fresh
for this deployment, and must not be reused from another box.

Do not publish `0.0.0.0:3000` "for a moment to test". If you need it from another machine, put an
authenticated tunnel in front (SSH local forward is enough) and keep the loopback binding.

## 2.4 Bring it up

```bash
cd deploy
cp .env.example .env
# edit .env: OPENCHAMBER_IMAGE=<digest> and OPENCHAMBER_UI_PASSWORD=<fresh secret>
docker compose config --quiet     # fails loudly on a missing variable or bad YAML
docker compose pull
docker compose up -d
docker compose ps
```

`docker compose config --quiet` before `up` is not ceremony: it is the only step that catches an
unset `:?` variable before the container is created half-configured.

The healthcheck hits `http://127.0.0.1:3000/` every 30 s with a 40 s start period. A container that
is `Up` but `unhealthy` is not up.

## 2.5 First run: provider, then a disposable workspace

1. Open `http://localhost:3000` and log in with the password from `.env`.
2. Add the model provider (base URL + key) in Settings. The key lives in `oc_config`; it is not in
   git and not in this document.
3. Create a **disposable** git project under `/home/openchamber/workspaces` and open it. Stage 2 is
   about proving the surface works; nothing here should be able to touch a real repository yet.

## 2.6 What survives a restart, and what does not

Restart the service, not the volumes:

```bash
docker compose restart openchamber
docker compose ps
```

- Survives: sessions and their prompt records (`oc_data`), provider settings (`oc_config`), the
  workspace files (`workspaces`).
- Does **not** survive: anything you wrote inside the container outside those four paths — treat the
  container filesystem as disposable.
- Does not survive by design: a `docker compose down -v`. That flag deletes the volumes and is the
  one command in this repository that destroys work.

## 2.7 Failures that do not announce themselves

- **A moved tag.** `latest` pulled today is not `latest` pulled next month; the UI looks the same and
  the behaviour is not. The digest is the only defence.
- **A silent volume typo.** Compose creates a missing named volume instead of failing, so a
  misspelled volume name starts clean and your history "disappears". Compare `docker volume ls`
  against the four names above after the first `up`.
- **A password in the shell history.** `OPENCHAMBER_UI_PASSWORD=... docker compose up` leaves the
  secret in `~/.bash_history`. Put it in `.env` (git-ignored) and only there.
- **`Up` is not `healthy`.** A failed healthcheck with `restart: unless-stopped` can flap quietly;
  `docker compose ps` and `docker inspect --format '{{.State.Health.Status}}'` are the read.

## Exit check

1. `docker compose config --quiet` exits 0 with the digest and a non-empty password.
2. The UI answers on `http://127.0.0.1:3000` and the container reports `healthy`.
3. Open a session, send one prompt that produces a stored record, then
   `docker compose restart openchamber`: after it is healthy again, **the prompt and its record are
   still there**.
4. `docker volume ls` shows exactly `oc_config`, `oc_data`, `oc_ssh` and `workspaces` for this
   project — no extra volume from a typo.

Only step 3 proves persistence. A container that restarts is not the same thing as a session that
survives it, and that difference is the whole point of this stage.
