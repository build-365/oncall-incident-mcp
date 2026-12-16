# PagerDuty MCP server: on-call and incident tools for an LLM

An MCP server that lets an LLM answer questions like:

- "Who's on call for the Payments service right now?"
- "Are there any open high-urgency incidents, and has anyone acknowledged them?"
- "What do I need to know to start investigating incident 4203?"

It is built on the provided Python skeleton and adds three read-only tools:

| Tool | Input | What the model gets back |
| --- | --- | --- |
| `who_is_on_call` | `service` (name or id) | People on call now, ordered by escalation level, each with first name, last name and contact methods (email, phone, SMS) |
| `list_open_incidents` | optional `service`, `urgency` (`high`/`low`), `limit` | Open incidents (triggered or acknowledged), newest first, each with an `acknowledged` flag, who acknowledged it and who it is assigned to |
| `get_incident_context` | `incident` (id or number) | The incident plus its latest alerts, responder notes, key timeline events and related change events (recent deploys) |

## Quick start

Requires Python 3.10 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt      # runtime deps + pytest, respx

pytest                                   # unit, MCP and end-to-end tests, no network needed
python demo.py --offline                 # scripted demo against a local fake API, no token needed
```

With a PagerDuty API token:

```bash
export PAGERDUTY_API_TOKEN=<your_token>
python demo.py                           # same scripted demo against the real account
pytest -m integration -v                 # one live, read-only test
```

The token is only ever read from the environment. It is not in this repo.

## Connect it to an LLM

The server speaks MCP over stdio. Any MCP client can launch it with
`python server.py` and `PAGERDUTY_API_TOKEN` in its environment. Use absolute
paths, and point at the virtualenv's Python so the dependencies are found.

**MCP Inspector** (no LLM, good for poking at tools by hand):

```bash
npx @modelcontextprotocol/inspector -e PAGERDUTY_API_TOKEN=$PAGERDUTY_API_TOKEN .venv/bin/python server.py
```

**Claude Code:**

```bash
claude mcp add --env PAGERDUTY_API_TOKEN=$PAGERDUTY_API_TOKEN --transport stdio pagerduty \
  -- "$PWD/.venv/bin/python" "$PWD/server.py"
