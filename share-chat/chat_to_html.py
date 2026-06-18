#!/usr/bin/env python3
"""
claude_chat_to_html.py  v3.1
Pixel-perfect HTML export of a Claude Code desktop chat session.

Key correctness invariants (verified against actual JSONL + desktop UI source):
- ALL tool_use records between two user-text records belong to ONE assistant response
- Consecutive same-category tools in one response → single collapsed "Ran N commands" group
- Tool categories (from eT in source): Bash, Read, Grep, Glob, WebSearch, WebFetch
- Write/Edit/MCP tools are individual (not collapsed), always shown expanded
- Thinking records are silently dropped
- Interrupted duplicate user messages are deduplicated (shorter prefix → skip)
- System continuation summaries (>8000 chars or starts with magic prefix) → skip
- Base64 images in user messages are embedded inline

Usage: python3 chat_to_html.py [session.jsonl] [output.html]
  session.jsonl: path to the JSONL file (auto-detected from CWD if omitted)
  output.html:   output path (defaults to /tmp/<session-id>.html)

Auto-detection: derives project path from CWD using the same logic as Claude Code:
  CWD /foo/bar → project key -foo-bar → ~/.claude/projects/-foo-bar/*.jsonl (most recent)
"""

import json, sys, os, re, html as html_mod, base64

# ─── Fonts ────────────────────────────────────────────────────────────────────

FONT_DIR = "/Applications/Claude.app/Contents/Resources/fonts"

def _b64(name):
    try:
        with open(os.path.join(FONT_DIR, name), 'rb') as f:
            return base64.b64encode(f.read()).decode()
    except Exception:
        return None

_SANS   = _b64("AnthropicSans-Romans-Variable-25x258.ttf")
_ITALIC = _b64("AnthropicSans-Italics-Variable-25x258.ttf")

def _font_css():
    parts = []
    if _SANS:
        parts.append(f"@font-face{{font-family:'Anthropic Sans Romans Variable';"
                     f"src:url('data:font/ttf;base64,{_SANS}')format('truetype');"
                     f"font-weight:100 900;font-style:normal;}}")
    if _ITALIC:
        parts.append(f"@font-face{{font-family:'Anthropic Sans Italics Variable';"
                     f"src:url('data:font/ttf;base64,{_ITALIC}')format('truetype');"
                     f"font-weight:100 900;font-style:italic;}}")
    return "\n".join(parts)

# ─── CSS ──────────────────────────────────────────────────────────────────────

