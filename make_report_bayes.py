"""make_report_bayes.py - explanatory report (Mongolian): how the Bayesian network, the road
model and A* search work together; which data is real and which is assumed; how the
network is (not yet) trained; why the simulation looks inaccurate; what to do next.

    python3 make_report_bayes.py            # -> report_bayes_explained.pdf

Every number in the report is computed here from the project's own code (traffic_bn.py,
traffic.py, city3d.drive_routes on data_ub_full), so the report cannot drift from it.
Needs: soffice (LibreOffice), matplotlib. Map data: OpenStreetMap contributors (ODbL).
"""
import base64
import csv
import html
import os
import shutil
import subprocess
import sys
import tempfile
import warnings
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
warnings.simplefilter("ignore")

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

import calendar_ub as cal  # noqa: E402
import city3d as C3  # noqa: E402
import places as PL  # noqa: E402
import traffic as T  # noqa: E402
import traffic_bn as BN  # noqa: E402
import viz_drive3d as VD  # noqa: E402
from graph import Graph  # noqa: E402

DATA = "data_ub_full"
DEPART, WEATHER = "2026-12-09 08:15", "snow"
FROM, TO = "Sukhbaatar Square", "airport"
OUT = os.path.join(HERE, "report_bayes_explained.pdf")
LEVEL_MN = {"low": "бага", "medium": "дунд", "high": "их"}
TIME_MN = {"off_peak": "оргил бус цаг", "morning_peak": "өглөөний оргил", "evening_peak": "оройн оргил"}
DAY_MN = {"workday": "ажлын өдөр", "weekend_holiday": "амралт / баярын өдөр"}
SCHOOL_MN = {"term": "хичээлтэй", "break": "сургуулийн амралт"}
WEATHER_MN = {"clear": "цэлмэг", "snow": "цас", "rain": "бороо"}
CLASS_MN = {"local": "орон нутгийн", "main": "гол", "arterial": "артерийн"}
# ordinal ramp low -> high (one hue, validated light->dark), text ink, muted ink, accent
RAMP = {"low": "#84b9f3", "medium": "#338ced", "high": "#1757ac"}
INK, MUTED, ACCENT, GRID = "#1A1F3D", "#6B7090", "#5B4FA8", "#E3E6EF"


def f2(x):
    return f"{x:.2f}"