```

**Claude Desktop** (`claude_desktop_config.json`), and most other clients that take a JSON config:

```json
{
  "mcpServers": {
    "pagerduty": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["/absolute/path/to/server.py"],
      "env": { "PAGERDUTY_API_TOKEN": "<your_token>" }
    }
  }
}
```

Then ask one of the questions at the top of this page.

**No LLM at hand:** `python demo.py` plays the tool-call sequence a model would
make (list incidents, drill into one, find who is on call for its service, then
one error path) through a real MCP client over stdio, so it exercises the same
path an LLM client uses. Add `--raw` to see the exact JSON each tool returns.

To serve over HTTP instead of stdio: `MCP_TRANSPORT=streamable-http python server.py`.

## Layout

```
server.py                 MCP wiring only: tool names, descriptions, annotations, error translation
pagerduty_mcp/client.py   HTTP: auth headers, retries, rate limits, error mapping, pagination
pagerduty_mcp/tools.py    The three tools as plain functions (no MCP imports), plus input validation
demo.py                   Scripted tool-call sequence over stdio (live or --offline)
tests/                    73 tests that need no network, plus 1 live integration test
```

The split is deliberate. `tools.py` can be unit-tested with a mocked HTTP layer
and reused behind another transport. `client.py` is the single place that knows
about PagerDuty's rate limits and pagination, so no tool can forget them.

## Design decisions

**Tools are shaped for a model, not for a human.**

- Three tools that map to questions, not thirty that map to endpoints. A model
  picks well from a short list with clear descriptions. `get_incident_context`
  makes five API calls so the model makes one tool call.
- Outputs are compact summaries with stable keys, not raw API objects. A raw
  incident is a few kilobytes of mostly references. The summary keeps what
  answers the question and drops the rest, which saves context and reduces the
  chance the model reads the wrong field.
- The assignment's question "has anyone acknowledged them?" is answered by an
  explicit `acknowledged` boolean, `acknowledged_by`, and list-level
  `acknowledged_count` / `unacknowledged_count`, so the model does not have to
  infer it from a status string or count rows itself.
- Ids travel next to names (`service: {id, name}`), so the model can chain one
  tool's output into the next tool's input without another lookup.
- Services are accepted by name or id. Users say "Payments"; earlier tool
  results carry ids. An ambiguous name is not guessed: the error lists the
  candidates with their ids.
- Nothing is silently partial. `truncated: true` says the list was cut.
  `unavailable` says which section of the incident context failed to load.
  Large alert payloads are capped at 1,500 characters with an explicit marker.
- Errors are instructions. "No service matches 'Paymnts'. Check the spelling, or
  try a shorter part of the name." gives the model a next step. Expected
  failures are raised as `ToolError` so the model sees the message; unexpected
  exceptions show the model a generic error and the stack trace stays in the
  server log.
- All three tools carry MCP annotations (`readOnlyHint`, not destructive,
  idempotent), so a client can let the model call them without a confirmation
  prompt each time.

**Pagination.** PagerDuty's classic pagination (`limit` / `offset` / `more`) is
followed in one helper, `client.paginate()`, with a hard cap on items and a
`truncated` flag. `list_open_incidents` returns at most `limit` incidents
(default 25, max 100) and tells the model when there are more, rather than
dumping every incident into the context window.

**Rate limits and transient errors.** `client.get()` retries network errors,
429 and 5xx up to three times. On 429 it waits for the time PagerDuty gives
(`Retry-After`, else `ratelimit-reset`), otherwise it backs off 1s, 2s, 4s. The
total wait per call is capped at 30 seconds: if PagerDuty asks for longer, the
tool returns "rate limited, try again in about N seconds" instead of hanging,
because a silent one-minute tool call is worse for an agent than a clear answer.
Other 4xx errors are not retried and are mapped to messages that say what to fix
(401 points at the token).

**Open incidents means all open incidents.** `GET /incidents` only looks back
one month by default. The tool sends `date_range=all` so an incident that has
been open for six weeks still shows up.

**The server starts without a token.** The skeleton read the token at import
time, so a missing token crashed the process before a client could list tools.
Here the client is built on first use, and a tool call returns a clear
"PAGERDUTY_API_TOKEN is not set" message.

**Input is validated before it reaches a URL.** Incident references are
upper-cased and checked against `[A-Z0-9]{1,20}` before being placed in a path.
`limit` and `urgency` are range and enum checked, and the enum is also in the
JSON schema so the model sees the allowed values up front.

## Assumptions and tradeoffs

- **"Right now" for on-call** means the API's default time window (the current
  moment). The tool returns every escalation level, ordered, with level 1 first,
  because "who is on call" sometimes means "who gets paged first" and sometimes
  "who is next if they do not answer".
- **First and last name:** PagerDuty stores a single `name`. I split on the first
  space ("Ana Maria de la Cruz" becomes first "Ana", last "Maria de la Cruz").
  That is wrong for some names; the full name is always recoverable by joining
  the two fields.
- **Contact methods:** email, phone and SMS are returned. Push notification
  entries are skipped because a device token is not a way to reach a person. If a
  user has no email contact method, their login email is used. If contact methods
  cannot be loaded for one user, that person is still listed, with a note.
- **N+1 calls for contact methods:** one call per on-call person, de-duplicated.
  On-call lists are short, so I chose the simple version over `include[]`
  tricks. At a larger scale I would cache contact methods for a few minutes.
- **Synchronous HTTP.** The incident context makes five calls in sequence. Async
  with `asyncio.gather` would cut latency; I kept it synchronous because it is
  easier to read and reason about, and the latency is acceptable for a read tool.
- **No caching.** Every call reads live data, which is what you want during an
  incident. Service lookups would be the first thing I would cache.
- **Read-only on purpose.** No acknowledge, resolve, reassign or note tools.
  See "Before production" for what I would add before allowing writes.
- **One account, one token** from the environment. Multi-tenant use needs
  per-user auth (see below).
- **The offline fake API** (`tests/fake_pagerduty.py`) covers only the endpoints
  and filters these tools use. It exists for the end-to-end test and for a demo
  that does not depend on network or a token. It is not a PagerDuty emulator.

## Testing

```bash
pytest                    # 73 tests, about 5 seconds, no network
pytest -m integration -v  # 1 live read-only test, needs PAGERDUTY_API_TOKEN
```

| File | What it covers |
| --- | --- |
| `tests/test_client.py` | Headers, 429 handling (`Retry-After`, `ratelimit-reset`, backoff, wait budget), 5xx and network retries, error mapping, pagination and truncation |
| `tests/test_tools.py` | Service resolution (exact, partial, ambiguous, id, not found), on-call ordering, de-duplication and contact methods, incident filters and summary shape, incident context sections, partial failure, payload caps, input validation |
| `tests/test_server.py` | The MCP surface through an in-process MCP client: three read-only tools with descriptions, schema enums, structured results, errors readable by the model, no internal details leaked, missing token |
| `tests/test_stdio_e2e.py` | The real server as a subprocess over stdio, against the local fake API |
| `tests/test_integration.py` | One live, read-only pass through all three tools (skipped without a token) |

HTTP is mocked with `respx`, and the client's `sleep` is injected, so retry and
rate-limit tests run instantly and assert the exact delays.

## Live demo

The whole flow from a clean checkout to an LLM answering on-call questions, in order. Every block is copy-paste.

**1. Environment** (once per terminal)

```bash
cd oncall-incident-mcp            # the repo folder
python3 -m venv .venv             # first time only
source .venv/bin/activate
pip install -r requirements-dev.txt   # first time only
export PAGERDUTY_API_TOKEN=<token>    # never committed; use `read -s PAGERDUTY_API_TOKEN && export PAGERDUTY_API_TOKEN` to keep it off screen
```

**2. Tests**

```bash
pytest -q                 # unit + MCP-layer tests, HTTP mocked
pytest -m integration -q  # one live test against the real API
```

**3. Scripted demo, no LLM** (open high-urgency incidents, then context for the first one, then who's on call for its service)

```bash
python demo.py
python demo.py "<service name>"   # filtered to one service
```

**4. Connect it to Claude Code and ask in plain English**

```bash
claude mcp add pagerduty -e PAGERDUTY_API_TOKEN=$PAGERDUTY_API_TOKEN -- "$PWD/.venv/bin/python" "$PWD/server.py"
claude mcp list           # pagerduty should show as connected
claude
```

Then ask:

1. `Are there any open high-urgency incidents, and has anyone acknowledged them?`
2. `Get me the context I need to start working on the first one.`
3. `Who's on call for that incident's service right now, and how do I reach them?`

To remove it later: `claude mcp remove pagerduty`.

**5. Raw tool calls in the MCP Inspector** (needs Node.js)

```bash
npx @modelcontextprotocol/inspector -e PAGERDUTY_API_TOKEN=$PAGERDUTY_API_TOKEN .venv/bin/python server.py
```

Opens a browser UI: Connect, then Tools, then List Tools, pick one, Run.

**6. Making a change live**

Write the test first in `tests/`, change one function in `pagerduty_mcp/tools.py` (and `server.py` if it is a new tool), then `pytest -q` and re-run step 3 or 4.

## Before production

What I would change before letting an agent use this on a real customer account:

1. **Auth and tenancy:** per-user OAuth with scoped tokens instead of one shared
   API key, so the agent can only see what the person asking can see, and every
   call is attributable. Serve over streamable HTTP behind an authenticated gateway.
2. **Write actions with guardrails:** acknowledge, add note, reassign, resolve as
   separate tools, annotated as non-read-only, with human confirmation for
   anything hard to undo, idempotency keys, and an audit log entry (who asked,
   which agent, what changed). Start with the reversible ones.
3. **Data minimisation:** phone numbers are personal data. Return contact methods
   only when asked for, or mask them by default, and keep them out of logs.
4. **Treat tool output as untrusted input:** incident titles, alert payloads and
   notes are free text that anyone who can fire an alert can write. They can
   contain instructions aimed at the model. Mark that content as data and never
   let it trigger a write without confirmation.
5. **Shared rate-limit budget:** a per-tenant limiter and a short cache in front
   of the API, so one busy agent cannot starve the rest of the account's
   integrations.
6. **Observability:** structured logs and metrics per tool (latency, error rate,
   retries, truncation rate), plus evals that replay real questions and check
   the model picks the right tool with the right arguments.

## AI tools

As the assignment allows, I used an AI coding assistant on this project. I am
happy to walk through how in the interview: what I delegated, what I decided,
and how I checked the result.
