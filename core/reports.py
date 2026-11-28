import math
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, Rect, String, Wedge
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    PageTemplate,
    Image,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


BLUE = colors.HexColor("#1a73e8")
INK = colors.HexColor("#202124")
MUTED = colors.HexColor("#5f6368")
GREEN = colors.HexColor("#188038")
YELLOW = colors.HexColor("#f9ab00")
RED = colors.HexColor("#d93025")
LIGHT = colors.HexColor("#f8f9fa")
LINE = colors.HexColor("#dadce0")
LOGO_PATH = Path(__file__).resolve().parent / "static" / "assets" / "logo.jpg"
PAGE_WIDTH = A4[0] - 36 * mm


def _text(value, style):
    return Paragraph(escape(str(value or "")), style)


def _clip(value, size=46):
    text = str(value or "")
    return text if len(text) <= size else text[: size - 3] + "..."


def _shade(color, factor):
    return colors.Color(
        min(1, color.red * factor),
        min(1, color.green * factor),
        min(1, color.blue * factor),
    )


def _alpha(color, value):
    return colors.Color(color.red, color.green, color.blue, alpha=value)


def _flat(points):
    return [coordinate for point in points for coordinate in point]


def _canvas_polygon(canvas, points, color):
    path = canvas.beginPath()
    path.moveTo(points[0][0], points[0][1])
    for x, y in points[1:]:
        path.lineTo(x, y)
    path.close()
    canvas.setFillColor(color)
    canvas.drawPath(path, fill=1, stroke=0)


def _styles():
    base = getSampleStyleSheet()
    return {
        "eyebrow": ParagraphStyle("eyebrow", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8, textColor=BLUE, spaceAfter=2),
        "title": ParagraphStyle("title", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=19, leading=23, textColor=INK, spaceAfter=2),
        "client": ParagraphStyle("client", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=13, leading=17, textColor=BLUE, spaceAfter=4),
        "body": ParagraphStyle("body", parent=base["Normal"], fontName="Helvetica", fontSize=9, leading=13, textColor=INK, spaceAfter=4),
        "small": ParagraphStyle("small", parent=base["Normal"], fontName="Helvetica", fontSize=7.5, leading=10, textColor=MUTED),
        "h2": ParagraphStyle("h2", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=INK, spaceBefore=10, spaceAfter=5),
        "h3": ParagraphStyle("h3", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=BLUE, spaceBefore=5, spaceAfter=3),
        "note": ParagraphStyle("note", parent=base["Normal"], fontName="Helvetica-Oblique", fontSize=8, leading=11, textColor=MUTED, spaceAfter=4),
        "cell": ParagraphStyle("cell", parent=base["Normal"], fontName="Helvetica", fontSize=8, leading=11, textColor=INK),
        "cell_small": ParagraphStyle("cell_small", parent=base["Normal"], fontName="Helvetica", fontSize=7.5, leading=10, textColor=INK),
        "cell_bold": ParagraphStyle("cell_bold", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8, leading=11, textColor=INK),
        "cell_center": ParagraphStyle("cell_center", parent=base["Normal"], fontName="Helvetica", fontSize=8, leading=11, textColor=INK, alignment=TA_CENTER),
        "cell_badge": ParagraphStyle("cell_badge", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8, leading=11, textColor=colors.white, alignment=TA_CENTER),
        "bullet": ParagraphStyle("bullet", parent=base["Normal"], fontName="Helvetica", fontSize=8.5, leading=12, textColor=INK, leftIndent=8, firstLineIndent=-8, spaceAfter=3),
    }


def _decorate(canvas, doc, payload):
    canvas.saveState()
    canvas.setFillColor(BLUE)
    canvas.rect(0, A4[1] - 18 * mm, A4[0], 18 * mm, fill=1, stroke=0)
    text_x = 18 * mm
    if LOGO_PATH.exists():
        canvas.drawImage(
            ImageReader(str(LOGO_PATH)), 18 * mm, A4[1] - 14 * mm,
            width=9 * mm, height=9 * mm, mask="auto",
        )
        text_x = 30 * mm
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 9)
    canvas.drawString(text_x, A4[1] - 11 * mm, "SISTGOY SEO MAPS · INTELIGENCIA LOCAL")
    canvas.setFont("Helvetica", 8)
    canvas.drawRightString(A4[0] - 18 * mm, A4[1] - 11 * mm, _clip(payload["client"]["name"]).upper())
    if doc.page == 1:
        accent = colors.Color(1, 1, 1, 0.14)
        _canvas_polygon(canvas, [
            (108 * mm, A4[1] - 17 * mm), (116 * mm, A4[1] - 12 * mm),
            (124 * mm, A4[1] - 17 * mm), (116 * mm, A4[1] - 22 * mm),
        ], accent)
        _canvas_polygon(canvas, [
            (128 * mm, A4[1] - 17 * mm), (136 * mm, A4[1] - 12 * mm),
            (144 * mm, A4[1] - 17 * mm), (136 * mm, A4[1] - 22 * mm),
        ], accent)
    canvas.setStrokeColor(LINE)
    canvas.line(18 * mm, 15 * mm, A4[0] - 18 * mm, 15 * mm)
    canvas.setFillColor(MUTED)
    canvas.setFont("Helvetica", 7.5)
    brand = payload["brand"]
    canvas.drawString(18 * mm, 11 * mm, f"{brand['name']} · {brand.get('tagline', '')}")
    canvas.setFont("Helvetica-Bold", 7.5)
    canvas.drawString(18 * mm, 7 * mm, f"WhatsApp {brand['whatsapp']} · {brand['email']}")
    canvas.setFont("Helvetica", 7.5)
    canvas.drawRightString(A4[0] - 18 * mm, 7 * mm, f"PÁGINA {doc.page}")
    canvas.restoreState()


