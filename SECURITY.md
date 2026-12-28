# Security policy

quant is a small project. Reports are welcome and handled on a best-effort basis, with no guaranteed timeline. Only the latest version on `main` receives fixes.

## How to report a vulnerability

Please **do not put the details in a public issue**. If the repository's Security tab shows **Report a vulnerability**, use that. Otherwise open an issue that says only that you have a security report and asks for a private way to send it.

## What the design does and does not protect

- **Adapters are ordinary Python** and run with your permissions. Run only code you trust.
- **The app is for your own computer.** It listens on 127.0.0.1 and rejects other hosts and origins, but it has no login: anything able to reach it can start a registered project or, if configured, a paid agent review. Never expose it to a network.
- **Projects can be registered only from the command line.** The browser sends a project id, an action and your consent.
- **Agent review sends data to Anthropic** when you start it. The [README](README.md) and [research guide](docs/RESEARCH.md) say what is sent. The spending cap applies to each request, not in total.
- **Reports contain values from your data.** Share them accordingly.
- **The public demo is static** and runs nothing.

## In scope

A way for a website or another machine to make the app run something; running a file that was not registered; uploaded or run-file text executing as HTML or script; credentials or private data written to logs, reports or this repository.

## Out of scope

What your own adapter does; other programs already running under your account; limits of third-party services and libraries.
