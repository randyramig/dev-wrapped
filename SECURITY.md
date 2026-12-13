# Security

dev-wrapped runs on your own machine and reads private data (git history, AI tool logs, and the
sources you connect), so security reports are very welcome.

## Reporting a vulnerability

Please report it privately through GitHub: on this repository's **Security** tab, choose
**Report a vulnerability**. Don't open a public issue for it.

Include what you found, how to reproduce it, and what it could expose. You'll get a reply within a
week. Once a fix is released, you're credited in the release notes unless you'd rather not be.

## What's in scope

- Anything that sends data off your machine that you didn't agree to (the scripts only call the
  APIs of sources enabled in your config, and feedback is filed only after you say yes).
- Prompt or reply text from AI tool logs, commit messages, or other raw text ending up in
  `data/wrapped.json`, the slide site or the carousel.
- Running code or commands you didn't ask for: collectors, sign-in commands, or the skill's
  instructions to the agent.
- Tokens or keys being written to the config, logs or output.

## Supported versions

The latest release tag gets fixes.