CSS = r"""
:root {
  /* Dark theme — from window-shared.css .darkTheme block */
  --bg-000: hsl(60,2.1%,18.4%);
  --bg-100: hsl(60,2.7%,14.5%);
  --bg-200: hsl(30,3.3%,11.8%);   /* user bubble */
  --bg-300: hsl(60,2.6%,7.6%);    /* code blocks */
  --text-000: hsl(48,33.3%,97.1%);
  --text-200: hsl(50,9%,73.7%);
  --text-300: hsl(50,9%,73.7%);
  --text-400: hsl(48,4.8%,59.2%);
  --text-500: hsl(48,4.8%,59.2%);
  --border: rgba(108,106,96,0.25);
  --danger-000: hsl(0,98.4%,75.1%);
  --success-100: hsl(97,75%,32.9%);
  --font-ui:   'Anthropic Sans Romans Variable',system-ui,-apple-system,sans-serif;
  --font-mono: 'SFMono-Regular','SF Mono','Cascadia Code',Menlo,Consolas,'Liberation Mono',monospace;
  --app-bg: #262624;
}
*,*::before,*::after{box-sizing:border-box;margin:0;padding:0;}
html,body{background:var(--app-bg);color:var(--text-000);font-family:var(--font-ui);
  font-size:14px;line-height:1.5;-webkit-font-smoothing:antialiased;}

/* ── Page ── */
.page{min-height:100vh;background:var(--app-bg);padding:24px 0 80px;}
.chat-title{font-family:var(--font-ui);font-size:13px;color:var(--text-400);
  text-align:center;padding:8px 24px 24px;letter-spacing:.01em;}
.convo{max-width:750px;margin:0 auto;padding:0 24px;display:flex;flex-direction:column;}

/* ── Human turn (exact HumanMessage CSS from source) ──
   outer: "flex flex-col items-end gap-2 ml-auto max-w-[85%] w-fit"
   row:   "group/message flex items-start gap-1 max-w-full min-w-0"
   bubble:"relative bg-bg-200 rounded-lg px-3 py-2 font-base break-words
           min-w-0 overflow-hidden text-text-000"                               */
.human-turn{display:flex;flex-direction:column;align-items:flex-end;
  gap:8px;margin-left:auto;max-width:85%;width:fit-content;padding:12px 0 16px;}
.human-row{display:flex;align-items:flex-start;gap:4px;max-width:100%;min-width:0;}
.human-bubble{background:var(--bg-200);border-radius:8px;padding:8px 12px;
  font-family:var(--font-ui);word-break:break-words;min-width:0;overflow:hidden;
  color:var(--text-000);font-size:14px;line-height:1.6;}
.human-image{max-width:400px;max-height:300px;border-radius:8px;
  border:1px solid var(--border);margin-bottom:8px;display:block;}

/* ── Assistant turn (AssistantTurn: "flex flex-col gap-4") ── */
.asst-turn{display:flex;flex-direction:column;gap:16px;padding:12px 0 16px;}

/* ── Markdown (q.o renderer — all text font-mono per source) ──
   p:     "mb-2 font-mono"
   h1-h6: "font-semibold mb-1 font-mono"
   ul:    "list-disc list-outside mb-2 space-y-1 font-mono ml-6"
   ol:    "list-decimal list-outside mb-2 space-y-1 font-mono ml-6"
   code:  "bg-bg-100/50 border-0.5 border-border-300 text-danger-000
           rounded-[0.4rem] px-1 py-px font-mono text-[13px]"                  */
.md p{margin-bottom:8px;font-family:var(--font-mono);font-size:14px;line-height:1.6;}
.md p:last-child{margin-bottom:0;}
.md h1,.md h2,.md h3,.md h4,.md h5,.md h6{font-weight:600;margin-bottom:4px;
  font-family:var(--font-mono);font-size:14px;}
.md ul{list-style-type:disc;list-style-position:outside;margin-bottom:8px;
  padding-left:24px;display:flex;flex-direction:column;gap:4px;
  font-family:var(--font-mono);font-size:14px;}
.md ol{list-style-type:decimal;list-style-position:outside;margin-bottom:8px;
  padding-left:24px;display:flex;flex-direction:column;gap:4px;
  font-family:var(--font-mono);font-size:14px;}
.md li{font-family:var(--font-mono);font-size:14px;line-height:1.6;}
.md blockquote{border-left:4px solid var(--border);padding-left:16px;
  font-style:italic;margin-bottom:8px;}
.md strong{font-weight:600;}
.md em{font-style:italic;}
.md a{color:var(--text-300);font-family:var(--font-mono);}
.md code{background:rgba(38,38,36,.5);border:.5px solid var(--border);
  color:var(--danger-000);border-radius:6px;padding:1px 4px;
  font-family:var(--font-mono);font-size:13px;}
.md pre{background:var(--bg-300);border-radius:8px;padding:16px;overflow-x:auto;
  margin-bottom:8px;border:1px solid var(--border);}
.md pre code{background:none;border:none;color:var(--text-000);border-radius:0;padding:0;}
.md .tw{overflow-x:auto;margin-bottom:8px;border-radius:4px;border:1px solid var(--border);}
.md table{min-width:100%;border-collapse:collapse;font-size:14px;font-family:var(--font-mono);}
.md thead{background:var(--bg-200);border-bottom:1px solid var(--border);}
.md tr{border-bottom:1px solid var(--border);}
.md tr:last-child{border-bottom:none;}
.md th{padding:8px 12px;text-align:left;font-weight:600;color:var(--text-200);
  border-right:1px solid var(--border);}
.md th:last-child,.md td:last-child{border-right:none;}
.md td{padding:8px 12px;color:var(--text-300);border-right:1px solid var(--border);}
/* Human bubble: markdown uses font-mono for prose */
.human-bubble .md p,.human-bubble .md li{font-family:var(--font-mono);}

/* ── Collapsed tool group (CollapsedToolGroup / ToolSegmentTimeline) ──
   toggle: "flex items-center gap-2 py-1 text-left transition-colors
            hover:text-text-300 cursor-pointer text-text-500"
   caret:  "inline-flex transition-transform duration-200" (rotate90 when open)
   items:  contentClassName="pl-3 ml-1.5 gap-1 mb-1"                           */
.tg{display:flex;flex-direction:column;}
.tg-btn{display:flex;align-items:center;gap:8px;padding:4px 0;cursor:pointer;
  color:var(--text-500);font-size:13px;font-family:var(--font-ui);font-weight:400;
  background:none;border:none;text-align:left;transition:color .15s;user-select:none;}
.tg-btn:hover{color:var(--text-300);}
.tg-caret{display:inline-flex;transition:transform .2s;flex-shrink:0;}
.tg-caret.open{transform:rotate(90deg);}
.tg-items{padding-left:12px;margin-left:6px;margin-bottom:4px;
  display:none;flex-direction:column;gap:4px;border-left:1px solid var(--border);}
.tg-items.open{display:flex;}

/* ── Individual tool row (both inside groups and standalone single tools) ──
   outer:   "relative flex items-start py-1"
   content: "flex-1 min-w-0 pl-[6px]"
   ea (timeline vertical):   "absolute left-[-12px] top-0 w-px bg-border-300"
   ea (timeline horizontal): "w-[6px] h-px bg-border-300 mt-[9px] shrink-0 -ml-3"
   eo (name): "text-text-300 font-bold shrink-0"
   eo (input):"text-text-500"
   output:   "mt-1 font-mono text-[13px] min-w-0 overflow-x-auto"
   └ prefix: "text-text-500 shrink-0 text-xs select-none"                       */
.tr{position:relative;display:flex;align-items:flex-start;padding:4px 0;}
.tr-vline{position:absolute;left:-12px;top:0;width:1px;background:var(--border);bottom:-4px;}
.tr-vline.last{bottom:auto;height:13px;}
.tr-hline{width:6px;height:1px;background:var(--border);margin-top:9px;flex-shrink:0;margin-left:-12px;}
.tr-body{flex:1;min-width:0;padding-left:6px;}
.tr-hdr{display:flex;align-items:flex-start;gap:6px;min-width:0;font-size:13px;line-height:1.4;}
.tr-name{color:var(--text-300);font-weight:700;flex-shrink:0;font-family:var(--font-ui);font-size:13px;}
.tr-input{color:var(--text-500);font-family:var(--font-mono);font-size:13px;
  min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
.tr-out{display:flex;align-items:flex-start;gap:8px;margin-top:4px;}
.tr-out-pfx{color:var(--text-500);flex-shrink:0;font-size:12px;
  user-select:none;line-height:1.6;font-family:var(--font-mono);}
.tr-out-txt{word-break:break-words;flex:1;font-family:var(--font-mono);
  font-size:13px;color:var(--text-400);white-space:pre-wrap;max-height:180px;overflow-y:auto;}
.tr-out-txt.err{color:var(--danger-000);}

/* Standalone single-tool wrapper (Write/Edit/MCP — no collapse button) */
.ts{display:flex;flex-direction:column;padding-left:0;}

/* ── Scrollbar, watermark ── */
::-webkit-scrollbar{width:6px;height:6px;}
::-webkit-scrollbar-track{background:transparent;}
::-webkit-scrollbar-thumb{background:var(--border);border-radius:3px;}
.wm{font-family:var(--font-ui);font-size:11px;color:var(--text-500);
  text-align:center;padding-top:40px;opacity:.6;}
"""

