"""
docgen/html_exporter.py
-----------------------
Generates a standalone, interactive HTML document for the repository documentation suite
with built-in Mermaid diagram renderer and dark developer theme.

Public API:
-----------
generate_html_documentation(repo_name: str, sections: list, master_md: str, output_path: Path) -> Path
"""
from __future__ import annotations

import html
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)


_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{repo_name} — Comprehensive Project Documentation</title>
  <script src="https://cdn.jsdelivr.net/npm/mermaid/dist/mermaid.min.js"></script>
  <style>
    :root {{
      --bg-primary: #090d16;
      --bg-secondary: #0f172a;
      --bg-card: #1e293b;
      --text-main: #f8fafc;
      --text-muted: #94a3b8;
      --accent-blue: #38bdf8;
      --accent-purple: #c084fc;
      --border-color: #334155;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background-color: var(--bg-primary);
      color: var(--text-main);
      display: flex;
      height: 100vh;
      overflow: hidden;
    }}
    /* Sidebar */
    .sidebar {{
      width: 300px;
      background-color: var(--bg-secondary);
      border-right: 1px solid var(--border-color);
      display: flex;
      flex-direction: column;
      shrink: 0;
    }}
    .sidebar-header {{
      padding: 20px;
      border-bottom: 1px solid var(--border-color);
    }}
    .sidebar-header h1 {{
      font-size: 1.1rem;
      font-weight: 700;
      color: var(--accent-blue);
    }}
    .sidebar-header p {{
      font-size: 0.75rem;
      color: var(--text-muted);
      margin-top: 4px;
    }}
    .sidebar-nav {{
      flex: 1;
      overflow-y: auto;
      padding: 12px;
    }}
    .nav-item {{
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 10px 12px;
      border-radius: 8px;
      color: var(--text-muted);
      text-decoration: none;
      font-size: 0.85rem;
      margin-bottom: 4px;
      transition: all 0.2s;
    }}
    .nav-item:hover, .nav-item.active {{
      background-color: var(--bg-card);
      color: var(--text-main);
    }}
    .nav-num {{
      width: 22px;
      height: 22px;
      border-radius: 6px;
      background-color: var(--bg-primary);
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 0.75rem;
      font-weight: 600;
      color: var(--accent-purple);
    }}
    /* Main Content */
    .content-area {{
      flex: 1;
      overflow-y: auto;
      padding: 40px;
      scroll-behavior: smooth;
    }}
    .section-card {{
      background-color: var(--bg-secondary);
      border: 1px solid var(--border-color);
      border-radius: 16px;
      padding: 32px;
      margin-bottom: 40px;
      box-shadow: 0 10px 25px -5px rgba(0, 0, 0, 0.5);
    }}
    .section-title {{
      font-size: 1.5rem;
      font-weight: 700;
      color: var(--accent-blue);
      border-bottom: 1px solid var(--border-color);
      padding-bottom: 12px;
      margin-bottom: 20px;
    }}
    p {{
      line-height: 1.7;
      color: #cbd5e1;
      margin-bottom: 14px;
      font-size: 0.95rem;
    }}
    h2, h3 {{
      color: var(--text-main);
      margin-top: 24px;
      margin-bottom: 12px;
    }}
    ul, ol {{
      margin-left: 24px;
      margin-bottom: 16px;
      color: #cbd5e1;
    }}
    li {{ margin-bottom: 6px; }}
    pre {{
      background-color: var(--bg-primary);
      border: 1px solid var(--border-color);
      border-radius: 10px;
      padding: 16px;
      overflow-x: auto;
      font-family: "Fira Code", monospace, Courier;
      font-size: 0.85rem;
      margin: 16px 0;
      color: #e2e8f0;
    }}
    code {{
      background-color: var(--bg-card);
      padding: 2px 6px;
      border-radius: 4px;
      font-family: monospace;
      font-size: 0.85em;
      color: var(--accent-blue);
    }}
    .mermaid {{
      background-color: var(--bg-primary);
      border: 1px solid var(--border-color);
      border-radius: 12px;
      padding: 20px;
      display: flex;
      justify-content: center;
      margin: 20px 0;
    }}
  </style>
</head>
<body>
  <div class="sidebar">
    <div class="sidebar-header">
      <h1>📚 {repo_name} Docs</h1>
      <p>16-Section Comprehensive Documentation</p>
    </div>
    <nav class="sidebar-nav">
      {nav_items}
    </nav>
  </div>
  <div class="content-area">
    {sections_html}
  </div>
  <script>
    mermaid.initialize({{ startOnLoad: true, theme: 'dark' }});
  </script>
</body>
</html>
"""


def generate_html_documentation(repo_name: str, sections: list, master_md: str, output_path: Path) -> Path:
    """Builds a styled, self-contained HTML documentation file with rendered diagrams."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    nav_items = []
    sections_html = []

    for i, sec in enumerate(sections, 1):
        title = getattr(sec, "title", "") or (sec.get("title") if isinstance(sec, dict) else f"Section {i}")
        content = getattr(sec, "content", "") or (sec.get("content") if isinstance(sec, dict) else "")
        sec_id = f"section-{i}"

        nav_items.append(
            f'<a href="#{sec_id}" class="nav-item">'
            f'<span class="nav-num">{i}</span>'
            f'<span class="truncate">{html.escape(title)}</span>'
            f'</a>'
        )

        # Process markdown content to HTML
        sec_body_html = []
        in_code = False
        in_mermaid = False
        code_buf = []

        for line in content.splitlines():
            line_str = line.rstrip()
            if line_str.startswith("```mermaid"):
                in_mermaid = True
                code_buf = []
                continue
            elif line_str.startswith("```"):
                if in_mermaid:
                    mermaid_code = html.escape("\n".join(code_buf))
                    sec_body_html.append(f'<div class="mermaid">\n{mermaid_code}\n</div>')
                    in_mermaid = False
                elif in_code:
                    code_text = html.escape("\n".join(code_buf))
                    sec_body_html.append(f'<pre><code>{code_text}</code></pre>')
                    in_code = False
                else:
                    in_code = True
                    code_buf = []
                continue

            if in_mermaid or in_code:
                code_buf.append(line_str)
                continue

            if not line_str:
                continue

            if line_str.startswith("# "):
                continue
            elif line_str.startswith("## "):
                sec_body_html.append(f'<h2>{html.escape(line_str[3:])}</h2>')
            elif line_str.startswith("### "):
                sec_body_html.append(f'<h3>{html.escape(line_str[4:])}</h3>')
            elif line_str.startswith("- ") or line_str.startswith("* "):
                sec_body_html.append(f'<li>{html.escape(line_str[2:])}</li>')
            else:
                formatted = html.escape(line_str)
                formatted = re.sub(r'\*\*(.*?)\*\*', r'<strong>\1</strong>', formatted)
                formatted = re.sub(r'`(.*?)`', r'<code>\1</code>', formatted)
                sec_body_html.append(f'<p>{formatted}</p>')

        sections_html.append(
            f'<div id="{sec_id}" class="section-card">\n'
            f'  <div class="section-title">{i}. {html.escape(title)}</div>\n'
            f'  {"".join(sec_body_html)}\n'
            f'</div>'
        )

    final_html = _HTML_TEMPLATE.format(
        repo_name=html.escape(repo_name),
        nav_items="\n".join(nav_items),
        sections_html="\n".join(sections_html),
    )

    output_path.write_text(final_html, encoding="utf-8")
    logger.info("HTML generated successfully at %s", output_path)
    return output_path
