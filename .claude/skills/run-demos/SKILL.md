---
name: run-demos
description: Runs the demos of this repository for the user, the supplier registration (one person) or the renovation quote (three people, with a page), from the setup to the result. The user only fills in two keys and answers the interviews. Use it whenever someone wants to run, try, test, see or set up one of these demos or "the InputLayer demo", asks how to start with this repository, or is stuck in any step.
---

# Run the demos

You run the commands, and the person watches the agents pause and come back. They only create
the keys and answer the interviews. Talk in their language, in short messages. Do not ask them
to type a command that you can run.

If they did not say which demo, suggest `supplier-registration` first: it takes two minutes.
The `README.md` of each demo explains its design. The commands start at the root of the
repository.

## What needs care

- **Keys stay with the person.** They write them in `.env`, in their editor. Do not read or
  print that file, and do not ask for a key in the chat. `keys.sh` says which ones are filled.
- **Each interview is real** and counts in the monthly limit of their InputLayer plan: one for
  the supplier, four for the renovation, and two or three more for each new version. Say it
  before you start, and do not start another run without a reason.
- **The answers are theirs.** Do not answer an interview yourself unless they ask.

## 1. Prepare

```bash
uv --version
.claude/skills/run-demos/scripts/keys.sh supplier-registration
(cd supplier-registration && uv run --all-extras pytest -q)
```

For the other demo, write `renovation-quote` in the last two lines. Without `uv`, point to
https://docs.astral.sh/uv/ and offer to install it. The tests show that the code runs here, not
that the keys work.

If a key is empty, open `.env` in their editor (`open -t` on macOS, `xdg-open` on Linux,
`notepad` on Windows) and give its full path. Each value goes right after the `=`.

- `INPUTLAYER_API_KEY`: sign in at https://input-layer.com, then **Agents** → **Add agent**.
  The key is shown once.
- `GEMINI_API_KEY`: https://aistudio.google.com/apikey

Wait for them to say that they saved the file, and check again.

## 2. Supplier registration

```bash
(cd supplier-registration && uv run python -m app.main start "Register Acme as a supplier")
```

Give them the link. Point out that the process ended: nothing runs during the wait. Then
start this in the background, so that they do not have to come back and tell you:

```bash
(cd supplier-registration && uv run python -m app.main watch)
```

It ends when no interview is waiting. A new link means that the agent asked again.

## 3. Renovation quote

Run it in the background, and open http://localhost:8000 in their browser:

```bash
(cd renovation-quote && uv run python -m app.server)
```

`PORT=8001` changes the port. They send the example and play the three people, and the page
gives each link. Suggest this path, which shows the most:

1. As John, choose the three services. A photo is welcome.
2. As Sarah, approve. The page says that the proposal is blocked until Michael answers.
3. As Michael, ask for changes in **Lighting**: "John already bought the LED spots. Take them
   out and keep the labor". Only the electrician works again, and both get version 2.
4. As Sarah and Michael, approve version 2. As John, accept. No money moves.

An answer appears in the page in about 10 seconds, or at once when they come back to its tab.
Stop the server when they finish. The requests stay in `renovation-quote/data`.

## When something fails

| What appears | What it is |
|---|---|
| `Set INPUTLAYER_API_KEY in .env` | The key is empty |
| 401 from InputLayer | Wrong key. They create another in the agent's **API key** page |
| `API_KEY_INVALID` from Gemini | Wrong key, or one of another Google product |
| 429 from Gemini | The free limit of AI Studio. Wait a minute, then `watch` or **Retry**: the answers are safe |
| `monthly_limit_reached` | InputLayer limits interviews by month. **Usage** shows it |
| `left to another process` | Another `watch` is resuming that interview. This is the protection working |
| `address already in use` | Another program uses the port. Use `PORT` |

If the cause is in the code, show it to the person before you change anything.