def _kpi_3d(kpis):
    drawing = Drawing(PAGE_WIDTH, 32 * mm)
    tones = {"good": GREEN, "warn": YELLOW, "bad": RED, "info": BLUE}
    gap = 4 * mm
    tile = (PAGE_WIDTH - gap * (len(kpis) - 1)) / len(kpis)
    depth = 4 * mm
    face_y = 5 * mm
    face_h = 20 * mm
    for index, kpi in enumerate(kpis):
        x = index * (tile + gap)
        tone = tones.get(kpi.get("tone"), BLUE)
        drawing.add(Rect(x, face_y, tile, face_h, fillColor=LIGHT, strokeColor=LINE, strokeWidth=0.4))
        drawing.add(Polygon(
            [x + tile, face_y, x + tile + depth, face_y + depth,
             x + tile + depth, face_y + face_h + depth, x + tile, face_y + face_h],
            fillColor=_shade(tone, 0.72), strokeColor=None,
        ))
        drawing.add(Polygon(
            [x, face_y + face_h, x + depth, face_y + face_h + depth,
             x + tile + depth, face_y + face_h + depth, x + tile, face_y + face_h],
            fillColor=_shade(tone, 1.25), strokeColor=None,
        ))
        drawing.add(String(
            x + tile / 2, face_y + face_h - 6 * mm, _clip(kpi["label"], 24),
            fontName="Helvetica-Bold", fontSize=6.5, fillColor=MUTED, textAnchor="middle",
        ))
        drawing.add(String(
            x + tile / 2, face_y + 4 * mm, str(kpi["value"]),
            fontName="Helvetica-Bold", fontSize=15, fillColor=tone, textAnchor="middle",
        ))
    return drawing


def _iso_chart(rows, color, height=48 * mm):
    selected = rows[:12]
    drawing = Drawing(PAGE_WIDTH, height)
    count = max(1, len(selected))
    slot = PAGE_WIDTH / count
    bar_w = min(14 * mm, slot * 0.55)
    depth = 3 * mm
    base_y = 12 * mm
    max_h = height - base_y - 10 * mm
    peak = max([row.get("value", 0) for row in selected] or [0]) or 1
    drawing.add(Line(4 * mm, base_y, PAGE_WIDTH - 4 * mm, base_y, strokeColor=LINE, strokeWidth=0.7))
    for index, row in enumerate(selected):
        value = row.get("value", 0)
        bar_h = max(0.8 * mm, max_h * value / peak)
        x = index * slot + (slot - bar_w) / 2
        drawing.add(Rect(x, base_y, bar_w, bar_h, fillColor=color, strokeColor=None))
        drawing.add(Polygon(
            [x + bar_w, base_y, x + bar_w + depth, base_y + depth,
             x + bar_w + depth, base_y + bar_h + depth, x + bar_w, base_y + bar_h],
            fillColor=_shade(color, 0.68), strokeColor=None,
        ))
        drawing.add(Polygon(
            [x, base_y + bar_h, x + depth, base_y + bar_h + depth,
             x + bar_w + depth, base_y + bar_h + depth, x + bar_w, base_y + bar_h],
            fillColor=_shade(color, 1.3), strokeColor=None,
        ))
        label_size = 6 if count > 8 else 7
        drawing.add(String(
            x + bar_w / 2, base_y - 5 * mm, _clip(row["label"], 9),
            fontName="Helvetica-Bold", fontSize=label_size, fillColor=MUTED, textAnchor="middle",
        ))
        drawing.add(String(
            x + bar_w / 2, base_y + bar_h + depth + 2 * mm, str(value),
            fontName="Helvetica-Bold", fontSize=label_size, fillColor=INK, textAnchor="middle",
        ))
    return drawing


