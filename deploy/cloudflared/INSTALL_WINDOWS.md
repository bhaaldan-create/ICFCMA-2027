# Install cloudflared on Windows

`cloudflared` is required for the named HTTPS tunnel. Detection on 26 December 2026 found that it is **not installed** on this machine.

Do not start a public tunnel until an administrator approves the hostname and tunnel configuration.

## Option 1: winget

```powershell
winget install --id Cloudflare.cloudflared --exact
```

Close and reopen the terminal, then confirm:

```powershell
cloudflared --version
```

## Option 2: official Windows installer

1. Open the Cloudflare downloads page for `cloudflared`.
2. Download the Windows 64-bit MSI or `cloudflared-windows-amd64.exe`.
3. Install the MSI, or place the executable in a directory on `PATH`.
4. Confirm with `cloudflared --version`.

## Named tunnel setup after approval

Quick tunnels (`cloudflared tunnel --url`) are not supported. They are temporary and would bypass the named-host configuration.

After the administrator approves a hostname:

```powershell
cloudflared tunnel login
cloudflared tunnel create icfcma-2027-mcp
cloudflared tunnel route dns icfcma-2027-mcp <approved-hostname>
```

Keep the generated credentials JSON and `cert.pem` in `%USERPROFILE%\.cloudflared\`. Do not copy them into the repository.

Then create `data/tunnel-approval.json` using `deploy/cloudflared/tunnel-approval.example.json` as the template, and run `START_AGENT.bat`.