# ------------------------------------------------------------------ numbers
def compute():
    n = {}
    bn = BN.CalendarBN()
    ev = {"weather": WEATHER, **cal.evidence(DEPART)}
    n["ev"] = ev
    pr = bn.cpd_demand[(ev["time"], ev["day"], ev["school"])]
    rows = {r: bn.cpd_cong[(r, WEATHER)] for r in BN.DEMAND}
    p = bn.congestion_dist(**ev)
    n.update(pr=dict(zip(BN.DEMAND, pr)), pcr=rows, p=p)
    n["sum_high"] = " + ".join(f"{pr[i]:.2f}×{rows[r][2]:.2f}" for i, r in enumerate(BN.DEMAND))
    n["n_rows"] = len(bn.cpd_demand) + len(bn.cpd_cong)

    # road model on three typical street types (speed = OSM default for the type)
    from osm_to_graph import DEFAULT_CONG, DEFAULT_SPEED
    roads = []
    for hw, label in (("trunk", "их зам (trunk)"), ("primary", "гол гудамж (primary)"),
                      ("residential", "хорооллын гудамж (residential)")):
        base, speed = DEFAULT_CONG[hw], DEFAULT_SPEED[hw]
        cls = T.road_class(speed, hw)
        k = T.ROAD_CLASS_K[cls]
        c = {l: T.edge_congestion(base, l, k) for l in T.LEVEL}
        t = {l: Graph.travel_time_min(1.0, speed, c[l]) for l in T.LEVEL}  # minutes per km, no lights
        et = sum(p[l] * t[l] for l in T.LEVEL)
        roads.append(dict(hw=hw, label=label, base=base, speed=speed, cls=cls, k=k, c=c, t=t,
                          ec=sum(p[l] * c[l] for l in T.LEVEL), et=et, ev_kmh=60 / et,
                          kmh={l: 60 / t[l] for l in T.LEVEL}))
    n["roads"] = roads

    # the example route on the full street graph
    g = Graph().load(f"{DATA}/nodes.csv", f"{DATA}/edges.csv")
    rws = PL.load(DATA)
    src, la = C3.resolve(g, rws, FROM)
    dst, lb = C3.resolve(g, rws, TO)
    a, b = g.nodes[src], g.nodes[dst]
    proj = C3.Projector((a[1] + b[1]) / 2, (a[2] + b[2]) / 2)
    routes, _ = C3.drive_routes(g, src, dst, p, T.ROAD_CLASS_K, proj, C3.load_geometry(DATA))
    n["routes"] = {m: dict(minutes=r["minutes"], km=r["km"], kmh=r["avg_kmh"], free=r["free_minutes"])
                   for m, r in routes.items()}
    n["mix"] = sum(p[l] * routes[l]["minutes"] for l in T.LEVEL)
    n["same_path"] = routes["bayes"]["path"] == routes["high"]["path"]
    n["labels"] = (la, lb)
    n["drive"] = VD.build(g, os.path.join(HERE, DATA), src, dst, bn, dict(T.ROAD_CLASS_K), ev,
                          labels=(la.split(" / ")[-1], lb.split(" / ")[-1]))

    # data: what is real, what is assumed
    tot, tag, base_by = 0, 0, Counter()
    with open(f"{DATA}/edges.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            tot += 1
            tag += r["speed_source"] == "tag"
            base_by[(r["highway"].replace("_link", ""), r["base_congestion"])] += 1
    n.update(edges=tot, speed_tag=tag, nodes=len(g.nodes), places=len(rws), base_by=base_by,
             signals=sum(1 for e in g.edges if e.get("signals")))
    n["k"] = dict(T.ROAD_CLASS_K)
    n["shift"] = dict(T.SHIFT)
    n["floor"] = 1 - 0.7 * T.C_MAX
    return n


# ------------------------------------------------------------------ figures
def fig_network(path):
    fig, ax = plt.subplots(figsize=(9.6, 3.9), dpi=170)
    ax.set_xlim(0, 100); ax.set_ylim(0, 40); ax.axis("off")

    def box(x, y, w, h, title, sub, fc, ec, bold=True):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.6", fc=fc, ec=ec, lw=1.3))
        ax.text(x + w / 2, y + h * 0.63, title, ha="center", va="center", fontsize=9.5, color=INK,
                fontweight="bold" if bold else "normal")
        ax.text(x + w / 2, y + h * 0.27, sub, ha="center", va="center", fontsize=7.6, color=MUTED, linespacing=1.0)

    def arrow(x1, y1, x2, y2, col=MUTED):
        ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=11, lw=1.2, color=col))

    known_fc, known_ec = "#FFF6CC", "#D9B400"
    box(1, 30, 15, 8, "T  цаг", "гарах цагаас", known_fc, known_ec)
    box(1, 19, 15, 8, "D  гараг", "хуанлиас", known_fc, known_ec)
    box(1, 8, 15, 8, "S  сургууль", "хуанлиас", known_fc, known_ec)
    box(22, 19, 17, 8, "R  эрэлт", "далд хувьсагч", "#ECEAF8", ACCENT)
    box(22, 3, 17, 8, "W  цаг агаар", "хэрэглэгч оруулна", known_fc, known_ec)
    box(45, 11, 16, 9, "C  түгжрэл", "хотын нэг түвшин", "#ECEAF8", ACCENT)
    for y in (34, 23, 12):
        arrow(16.6, y, 21.6, 23)
    arrow(39.6, 23, 44.6, 17.5)
    arrow(39.6, 7, 44.6, 13.5)
    box(66, 11, 15, 9, "Замын загвар", "гудамж бүрийн\nхугацаа", "#F2F4F9", MUTED, bold=False)
    box(85.5, 11, 14, 9, "A* хайлт", "хамгийн\nхурдан зам", "#F2F4F9", MUTED, bold=False)
    arrow(61.6, 15.5, 65.6, 15.5, ACCENT)
    arrow(81.6, 15.5, 85.1, 15.5, ACCENT)
    ax.text(50, 38.5, "Байесийн сүлжээ", fontsize=10, color=ACCENT, fontweight="bold", ha="center")
    ax.text(83, 24.5, "сүлжээний гадна", fontsize=8.5, color=MUTED, ha="center")
    ax.plot([0.5, 62.5, 62.5, 0.5, 0.5], [1.5, 1.5, 40, 40, 1.5], color=ACCENT, lw=0.8, ls=(0, (4, 3)))
    fig.savefig(path, bbox_inches="tight"); plt.close(fig)