CARET = ('<svg width="12" height="12" viewBox="0 0 12 12" fill="none" '
         'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" '
         'stroke-linejoin="round" xmlns="http://www.w3.org/2000/svg">'
         '<polyline points="4,2 8,6 4,10"/></svg>')

# ─── Tool config ──────────────────────────────────────────────────────────────

# Tools that are GROUPED (from `eT` in source): same category → merged
GROUPED = {
    'Bash':      'bash',
    'Read':      'read',
    'Grep':      'grep',
    'Glob':      'glob',
    'WebSearch': 'search',
    'WebFetch':  'fetch',
}

def _display_name(name):
    if name.startswith('mcp__'):
        parts = name.split('__')
        if len(parts) >= 3:
            srv  = parts[1].replace('-','_').replace('_',' ').title()
            tool = '__'.join(parts[2:]).replace('_',' ').title()
            return f"{srv}: {tool}"
    names = {
        'Bash':'Bash','Read':'Read','Write':'Write','Edit':'Edit',
        'MultiEdit':'MultiEdit','Grep':'Grep','Glob':'Glob',
        'WebSearch':'WebSearch','WebFetch':'WebFetch',
        'Task':'Task','Agent':'Agent','Skill':'Skill',
        'ToolSearch':'ToolSearch',
    }
    return names.get(name, name)

