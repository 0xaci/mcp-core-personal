# Security Policy

Only the latest release receives security fixes.

Please do not report vulnerabilities in a public issue. Use **Security → Report
a vulnerability** on GitHub, or write to info@mcpcorestudio.com, with the
affected version, steps to reproduce and the impact. Remove tokens and personal
data from logs before sending them.

## Things to know

- The gateway listens on localhost by default. Opening a public URL exposes the
  MCP endpoint to anyone holding the keyed address.
- Installed MCP servers are third-party programs running with your Windows
  account's permissions. Install only servers you trust.
- The published 2.1.1 installer is not Authenticode-signed. Compare its SHA-256
  with the value on the download page.