def _axes_style(ax):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color("#B8BDCC")
    ax.tick_params(colors=MUTED, labelsize=8.5, length=0)
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def fig_roads(n, path):
    """Speed on 1 km of each street type at each city level (ordinal ramp), the Bayes average
    (accent) and the speed limit (dashed)."""
    roads = n["roads"]
    fig, ax = plt.subplots(figsize=(6.6, 3.5), dpi=200)
    h = 0.19
    series = [(l, f"хотын түвшин: {LEVEL_MN[l]}", RAMP[l]) for l in T.LEVEL] + [("avg", "Байесийн дундаж", ACCENT)]
    for i, r in enumerate(roads):
        y = len(roads) - 1 - i
        for j, (key, lab, col) in enumerate(series):
            v = r["ev_kmh"] if key == "avg" else r["kmh"][key]
            yy = y + (1.5 - j) * (h + 0.02)
            ax.barh(yy, v, height=h, color=col, label=lab if i == 0 else None)
            ax.text(v + 0.8, yy, f"{v:.0f}", va="center", fontsize=7.5, color=INK,
                    fontweight="bold" if key == "avg" else "normal")
        ax.plot([r["speed"]] * 2, [y - 0.45, y + 0.45], color=INK, lw=1.4, ls=(0, (2, 2)),
                label="хурдны хязгаар" if i == 0 else None)
    ax.set_yticks(range(len(roads)), [r["label"].replace(" (", "\n(") for r in roads][::-1], fontsize=8, color=INK)
    ax.set_xlabel("хурд, км/ц (1 км, гэрлэн дохиогүй)", fontsize=8, color=MUTED)
    ax.set_xlim(0, max(r["speed"] for r in roads) * 1.12)
    _axes_style(ax)
    ax.legend(loc="upper left", bbox_to_anchor=(1.0, 1.0), fontsize=7.5, frameon=False, labelcolor=INK)
    fig.savefig(path, bbox_inches="tight"); plt.close(fig)


def fig_route(n, path):
    R = n["routes"]
    items = [("Байес (хүлээгдэх)", R["bayes"]["minutes"], ACCENT), ("бага түгжрэл", R["low"]["minutes"], RAMP["low"]),
             ("дунд түгжрэл", R["medium"]["minutes"], RAMP["medium"]), ("их түгжрэл", R["high"]["minutes"], RAMP["high"]),
             ("зөвхөн хурдны хязгаар", R["bayes"]["free"], "#C9CEDB")]
    fig, ax = plt.subplots(figsize=(6.4, 2.4), dpi=200)
    for i, (lab, v, col) in enumerate(items):
        y = len(items) - 1 - i
        ax.barh(y, v, height=0.62, color=col)
        ax.text(v + 0.4, y, f"{v:.1f} мин", va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(items)), [x[0] for x in items][::-1], fontsize=8, color=INK)
    ax.set_xlabel("маршрутын хугацаа, минут", fontsize=8.5, color=MUTED)
    ax.set_xlim(0, max(x[1] for x in items) * 1.18)
    _axes_style(ax)
    fig.savefig(path, bbox_inches="tight"); plt.close(fig)


def fig_drive(n, path):
    fig = plt.figure(figsize=(12, 7.5), dpi=130)
    VD.draw_drive3d(fig, n["drive"], mode="bayes", t=n["drive"]["routes"]["bayes"]["T"] * 0.35)
    fig.savefig(path); plt.close(fig)


# ------------------------------------------------------------------ HTML -> PDF
def img(path, width=640):
    b = base64.b64encode(open(path, "rb").read()).decode()
    return f'<p align="center"><img src="data:image/png;base64,{b}" width="{width}"></p>'


def boxed(kind, inner):
    """A coloured note box; a one-cell table because LibreOffice's HTML import ignores <p> backgrounds."""
    bg, bar = {"warn": ("#FDECEC", "#C0392B"), "key": ("#ECEAF8", "#5B4FA8")}[kind]
    return (f'<table width="100%" cellpadding="6" cellspacing="0" style="margin:6pt 0"><tr>'
            f'<td width="4" bgcolor="{bar}"></td><td bgcolor="{bg}" style="border:none">{inner}</td></tr></table>')