def _primary_input(inp, name):
    if not inp:
        return ''
    for k in ('command','pattern','file_path','url','query','path','description'):
        if k in inp:
            v = str(inp[k])
            return v[:80] + ('…' if len(v) > 80 else '')
    for v in inp.values():
        if isinstance(v, str):
            return v[:80]
    return ''

def _group_label(tool_name, count):
    n = count
    if tool_name == 'Bash':      return f"Ran {n} command{'s' if n!=1 else ''}"
    if tool_name == 'Read':      return f"Read {n} file{'s' if n!=1 else ''}"
    if tool_name == 'Grep':      return f"Searched {n} pattern{'s' if n!=1 else ''}"
    if tool_name == 'Glob':      return f"Found {n} pattern{'s' if n!=1 else ''}"
    if tool_name == 'WebSearch': return f"Searched {n} quer{'ies' if n!=1 else 'y'}"
    if tool_name == 'WebFetch':  return f"Fetched {n} URL{'s' if n!=1 else ''}"
    if tool_name in ('Task','Agent','Skill'): return f"Ran {n} agent{'s' if n!=1 else ''}"
    return f"Used {n} tool{'s' if n!=1 else ''}"

# ─── Markdown → HTML ─────────────────────────────────────────────────────────

def md(text):
    """Minimal Markdown → HTML.  All prose uses font-mono via CSS."""
    if not text:
        return ''
    E = html_mod.escape

    def inline(s):
        r, i = '', 0
        while i < len(s):
            c = s[i]
            if c == '`':
                j = s.find('`', i+1)
                if j == -1: r += E(c); i += 1; continue
                r += f'<code>{E(s[i+1:j])}</code>'; i = j+1
            elif s[i:i+2] == '**':
                j = s.find('**', i+2)
                if j == -1: r += E(c); i += 1; continue
                r += f'<strong>{inline(s[i+2:j])}</strong>'; i = j+2
            elif c == '*' and (i==0 or s[i-1]!='*') and i+1<len(s) and s[i+1]!='*':
                j = s.find('*', i+1)
                if j==-1 or s[j-1]=='*': r += E(c); i += 1; continue
                r += f'<em>{inline(s[i+1:j])}</em>'; i = j+1
            elif s[i:i+2] == '__':
                j = s.find('__', i+2)
                if j==-1: r += E(c); i += 1; continue
                r += f'<strong>{inline(s[i+2:j])}</strong>'; i = j+2
            elif c == '[':
                k = s.find('](', i)
                if k != -1:
                    l = s.find(')', k)
                    if l != -1:
                        r += f'<a href="{E(s[k+2:l])}">{inline(s[i+1:k])}</a>'
                        i = l+1; continue
                r += E(c); i += 1
            else:
                r += E(c); i += 1
        return r

    lines = text.split('\n'); out = []; i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith('```'):
            lang = E(line[3:].strip()); code = []; i += 1
            while i < len(lines) and not lines[i].startswith('```'):
                code.append(E(lines[i])); i += 1
            lc = f' class="language-{lang}"' if lang else ''
            out.append(f'<pre><code{lc}>' + '\n'.join(code) + '</code></pre>'); i += 1; continue
        hm = re.match(r'^(#{1,6})\s+(.*)', line)
        if hm:
            lv = len(hm.group(1))
            out.append(f'<h{lv}>{inline(hm.group(2))}</h{lv}>'); i += 1; continue
        if line.startswith('> '):
            blines = []
            while i < len(lines) and lines[i].startswith('> '):
                blines.append(lines[i][2:]); i += 1
            out.append(f'<blockquote>{md(chr(10).join(blines))}</blockquote>'); continue
        if re.match(r'^\s*[-*+]\s+', line):
            items = []
            while i < len(lines) and re.match(r'^\s*[-*+]\s+', lines[i]):
                m2 = re.match(r'^\s*[-*+]\s+(.*)', lines[i])
                items.append(f'<li>{inline(m2.group(1))}</li>'); i += 1
            out.append('<ul>' + ''.join(items) + '</ul>'); continue
        if re.match(r'^\d+\.\s+', line):
            items = []
            while i < len(lines) and re.match(r'^\d+\.\s+', lines[i]):
                m2 = re.match(r'^\d+\.\s+(.*)', lines[i])
                items.append(f'<li>{inline(m2.group(1))}</li>'); i += 1
            out.append('<ol>' + ''.join(items) + '</ol>'); continue
        if '|' in line and i+1 < len(lines) and re.match(r'\|?\s*[-:]+[-| :]*', lines[i+1]):
            hdrs = [c.strip() for c in line.strip('|').split('|')]; i += 2
            ths = ''.join(f'<th>{inline(c)}</th>' for c in hdrs); tbody = []
            while i < len(lines) and '|' in lines[i] and lines[i].strip():
                cells = [c.strip() for c in lines[i].strip('|').split('|')]
                tbody.append('<tr>'+''.join(f'<td>{inline(c)}</td>' for c in cells)+'</tr>'); i += 1
            out.append(f'<div class="tw"><table><thead><tr>{ths}</tr></thead>'
                       f'<tbody>{"".join(tbody)}</tbody></table></div>'); continue
        if not line.strip(): out.append(''); i += 1; continue
        plines = []
        while i < len(lines):
            l = lines[i]
            if (not l.strip() or l.startswith('```') or l.startswith('#')
                    or l.startswith('> ') or re.match(r'^\s*[-*+]\s+', l)
                    or re.match(r'^\d+\.\s+', l)): break
            plines.append(inline(l)); i += 1
        if plines:
            out.append(f'<p>{"<br>".join(plines)}</p>')
    return '\n'.join(x for x in out if x is not None)

