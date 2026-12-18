"""Screenshot every slide at 1080x1350 and build a LinkedIn-ready carousel PDF.

Also checks the text on every slide as rendered (text running off the slide, a paragraph whose last
line is a single word) and writes one contact sheet of all slides, so a review takes one image."""
import os
import pathlib

from .common import log

# Runs in the page for one slide: what a reader would notice before an agent looking at PNGs does.
CHECK_JS = """
slide => {
  const out = [], box = slide.getBoundingClientRect();
  for (const el of slide.querySelectorAll('.title, .line, .joke, .kicker, li, .label, .value')) {
    const r = el.getBoundingClientRect();
    const name = (el.className || el.tagName).toString().split(' ')[0];
    const text = el.textContent.trim();
    if (!text) continue;
    if (r.right > box.right + 1 || r.bottom > box.bottom + 1 || el.scrollWidth > el.clientWidth + 2)
      out.push(`${name} runs off the slide: "${text.slice(0, 60)}"`);
    // big display titles are meant to break into short lines; body text shouldn't end on one word.
    // A word broken at its hyphen is wrong anywhere.
    const body = ['line', 'joke'].includes(name);
    const tops = [];
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let w = 0;
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const re = /\\S+/g; let m;
      while ((m = re.exec(n.data))) {
        const rg = document.createRange(); rg.setStart(n, m.index); rg.setEnd(n, m.index + m[0].length);
        // a word broken at a hyphen (B-|sides) has a rect on each line it touches
        const rects = [...rg.getClientRects()];
        for (const rc of rects) tops.push([Math.round(rc.top), m[0], w]);
        if (new Set(rects.map(rc => Math.round(rc.top))).size > 1) {
          // where it broke: the first character on a lower row. Flag it only at a hyphen; a long
          // link broken without one has nowhere better to go
          const top0 = Math.round(rects[0].top);
          for (let i = 1; i < m[0].length; i++) {
            const cr = document.createRange(); cr.setStart(n, m.index + i); cr.setEnd(n, m.index + i + 1);
            const cb = cr.getBoundingClientRect();
            if (cb.height && Math.round(cb.top) > top0) {
              if (/[-\u2010]/.test(m[0][i - 1]))
                out.push(`${name} breaks a word at its hyphen: "${m[0].slice(0, i)}|${m[0].slice(i)}"`);
              break;
            }
          }
        }
        w++;
      }
    }
    if (!body) continue;
    const lines = [...new Set(tops.map(t => t[0]))];
    const last = tops.filter(t => t[0] === lines[lines.length - 1]);
    // one word alone on the last row, and not the tail of a word broken across rows (a long link)
    const lone = last.length === 1 && tops.filter(t => t[2] === last[0][2]).length === 1;
    if (lines.length > 1 && lone) {
      // show the rows as rendered, so the fix can be judged without another export
      const rows = lines.map(top => tops.filter(t => t[0] === top).map(t => t[1]).join(' '));
      out.push(`${name} ends on a lone word ("${last[0][1]}"), rendered as: ${rows.map(r => `[${r}]`).join(' ')}`);
    }
  }
  return out;
}
"""

SHEET = """<!doctype html><meta charset="utf-8"><style>
body{margin:0;background:#111;display:grid;grid-template-columns:repeat(4,270px);gap:8px;padding:8px;width:1112px}
figure{margin:0;color:#ccc;font:14px system-ui}img{width:270px;height:337px;display:block}</style>
"""


def build(cfg, check_only=False):
    """check_only: run the text check and print it, without writing PNGs, the PDF or the contact sheet."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("Export needs Playwright (the site in site/index.html works without it). Ask the user, then: "
                         "python -m pip install playwright==1.66.0 && python -m playwright install chromium")
    site = os.path.join(cfg["_workdir"], "site", "index.html")
    if not os.path.exists(site):
        raise SystemExit("No site yet. Run `wrapped.py render` first.")
    out = os.path.join(cfg["_workdir"], "carousel")
    review = os.path.join(cfg["_workdir"], "review")
    os.makedirs(out, exist_ok=True)
    os.makedirs(review, exist_ok=True)
    url = pathlib.Path(site).resolve().as_uri() + "?export"
    problems, pngs = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
        page.goto(url, wait_until="networkidle")
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(300)
        slides = page.query_selector_all(".slide")
        if not check_only:
            for old in pathlib.Path(out).glob("*.png"):
                old.unlink()  # a slide skipped since the last export shouldn't linger in the carousel
        for i, el in enumerate(slides, 1):
            sid = (el.get_attribute("id") or f"slide-{i}").replace("slide-", "")
            if not check_only:
                png = os.path.join(out, f"{i:02d}-{sid}.png")
                el.screenshot(path=png)
                pngs.append(png)
            problems += [f"{i:02d}-{sid}: {msg}".replace("\u2060", "").replace("\u200b", "")  # invisible in a report
                         for msg in el.evaluate(CHECK_JS)]
        if check_only:
            browser.close()
            _report(problems, "then check again (`render --check`)")
            return site
        pdf = os.path.join(out, "dev-wrapped-carousel.pdf")
        page.pdf(path=pdf, width="1080px", height="1350px", print_background=True,
                 margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})

        sheet_html = os.path.join(review, "contact-sheet.html")
        with open(sheet_html, "w", encoding="utf-8") as f:
            f.write(SHEET + "".join(
                f'<figure><img src="{pathlib.Path(png).resolve().as_uri()}">{os.path.basename(png)}</figure>'
                for png in pngs))
        page.set_viewport_size({"width": 1128, "height": 800})
        page.goto(pathlib.Path(sheet_html).resolve().as_uri(), wait_until="load")
        sheet = os.path.join(review, "contact-sheet.png")
        page.screenshot(path=sheet, full_page=True)
        browser.close()
    log(f"wrote {len(slides)} PNGs, {pdf}, and {sheet} (all slides on one image, for review)")
    _report(problems, "then export again")
    return out


def _report(problems, then):
    if problems:
        print(f"Text to fix (wrap.md), {then}:")
        print("\n".join(f"- {m}" for m in problems))
        print("To keep the last two words together, join them with &nbsp; in wrap.md (\\u00a0 in a v0.1 copy.json).")
        print("To keep a hyphenated word on one row, put &wj; right after its hyphen (dev-&wj;wrapped); "
              "to let a long link break, put &wbr; where it may (github.com/&wbr;you).")
    else:
        print("No text runs off a slide, and no paragraph ends on a lone word.")
