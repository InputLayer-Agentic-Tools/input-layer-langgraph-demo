# For coding agents

To run a demo for the user, follow [the skill](.claude/skills/run-demos/SKILL.md). Each demo
also has its own README.

The keys live in the `.env` of each demo. Do not read or print that file, and do not ask for
a key in the chat. Each run creates real interviews: ask before you start one.

Each demo runs alone, so `inputlayer.py` and `webhook.py` are copied. Change both, and run
`./check_copies.sh`.