# ─── HTML Render helpers ──────────────────────────────────────────────────────

_gid = [0]

def _out_html(out_str, is_err):
    if not out_str: return ''
    lines = out_str.split('\n')
    if len(lines) > 25:
        out_str = '\n'.join(lines[:25]) + f'\n… ({len(lines)-25} more lines)'
    cls = 'tr-out-txt err' if is_err else 'tr-out-txt'
    return (f'<div class="tr-out">'
            f'<span class="tr-out-pfx">└</span>'
            f'<div class="{cls}">{html_mod.escape(out_str)}</div></div>')

def _tool_row(tool, is_last, rmap):
    """Render one tool row (ea + eo + output)."""
    nm  = _display_name(tool['name'])
    inp = _primary_input(tool.get('input', {}), tool['name'])
    tid = tool.get('id', '')

    res = rmap.get(tid, {})
    out_str, is_err = '', False
    if res:
        c = res.get('content', '')
        if isinstance(c, list):
            out_str = '\n'.join(x.get('text','') for x in c
                                if isinstance(x, dict) and x.get('type')=='text')
        elif isinstance(c, str):
            out_str = c
        if res.get('is_error'):
            is_err = True

    vline_cls = 'tr-vline last' if is_last else 'tr-vline'
    return (f'<div class="tr">'
            f'<div class="{vline_cls}"></div>'
            f'<div class="tr-hline"></div>'
            f'<div class="tr-body">'
            f'<div class="tr-hdr">'
            f'<span class="tr-name">{html_mod.escape(nm)}</span>'
            f'<span class="tr-input">{html_mod.escape(inp)}</span>'
            f'</div>{_out_html(out_str, is_err)}</div></div>')

