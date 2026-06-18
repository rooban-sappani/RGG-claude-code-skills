# RGG Claude Code Skills

Custom Claude Code skills for the RGG Media / Puffy team.

## Skills

### `share-chat`

Exports a Claude Code chat session as a pixel-perfect HTML replica of the Claude Code desktop UI, uploads it to Google Drive, and returns a shareable link.

**Usage:** Say `/share-chat` (or ask Claude to share the chat) in any Claude Code session.

**Files:**
- `SKILL.md` — the skill definition (drop into `~/.claude/skills/share-chat/`)
- `chat_to_html.py` — the Python converter script (drop into `~/.claude/skills/`)

**Setup:**
1. Copy `share-chat/SKILL.md` → `~/.claude/skills/share-chat/SKILL.md`
2. Copy `share-chat/chat_to_html.py` → `~/.claude/skills/chat_to_html.py`
3. Ensure `~/Desktop/Puffy/PPC/ppc_token.json` exists with a valid Google OAuth token

The converter script requires Python 3 stdlib only. Fonts are loaded from `/Applications/Claude.app/Contents/Resources/fonts/` (falls back to system fonts if not found).
