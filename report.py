"""One-page faculty summary as a PDF (fpdf2, no browser or image libraries needed).

The page holds only what the faculty dashboard already shows: key numbers, the summary text
(the AI draft only if it passed the number check, otherwise the rule-based text), topic mastery
and the students flagged for review with their reasons. Everything fits on one A4 page; long
lists are cut with a note to see the app.
"""
from __future__ import annotations
import re
from datetime import date

from fpdf import FPDF

import analytics as A

ACC = (255, 74, 28)
INK = (20, 17, 16)
MUTED = (120, 112, 108)
LIGHT = (246, 243, 240)
PAGE_BOTTOM = 280  # mm; A4 is 297 mm tall, keep room for the footer

_REPLACE = {"–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "...", "→": "->", "≥": ">=",
            "≤": "<=", "✅": "", "⚑": "", "•": "-"}


def clean(text: str) -> str:
    """Fit text to the PDF core fonts (Latin-1) and drop Markdown emphasis."""
    text = re.sub(r"\*\*(.+?)\*\*|\*(.+?)\*", lambda m: m.group(1) or m.group(2), str(text))
    for a, b in _REPLACE.items():
        text = text.replace(a, b)
    return text.encode("latin-1", "replace").decode("latin-1")


class _PDF(FPDF):
    footer_text = ""

    def footer(self):
        self.set_y(-14)
        self.set_font("Helvetica", "", 7)
        self.set_text_color(*MUTED)
        self.multi_cell(0, 3.5, clean(self.footer_text), align="L")


def faculty_pdf(res: A.Result, summary_text: str, summary_source: str, is_test: bool) -> bytes:
    C = res.course
    T = C.topic_by_id
    pdf = _PDF(format="A4")
    pdf.footer_text = ("Course Insight prototype. Numbers are computed by rules in analytics.py; AI text is shown only if "
                       "every number in it appears in the data. Flags are suggestions for faculty review: nothing is sent "
                       "to students and nothing touches grades.")
    pdf.set_auto_page_break(False)
    pdf.set_margins(15, 14, 15)
    pdf.add_page()
    w = pdf.w - 30

    # Title
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(*INK)
    pdf.cell(w, 8, "Faculty summary", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*MUTED)
    meta = f"{C.info['name']} ({C.code}) · {C.info['programme']} · {C.info['as_of']} · {len(res.students)} students · " \
           f"generated {date.today():%d %b %Y}"
    pdf.multi_cell(w, 4.5, clean(meta), new_x="LMARGIN", new_y="NEXT")
    if is_test:
        pdf.set_text_color(*ACC)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.cell(w, 5, "Generated test data: made-up students, no real records.", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    # Key numbers
    weakest = A.weakest_topics(res)
    tiles = [(f"{q} average", f"{v}%") for q, v in list(res.quiz_avg.items())[:2]]
    if weakest:
        w1 = weakest[0]
        tiles.append(("Weakest topic", f"{T[w1]['short']} {res.class_avg[w1]}%"))
    tiles.append(("May need support", f"{len(res.flagged)} of {len(res.students)}"))
    tw, gap, y = (w - 3 * 3) / 4, 3, pdf.get_y()
    for i, (label, value) in enumerate(tiles[:4]):
        x = 15 + i * (tw + gap)
        pdf.set_fill_color(*LIGHT)
        pdf.rect(x, y, tw, 16, style="F")
        pdf.set_xy(x + 3, y + 2)
        pdf.set_font("Helvetica", "", 7.5)
        pdf.set_text_color(*MUTED)
        pdf.cell(tw - 6, 4, clean(label))
        pdf.set_xy(x + 3, y + 7)
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(*INK)
        pdf.cell(tw - 6, 7, clean(value))
    pdf.set_xy(15, y + 20)

    def heading(text):
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_text_color(*INK)
        pdf.cell(w, 6, clean(text), new_x="LMARGIN", new_y="NEXT")

    # Summary
    heading("Summary")
    pdf.set_font("Helvetica", "I", 7.5)
    pdf.set_text_color(*MUTED)
    pdf.cell(w, 4, clean(summary_source), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*INK)
    pdf.multi_cell(w, 4.6, clean(summary_text), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # Topic mastery table with bars
    heading("Topic mastery across the class")
    cols = [("Topic", 58), ("Sessions", 22), ("Class average", 44), ("Below 50%", 16), ("Based on", w - 140)]
    pdf.set_font("Helvetica", "B", 7.5)
    pdf.set_text_color(*MUTED)
    for name, cw in cols:
        pdf.cell(cw, 5, name)
    pdf.ln(5)
    pdf.set_font("Helvetica", "", 8)
    for tid, avg in res.class_avg.items():
        t = T[tid]
        y = pdf.get_y()
        pdf.set_text_color(*INK)
        pdf.cell(cols[0][1], 5.5, clean(t["name"])[:40])
        pdf.cell(cols[1][1], 5.5, clean(t["sessions"]))
        bar_x, bar_w = pdf.get_x(), cols[2][1] - 12
        pdf.set_fill_color(*(ACC if tid in weakest else INK))
        pdf.rect(bar_x, y + 1.3, bar_w * min(avg, 100) / 100, 3, style="F")
        pdf.set_x(bar_x + bar_w + 1)
        pdf.cell(11, 5.5, f"{avg}%")
        pdf.cell(cols[3][1], 5.5, str(res.below_50[tid]))
        pdf.set_text_color(*MUTED)
        pdf.cell(cols[4][1], 5.5, clean(res.evidence[tid]), new_x="LMARGIN", new_y="NEXT")
    if len(res.untagged):
        pdf.set_font("Helvetica", "I", 7.5)
        pdf.set_text_color(*MUTED)
        pdf.cell(w, 4.5, f"{len(res.untagged)} quiz questions have no topic tag and are left out of topic mastery.",
                 new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # Students who may need support
    heading(f"Students who may need support ({len(res.flagged)})")
    pdf.set_font("Helvetica", "I", 7.5)
    pdf.set_text_color(*MUTED)
    pdf.cell(w, 4, "Suggestions for your review, with the reasons. Lowest overall first.", new_x="LMARGIN", new_y="NEXT")
    rows = list(res.flagged.itertuples())
    for i, s in enumerate(rows):
        line = f"{s.name} ({s.team}, overall {s.overall}%): " + "; ".join(s.reasons)
        lines_needed = max(1, len(clean(line)) // 120 + 1)
        if pdf.get_y() + 4.3 * lines_needed > PAGE_BOTTOM - 6:
            pdf.set_font("Helvetica", "I", 8)
            pdf.set_text_color(*MUTED)
            pdf.cell(w, 4.5, f"... and {len(rows) - i} more. See the faculty dashboard for the full list.",
                     new_x="LMARGIN", new_y="NEXT")
            break
        pdf.set_font("Helvetica", "", 8)
        pdf.set_text_color(*INK)
        pdf.multi_cell(w, 4.3, clean(line), new_x="LMARGIN", new_y="NEXT")
    if not rows:
        pdf.set_font("Helvetica", "", 8.5)
        pdf.cell(w, 5, "No student is flagged under the current rules.", new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())