def _tool_group(seg, rmap):
    """Collapsed group: Ran N commands ›"""
    _gid[0] += 1; gid = f'g{_gid[0]}'
    lbl = _group_label(seg['name'], len(seg['tools']))
    rows = ''.join(_tool_row(t, i==len(seg['tools'])-1, rmap)
                   for i, t in enumerate(seg['tools']))
    return (f'<div class="tg">'
            f'<button class="tg-btn" onclick="tg(\'{gid}\')">'
            f'<span class="tg-caret" id="{gid}c">{CARET}</span>'
            f'<span>{html_mod.escape(lbl)}</span>'
            f'</button>'
            f'<div class="tg-items" id="{gid}i">{rows}</div>'
            f'</div>')

def _tool_single(seg, rmap):
    """Standalone non-collapsed tool (Write, Edit, MCP tools, ToolSearch)."""
    tool = {'name': seg['name'], 'id': seg['id'], 'input': seg['input']}
    return (f'<div class="ts">{_tool_row(tool, True, rmap)}</div>')

def _r_human(text, images):
    img_html = ''.join(
        f'<img class="human-image" src="data:{img["media_type"]};base64,{img["data"]}" '
        f'alt="Attached image">'
        for img in images
    )
    return (f'<div class="human-turn"><div class="human-row">'
            f'<div class="human-bubble">'
            f'{img_html}'
            f'<div class="md">{md(text)}</div>'
            f'</div></div></div>')

def _r_assistant(segments, rmap):
    parts = []
    for seg in segments:
        if seg['type'] == 'text':
            parts.append(f'<div class="md">{md(seg["text"])}</div>')
        elif seg['type'] == 'tool_group':
            parts.append(_tool_group(seg, rmap))
        elif seg['type'] == 'tool_single':
            parts.append(_tool_single(seg, rmap))
    return (f'<div class="asst-turn">{"".join(parts)}</div>' if parts else '')

# ─── JSONL Parser ─────────────────────────────────────────────────────────────

GROUPED_CATS = {
    'Bash':'bash', 'Read':'read', 'Grep':'grep',
    'Glob':'glob', 'WebSearch':'search', 'WebFetch':'fetch',
}

SKIP_TEXTS = frozenset([
    '[Request interrupted by user for tool use]',
    '[Request interrupted by user]',
])

def _is_continuation_summary(text):
    """System-injected context summary; do not show as user bubble."""
    return (text.strip().startswith('This session is being continued from a previous')
            or len(text) > 8000)