def _radar_3d(rows, height=62 * mm):
    drawing = Drawing(PAGE_WIDTH, height)
    center_x = PAGE_WIDTH / 2
    center_y = height / 2 + 2 * mm
    radius = min(PAGE_WIDTH * 0.27, height * 0.33)
    count = max(3, len(rows))

    def point(index, ratio):
        angle = -math.pi / 2 + 2 * math.pi * index / count
        return (
            center_x + math.cos(angle) * radius * ratio,
            center_y + math.sin(angle) * radius * ratio,
        )

    for level in (0.25, 0.5, 0.75, 1):
        drawing.add(Polygon(
            _flat([point(index, level) for index in range(count)]),
            fillColor=None, strokeColor=LINE, strokeWidth=0.35,
        ))
    for index, row in enumerate(rows):
        end_x, end_y = point(index, 1)
        drawing.add(Line(center_x, center_y, end_x, end_y, strokeColor=LINE, strokeWidth=0.35))
        label_x, label_y = point(index, 1.2)
        anchor = "middle"
        if label_x > center_x + radius * 0.25:
            anchor = "start"
        elif label_x < center_x - radius * 0.25:
            anchor = "end"
        drawing.add(String(
            label_x, label_y, _clip(row["label"], 18),
            fontName="Helvetica-Bold", fontSize=6.2, fillColor=MUTED, textAnchor=anchor,
        ))

    for key, color, offset in (
        ("portfolio", MUTED, (2, 2)),
        ("current", BLUE, (0, 0)),
    ):
        points = [point(index, max(0, min(100, row.get(key, 0))) / 100) for index, row in enumerate(rows)]
        if offset != (0, 0):
            drawing.add(Polygon(
                _flat([(x + offset[0], y + offset[1]) for x, y in points]),
                fillColor=_alpha(MUTED, 0.18), strokeColor=None,
            ))
        drawing.add(Polygon(_flat(points), fillColor=_alpha(color, 0.2), strokeColor=color, strokeWidth=1.2))
        for x, y in points:
            drawing.add(Rect(x - 1.2, y - 1.2, 2.4, 2.4, fillColor=color, strokeColor=None))

    drawing.add(String(4 * mm, 4 * mm, "● Cliente", fontName="Helvetica-Bold", fontSize=7, fillColor=BLUE))
    drawing.add(String(28 * mm, 4 * mm, "● Cartera", fontName="Helvetica-Bold", fontSize=7, fillColor=MUTED))
    return drawing


def _sentiment_3d(rows, height=34 * mm):
    drawing = Drawing(PAGE_WIDTH, height)
    tones = {"Positivas": GREEN, "Neutras": YELLOW, "Negativas": RED}
    count = max(1, len(rows))
    slot = PAGE_WIDTH / count
    bar_w = min(24 * mm, slot * 0.55)
    depth = 3 * mm
    base_y = 9 * mm
    max_h = height - base_y - 8 * mm
    for index, row in enumerate(rows):
        percent = row.get("percent", 0)
        bar_h = max(0.8 * mm, max_h * percent / 100)
        x = index * slot + (slot - bar_w) / 2
        color = tones.get(row["label"], BLUE)
        drawing.add(Rect(x, base_y, bar_w, bar_h, fillColor=color, strokeColor=None))
        drawing.add(Polygon(
            _flat([(x + bar_w, base_y), (x + bar_w + depth, base_y + depth),
                   (x + bar_w + depth, base_y + bar_h + depth), (x + bar_w, base_y + bar_h)]),
            fillColor=_shade(color, 0.68), strokeColor=None,
        ))
        drawing.add(Polygon(
            _flat([(x, base_y + bar_h), (x + depth, base_y + bar_h + depth),
                   (x + bar_w + depth, base_y + bar_h + depth), (x + bar_w, base_y + bar_h)]),
            fillColor=_shade(color, 1.3), strokeColor=None,
        ))
        drawing.add(String(
            x + bar_w / 2, base_y + bar_h + depth + 2 * mm, f"{percent}%",
            fontName="Helvetica-Bold", fontSize=9, fillColor=color, textAnchor="middle",
        ))
        drawing.add(String(
            x + bar_w / 2, base_y - 5 * mm, _clip(row["label"], 12),
            fontName="Helvetica-Bold", fontSize=7, fillColor=MUTED, textAnchor="middle",
        ))
        drawing.add(String(
            x + bar_w / 2, 3 * mm, f"{row.get('value', 0)} reseñas",
            fontName="Helvetica", fontSize=6.5, fillColor=MUTED, textAnchor="middle",
        ))
    return drawing


def _funnel_3d(funnel, height=40 * mm):
    drawing = Drawing(PAGE_WIDTH, height)
    rows = [
        ("Recibidas", funnel.get("received", 0), BLUE),
        ("Respondidas", funnel.get("answered", 0), GREEN),
        ("Pendientes", funnel.get("pending", 0), YELLOW),
        ("Negativas sin responder", funnel.get("negative_pending", 0), RED),
    ]
    peak = max([row[1] for row in rows] or [1]) or 1
    max_width = PAGE_WIDTH - 55 * mm
    row_h = 6 * mm
    gap = 3 * mm
    depth = 2 * mm
    for index, (label, value, color) in enumerate(rows):
        y = height - 8 * mm - index * (row_h + gap)
        bar_w = max(2 * mm, max_width * value / peak)
        x = 38 * mm
        drawing.add(Rect(x, y, bar_w, row_h, fillColor=color, strokeColor=None))
        drawing.add(Polygon(
            _flat([(x + bar_w, y), (x + bar_w + depth, y + depth),
                   (x + bar_w + depth, y + row_h + depth), (x + bar_w, y + row_h)]),
            fillColor=_shade(color, 0.68), strokeColor=None,
        ))
        drawing.add(Polygon(
            _flat([(x, y + row_h), (x + depth, y + row_h + depth),
                   (x + bar_w + depth, y + row_h + depth), (x + bar_w, y + row_h)]),
            fillColor=_shade(color, 1.28), strokeColor=None,
        ))
        drawing.add(String(2 * mm, y + 2 * mm, _clip(label, 24), fontName="Helvetica-Bold", fontSize=7, fillColor=MUTED))
        drawing.add(String(x + bar_w + depth + 2 * mm, y + 2 * mm, str(value), fontName="Helvetica-Bold", fontSize=8, fillColor=color))
    return drawing


