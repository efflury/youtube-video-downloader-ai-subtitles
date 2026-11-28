# Security Policy

This is a community-maintained application. It is not affiliated with YouTube or Google.

## Sensitive data

- Browser cookies are account credentials. The browser-session option is **opt-in** and must only be used on trusted computers.
- Do not share cookie files, browser profiles, passwords, API keys, or logged-in user data with maintainers or issues.
- The OpenAI engine requires `OPENAI_API_KEY` in your own environment; do not place it in source code or commit it.
- Local translation with Ollama requires a locally running service. Keep it bound to your trusted machine and avoid opening it to the public Internet.

## Reporting a vulnerability

Contact the repository owner privately via GitHub's **Report a vulnerability** / security advisory option (if enabled). Avoid opening a public issue containing exploit details or sensitive data.

## Supported version

Security fixes target the latest released version; older incremental update ZIPs are not recommended.