def _extract_user_content(content):
    """Returns (texts, images, has_tool_result) from a user-role content list."""
    texts, images, has_tool_result = [], [], False
    for item in content:
        if not isinstance(item, dict): continue
        t = item.get('type', '')
        if t == 'text':
            txt = item.get('text', '').strip()
            if txt and txt not in SKIP_TEXTS:
                texts.append(txt)
        elif t == 'image':
            src = item.get('source', {})
            if src.get('type') == 'base64':
                images.append({'media_type': src.get('media_type','image/png'),
                               'data': src.get('data','')})
        elif t == 'tool_result':
            has_tool_result = True
    return texts, images, has_tool_result

def _group_asst_items(raw_items):
    """
    Given a list of ('tool_use', name, id, inp) and ('asst_text', text) items,
    build display segments: tool_group / tool_single / text.
    Grouping: consecutive same-category tools → one group; text/different type → flush.
    """
    segments = []
    cur_group = [None]

    def flush():
        if cur_group[0]:
            segments.append(cur_group[0])
            cur_group[0] = None

    for item in raw_items:
        if item[0] == 'tool_use':
            _, name, tid, inp = item
            cat = GROUPED_CATS.get(name)
            if cat is not None:
                if cur_group[0] and cur_group[0].get('category') == cat:
                    cur_group[0]['tools'].append({'name': name, 'id': tid, 'input': inp})
                else:
                    flush()
                    cur_group[0] = {'type':'tool_group','category':cat,'name':name,
                                    'tools':[{'name':name,'id':tid,'input':inp}]}
            else:
                flush()
                segments.append({'type':'tool_single','name':name,'id':tid,'input':inp})
        elif item[0] == 'asst_text':
            flush()
            segments.append({'type':'text','text':item[1]})

    flush()
    return segments

def parse_session(path):
    with open(path, encoding='utf-8') as f:
        records = [json.loads(l) for l in f if l.strip()]

    title = ''
    rmap  = {}  # tool_use_id → result item

    display = []  # tuples: ('user_text', text, images) | ('asst_text', text) | ('tool_use', nm, id, inp)

    for r in records:
        rtype = r.get('type', '')
        if rtype == 'ai-title':
            t = r.get('title','')
            if t and not title: title = t
            continue
        if rtype not in ('user','assistant'):
            continue

        msg  = r.get('message', {})
        role = msg.get('role', '')
        cont = msg.get('content', '')

        if role == 'user':
            if isinstance(cont, str):
                txt = cont.strip()
                if txt and txt not in SKIP_TEXTS and not _is_continuation_summary(txt):
                    display.append(('user_text', txt, []))
            elif isinstance(cont, list):
                texts, images, has_tr = _extract_user_content(cont)
                for item in cont:
                    if isinstance(item, dict) and item.get('type') == 'tool_result':
                        rmap[item.get('tool_use_id','')] = item
                if not has_tr and texts:
                    combined = '\n\n'.join(texts)
                    if not _is_continuation_summary(combined):
                        display.append(('user_text', combined, images))
                elif texts and not all(t in SKIP_TEXTS for t in texts):
                    combined = '\n\n'.join(t for t in texts if t not in SKIP_TEXTS)
                    if combined and not _is_continuation_summary(combined):
                        display.append(('user_text', combined, images))

        elif role == 'assistant':
            if isinstance(cont, list):
                for item in cont:
                    if not isinstance(item, dict): continue
                    t = item.get('type','')
                    if t == 'thinking':
                        continue
                    elif t == 'text':
                        txt = item.get('text','').strip()
                        if txt: display.append(('asst_text', txt))
                    elif t == 'tool_use':
                        display.append(('tool_use', item.get('name',''),
                                        item.get('id',''), item.get('input',{})))

    # Deduplicate interrupted user messages
    user_indices = [i for i, d in enumerate(display) if d[0] == 'user_text']
    skip = set()
    for a, b in zip(user_indices, user_indices[1:]):
        ta, tb = display[a][1], display[b][1]
        if ta == tb or tb.startswith(ta):
            skip.add(a)
    display = [d for i, d in enumerate(display) if i not in skip]

    # Group into turns
    turns = []
    asst_buf = []

    def flush_asst():
        if asst_buf:
            segs = _group_asst_items(asst_buf)
            if segs:
                turns.append({'role':'assistant','segments':segs})
        asst_buf.clear()

    for d in display:
        if d[0] == 'user_text':
            flush_asst()
            turns.append({'role':'user','text':d[1],'images':d[2]})
        elif d[0] in ('asst_text','tool_use'):
            asst_buf.append(d)
    flush_asst()

    if not title:
        for t in turns:
            if t['role'] == 'user':
                title = t['text'][:60]
                break

    return title, turns, rmap