def _pillar_table(pillars, styles):
    data = [[
        _text("Pilar", styles["cell_bold"]),
        _text("Puntuación", styles["cell_bold"]),
        _text("Diagnóstico", styles["cell_bold"]),
    ]]
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("LINEBEFORE", (0, 1), (0, -1), 2, BLUE),
        ("BOX", (0, 0), (-1, -1), 0.7, BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    for index, pillar in enumerate(pillars, start=1):
        tone = GREEN if pillar["percent"] >= 80 else YELLOW if pillar["percent"] >= 40 else RED
        data.append([
            _text(pillar["label"], styles["cell_bold"]),
            _text(f"{pillar['score']}/{pillar['max']} · {pillar['percent']}%", styles["cell_center"]),
            _text(pillar["diagnosis"], styles["cell_small"]),
        ])
        table_style.append(("TEXTCOLOR", (1, index), (1, index), tone))
    table = Table(data, colWidths=[42 * mm, 30 * mm, 102 * mm])
    table.setStyle(TableStyle(table_style))
    return table


def _priority_table(priorities, styles):
    data = [[
        _text("Prio", styles["cell_bold"]),
        _text("Hallazgo", styles["cell_bold"]),
        _text("Acción recomendada", styles["cell_bold"]),
        _text("Impacto", styles["cell_bold"]),
        _text("Plato", styles["cell_bold"]),
    ]]
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("BOX", (0, 0), (-1, -1), 0.7, BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    for index, item in enumerate(priorities, start=1):
        tone = RED if item["priority"] == "P1" else YELLOW
        data.append([
            _text(item["priority"], styles["cell_badge"]),
            _text(item["finding"], styles["cell_small"]),
            _text(item["action"], styles["cell_small"]),
            _text(item["impact"], styles["cell_center"]),
            _text(item["effort"], styles["cell_center"]),
        ])
        table_style.extend([
            ("BACKGROUND", (0, index), (0, index), tone),
            ("TEXTCOLOR", (3, index), (3, index), RED if item["impact"] == "ALTO" else MUTED),
        ])
    table = Table(data, colWidths=[12 * mm, 48 * mm, 84 * mm, 16 * mm, 14 * mm])
    table.setStyle(TableStyle(table_style))
    return table


def _plan_table(plan, styles):
    data = [[
        _text("30 DÍAS", styles["cell_bold"]),
        _text("60 DÍAS", styles["cell_bold"]),
        _text("90 DÍAS", styles["cell_bold"]),
    ]]
    data.append([
        _text(plan["30"], styles["cell_small"]),
        _text(plan["60"], styles["cell_small"]),
        _text(plan["90"], styles["cell_small"]),
    ])
    table = Table(data, colWidths=[PAGE_WIDTH / 3] * 3)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 1), (-1, 1), LIGHT),
        ("LINEBEFORE", (0, 0), (0, -1), 2, GREEN),
        ("BOX", (0, 0), (-1, -1), 0.7, BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return table


def _insight_box(text, styles, color=BLUE):
    table = Table([[_text(text, styles["body"])]], colWidths=[PAGE_WIDTH])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.5, LINE),
        ("LINEBEFORE", (0, 0), (0, -1), 3, color),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return table


