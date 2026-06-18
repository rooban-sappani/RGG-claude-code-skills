---
name: share-chat
description: Export the current Claude Code chat session as a pixel-perfect HTML replica of Claude Code's UI, upload it to Google Drive, and return a shareable link.
user-invocable: true
argument-hint: [optional: path to .jsonl] [optional: Google Drive folder ID]
allowed-tools: Bash Read Write
---

# Share Chat

Export this session's chat to a shareable HTML file that looks exactly like Claude Code's desktop UI.

## What this does

1. Finds the current session's JSONL file (auto-detected from CWD, or use provided path)
2. Converts it to a self-contained HTML file matching Claude Code's pixel-perfect UI
3. Uploads the HTML to Google Drive
4. Makes it publicly accessible (anyone with the link can view)
5. Returns the shareable link

---

## Step 1 — Resolve JSONL path

If `$ARGUMENTS` contains a `.jsonl` path, use it directly. Otherwise auto-detect:

```bash
CWD=$(pwd)
PROJECT_KEY=$(echo "$CWD" | sed 's|^/||' | tr '/' '-')
PROJECT_DIR="$HOME/.claude/projects/$PROJECT_KEY"
JSONL=$(ls -t "$PROJECT_DIR"/*.jsonl 2>/dev/null | head -1)

if [ -z "$JSONL" ]; then
  echo "ERROR: No JSONL found for project '$PROJECT_KEY' in $PROJECT_DIR"
  echo "Pass the path explicitly: /share-chat /path/to/session.jsonl"
  exit 1
fi
echo "Session: $JSONL"
```

If `$ARGUMENTS` contains a path ending in `.jsonl`, set `JSONL=$ARGUMENTS` (first token).

---

## Step 2 — Generate HTML

```bash
OUT_HTML="/tmp/claude-chat-export.html"
python3 "$HOME/.claude/skills/chat_to_html.py" "$JSONL" "$OUT_HTML"
```

If the script fails (e.g., Python error, file not found), report the error to the user and stop.

---

## Step 3 — Upload to Google Drive

Use the PPC OAuth token at `~/Desktop/Puffy/PPC/ppc_token.json`. Read the token, then upload using the Drive v3 API.

```python
import json, requests, os, sys

TOKEN_PATH = os.path.expanduser('~/Desktop/Puffy/PPC/ppc_token.json')
HTML_PATH  = '/tmp/claude-chat-export.html'

with open(TOKEN_PATH) as f:
    tok = json.load(f)
access_token = tok['access_token']

# Read the HTML
with open(HTML_PATH, 'rb') as f:
    html_bytes = f.read()

# Determine filename from the HTML title tag
import re
title_match = re.search(rb'<title>(.*?)</title>', html_bytes)
safe_name = title_match.group(1).decode('utf-8', errors='replace') if title_match else 'Claude Chat'
# Sanitize filename
safe_name = re.sub(r'[^\w\s\-]', '', safe_name).strip()[:80] or 'Claude Chat'
filename = f"{safe_name}.html"

# Upload (multipart)
metadata = json.dumps({'name': filename, 'mimeType': 'text/html'})
boundary = 'boundary_claude_chat_upload'
body = (
    f'--{boundary}\r\n'
    f'Content-Type: application/json; charset=UTF-8\r\n\r\n'
    f'{metadata}\r\n'
    f'--{boundary}\r\n'
    f'Content-Type: text/html\r\n\r\n'
).encode() + html_bytes + f'\r\n--{boundary}--'.encode()

resp = requests.post(
    'https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart',
    headers={
        'Authorization': f'Bearer {access_token}',
        'Content-Type': f'multipart/related; boundary={boundary}',
    },
    data=body,
    timeout=60,
)
resp.raise_for_status()
file_id = resp.json()['id']

# Share with rgg.media domain (workspace policy blocks public "anyone" sharing)
perm_resp = requests.post(
    f'https://www.googleapis.com/drive/v3/files/{file_id}/permissions',
    headers={
        'Authorization': f'Bearer {access_token}',
        'Content-Type': 'application/json',
    },
    json={'role': 'reader', 'type': 'domain', 'domain': 'rgg.media', 'allowFileDiscovery': False},
    timeout=30,
)
if perm_resp.status_code == 400 and 'publishOutNotPermitted' in perm_resp.text:
    # Workspace restricts public sharing — domain-only is acceptable
    pass  # webViewLink still works for rgg.media users
else:
    perm_resp.raise_for_status()

# Get shareable link
link_resp = requests.get(
    f'https://www.googleapis.com/drive/v3/files/{file_id}?fields=webViewLink',
    headers={'Authorization': f'Bearer {access_token}'},
    timeout=30,
)
link_resp.raise_for_status()
link = link_resp.json()['webViewLink']
print(f"FILE_ID={file_id}")
print(f"SHARE_LINK={link}")
```

Run this Python snippet inline via:
```bash
python3 -c "$(cat << 'PYEOF'
<paste the above python block here>
PYEOF
)"
```

Or write it to `/tmp/drive_upload.py` and run `python3 /tmp/drive_upload.py`.

### Token refresh (if access_token is expired)

If the upload returns HTTP 401, refresh the token first:

```python
import json, requests, os

TOKEN_PATH = os.path.expanduser('~/Desktop/Puffy/PPC/ppc_token.json')
with open(TOKEN_PATH) as f:
    tok = json.load(f)

resp = requests.post('https://oauth2.googleapis.com/token', data={
    'client_id':     tok['client_id'],
    'client_secret': tok['client_secret'],
    'refresh_token': tok['refresh_token'],
    'grant_type':    'refresh_token',
})
resp.raise_for_status()
new_access = resp.json()['access_token']

# Update token file
tok['access_token'] = new_access
with open(TOKEN_PATH, 'w') as f:
    json.dump(tok, f, indent=2)

print(f"ACCESS_TOKEN={new_access}")
```

Then retry the upload with the new access token.

---

## Step 4 — Report to user

Once upload succeeds, present the result clearly:

```
Chat exported and uploaded successfully.

Title:  <session title>
Link:   <Google Drive share link>

Anyone with this link can view the HTML export of this chat session.
```

---

## Notes for adapting to other setups

- **Google Drive auth**: This skill uses an OAuth 2.0 token at `~/Desktop/Puffy/PPC/ppc_token.json`. The rgg.media Google Workspace blocks public ("anyone") sharing, so the file is shared at domain level (`rgg.media` users). To use with a different account, replace with any valid Google OAuth token file containing `access_token`, `refresh_token`, `client_id`, `client_secret`; update the domain in the permissions call accordingly.
- **No Drive account**: Skip Step 3 and just provide the local HTML path at `/tmp/claude-chat-export.html` — it's fully self-contained and can be opened in any browser or uploaded anywhere.
- **Chat script location**: The conversion script lives at `~/.claude/skills/chat_to_html.py`. It has no dependencies beyond Python 3 stdlib + Claude.app fonts.
- **Fonts**: The HTML embeds Anthropic Sans from `/Applications/Claude.app/Contents/Resources/fonts/`. If Claude.app is not installed, the HTML falls back to system-ui/sans-serif gracefully.