def table(head, rows):
    h = "".join(f"<th>{html.escape(str(x))}</th>" for x in head)
    b = "".join("<tr>" + "".join(f"<td>{x}</td>" for x in r) + "</tr>" for r in rows)
    return f'<table border="1" cellpadding="3" cellspacing="0" width="100%"><tr>{h}</tr>{b}</table>'


def build_html(n, figs):
    ev, p, pr, pcr, R = n["ev"], n["p"], n["pr"], n["pcr"], n["routes"]
    css = ("body{font-family:'DejaVu Sans';font-size:9.5pt;color:#1A1F3D;line-height:1.4}"
           "h1,h2,h3{font-family:'DejaVu Sans'} h1{color:#5B4FA8;font-size:18pt;margin-bottom:2pt}"
           "h2{color:#5B4FA8;font-size:13pt;margin-top:14pt} h3{font-size:10.5pt;margin-top:8pt} th{background:#FFF3B0;font-size:8.5pt} td{font-size:8.5pt}"
           ".warn{background:#FDECEC;border-left:4px solid #C0392B;padding:6px}"
           ".key{background:#ECEAF8;border-left:4px solid #5B4FA8;padding:6px} .note{color:#6B7090;font-size:8pt}"
           "code{font-family:'DejaVu Sans Mono';font-size:8.5pt}")
    H = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>Байесийн сүлжээ, түгжрэл ба маршрут</title>"
         f"<style>{css}</style></head><body>"]
    H.append("<h1>Байесийн сүлжээ, түгжрэл ба хамгийн сайн маршрут</h1>")
    H.append("<p><b>Систем хэрхэн ажилладаг вэ · тайлбар тайлан</b> · У.Жавхлан, Э.Пүрэвдорж · 2026 оны 12-р сар</p>")
    H.append(boxed("warn", "<b>Уншихын өмнө.</b> Байесийн сүлжээг <b>бодит Улаанбаатарын замын хөдөлгөөний өгөгдлөөр "
             "сургаагүй</b>. Сүлжээний бүх магадлал (CPD), гудамж бүрийн суурь түгжрэл, замын ангиллын мэдрэмж k нь "
             "<b>ТААМАГ</b> утга. Бодит өгөгдөл нь зөвхөн OpenStreetMap-ийн замын сүлжээ ба газрууд. Иймд энэ тайлангийн "
             "бүх минут, хурд нь <b>загварын таамаглал</b> бөгөөд хэмжсэн утга биш."))

    # 1
    H.append("<h2>1. Товч хариулт</h2>")
    H.append("<p><b>Асуулт:</b> Naive Bayes аль зам түгжрэлтэй, аль маршрут хамгийн сайныг тооцдог уу?</p>")
    H.append(boxed("key", "<b>Хариулт: үгүй.</b> (1) Төсөл <b>Naive Bayes биш, Байесийн сүлжээ</b> ашигладаг. Naive Bayes "
             "нь нэг ангийг (class) таамагладаг, шинж тэмдгүүдийг тухайн ангид нөхцөлтэйгээр бие биеэсээ хамааралгүй гэж "
             "үздэг явцуу загвар. Манай сүлжээнд ажиглагддаггүй далд <b>эрэлт</b> хувьсагч, хоёр давхар хамаарал бий. "
             "(2) Сүлжээ <b>ганцаараа аль ч асуултад хариулдаггүй</b>: гурван хэсэг дараалан ажилладаг."))
    H.append(table(["Асуулт", "Хэн хариулдаг", "Хэрхэн"], [
        ("Хотын түгжрэл одоо ямар вэ?", "<b>Байесийн сүлжээ</b> (<code>traffic_bn.py</code>)",
         "Цаг, гараг, сургууль, цаг агаараас <b>хотын нэг</b> түгжрэлийн түвшний магадлалыг гаргана"),
        ("Аль гудамж түгжрэлтэй вэ?", "<b>Замын загвар</b> (<code>traffic.py</code>)",
         "Гудамжны түгжрэл = түүний суурь түгжрэл + k × хотын түвшний шилжилт"),
        ("Аль маршрут хамгийн сайн бэ?", "<b>A* хайлт</b> (<code>search.py</code>)",
         "Гудамжны хүлээгдэх хугацааг нэмж, хамгийн хурдан маршрутыг олно"),
    ]))
    H.append(img(figs["net"], 640))
    H.append("<p class='note' align='center'>Зураг 1. Шар: мэдэгдэх оролт; ягаан: сүлжээний дотоод хувьсагч; саарал: "
             "сүлжээний гаднах алхмууд.</p>")

    # 2
    H.append("<h2>2. Байесийн сүлжээ: хотын түгжрэлийн магадлал</h2>")
    H.append(f"<p>Хамтарсан тархалт: <code>P(W)·P(T)·P(D)·P(S)·P(R | T, D, S)·P(C | R, W)</code>, нийт "
             f"{n['n_rows']} CPD мөр, мөр бүрийг гараар шалгаж болно.</p>")
    H.append(table(["Хувьсагч", "Утгууд", "Хаанаас"], [
        ("T цаг", "оргил бус / өглөөний оргил / оройн оргил", "гарах цагаас"),
        ("D гараг", "ажлын өдөр / амралт, баярын өдөр", "хуанли (<code>holidays.csv</code>)"),
        ("S сургууль", "хичээлтэй / амралт", "хуанли (<code>school_breaks.csv</code>)"),
        ("W цаг агаар", "цэлмэг / цас / бороо", "хэрэглэгч оруулна"),
        ("R эрэлт", "бага / дунд / их", "<b>далд</b>: хэзээ ч ажиглагддаггүй"),
        ("C түгжрэл", "бага / дунд / их", "<b>хотын нэг түвшин</b>: бүх гудамжинд нэгэн зэрэг"),
    ]))
    H.append(f"<h3>Жишээ: {DEPART} ({TIME_MN[ev['time']]}, {DAY_MN[ev['day']]}, {SCHOOL_MN[ev['school']]}), "
             f"{WEATHER_MN[WEATHER]}</h3>")
    H.append("<p><b>Алхам 1.</b> Эрэлт: " + ", ".join(f"P(R={LEVEL_MN[r]}) = {pr[r]:.2f}" for r in BN.DEMAND) + ".</p>")
    H.append("<p><b>Алхам 2.</b> Цастай үед эрэлт бүрээс их түгжрэл гарах магадлал: "
             + ", ".join(f"P(C=их | R={LEVEL_MN[r]}, цас) = {pcr[r][2]:.2f}" for r in BN.DEMAND) + ".</p>")
    H.append(f"<p><b>Алхам 3.</b> Эрэлтийн бүх хувилбарыг нэмнэ: <code>P(C=их) = {n['sum_high']} = {p['high']:.2f}</code>.</p>")
    H.append(boxed("key", "<b>Үр дүн:</b> " + ", ".join(f"P(C={LEVEL_MN[l]}) = {p[l]:.0%}" for l in T.LEVEL)
             + ". Энэ бол <b>бүх хотын</b> түвшин: сүлжээ аль гудамж түгжрэлтэйг мэддэггүй."))

    # 3
    sh, k = n["shift"], n["k"]
    H.append("<h2>3. Аль гудамж түгжрэлтэй вэ: замын загвар</h2>")
    H.append(f"<p>Гудамж <i>e</i>-ийн түгжрэл: <code>c<sub>e</sub>(түвшин) = clip(суурь<sub>e</sub> + k<sub>анги</sub> × Δ<sub>түвшин</sub>, 0, "
             f"{T.C_MAX})</code>, энд Δ: бага {sh['low']:+.2f}, дунд {sh['medium']:+.2f}, их {sh['high']:+.2f}; k: "
             + ", ".join(f"{CLASS_MN[c]} {v}" for c, v in k.items())
             + ". Хурд = хязгаар × (1 − 0.7·c), гэрлэн дохионы хүлээлт түгжрэлээр өснө. Сүлжээний магадлалаар "
               "<b>хүлээгдэх хугацааг</b> гаргана: <code>E[t<sub>e</sub>] = Σ<sub>c</sub> P(c)·t<sub>e</sub>(c)</code>.</p>")
    rows = []
    for r in n["roads"]:
        rows.append((r["label"], f"{r['base']:.2f}", f"{CLASS_MN[r['cls']]}, k = {r['k']}",
                     " / ".join(f2(r["c"][l]) for l in T.LEVEL), f2(r["ec"]), f"{r['speed']} → <b>{r['ev_kmh']:.0f}</b>"))
    H.append(table(["Гудамжны төрөл", "Суурь", "Анги, k", "c: бага / дунд / их", "Хүлээгдэх c", "км/ц: хязгаар → дундаж"], rows))
    H.append(img(figs["roads"], 600))
    H.append("<p class='note' align='center'>Зураг 2. Гудамжны төрөл бүрийн хурд хотын түвшин бүрт (тооцоолсон, ТААМАГ "
             "параметрүүдээр). Тасархай зураас: хурдны хязгаар.</p>")
    res = n["base_by"].get(("residential", "0.2"), 0)
    H.append(boxed("warn", f"<b>Чухал.</b> Гудамж хоорондын ялгаа <b>зөвхөн суурь түгжрэлээс</b> ирдэг бөгөөд суурь "
             f"түгжрэлийг зөвхөн замын <b>төрлөөр</b> нь тавьсан: жишээ нь бүх {res:,} хорооллын гудамжинд яг 0.2. Энхтайвны "
             f"өргөн чөлөө ба хотын захын ижил төрлийн зам загварт ижил."))

    # 4
    H.append("<h2>4. Хамгийн сайн маршрут: A* хайлт</h2>")
    H.append("<p>A* гудамж бүрийн хүлээгдэх хугацааг маршрутын дагуу нэмж, хамгийн бага нийлбэртэй маршрутыг олно "
             "(эвристик = шулуун зай / хамгийн их хурд, тул хариу оновчтой). «Хамгийн сайн» гэдэг нь <b>дунджаар хамгийн "
             "хурдан</b> гэсэн утгатай; өнөөдрийн баталгаа биш.</p>")
    H.append(f"<h3>Жишээ маршрут: {html.escape(n['labels'][0])} → {html.escape(n['labels'][1])} (бүх гудамжтай граф, "
             f"{n['nodes']:,} зангилаа)</h3>")
    H.append(table(["Хэрхэн жолоодох", "км", "мин", "дундаж км/ц", "Тайлбар"], [
        ("<b>Байес (хүлээгдэх)</b>", f"{R['bayes']['km']:.1f}", f"<b>{R['bayes']['minutes']:.1f}</b>", f"{R['bayes']['kmh']:.0f}",
         "гудамж бүр хүлээгдэх хугацаагаараа: «хэр хурдан явах ёстой вэ»"),
        ("бага түгжрэл", f"{R['low']['km']:.1f}", f"{R['low']['minutes']:.1f}", f"{R['low']['kmh']:.0f}",
         f"P = {p['low']:.0%}; " + ("өөр, урт боловч хурдан зам" if R["low"]["km"] > R["bayes"]["km"] + 0.3 else "")),
        ("дунд түгжрэл", f"{R['medium']['km']:.1f}", f"{R['medium']['minutes']:.1f}", f"{R['medium']['kmh']:.0f}", f"P = {p['medium']:.0%}"),
        ("их түгжрэл", f"{R['high']['km']:.1f}", f"{R['high']['minutes']:.1f}", f"{R['high']['kmh']:.0f}", f"P = {p['high']:.0%}"),
        ("зөвхөн хурдны хязгаар", f"{R['bayes']['km']:.1f}", f"{R['bayes']['free']:.1f}", "-", "түгжрэл, гэрлэн дохиогүй"),
    ]))
    H.append(f"<p class='note'>Гурван түвшний маршрутыг магадлалаар жигнэсэн дундаж: {n['mix']:.1f} мин "
             f"(<code>calibrate.py</code> энэ тоогоор таамагладаг).</p>")
    H.append(img(figs["route"], 600))
    H.append("<p class='note' align='center'>Зураг 3. Жишээ маршрутын хугацаа (загварын тооцоо, хэмжилт биш).</p>")
    H.append(img(figs["drive"], 660))
    H.append("<p class='note' align='center'>Зураг 4. Visualizer-ийн «3D drive» таб: машин маршрутаар сүлжээний хүлээгдэх "
             "хурдаар явна; гудамжны өнгө = түгжрэл. Доор: хурдны хязгаар ба хүлээгдэх хурд.</p>")

    # 5
    H.append("<h2>5. Өгөгдлийн эх үүсвэр: бодит ба таамаг</h2>")
    H.append(table(["Юу", "Эх үүсвэр", "Бодит уу?"], [
        (f"Замын сүлжээ ({n['edges']:,} хэсэг), хэлбэр, урт, нэр, төрөл, нэг чиглэл, гэрлэн дохио",
         "OpenStreetMap, 2026-11-25/26 нэг удаа татсан (<code>fetch_osm_ub.sh</code>)", "<b>бодит</b>"),
        (f"Газрууд ({n['places']:,}): талбай, их сургууль, худалдааны төв, сургууль, эмнэлэг...", "OpenStreetMap", "<b>бодит</b>"),
        (f"Хурдны хязгаар: {n['speed_tag']:,} хэсэгт OSM-ийн тэмдэглэгээ", "OpenStreetMap", "<b>бодит</b>"),
        (f"Хурдны хязгаар: үлдсэн {n['edges'] - n['speed_tag']:,} хэсэг ({1 - n['speed_tag'] / n['edges']:.0%})",
         "замын төрлийн анхдагч утга", "таамаг"),
        ("Гудамж бүрийн суурь түгжрэл", "замын төрлөөр (<code>assumed_by_class</code>)", "<b>таамаг</b>"),
        (f"Сүлжээний {n['n_rows']} CPD мөр, k, Δ", "гараар тавьсан", "<b>таамаг</b>"),
        ("Баярын өдөр, сургуулийн амралт", "хууль, засгийн шийдвэр, ikon.mn (мөр бүрт эх сурвалж)", "шалгасан"),
        ("Хэмжсэн аяллын хугацаа", "—", "<b>одоогоор байхгүй</b>"),
    ]))

    # 6
    H.append("<h2>6. Сүлжээг хэрхэн сургадаг вэ</h2>")
    H.append("<p>Сургах код бэлэн: <code>calibrate.py</code> аяллын хугацаанаас (<code>trips.csv</code>) CPD-г "
             "<b>EM (expectation–maximisation)</b> аргаар сурна. Аялал зөвхөн «24 минут явсан» гэдгийг хэлдэг, эрэлт ба "
             "түгжрэлийн түвшин хэзээ ч ажиглагддаггүй тул: (E) аялал бүрт эрэлт, түгжрэл ямар байсан магадлалыг тооцох, "
             "(M) хүснэгтийг шинэчлэх, давтах. <b>Дирихлейн prior</b> (α = 10) таамаг хүснэгтийг эхлэл болгон хадгална: мөр "
             "бүр 10 аялал үзсэн мэт тул цөөн аялалтай үед хүснэгт хэт хэлбэлзэхгүй.</p>")
    H.append(boxed("warn", "<b>Одоогийн байдал:</b> сургалтыг зөвхөн <b>синтетик</b> (бид өөрсдөө үүсгэсэн) аялал дээр "
             "туршсан. Бодит хэмжсэн аялал байхгүй тул сүлжээ <b>бодит өгөгдлөөр сураагүй</b>."))

    # 7
    H.append("<h2>7. Загварчлал яагаад бодит биш харагддаг вэ</h2><ol>")
    H.append("<li><b>Гудамж бүр төрлөөрөө ижил.</b> Суурь түгжрэл зөвхөн замын төрлөөс хамаарна; гацдаг гүүр, уулзвар "
             "загварт онцгой биш.</li>")
    H.append(f"<li><b>Түгжрэл хангалттай удаан болж чаддаггүй.</b> Хамгийн их түгжрэлд хурд = хязгаарын {n['floor']:.1%}: "
             f"60 км/ц зам {60 * n['floor']:.0f} км/ц-ээс доош буудаггүй. Явган хүний хурдтай «зогс-яв» түгжрэл загварт боломжгүй.</li>")
    H.append("<li><b>Бүх хот нэг түвшинд.</b> «Их» гэвэл бүх гудамж нэгэн зэрэг түгжирнэ; бодит түгжрэл газар газраа өөр.</li>")
    H.append("<li><b>Уулзварын хүлээлт бараг байхгүй.</b> Зөвхөн гэрлэн дохио хугацаа нэмнэ; уулзварын дараалал, эргэлт тооцогдохгүй.</li>")
    H.append(f"<li><b>Хурдны хязгаарын ихэнх нь таамаг</b> ({1 - n['speed_tag'] / n['edges']:.0%}).</li></ol>")
    H.append("<p>Хүснэгт төгс байсан ч 1–3 дугаар хязгаарлалт загварчлалыг бодит бус харагдуулна: бодит өгөгдлөөр "
             "<b>гудамж бүрийн</b> утгыг тогтоож, загварыг өөрчлөх хэрэгтэй.</p>")

    # 8
    H.append("<h2>8. Цаашид хийх ажил</h2><ol>")
    H.append("<li><b>Өөрсдийн жолоодлогын GPS трек</b> (утасны GPX бичигч): аяллын нийт хугацаа биш, <b>гудамж бүрийн</b> "
             "хурдыг өгнө. 20 аялал хэдэн зуун гудамжийг хэмжинэ. GPX-ийг манай гудамжтай тааруулах импортлогч бичих.</li>")
    H.append("<li><b>100–200 аялал</b> <code>log_trip.py</code>-оор бичих (өөр өөр цаг, өдөр, цаг агаарт), "
             "<code>check_trips.py</code>-оор загвар хаана буруу байгааг харах, <code>calibrate.py</code>-оор сургах.</li>")
    H.append("<li><b>Албан ёсны өгөгдөл:</b> Улаанбаатарын замын хөдөлгөөний удирдлагын төв, нийтийн тээврийн GPS-ээс "
             "их сургуулиар дамжуулан судалгааны хүсэлт гаргах.</li>")
    H.append("<li><b>Загварын засвар:</b> түгжрэлийн доод хурдыг бууруулах; төв болон гүүр, гол уулзварт өөрийн суурь "
             "түгжрэл; «бүс» хувьсагч нэмж нэг бүс түгжрэлтэй, нөгөө нь чөлөөтэй байх боломж олгох.</li></ol>")
    H.append("<p class='note'>Google / Yandex-ийн түгжрэлийн мэдээллийг нүдээр шалгахад ашиглаж болно; харин автоматаар "
             "татах, загвар сургахад ашиглах нь ихэвчлэн тэдний үйлчилгээний нөхцөлтэй зөрчилддөг.</p>")

    H.append("<h2>Хавсралт: ажиллуулах</h2><p><code>python3 visualizer.py --graph ub_full --depart \"2026-12-09 08:15\" "
             "--weather snow --road-class</code> (табууд: «3D drive», «Bayes network (explained)»)<br>"
             "<code>python3 city3d.py --from \"Sukhbaatar Square\" --to airport --depart \"2026-12-09 08:15\" --weather snow --open</code><br>"
             "<code>python3 make_report_bayes.py</code> (энэ тайланг дахин үүсгэнэ)</p>")
    H.append("<p class='note'>Газрын зургийн өгөгдөл © OpenStreetMap contributors (ODbL). Тайлангийн бүх тоог "
             "<code>make_report_bayes.py</code> төслийн кодоос тооцож гаргасан.</p></body></html>")
    return "".join(H)


def to_pdf(src, dst):
    outdir = tempfile.mkdtemp()
    subprocess.run(["soffice", "--headless", "--writer", "--convert-to", "pdf:writer_pdf_Export", "--outdir", outdir, src],
                   check=True, capture_output=True, timeout=300)
    shutil.move(os.path.join(outdir, os.path.splitext(os.path.basename(src))[0] + ".pdf"), dst)
    shutil.rmtree(outdir)


def main():
    n = compute()
    tmp = tempfile.mkdtemp()
    figs = {k: os.path.join(tmp, f"{k}.png") for k in ("net", "roads", "route", "drive")}
    fig_network(figs["net"])
    fig_roads(n, figs["roads"])
    fig_route(n, figs["route"])
    fig_drive(n, figs["drive"])
    src = os.path.join(tmp, "report_bayes_explained.html")
    with open(src, "w", encoding="utf-8") as f:
        f.write(build_html(n, figs))
    to_pdf(src, OUT)
    shutil.rmtree(tmp)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