def _cover_letter(payload, styles):
    letter = payload.get("cover_letter")
    if not letter:
        return Spacer(1, 0)
    content = [
        _text(letter["title"], styles["h3"]),
        _text(letter["greeting"], styles["body"]),
    ]
    for paragraph in letter.get("paragraphs", []):
        content.append(_text(paragraph, styles["body"]))
    for service in letter.get("services", []):
        content.append(Paragraph("&bull; " + escape(service), styles["bullet"]))
    content.append(_text(letter.get("closing", ""), styles["body"]))
    brand = payload["brand"]
    content.append(_text(f"Atentamente, {letter.get('signature', brand['name'])}", styles["cell_bold"]))
    content.append(_text(f"WhatsApp {brand['whatsapp']} · {brand['email']}", styles["small"]))
    table = Table([[content]], colWidths=[PAGE_WIDTH])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.7, BLUE),
        ("LINEBEFORE", (0, 0), (0, -1), 3, GREEN),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def _brand_cta(payload, styles):
    brand = payload["brand"]
    logo = Image(str(LOGO_PATH), width=20 * mm, height=20 * mm) if LOGO_PATH.exists() else ""
    content = [
        _text(brand["name"], styles["client"]),
        _text(brand.get("tagline", ""), styles["body"]),
        _text(f"WhatsApp {brand['whatsapp']} · {brand['email']}", styles["body"]),
        _text(brand.get("cta", ""), styles["h3"]),
    ]
    whatsapp_url = brand.get("whatsapp_url")
    if whatsapp_url:
        safe_url = escape(whatsapp_url, {'"': '&quot;'})
        direct_url = f"https://wa.me/{str(brand['whatsapp']).lstrip('+')}"
        safe_direct = escape(direct_url, {'"': '&quot;'})
        content.append(_text("Consulta los precios por WhatsApp", styles["cell_bold"]))
        content.append(Paragraph(
            f'<link href="{safe_direct}">ENTRAR DIRECTO A WHATSAPP: {direct_url}</link>',
            styles["cell_bold"],
        ))
        content.append(Paragraph(
            f'<link href="{safe_url}">ABRIR CHAT CON MENSAJE PREESCRITO</link>',
            styles["small"],
        ))
        content.append(_text(f"Mensaje: {brand.get('whatsapp_message', '')}", styles["small"]))
    table = Table([[logo, content]], colWidths=[24 * mm, PAGE_WIDTH - 24 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.8, BLUE),
        ("LINEBEFORE", (0, 0), (0, -1), 3, BLUE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def _signal_table(title, rows, styles, color, width):
    data = [[
        _text(title, styles["cell_bold"]),
        _text("VALOR", styles["cell_bold"]),
        _text("POR QUÉ IMPORTA", styles["cell_bold"]),
    ]]
    for item in rows:
        data.append([
            _text(item["label"], styles["cell_small"]),
            _text(item["value"], styles["cell_center"]),
            _text(item["detail"], styles["cell_small"]),
        ])
    table = Table(data, colWidths=[width * 0.28, width * 0.18, width * 0.54])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), color),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("LINEBEFORE", (0, 1), (0, -1), 2, color),
        ("BOX", (0, 0), (-1, -1), 0.7, color),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def _positioning_table(rows, styles):
    data = [[
        _text("PASO", styles["cell_bold"]),
        _text("ACCIÓN", styles["cell_bold"]),
        _text("CÓMO HACERLO", styles["cell_bold"]),
    ]]
    for item in rows:
        data.append([
            _text(item["step"], styles["cell_badge"]),
            _text(item["title"], styles["cell_bold"]),
            _text(item["detail"], styles["cell_small"]),
        ])
    table = Table(data, colWidths=[14 * mm, 46 * mm, 114 * mm])
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("BOX", (0, 0), (-1, -1), 0.7, BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for index in range(1, len(data)):
        table_style.append(("BACKGROUND", (0, index), (0, index), GREEN))
    table.setStyle(TableStyle(table_style))
    return table


def _checks_table(checks, styles):
    data = [[_text("Factor", styles["cell_bold"]), _text("Resultado", styles["cell_bold"]), _text("Puntos", styles["cell_bold"])]]
    for check in checks[:6]:
        data.append([
            _text(check["label"], styles["cell"]),
            _text(check["detail"], styles["cell_small"]),
            _text(f"{check['points']}/{check['weight']}", styles["cell_center"]),
        ])
    table = Table(data, colWidths=[54 * mm, 96 * mm, 24 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("LINEBEFORE", (0, 1), (0, -1), 2, BLUE),
        ("BOX", (0, 0), (-1, -1), 0.7, BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def _reviews_table(reviews, styles, color=GREEN):
    data = [[_text("Fecha", styles["cell_bold"]), _text("Autor", styles["cell_bold"]), _text("Nota", styles["cell_bold"]), _text("Reseña / respuesta", styles["cell_bold"])]]
    for review in reviews[:6]:
        detail = _clip(review.get("text"), 110)
        if review.get("response"):
            detail += " | Respuesta: " + _clip(review["response"], 60)
        data.append([
            _text(review.get("date"), styles["cell_small"]),
            _text(_clip(review.get("author"), 24), styles["cell_small"]),
            _text(review.get("rating", "-"), styles["cell_center"]),
            _text(detail, styles["cell_small"]),
        ])
    table = Table(data, colWidths=[20 * mm, 30 * mm, 14 * mm, 110 * mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("LINEBEFORE", (0, 1), (0, -1), 2, color),
        ("BOX", (0, 0), (-1, -1), 0.7, color),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def _verdict_box(payload, styles):
    verdict = payload.get("verdict")
    if not verdict:
        return Spacer(1, 0)
    tone = {"red": RED, "yellow": YELLOW, "green": GREEN}.get(verdict["tone"], BLUE)
    content = [
        _text(verdict["title"], styles["h3"]),
        _text(f"RESULTADO: {verdict['label']}", styles["client"]),
        _text(verdict["recommendation"], styles["body"]),
        _text(
            f"Semáforo: {verdict['greens']} verdes · {verdict['yellows']} amarillos · {verdict['reds']} rojos",
            styles["small"],
        ),
    ]
    table = Table([[content]], colWidths=[PAGE_WIDTH])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.8, tone),
        ("LINEBEFORE", (0, 0), (0, -1), 4, tone),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def _kpi_detail_table(kpis, styles):
    data = [[
        _text("#", styles["cell_bold"]),
        _text("INDICADOR", styles["cell_bold"]),
        _text("VALOR", styles["cell_bold"]),
        _text("ESTADO", styles["cell_bold"]),
        _text("PARA QUÉ SIRVE / META", styles["cell_bold"]),
    ]]
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), BLUE),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("BOX", (0, 0), (-1, -1), 0.7, BLUE),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    tones = {
        "green": (GREEN, "VERDE", colors.white),
        "yellow": (YELLOW, "AMARILLO", colors.black),
        "red": (RED, "ROJO", colors.white),
        "blue": (BLUE, "AZUL", colors.white),
    }
    for index, kpi in enumerate(kpis, start=1):
        color, label, text_color = tones.get(kpi.get("tone"), (BLUE, "AZUL", colors.white))
        data.append([
            _text(kpi.get("glyph", f"{index:02d}"), styles["cell_center"]),
            _text(kpi["label"], styles["cell_bold"]),
            _text(kpi["value"], styles["cell_center"]),
            _text(label, styles["cell_badge"]),
            _text(
                f"{kpi.get('purpose', '')} {kpi.get('foot', '')}".strip(),
                styles["cell_small"],
            ),
        ])
        table_style.append(("BACKGROUND", (3, index), (3, index), color))
        table_style.append(("TEXTCOLOR", (3, index), (3, index), text_color))
    table = Table(data, colWidths=[9 * mm, 46 * mm, 20 * mm, 20 * mm, PAGE_WIDTH - 95 * mm])
    table.setStyle(TableStyle(table_style))
    return table


def _analysis_chart_drawing(chart):
    drawing = Drawing(PAGE_WIDTH, 34 * mm)
    baseline = 7 * mm
    plot_h = 20 * mm
    columns = chart.get("columns", [])
    colors_by_key = {
        "blue": BLUE, "green": GREEN, "red": RED, "yellow": YELLOW,
    }
    if columns:
        col_w = PAGE_WIDTH / len(columns)
        bar_w = min(col_w * 0.62, 5 * mm)
        for index, column in enumerate(columns):
            x = index * col_w + (col_w - bar_w) / 2
            y = baseline
            for segment in column.get("segments", []):
                height = plot_h * max(0, min(100, segment.get("height", 0))) / 100
                if height:
                    drawing.add(Rect(
                        x, y, bar_w, height,
                        fillColor=colors_by_key.get(segment.get("key"), BLUE),
                        strokeColor=None,
                    ))
                    y += height
            if len(columns) <= 8 or index % 2 == 0:
                drawing.add(String(
                    x + bar_w / 2, baseline - 4 * mm, _clip(column.get("label"), 6),
                    fontName="Helvetica-Bold", fontSize=5.5,
                    textAnchor="middle", fillColor=MUTED,
                ))
    points = chart.get("chart", {}).get("points", [])
    if len(points) > 1:
        for first, second in zip(points, points[1:]):
            drawing.add(Line(
                first["x"] * PAGE_WIDTH / 230,
                baseline + (first["y"] - 6) * plot_h / 38,
                second["x"] * PAGE_WIDTH / 230,
                baseline + (second["y"] - 6) * plot_h / 38,
                strokeColor=INK, strokeWidth=1.1,
            ))
    legend = " · ".join(
        f"{item['label']}" for item in chart.get("legend", [])
    )
    drawing.add(String(
        0, 32 * mm, _clip(legend, 92),
        fontName="Helvetica-Bold", fontSize=6.5, fillColor=MUTED,
    ))
    return drawing


def _analysis_block(chart, styles):
    return KeepTogether([
        _text(f"{chart['index']} · {chart['title']}", styles["h3"]),
        _text(chart.get("subtitle", ""), styles["small"]),
        _analysis_chart_drawing(chart),
        _text("PARA QUÉ SIRVE: " + chart.get("purpose", ""), styles["small"]),
        _text("ACCIÓN: " + chart.get("action", ""), styles["small"]),
        _text(chart.get("note", ""), styles["small"]),
        Spacer(1, 3 * mm),
    ])


def _seo_radar_5_drawing(radar, styles):
    drawing = Drawing(PAGE_WIDTH, 62 * mm)
    cx, cy, radius = 62 * mm, 30 * mm, 22 * mm

    def polygon(points):
        return [(
            cx + (point[0] - 100) * radius / 70,
            cy + (point[1] - 100) * radius / 70,
        ) for point in points]

    for percent in (25, 50, 75, 100):
        ring = []
        for index in range(5):
            angle = -math.pi / 2 + index * 2 * math.pi / 5
            ring.append((
                100 + 70 * percent / 100 * math.cos(angle),
                100 + 70 * percent / 100 * math.sin(angle),
            ))
        drawing.add(Polygon(
            _flat(polygon(ring)), fillColor=None, strokeColor=LINE, strokeWidth=0.5,
        ))
    target = [(100 + (axis["x"] - 100) * 100 / max(axis["value"], 1),
               100 + (axis["y"] - 100) * 100 / max(axis["value"], 1))
              for axis in radar["axes"]]
    drawing.add(Polygon(
        _flat(polygon(target)), fillColor=_alpha(GREEN, 0.10),
        strokeColor=GREEN, strokeWidth=0.9,
    ))
    actual = polygon([(axis["x"], axis["y"]) for axis in radar["axes"]])
    drawing.add(Polygon(
        _flat(actual), fillColor=_alpha(BLUE, 0.18), strokeColor=BLUE, strokeWidth=1.4,
    ))
    drawing.add(String(
        cx + radius + 6 * mm, cy + radius - 2 * mm,
        "OBJETIVO 80% · Ejes: categoría, descripción, atributos, respuesta y fotos",
        fontName="Helvetica-Bold", fontSize=7, fillColor=MUTED,
    ))
    for axis in radar["axes"]:
        point = polygon([(axis["x"], axis["y"])])[0]
        drawing.add(Circle(point[0], point[1], 1.4 * mm, fillColor=BLUE, strokeColor=None))
        label_x = cx + (axis["lx"] - 100) * radius * 1.32 / 70
        label_y = cy + (axis["ly"] - 100) * radius * 1.32 / 70
        drawing.add(String(
            label_x, label_y, f"{axis['label']} {axis['value']}%",
            fontName="Helvetica-Bold", fontSize=6.2,
            textAnchor="middle", fillColor=MUTED,
        ))
    return drawing


def _word_topics_table(topics, styles):
    width = (PAGE_WIDTH - 5 * mm) / 2
    blocks = []
    for key, title, color in (
        ("positive", "PALABRAS EN RESEÑAS 4-5★", GREEN),
        ("negative", "PALABRAS EN RESEÑAS 1-2★", RED),
    ):
        data = [[
            _text("PALABRA", styles["cell_bold"]),
            _text("VECES", styles["cell_bold"]),
            _text("%", styles["cell_bold"]),
        ]]
        rows = topics.get(key, [])
        if not rows:
            data.append([_text("Sin datos en el periodo", styles["cell_small"]), "", ""])
        for item in rows:
            data.append([
                _text(item["word"], styles["cell_small"]),
                _text(item["count"], styles["cell_center"]),
                _text(f"{item['pct']}%", styles["cell_center"]),
            ])
        table = Table(data, colWidths=[width * 0.6, width * 0.2, width * 0.2])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), color),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, LINE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
            ("BOX", (0, 0), (-1, -1), 0.7, color),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        blocks.append([
            _text(title, styles["h3"]),
            table,
        ])
    return Table([[blocks[0], blocks[1]]], colWidths=[width, width])


def _summary_table(summary, styles):
    colors = {
        "good": GREEN, "bad": RED, "improve": BLUE, "maintain": YELLOW,
    }
    titles = {
        "good": "LO QUE YA FUNCIONA",
        "bad": "LO QUE FALLA",
        "improve": "CÓMO MEJORAR",
        "maintain": "CÓMO MANTENERLO",
    }
    cells = []
    for key in ("good", "bad", "improve", "maintain"):
        content = [_text(titles[key], styles["h3"])]
        for item in summary.get(key, []):
            content.append(Paragraph("&bull; " + escape(item), styles["bullet"]))
        cells.append(content)
    table = Table([
        [cells[0], cells[1]],
        [cells[2], cells[3]],
    ], colWidths=[PAGE_WIDTH / 2, PAGE_WIDTH / 2])
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
        ("GRID", (0, 0), (-1, -1), 0.5, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    for index, key in enumerate(("good", "bad", "improve", "maintain")):
        row, column = divmod(index, 2)
        style.append(("LINEBEFORE", (column, row), (column, row), 3, colors[key]))
    table.setStyle(TableStyle(style))
    return table


def build_pdf_report(payload, output=None):
    buffer = output or BytesIO()
    styles = _styles()
    doc = BaseDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=30 * mm,
        bottomMargin=20 * mm,
        pageCompression=0,
        title=f"Informe {payload['kind']} · {payload['client']['name']}",
        author=payload["brand"]["name"],
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="main")
    doc.addPageTemplates([PageTemplate(id="main", frames=[frame], onPage=lambda canvas, document: _decorate(canvas, document, payload))])

    client = payload["client"]
    story = [
        _text(payload["period_label"], styles["eyebrow"]),
        Spacer(1, 2 * mm),
        _text("Informe profesional de posicionamiento local", styles["title"]),
        _text(client["name"], styles["client"]),
        _text(f"{client['category']} · {client['zone']} · {client['country']}", styles["body"]),
        _text(f"Generado el {payload['generated']} · Datos de Google Maps", styles["small"]),
        Spacer(1, 3 * mm),
        _cover_letter(payload, styles),
        Spacer(1, 4 * mm),
        _brand_cta(payload, styles),
        Spacer(1, 4 * mm),
        _kpi_3d(payload["kpis"]),
        Spacer(1, 4 * mm),
        _verdict_box(payload, styles),
        Spacer(1, 4 * mm),
        _text("Cuadro de mando · 13 indicadores explicados", styles["h2"]),
        _kpi_detail_table(payload.get("kpi_table", []), styles),
        Spacer(1, 4 * mm),
        _text("Balance ejecutivo", styles["h2"]),
        _text(payload["summary"], styles["body"]),
    ]

    for highlight in payload.get("highlights", []):
        story.append(Paragraph("&bull; " + escape(highlight), styles["bullet"]))

    signal_width = (PAGE_WIDTH - 4 * mm) / 2
    story.append(KeepTogether([
        _text("Altas y bajas del periodo", styles["h2"]),
        Table(
            [[
                _signal_table("ALTAS · FORTALEZAS", payload.get("highs", []), styles, GREEN, signal_width),
                _signal_table("BAJAS · RIESGOS", payload.get("lows", []), styles, RED, signal_width),
            ]],
            colWidths=[signal_width, signal_width],
        ),
    ]))
    story.append(KeepTogether([
        _text("Cómo posicionarse", styles["h2"]),
        _positioning_table(payload.get("positioning", []), styles),
    ]))

    story.extend([
        _insight_box(payload.get("analysis", payload["summary"]), styles),
        _text("Distribución de la valoración", styles["h2"]),
        _iso_chart(payload["distribution"], YELLOW, 42 * mm),
        _text("Sentimiento del periodo", styles["h2"]),
        _sentiment_3d(payload.get("sentiment", []), 34 * mm),
        _text("Vocabulario de reseñas", styles["h2"]),
        _word_topics_table(payload.get("word_topics", {}), styles),
        _text(payload["evolution_title"], styles["h2"]),
        _iso_chart(payload["evolution"], BLUE, 50 * mm),
    ])

    charts = payload.get("analysis_charts", [])
    if charts:
        story.append(_text("Panel de análisis · últimos 12 meses", styles["h2"]))
        story.append(_text(
            "Cada gráfico indica para qué sirve y la acción recomendada.", styles["small"]
        ))
        for chart in charts:
            story.append(_analysis_block(chart, styles))

    story.append(KeepTogether([
        _text("Auditoría SEO local por pilares", styles["h2"]),
        _text(
            f"Puntuación actual: {payload['seo']['score']}/100 · {payload['seo']['state'].upper()}",
            styles["body"],
        ),
        _pillar_table(payload.get("pillars", []), styles),
    ]))
    story.append(KeepTogether([
        _text("Factores revisados", styles["h3"]),
        _checks_table(payload["seo"]["checks"], styles),
    ]))

    story.extend([
        _text("Embudo de interacción", styles["h2"]),
        _funnel_3d(payload.get("funnel", {}), 40 * mm),
        _text("Posicionamiento frente a la cartera", styles["h2"]),
        _radar_3d(payload.get("radar", []), 62 * mm),
        _text("Nota: el radar compara fortalezas relativas; 100 representa el mejor valor observado en la cartera.", styles["note"]),
    ])
    seo_radar_5 = payload.get("seo_radar_5")
    if seo_radar_5:
        story.append(KeepTogether([
            _text("Radar SEO · 5 ejes de la ficha", styles["h2"]),
            _seo_radar_5_drawing(seo_radar_5, styles),
            _text(
                "El azul es el estado actual y el verde el objetivo del 80%. "
                "Cada eje corresponde a un factor que puedes mejorar.",
                styles["note"],
            ),
        ]))

    story.append(KeepTogether([
        _text("Recomendaciones priorizadas", styles["h2"]),
        _priority_table(payload.get("priorities", []), styles),
    ]))
    story.append(KeepTogether([
        _text("Plan de ejecución", styles["h2"]),
        _plan_table(payload.get("plan", {}), styles),
    ]))

    final_summary = payload.get("final_summary")
    if final_summary:
        story.append(KeepTogether([
            _text("Resumen final", styles["h2"]),
            _text(
                f"Veredicto: {final_summary.get('label', '')} · "
                f"lo que ya funciona, lo que falla, cómo mejorar y cómo mantenerlo.",
                styles["body"],
            ),
            _summary_table(final_summary, styles),
        ]))

    if payload.get("reviews"):
        story.extend([
            _text("Reseñas destacadas del periodo", styles["h2"]),
            _reviews_table(payload["reviews"], styles),
        ])
    if payload.get("bad_reviews"):
        story.extend([
            Spacer(1, 3 * mm),
            _text("TOP RESEÑAS 1-2★ · LO QUE HAY QUE CORREGIR", styles["h2"]),
            _reviews_table(payload["bad_reviews"], styles, RED),
            _text(
                "Prioriza estas reseñas: responde con empatía y una solución concreta.",
                styles["note"],
            ),
        ])

    doc.build(story)
    return buffer.getvalue()
