# Running it for a team

For yourself, `agentlab serve` is enough. It keeps everything in `.arl`, runs the tests itself and only answers your own computer.

## With Docker

```sh
cp .env.example .env
# set POSTGRES_PASSWORD and ARL_API_KEY in .env, each with: openssl rand -hex 24
docker compose up --build --detach
```

This starts PostgreSQL, the API, two workers and the dashboard on http://localhost:3000. All ports are only open to the computer it runs on.

| Part | What it does |
| --- | --- |
| `api` | Takes runs and shows results. It does not run any agent |
| `worker` | Takes one trial after the other. More of them make it faster: `docker compose up --scale worker=8` |
| `web` | The dashboard. It has the key, and passes requests on to the API |
| `postgres` | Waiting and running trials |
| `evidence` | A folder that all of them share, with the finished runs |

If a worker dies in the middle of a trial, another one takes it over when its lease runs out.

## Who may do what

Keys are set in `ARL_API_KEYS`, for example `admin:<key>,operator:<key>,viewer:<key>`. A request sends one as `X-API-Key` or as `Authorization: Bearer <key>`.

| Role | May |
| --- | --- |
| `viewer` | read |
| `operator` | also start runs and register agents |
| `admin` | also stop runs and delete projects |

**Whoever can open the dashboard has the rights of its key.** Before you open it to others, put a login in front of it, for example oauth2-proxy or the access rules of your cloud, and add its name to `ARL_DASHBOARD_HOSTS`. There are no separate tenants: everybody with a key sees every project.

## Settings

[`.env.example`](../.env.example) lists all of them. Two deserve a second look:

- `ARL_ALLOW_LOCALHOST_TARGETS` together with `ARL_ENVIRONMENT=development` lets agents have private addresses. Whoever may start runs could then send requests into your network.
- `OPENAI_API_KEY` is used for agents of the kind `openai:<model>`. Everybody who may start runs can spend it. It is only sent to OpenAI and to the hosts in `ARL_MODEL_HOSTS`, because whoever registers an agent chooses its address.

Python functions cannot be tested through the server, because it would have to run code of whoever sends the request. Use the command line for them. Its runs show up in the dashboard if both use the same `ARL_DATA_DIR`.

## Updating and backup

The server creates missing tables when it starts. For changes of existing tables there are migrations: `uv run --with alembic alembic upgrade head`, with `DATABASE_URL` set.

Back up the database and the volume `evidence`. Finished runs only need the folder.