# ─── Auto-detect JSONL from CWD ───────────────────────────────────────────────

def find_current_session_jsonl(cwd=None):
    """
    Derives the Claude Code project directory from a working directory path
    using the same convention Claude Code uses:
      /some/path → project key: -some-path → ~/.claude/projects/-some-path/
    Returns the most-recently-modified .jsonl in that directory, or None.
    """
    if cwd is None:
        cwd = os.getcwd()
    cwd = os.path.abspath(cwd)
    # CWD → project key: strip leading slash, replace remaining / with -
    project_key = cwd.lstrip('/').replace('/', '-')
    project_dir = os.path.expanduser(f'~/.claude/projects/{project_key}')
    if not os.path.isdir(project_dir):
        return None
    jsonl_files = [os.path.join(project_dir, f)
                   for f in os.listdir(project_dir) if f.endswith('.jsonl')]
    if not jsonl_files:
        return None
    return max(jsonl_files, key=os.path.getmtime)

# ─── Final HTML ───────────────────────────────────────────────────────────────

JS = """
function tg(id){
  var items=document.getElementById(id+'i'),caret=document.getElementById(id+'c');
  if(!items)return;
  var open=items.classList.contains('open');
  items.classList.toggle('open',!open);
  caret.classList.toggle('open',!open);
}
"""

def build_html(title, turns, rmap):
    body = []
    for t in turns:
        if t['role'] == 'user':
            body.append(_r_human(t['text'], t.get('images',[])))
        elif t['role'] == 'assistant':
            h = _r_assistant(t['segments'], rmap)
            if h: body.append(h)

    safe_title = html_mod.escape(title or 'Claude Code Chat')
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>{safe_title}</title>
<style>
{_font_css()}
{CSS}
</style>
</head>
<body>
<div class="page">
  <div class="chat-title">{safe_title}</div>
  <div class="convo">
{"".join(body)}
  </div>
  <div class="wm">Exported from Claude Code</div>
</div>
<script>{JS}</script>
</body>
</html>"""

# ─── Entry point ─────────────────────────────────────────────────────────────

def main():
    if len(sys.argv) > 1:
        path = sys.argv[1]
    else:
        path = find_current_session_jsonl()
        if not path:
            print("ERROR: Could not auto-detect session JSONL. "
                  "Pass the path explicitly: python3 chat_to_html.py session.jsonl")
            sys.exit(1)
        print(f"Auto-detected: {path}")

    out_path = sys.argv[2] if len(sys.argv) > 2 else \
               f'/tmp/{os.path.splitext(os.path.basename(path))[0]}.html'

    print(f'Reading {path}')
    title, turns, rmap = parse_session(path)
    u = sum(1 for t in turns if t['role']=='user')
    a = sum(1 for t in turns if t['role']=='assistant')
    print(f'  Title : {title!r}')
    print(f'  Turns : {len(turns)} ({u} user, {a} assistant)')
    print(f'  Tool results: {len(rmap)}')

    html = build_html(title, turns, rmap)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f'Written: {out_path}  ({os.path.getsize(out_path)//1024} KB)')
    return out_path

if __name__ == '__main__':
    main()
