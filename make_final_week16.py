"""make_final_week16.py - Week XVI final deck + written final report (Mongolian).

Reads the experiment outputs (results/week15_*.csv, results/week16_*.csv; run
experiments_week15.py and experiments_week16.py first, or pass --run) and runs two
short app.py demos, then builds:

    UBT_final_week16.pptx + final_week16.pdf   13 slides, the Week XII deck design
    final_report_week16.pdf                    written report (HTML -> PDF with LibreOffice)
    results/week16_places_map.png              map used on the places slide

Every SYNTHETIC or ASSUMED number is labelled as such on the slides and in the report.
Needs: soffice (LibreOffice), matplotlib. Map data: OpenStreetMap contributors (ODbL).

    python3 make_final_week16.py          # build from the existing results
    python3 make_final_week16.py --run    # rerun experiments_week15 + experiments_week16 first (~11 min)
"""
import base64
import csv
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)

from make_progress_week13 import set_paras  # noqa: E402
from make_progress_week14 import png_size  # noqa: E402

TEMPLATE = "UBT_progress_week12.pptx"
OUT_PPTX, OUT_PDF, OUT_REPORT = "UBT_final_week16.pptx", "final_week16.pdf", "final_report_week16.pdf"
R = "results"
DEMO_FROM, DEMO_TO = "Sukhbaatar Square", "airport"
SHORT = {"no network (base congestion)": "Сүлжээгүй (суурь түгжрэл)",
         "Week XIII network, assumed CPD": "XIII сүлжээ, таамаг CPD",
         "Week XIII network, learned": "XIII сүлжээ, сурсан",
         "Week XVI network, assumed CPD": "XVI сүлжээ, таамаг CPD",
         "Week XVI network, learned": "XVI сүлжээ, сурсан",
         "Week XVI network, learned + k fitted": "XVI сүлжээ, сурсан + k",
         "SYNTHETIC truth (best possible)": "Үнэн загвар (боломжит хязгаар)",
         "Week XVI network, learned, alpha 30": "XVI сүлжээ, сурсан, α = 30",
         "Week XVI network, learned with observed level": "XVI сүлжээ, сурсан + ажигласан түвшин"}


# ----------------------------- data -----------------------------
def rd(name):
    with open(os.path.join(R, name), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def app(*args):
    return subprocess.run([sys.executable, "app.py", *args], capture_output=True, text=True, check=True).stdout


def demo_runs():
    base = ["--data", "data_ub_full", "--from-place", DEMO_FROM, "--to-place", DEMO_TO, "--road-class"]
    out = {}
    for key, extra in (("snow_morning", ["--weather", "snow", "--depart", "2026-12-03 08:15"]),
                       ("clear_sat_evening", ["--weather", "clear", "--depart", "2026-12-05 18:00"]),
                       ("clear_break_morning", ["--weather", "clear", "--depart", "2026-07-07 08:15"]),
                       ("clear_term_morning", ["--weather", "clear", "--depart", "2026-12-03 08:15"])):
        o = app(*base, *extra)
        m = re.search(r"Cost  : ([\d.]+) min \| expanded (\d+) nodes", o)
        p = re.search(r"P\(congestion low/medium/high\) = ([\d.]+) / ([\d.]+) / ([\d.]+)", o)
        out[key] = dict(text=o, cost=float(m.group(1)), nodes=int(m.group(2)), p_high=float(p.group(3)),
                        frm=re.search(r"From: (.*) = ", o).group(1), to=re.search(r"To  : (.*) = ", o).group(1),
                        snap_to=re.search(r"To  : .* -> node (\S+) \((\d+) m\)", o).groups())
    return out


def collect():
    n = {"cv": rd("week16_cv.csv"), "boot": rd("week16_cv_bootstrap.csv"), "lc": rd("week16_learning_curve.csv"),
         "sens": rd("week16_sensitivity_summary.csv"), "kr": rd("week16_k_recovery.csv"), "pl": rd("week16_places.csv"),
         "e1": rd("week15_osm_search.csv"), "e2": rd("week15_osm_routes.csv"), "e3": rd("week15_expected_time.csv"),
         "ind": rd("week16_cv_independent.csv"), "ind_boot": rd("week16_cv_independent_bootstrap.csv"),
         "audit": rd("week16_places_audit.csv"), "hol": rd("../holidays.csv"), "brk": rd("../school_breaks.csv")}
    n["demo"] = demo_runs()
    return n


def cv(n, world, model):
    return next(r for r in n["cv"] if r["world"] == world and r["model"] == model)


def boot(n, world, a, b):
    return next(r for r in n["boot"] if r["world"] == world and r["model_a"] == a and r["model_b"] == b)


def ind(n, world, model, trips=480):
    return next(r for r in n["ind"] if r["world"] == world and r["model"] == model and int(r["trips"]) == trips)


def ind_boot(n, world, a, b, trips=480):
    return next(r for r in n["ind_boot"] if r["world"] == world and r["model_a"] == a and r["model_b"] == b
                and int(r["trips"]) == trips)


def gain(n):
    """The plain size of the Week XVI gain in the calendar world: (old, new, minutes, seconds, %)."""
    old = float(cv(n, "calendar", "Week XIII network, assumed CPD")["rmse_min"])
    new = float(cv(n, "calendar", "Week XVI network, learned")["rmse_min"])
    return old, new, old - new, (old - new) * 60, 100 * (old - new) / old


def short_url(u):
    """URL without scheme / www (full URLs are in holidays.csv, school_breaks.csv)."""
    return re.sub(r"^https?://(www\.)?", "", u)


def mn(x):
    """+0.05 / −0.04 with a real minus sign."""
    return f"{x:+.2f}".replace("-", "−")


def ci_txt(r):
    return f"{mn(float(r['rmse_diff_min']))} [{mn(float(r['ci95_low']))}, {mn(float(r['ci95_high']))}]"


SHORT["SYNTHETIC oracle (generator mean, best possible)"] = "Үүсгэгчийн дундаж (боломжит хязгаар)"
NEW, OLD_A, OLD_L, NONE = ("Week XVI network, learned", "Week XIII network, assumed CPD", "Week XIII network, learned",
                           "no network (base congestion)")
ORACLE = "SYNTHETIC oracle (generator mean, best possible)"


def places_stat(n, graph, typ):
    return int(next(r for r in n["pl"] if r["graph"] == graph and r["type"] == typ)["places"])


def sens(n, perturbation):
    return next(r for r in n["sens"] if r["perturbation"] == perturbation)


def kr(n, mode, trips):
    return next(r for r in n["kr"] if r["mode"] == mode and int(r["trips"]) == trips)


# ----------------------------- map -----------------------------
def places_map(path):
    """Streets of data_ub_full (thin), places by group, and the demo route."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection

    import places as PL
    import traffic_bn as BN
    from graph import Graph
    from search import astar
    from traffic import apply_conditions
    with open("data_ub_full/nodes.csv", encoding="utf-8") as f:
        pos = {r["id"]: (float(r["lon"]), float(r["lat"])) for r in csv.DictReader(f)}
    box = (106.74, 107.03, 47.83, 47.965)
    inside = lambda p: box[0] <= p[0] <= box[1] and box[2] <= p[1] <= box[3]
    segs = []
    with open("data_ub_full/edges.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            a, b = pos[r["from"]], pos[r["to"]]
            if inside(a) or inside(b):
                segs.append((a, b))
    rows = PL.load("data_ub_full")
    fig, ax = plt.subplots(figsize=(6.6, 4.0), dpi=200)
    ax.add_collection(LineCollection(segs, colors="#C9CBD6", linewidths=0.25))
    groups = [("supermarket", "дэлгүүр", "#B8BCCB", 1.5, lambda r: r["type"] == "supermarket"),
              ("other", "сургууль, эмнэлэг, буудал …", "#E0A100", 3, lambda r: r["type"] not in PL.MAJOR and r["type"] not in ("bus_stop", "supermarket")),
              ("bus_stop", "автобусны буудал", "#5B4FA8", 4, lambda r: r["type"] == "bus_stop"),
              ("major", "томоохон газар", "#C0392B", 9, lambda r: r["type"] in PL.MAJOR)]
    for _, lab, col, size, sel in groups:
        pts = [(r["lon"], r["lat"]) for r in rows if sel(r)]
        ax.scatter([p[0] for p in pts], [p[1] for p in pts], s=size, c=col, label=f"{lab} ({len(pts)})", linewidths=0, zorder=3)
    g = Graph().load("data_ub_full/nodes.csv", "data_ub_full/edges.csv")
    gc = apply_conditions(g, dist=BN.CalendarBN().congestion_dist("snow", "morning_peak", "workday", "term"), by_class=True)
    a, b = PL.resolve(rows, DEMO_FROM)[0], PL.resolve(rows, DEMO_TO)[0]
    p, _, _ = astar(gc, a["node_id"], b["node_id"])
    ax.plot([pos[i][0] for i in p], [pos[i][1] for i in p], color="#1A1F3D", linewidth=2.2, zorder=4, label="жишээ маршрут")
    for r_, txt in ((a, "Сүхбаатарын талбай"), (b, "Нисэх буудал")):
        ax.annotate(txt, (r_["lon"], r_["lat"]), xytext=(4, 4), textcoords="offset points", fontsize=7, color="#1A1F3D",
                    zorder=5, bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85))
    ax.set_xlim(box[0], box[1])
    ax.set_ylim(box[2], box[3])
    ax.set_aspect(1 / 0.67)
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    ax.legend(loc="lower right", fontsize=6.5, frameon=True, framealpha=0.9, markerscale=2)
    ax.text(0.01, 0.01, "© OpenStreetMap contributors, ODbL", transform=ax.transAxes, fontsize=5.5, color="#6B7090")
    fig.tight_layout(pad=0.2)
    fig.savefig(path)
    plt.close(fig)


# ----------------------------- deck -----------------------------
IMG_FRAME = (594360, 1143000, 5212080, 3108960)


def place_image(s, img):
    """Fit `img` into the map frame of a slide-3 copy (keeps aspect ratio, centred)."""
    w_px, h_px = png_size(img)
    fx, fy, fw, fh = IMG_FRAME
    pw, ph = fw, int(fw * h_px / w_px)
    if ph > fh:
        ph, pw = fh, int(fh * w_px / h_px)
    return re.sub(r"<a:off x=\"594360\" y=\"1188720\"/>\s*<a:ext cx=\"5212080\" cy=\"3159343\"/>",
                  f'<a:off x="{fx + (fw - pw) // 2}" y="{fy + (fh - ph) // 2}"/><a:ext cx="{pw}" cy="{ph}"/>', s)


def add_slide_copy(tmp, src_no, new_no, media_name=None):
    """Copy slide `src_no` as slide `new_no` (a slide-3 picture layout gets its own picture file
    `media_name`); no speaker notes. Returns the new presentation rel id."""
    sl = os.path.join(tmp, "ppt/slides")
    shutil.copy(os.path.join(sl, f"slide{src_no}.xml"), os.path.join(sl, f"slide{new_no}.xml"))
    rels = open(os.path.join(sl, f"_rels/slide{src_no}.xml.rels"), encoding="utf-8").read()
    rels = re.sub(r'<Relationship Id="rId\d+" Type="[^"]+/notesSlide" Target="[^"]+"/>', "", rels)
    if media_name:
        rels = rels.replace("../media/image-3-1.png", f"../media/{media_name}")
    open(os.path.join(sl, f"_rels/slide{new_no}.xml.rels"), "w", encoding="utf-8").write(rels)
    ct_path = os.path.join(tmp, "[Content_Types].xml")
    ct = open(ct_path, encoding="utf-8").read()
    ct = ct.replace("</Types>", f'<Override PartName="/ppt/slides/slide{new_no}.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/></Types>')
    open(ct_path, "w", encoding="utf-8").write(ct)
    pr_path = os.path.join(tmp, "ppt/_rels/presentation.xml.rels")
    pr = open(pr_path, encoding="utf-8").read()
    rid = f"rId{200 + new_no}"
    pr = pr.replace("</Relationships>", f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/'
                    f'2006/relationships/slide" Target="slides/slide{new_no}.xml"/></Relationships>')
    open(pr_path, "w", encoding="utf-8").write(pr)
    return rid


def picture_slide(tmp, no, title, img, stats, descr):
    """Fill a slide-3-layout slide: title, picture, three stats (value, label)."""
    p = os.path.join(tmp, f"ppt/slides/slide{no}.xml")
    s = open(p, encoding="utf-8").read()
    s = set_paras(s, "Text 0", [title])
    s = place_image(s, img)
    s = re.sub(r'descr="[^"]*"', f'descr="{escape(descr)}"', s, count=1)
    for i, (v, lab) in enumerate(stats):
        s = set_paras(s, f"Stat {i}", [v], size=3400 if len(v) <= 6 else 2400)
        s = set_paras(s, f"Stat label {i}", [lab])
    open(p, "w", encoding="utf-8").write(s)


def build_deck(n, imgs):
    tmp = tempfile.mkdtemp()
    with zipfile.ZipFile(TEMPLATE) as z:
        z.extractall(tmp)
    rdx = lambda p: open(os.path.join(tmp, p), encoding="utf-8").read()
    wr = lambda p, s: open(os.path.join(tmp, p), "w", encoding="utf-8").write(s)
    d = n["demo"]
    e1 = next(r for r in n["e1"] if r["condition"] == "default")
    pmap = {k: places_stat(n, "data_ub_full", k) for k in ("ALL", "bus_stop", "(median snap m)", "(both MN and EN name)")}
    old_a = cv(n, "calendar", "Week XIII network, assumed CPD")
    new_l = cv(n, "calendar", "Week XVI network, learned")
    none_ = cv(n, "calendar", "no network (base congestion)")
    truth = cv(n, "calendar", "SYNTHETIC truth (best possible)")
    ctrl_old, ctrl_new = cv(n, "no_calendar", "Week XIII network, assumed CPD"), cv(n, "no_calendar", "Week XVI network, learned")
    b_new_old = boot(n, "calendar", "Week XVI network, learned", "Week XIII network, learned")
    s_cpd, s_base = sens(n, "random ±20% (30 draws)"), sens(n, "base congestion x1.2")
    s_k = sens(n, "k (= level shift Δ) x1.2")
    k60, k480 = kr(n, "sampled", 60), kr(n, "sampled", 480)
    e60, e480 = kr(n, "expected", 60), kr(n, "expected", 480)

    # 1 title
    s = rdx("ppt/slides/slide1.xml")
    wr("ppt/slides/slide1.xml", s.replace("Явцийн тайлан · XII долоо хоног", "Эцсийн тайлан · XVI долоо хоног"))

    # 2 done work
    s = rdx("ppt/slides/slide2.xml")
    s = set_paras(s, "Text 0", ["ХИЙГДСЭН АЖИЛ (X–XVI)"])
    for old, badge, task, files in [
        ("X", "XI", "UCS ба A* хайлт, замын граф", "graph.py · search.py · app.py"),
        ("XI", "XV", "Байесийн сүлжээ, бодит OSM граф, E[t]", "traffic.py · data_osm · data_ub_full"),
        ("XII", "XVI", "Хуанлийн сүлжээ, сургалт, газрууд", "traffic_bn.py · places.py · calibrate.py"),
    ]:
        s = set_paras(s, f"Badge text {old}", [badge])
        s = set_paras(s, f"Task {old}", [task])
        s = set_paras(s, f"File {old}", [files])
    wr("ppt/slides/slide2.xml", s)

    # 3 (template slide 4): the new network
    s = rdx("ppt/slides/slide4.xml")
    s = set_paras(s, "Text 0", ["ШИНЭ БАЙЕСИЙН СҮЛЖЭЭ"])
    s = set_paras(s, "UCS title", ["Хувьсагчид"])
    s = set_paras(s, "UCS text", ["Цаг агаар W, цаг T (хуучин)",
                                  "Гараг D: ажлын / амралт, баяр",
                                  "Сургууль S: хичээлтэй / амралт",
                                  "Эрэлт R (далд) → түгжрэл C"])
    s = set_paras(s, "A* title", ["Сургалт (EM)"])
    s = set_paras(s, "A* text", ["T, D, S-ийг гарах цагаас гаргана",
                                 "21 CPD мөр, гараар шалгах боломжтой",
                                 "Аяллын хугацаанаас EM + Дирихле",
                                 "CPD = ТААМАГ (хэмжилт байхгүй)"])
    s = set_paras(s, "Travel time formula", ["P(C | e) = Σ_R P(R | T, D, S) · P(C | R, W)"])
    wr("ppt/slides/slide4.xml", s)

    # 4 (template slide 3): places map
    shutil.copy(imgs["map"], os.path.join(tmp, "ppt/media/image-3-1.png"))
    picture_slide(tmp, 3, "ГАЗАР, ЗОГСООЛУУД", imgs["map"],
                  [(f"{pmap['ALL']}", "нэртэй газар (OSM)"), (f"{pmap['bus_stop']}", "автобусны буудал"),
                   (f"{pmap['(median snap m)']} м", "замд хүрэх медиан зай")],
                  "Улаанбаатарын нэртэй газрууд, гудамжны сүлжээ, жишээ маршрут")

    # 5-8 copies of the picture slide
    g_old, g_new, g_min, g_s, g_pct = gain(n)
    ctrl_b = boot(n, "no_calendar", NEW, OLD_A)
    h_b, f_b = ind_boot(n, "hidden_var", NEW, OLD_L), ind_boot(n, "smooth_form", NEW, OLD_L)
    h_x = ind_boot(n, "hidden_var", NEW, NONE)
    sig = lambda r: "ач холбогдолтой" if r["significant"] == "yes" else "ач холбогдолгүй"
    extra = {}
    for no, key, title, stats, descr in [
        (9, "cv", "АРГЫН ШАЛГАЛТ (СИНТЕТИК)", [
            (f"−{g_min:.2f}", f"RMSE {g_old:.2f} → {g_new:.2f} мин ≈ {g_s:.0f} секунд, {g_pct:.0f}% (СИНТЕТИК)"),
            (f"{float(truth['rmse_min']):.2f}", "үнэн загварын RMSE: доод хязгаар"),
            (mn(float(ctrl_b['rmse_diff_min'])), f"нөлөөгүй ертөнц: XVI арай муу, {sig(ctrl_b)}")],
         "Синтетик аяллын RMSE: хуанлийн нөлөөтэй ба нөлөөгүй ертөнц (BN-ээс үүсгэсэн)"),
        (12, "ind", "СҮЛЖЭЭГҮЙ ҮҮСГЭСЭН ЕРТӨНЦ", [
            (mn(float(h_b['rmse_diff_min'])), f"далд хувьсагч: XVI − XIII, мин; {sig(h_b)}"),
            (mn(float(f_b['rmse_diff_min'])), f"өөр хэлбэр: XVI − XIII, мин; {sig(f_b)}"),
            (mn(float(h_x['rmse_diff_min'])), f"далд: XVI − сүлжээгүй; {sig(h_x)}")],
         "XVI сүлжээний ашиг 95% интервалтай (XIII-тай харьцуулахад хоёулаа сурсан): BN-ээс ба BN-ээс үл хамаарах синтетик ертөнц"),
        (10, "sens", "МЭДРЭМЖ ±20%", [
            (f"{float(s_cpd['time_change_pct_mean']):.1f}%", "CPD санамсаргүй ±20%: хугацаа"),
            (f"{float(s_base['time_change_pct_mean']):.0f}%", "суурь түгжрэл +20%: хугацаа"),
            (f"{float(s_k['time_change_pct_mean']):.1f}%", "k (= Δ) +20%: хугацаа")],
         "Мэдрэмжийн шинжилгээ: хугацаа ба маршрутын өөрчлөлт"),
        (11, "kr", "k: 480+ АЯЛАЛ ХЭРЭГТЭЙ", [
            (f"{float(k480['mean_abs_err_local']):.2f}", f"|алдаа| k орон нутаг, 480 бодитой аялал (60: {float(k60['mean_abs_err_local']):.2f})"),
            (f"{float(e480['mean_abs_err_local']):.2f}", f"идеал аялал, 480 (60: {float(e60['mean_abs_err_local']):.2f}); бодит биш"),
            ("240 → 480+", "XV-ийн «~240» буруу: жишээ граф, идеал аялал")],
         "k-г сэргээх алдаа аяллын тооноос хамаарах нь (СИНТЕТИК)"),
    ]:
        media = f"final-{key}.png"
        shutil.copy(imgs[key], os.path.join(tmp, "ppt/media", media))
        extra[no] = add_slide_copy(tmp, 3, no, media)
        picture_slide(tmp, no, title, imgs[key], stats, descr)

    # 8 (template slide 5): search, final numbers on the OSM graph
    s = rdx("ppt/slides/slide5.xml")
    s = set_paras(s, "Text 0", ["ХАЙЛТ: UCS VS A* (OSM)"])
    total = sum(int(r["optimal_same"].split("/")[1]) for r in n["e1"])
    good = sum(int(r["optimal_same"].split("/")[0]) for r in n["e1"])
    s = set_paras(s, "Optimal count", [f"{good}/{total}"])
    s = set_paras(s, "Optimal label", [f"{e1['pairs']} хос × 5 нөхцөл × хугацаа/зай: UCS = A*"])
    s = set_paras(s, "Saving", [f"−{round(float(e1['reduction_time_pct']))}% / −{round(float(e1['reduction_dist_pct']))}%"])
    s = set_paras(s, "Saving label", ["A*-ийн шалгасан зангилаа: хугацаа / зай (XII, 15 зангилаа: −17% / −34%)"])
    wr("ppt/slides/slide5.xml", s)
    ch = rdx("ppt/charts/chart1.xml")
    ch = ch.replace("<a:t>Дундаж шалгасан зангилаа</a:t>", f"<a:t>Дундаж шалгасан зангилаа (OSM, {e1['pairs']} хос)</a:t>")
    vals = [e1["ucs_nodes_time"], e1["ucs_nodes_dist"], e1["astar_nodes_time"], e1["astar_nodes_dist"]]
    it = iter(vals)
    ch = re.sub(r'(<c:pt idx="[01]"><c:v>)([\d.]+)(</c:v></c:pt>)', lambda m: f"{m.group(1)}{next(it)}{m.group(3)}", ch)
    ch = ch.replace('<c:max val="10"/>', '<c:max val="1000"/>').replace('formatCode="0.0"', 'formatCode="0"')
    wr("ppt/charts/chart1.xml", ch)
    xl = os.path.join(tmp, "ppt/embeddings/Microsoft_Excel_Worksheet1.xlsx")
    with zipfile.ZipFile(xl) as z:
        files = {i: z.read(i) for i in z.namelist()}
    sh = files["xl/worksheets/sheet1.xml"].decode()
    for cell, v in zip(["B2", "B3", "C2", "C3"], vals):
        sh = re.sub(rf'(<c r="{cell}"><v>)[\d.]+(</v>)', rf"\g<1>{v}\g<2>", sh)
    files["xl/worksheets/sheet1.xml"] = sh.encode()
    with zipfile.ZipFile(xl, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in files.items():
            z.writestr(k, v)

    # 9 (template slide 6): demo with places
    s = rdx("ppt/slides/slide6.xml")
    s = s.replace("<a:t>PROTOTYPE: app.py</a:t>", "<a:t>DEMO: ГАЗРЫН НЭРЭЭР</a:t>")
    sm, sat, brk, term = d["snow_morning"], d["clear_sat_evening"], d["clear_break_morning"], d["clear_term_morning"]
    short_name = lambda lab: re.sub(r" / [^\[]*", " ", lab).split(",")[0].replace("  ", " ") + ("]" if "," in lab else "")
    s = set_paras(s, "Terminal text", [
        ("$ python3 app.py --data data_ub_full \\", 0),
        (f'   --from-place "{DEMO_FROM}" --to-place {DEMO_TO} \\', 0),
        ('   --weather snow --depart "2026-12-03 08:15"', 0),
        (f"From: {short_name(sm['frm'])[:42]}", 5),
        (f"To  : {sm['to'].split(' / ')[-1].split(' [')[0][:42]}", 5),
        (f"[XVI] snow, Thu 08:15, term: P(high) {sm['p_high']:.2f}", 6),
        (f"[A*]  {sm['cost']:.2f} min | {sm['nodes']} nodes", 3),
        (" ", 8),
        (f"clear, Thu 08:15 (term) : {term['cost']:.2f} min", 5),
        (f"clear, Tue 08:15 (July) : {brk['cost']:.2f} min", 5),
        (f"clear, Sat 18:00        : {sat['cost']:.2f} min", 5),
        ("WARNING: CPDs are ASSUMPTIONS (stderr)", 9),
    ], size=1100)
    s = set_paras(s, "Options title", ["Шинэ сонголтууд"])
    s = set_paras(s, "Options list", ["--search: нэрээр хайх",
                                      "--from-place / --to-place",
                                      "--places [төрөл]: жагсаалт",
                                      "--depart: огноо, цаг",
                                      "--day, --school, --cpd"])
    wr("ppt/slides/slide6.xml", s)

    # 13 (copy of template slide 7): limitations
    add_slide_copy(tmp, 7, 13)
    s = rdx("ppt/slides/slide13.xml")
    s = set_paras(s, "Text 0", ["ХЯЗГААРЛАЛТ"])
    s = set_paras(s, "Next title", ["Өгөгдөл ба шалгалт"])
    s = set_paras(s, "Next list", ["Бүх аялал СИНТЕТИК: хэмжсэн аялал 0",
                                   "CPD, суурь түгжрэл, k = ТААМАГ",
                                   "E4 үүсгэгч = загварын бүтэц (тойрог)",
                                   "Аргыг шалгасан, УБ-ыг биш"])
    s = set_paras(s, "Risk title", ["Аяллын тоо"])
    s = set_paras(s, "Risk list", ["Сургалт ~2000 аялалд л тусна",
                                   "k: 480+ бодитой аялал",
                                   "100–200 аялал: зөвхөн шалгах",
                                   f"Ашиг ≈ {g_s:.0f} с / {g_pct:.0f}% (синтетик)"])
    wr("ppt/slides/slide13.xml", s)

    # 7 (template slide 7): next actions
    s = rdx("ppt/slides/slide7.xml")
    s = set_paras(s, "Text 0", ["ДАРААГИЙН АЛХАМ"])
    s = set_paras(s, "Next title", ["Хэмжих"])
    s = set_paras(s, "Next list", ["Суурь түгжрэл (хамгийн их нөлөөтэй)",
                                   "Бодит аялал: ажлын өдөр, амралт",
                                   "Аялал бүрт түгжрэлийн өнгө",
                                   "2027 оны сарны баярыг батлах"])
    s = set_paras(s, "Risk title", ["Эхний 100–200 аялал"])
    s = set_paras(s, "Risk list", ["Таамгийг шалгах, сургахгүй",
                                   "CV RMSE ба хазайлтыг харах",
                                   "Ажлын / амралтын өдрөөр задлах",
                                   "Таамаг буруу бол дараа нь сургах"])
    wr("ppt/slides/slide7.xml", s)

    # slide order: 1 2 | 4 (network) 3 (places) | 9 12 10 11 | 5 6 | 13 7 8
    pres = rdx("ppt/presentation.xml")
    rels = rdx("ppt/_rels/presentation.xml.rels")
    rid_of = {int(m.group(2)): m.group(1) for m in re.finditer(r'Id="(rId\d+)"[^>]*Target="slides/slide(\d+)\.xml"', rels)}
    order = [1, 2, 4, 3, 9, 12, 10, 11, 5, 6, 13, 7, 8]
    lst = "".join(f'<p:sldId id="{256 + i}" r:id="{rid_of[no]}"/>' for i, no in enumerate(order))
    pres = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", f"<p:sldIdLst>{lst}</p:sldIdLst>", pres, flags=re.S)
    wr("ppt/presentation.xml", pres)

    notes = {
        1: "Эцсийн тайлан: XVI долоо хоног. Бүх тоо results/ хавтсанд, синтетик утгыг тусгайлан тэмдэглэсэн.",
        2: "XI-XV-ийн ажил дээр XVI-д хуанлийн сүлжээ, сургалт, газрууд, калибровк нэмэгдсэн.",
        3: f"OSM-ийн {pmap['ALL']} нэртэй газар, монгол ба англи нэр хоёулаа ({pmap['(both MN and EN name)']} газарт хоёр нэр).",
        4: "Шинэ хувьсагчдыг гарах цагаас гаргадаг, шинэ өгөгдөл шаардахгүй. CPD нь таамаг хэвээр.",
        5: f"{e1['pairs']} санамсаргүй хос, XII-тэй ижил аргаар. Бүх нөхцөлд UCS = A*.",
        6: "Terminal дээр шууд ажиллуулж үзүүлнэ. Анхааруулга stderr-д гарна.",
        7: "Эхний 100–200 бодит аяллаар таамгийг шалгана; сургалт ба k-г тааруулах нь илүү олон аялал шаардана.",
    }
    for i, t in notes.items():
        path = f"ppt/notesSlides/notesSlide{i}.xml"
        x = rdx(path)
        wr(path, re.sub(r"<a:t>[^<]*[^\d<][^<]*</a:t>", f"<a:t>{escape(t)}</a:t>", x, count=1))

    if os.path.exists(OUT_PPTX):
        os.remove(OUT_PPTX)
    with zipfile.ZipFile(OUT_PPTX, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(tmp, "[Content_Types].xml"), "[Content_Types].xml")
        for root, _, fs in os.walk(tmp):
            for f in fs:
                full = os.path.join(root, f)
                arc = os.path.relpath(full, tmp)
                if arc != "[Content_Types].xml":
                    z.write(full, arc)
    shutil.rmtree(tmp)
    to_pdf(OUT_PPTX, OUT_PDF)
    _ = b_new_old  # used in the report


def to_pdf(src, dst, writer=False):
    outdir = tempfile.mkdtemp()
    cmd = ["soffice", "--headless"] + (["--writer"] if writer else []) + \
          ["--convert-to", "pdf:writer_pdf_Export" if writer else "pdf", "--outdir", outdir, src]
    subprocess.run(cmd, check=True, capture_output=True, timeout=300)
    shutil.move(os.path.join(outdir, os.path.splitext(os.path.basename(src))[0] + ".pdf"), dst)
    shutil.rmtree(outdir)


# ----------------------------- written report -----------------------------
def img_tag(path, width=620):
    b = base64.b64encode(open(path, "rb").read()).decode()
    return f'<p align="center"><img src="data:image/png;base64,{b}" width="{width}"></p>'


def table(head, rows):
    h = "".join(f"<th>{html.escape(str(x))}</th>" for x in head)
    b = "".join("<tr>" + "".join(f"<td>{html.escape(str(x))}</td>" for x in r) + "</tr>" for r in rows)
    return f'<table border="1" cellpadding="2" cellspacing="0" width="100%"><tr>{h}</tr>{b}</table>'


def build_report(n, imgs):
    d = n["demo"]
    e1 = {r["condition"]: r for r in n["e1"]}
    cvr = lambda w: [(SHORT[r["model"]], r["rmse_min"], r["mae_min"], r["bias_min"], r["mape_pct"], r["rmse_workday"],
                      r["rmse_weekend_holiday"]) for r in n["cv"] if r["world"] == w]
    yes = {"yes": "тийм", "no": "үгүй"}
    world_mn = {"calendar": "хуанлийн нөлөөтэй", "no_calendar": "хяналт (нөлөөгүй)"}
    bt = [(world_mn[r["world"]], f"{SHORT[r['model_a']]} − {SHORT[r['model_b']]}", r["rmse_diff_min"],
           f"[{r['ci95_low']}, {r['ci95_high']}]", yes[r["significant"]]) for r in n["boot"]]
    lc = [r for r in n["lc"] if r["metric"].startswith("held-out")]
    lcp = [r for r in n["lc"] if r["metric"].startswith("L1") and "truth" not in r["model"]]
    sizes = sorted({int(r["train_trips"]) for r in lc})
    lc_rows = [(SHORT[m], *[next(r["value"] for r in lc if r["model"] == m and int(r["train_trips"]) == s) for s in sizes])
               for m in dict.fromkeys(r["model"] for r in lc)]
    lcp_rows = [(SHORT[m], *[next(r["value"] for r in lcp if r["model"] == m and int(r["train_trips"]) == s) for s in sizes])
                for m in dict.fromkeys(r["model"] for r in lcp)]
    sens_rows = [(r["perturbation"], r["routes_changed_pct_mean"], r["routes_changed_pct_max"], r["time_change_pct_mean"],
                  r["time_change_pct_max"], r["max_regret_pct"], r["p_high_range"]) for r in n["sens"]]
    kr_rows = [("идеал (E[t] + 5%)" if r["mode"] == "expected" else "бодитой (санамсаргүй түвшин + 10%)", r["trips"],
                f"{r['exact_recoveries']}/{r['runs']}", r["mean_abs_err_local"], r["mean_abs_err_main"], r["mean_abs_err_arterial"])
               for r in n["kr"]]
    pl = {r["type"]: int(r["places"]) for r in n["pl"] if r["graph"] == "data_ub_full"}
    plo = {r["type"]: int(r["places"]) for r in n["pl"] if r["graph"] == "data_osm"}
    top_types = [(t, c) for t, c in pl.items() if not t.startswith("(") and t != "ALL"][:14]
    old_a = cv(n, "calendar", "Week XIII network, assumed CPD")
    new_a = cv(n, "calendar", "Week XVI network, assumed CPD")
    new_l = cv(n, "calendar", "Week XVI network, learned")
    none_ = cv(n, "calendar", "no network (base congestion)")
    truth = cv(n, "calendar", "SYNTHETIC truth (best possible)")
    kfit = cv(n, "calendar", "Week XVI network, learned + k fitted")
    c_old, c_new_a, c_new_l = (cv(n, "no_calendar", m) for m in ("Week XIII network, assumed CPD", "Week XVI network, assumed CPD",
                                                                  "Week XVI network, learned"))
    s_cpd, s_base = sens(n, "random ±20% (30 draws)"), sens(n, "base congestion x1.2")
    s_k, s_worse = sens(n, "k (= level shift Δ) x1.2"), sens(n, "CPD worse: P(high) x1.2, P(low) x0.8")
    e3 = n["e3"]
    sm, sat, brk, term = d["snow_morning"], d["clear_sat_evening"], d["clear_break_morning"], d["clear_term_morning"]
    css = ("body{font-family:'DejaVu Sans';font-size:9.5pt;color:#1A1F3D;line-height:1.35}"
           "h1,h2,h3{font-family:'DejaVu Sans'} h1{color:#5B4FA8;font-size:20pt;margin-bottom:2pt}"
           "h2{color:#5B4FA8;font-size:13pt;margin-top:14pt} h3{font-size:10.5pt;margin-top:8pt} th{background:#FFF3B0;font-size:8.5pt} td{font-size:8.5pt}"
           ".warn{background:#FDECEC;border-left:4px solid #C0392B;padding:5px} .note{color:#6B7090;font-size:8pt}"
           "code{font-family:'DejaVu Sans Mono';font-size:8.5pt} td p,th p{margin:0}")
    H = []
    H.append(f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>Улаанбаатарын маршрутын хайлт · Эцсийн тайлан</title>"
             f"<style>{css}</style></head><body>")
    H.append("<h1>Улаанбаатарын маршрутын хайлт · Эцсийн тайлан</h1>")
    H.append("<p><b>XVI долоо хоног</b> · У.Жавхлан, Э.Пүрэвдорж · 2026 оны 12-р сар</p>")
    H.append("<p class='warn'><b>Уншихын өмнө.</b> Замын геометр, урт, ангилал, нэг чиглэлтэй зам, нэр, гэрлэн дохио, газрууд нь "
             "OpenStreetMap-ийн <b>бодит</b> өгөгдөл. Харин суурь түгжрэл, Байесийн сүлжээний бүх CPD, k ба Δ, гэрлэн дохионы хүлээлт "
             "нь <b>ТААМАГ</b> утга. Төсөлд хэмжсэн аялал <b>байхгүй</b>; иймд алдааны бүх тоо <b>СИНТЕТИК</b> аялал дээр гарсан: аргыг синтетик өгөгдөл дээр шалгасан бөгөөд "
             "арга ажиллаж байгааг харуулна, бодит Улаанбаатарын түгжрэлтэй таарч байгааг харуулахгүй.</p>")
    H.append("<p class='warn'><b>Залруулга (XV долоо хоногийн дүгнэлт).</b> «k-г тогтооход ~240 аялал хангалттай» гэсэн тоо "
             "15 зангилаат <i>жишээ</i> граф дээр, <i>идеал</i>, СИНТЕТИК аялал дээр гарсан байсан. Идеал аялал гэдэг нь аялал бүрийн "
             "хугацаа = мэдэгдэж буй загварын хүлээгдэх утга E[t] + 5% шуугиан; өөрөөр хэлбэл аялал бүр k-ийн тухай бараг яг "
             "тэгшитгэл болно. Бодит аялал тухайн өдрийн <i>санамсаргүй</i> түгжрэлтэй тааралддаг (нэг аялал сул, нөгөө нь "
             "түгжрэлтэй) — энэ санамсаргүй байдал хугацааны алдааны гол хэсэг болж k-ийн нөлөөг дардаг. Бодит OSM граф дээр ийм "
             "«бодитой» синтетик аялалтай k-г тааруулахад <b>480-аас олон</b> аялал хэрэгтэй (480 аялалд ч яг таарсангүй, §5.6). "
             f"Иймд <code>calibrate.py</code> k-г зөвхөн {480}+ аялалтай үед тааруулна.</p>")

    H.append("<h2>1. Товч агуулга</h2><ul>")
    tot = sum(int(r["optimal_same"].split("/")[1]) for r in n["e1"])
    good = sum(int(r["optimal_same"].split("/")[0]) for r in n["e1"])
    H.append(f"<li>UCS ба A* нь бодит OSM граф дээр ижил оновчтой зардал өгдөг ({e1['default']['pairs']} хос × 5 нөхцөл × "
             f"хугацаа/зай: {good}/{tot}); "
             f"A* шалгах зангилааг хугацаагаар −{e1['default']['reduction_time_pct']}%, зайгаар −{e1['default']['reduction_dist_pct']}% цөөрүүлнэ.</li>")
    H.append("<li>Шинэ Байесийн сүлжээнд <b>гараг</b> (ажлын / амралт, баярын өдөр), <b>сургуулийн улирал</b>, далд <b>эрэлт</b> хувьсагч "
             "нэмсэн. Эдгээрийг гарах цагаас гаргадаг тул шинэ өгөгдлийн эх үүсвэр шаардахгүй. 21 CPD мөр гараар шалгагдана.</li>")
    g_old, g_new, g_min, g_s, g_pct = gain(n)
    hb, fb = ind_boot(n, "hidden_var", NEW, OLD_A), ind_boot(n, "smooth_form", NEW, OLD_A)
    hb_l, fb_l = ind_boot(n, "hidden_var", NEW, OLD_L), ind_boot(n, "smooth_form", NEW, OLD_L)
    cb = boot(n, "no_calendar", NEW, OLD_A)
    yesno = lambda r: "ач холбогдолтой" if r["significant"] == "yes" else "ач холбогдолгүй"
    H.append(f"<li><b>Аргыг синтетик өгөгдөл дээр шалгасан</b> (бодит аялал байхгүй). Хуанлийн нөлөөтэй синтетик ертөнцөд хадгалсан "
             f"аяллын RMSE {g_old:.2f} → {g_new:.2f} мин: <b>{g_min:.2f} мин ≈ {g_s:.0f} секунд, {g_pct:.0f}%</b> сайжирсан "
             f"(XIII таамаг → XVI сурсан). Хуанлийн нөлөөгүй ертөнцөд шинэ сүлжээ бага зэрэг <b>муу</b> "
             f"({float(cb['rmse_diff_min']):+.2f} мин, 95% интервал [{float(cb['ci95_low']):+.2f}, {float(cb['ci95_high']):+.2f}]), "
             f"ялгаа {yesno(cb)}.</li>")
    hx = ind_boot(n, "hidden_var", NEW, NONE)
    H.append(f"<li><b>Тойрог шалгалтаас ангид ертөнц.</b> Дээрх ертөнцүүдийг загвартай ижил бүтэцтэй сүлжээнээс үүсгэсэн. Байесийн "
             f"сүлжээгүйгээр үүсгэсэн хоёр ертөнцөд (сүлжээнд байхгүй далд хувьсагч; өөр функцийн хэлбэр), 480 аялал, 95% интервал: "
             f"зөвхөн <b>бүтцийн</b> ашиг (XVI − XIII, хоёулаа сурсан) {ci_txt(hb_l)} мин ({yesno(hb_l)}) ба {ci_txt(fb_l)} мин "
             f"({yesno(fb_l)}). Далд хувьсагчтай ертөнцөд XVI сүлжээгүй загвараас {ci_txt(hx)} мин — {yesno(hx)}. "
             "Таамаг CPD-тэй хоёр сүлжээ хоёулаа энд хазайлттай; ихэнх ашгийг <i>сургалт</i> өгнө (§5.3).</li>")
    H.append(f"<li>Мэдрэмжийн шинжилгээ: CPD-г санамсаргүй ±20% өөрчлөхөд хугацаа дунджаар {s_cpd['time_change_pct_mean']}% өөрчлөгдөнө, "
             f"харин суурь түгжрэлийг +20% болгоход {s_base['time_change_pct_mean']}%. <b>Хамгийн түрүүнд хэмжих ёстой нь суурь түгжрэл.</b></li>")
    H.append(f"<li>OSM-оос {pl['ALL']} нэртэй газар (автобусны буудал {pl['bus_stop']}, сургууль {pl.get('school', 0)}, эмнэлэг "
             f"{pl.get('hospital', 0)} …) гаргаж, гудамжны сүлжээнд холбосон (медиан зай {pl['(median snap m)']} м). "
             "Монгол, англи нэрээр алдаа зөвшөөрч хайна.</li></ul>")

    H.append("<h2>2. Өгөгдөл: бодит ба таамаг</h2>")
    H.append(table(["Зүйл", "Төлөв", "Эх сурвалж"], [
        ("Замын геометр, урт, ангилал, нэг чиглэл, нэр, гэрлэн дохио", "БОДИТ", "OpenStreetMap, 2026-11-25/26"),
        ("Нэртэй газрууд, автобусны буудал", "БОДИТ", "OpenStreetMap (data_osm_raw/*.json)"),
        ("Хурдны хязгаар", "бодит / таамаг", "OSM maxspeed байвал, эс бөгөөс ангиллын утга"),
        ("Суурь түгжрэл (base_congestion)", "ТААМАГ", "замын ангиллаар"),
        ("P(W), P(T), бүх CPD, Δ, k, гэрлэн дохионы хүлээлт", "ТААМАГ", "шинжээчийн маягийн таамаг, кодонд тайлбартай"),
        ("P(D), P(S)", "тооцсон", "2026 оны хуанлиас тоолсон"),
        ("Баярын өдөр, сургуулийн амралт (2026, 2026–2027 хичээлийн жил)", "БОДИТ / unverified",
         "holidays.csv, school_breaks.csv: мөр бүр эх сурвалжтай"),
        ("15 зангилаат жишээ граф (nodes.csv)", "ШАЛГААГҮЙ", "XII долоо хоногийн жишээ"),
        ("Аяллын хугацаа (results/trips_synthetic_week16.csv)", "СИНТЕТИК", "мэдэгдэж буй загвараас үүсгэсэн"),
    ]))

    H.append("<h3>2.1 Хуанли: эх сурвалж</h3>")
    H.append("<p>Баяр ба сургуулийн амралтыг мэдээний сайтад нийтлэгдсэн Засгийн газрын шийдвэр (ikon.mn), Wikipedia, officeholidays.com-оос "
             "авав. Нэг л хоёрдогч эх сурвалжтай, эсвэл эх сурвалжууд зөрсөн огноог <b>unverified</b> гэж тэмдэглэж, ашиглаагүй "
             "(<code>CALENDAR_UNVERIFIED=1</code> үед л ашиглана). Хуанлийн файл хоосон, эсвэл тухайн оны огноо байхгүй бол программ "
             "анхааруулга өгнө.</p>")
    hol_g = {}
    for r in n["hol"]:
        k_ = (r["name"].split(" day ")[0].split(" (")[0], r["date"][:4], r["kind"], r["status"], r["source_url"])
        hol_g.setdefault(k_, []).append(r["date"][5:])
    H.append(table(["Нэр", "Он", "Огноо (сар-өдөр)", "Төрөл", "Төлөв", "Эх сурвалж"],
                   [(k_[0], k_[1], ", ".join(v), {"holiday": "амралт", "workday": "ажлын"}[k_[2]], k_[3], short_url(k_[4])) for k_, v in hol_g.items()]))
    H.append(table(["Сургуулийн амралт", "Эхлэх", "Дуусах", "Төлөв", "Эх сурвалж"],
                   [(r["name"], r["start"], r["end"], r["status"], short_url(r["source_url"])) for r in n["brk"]]))
    H.append("<p class='note'>2026 оны 1–5-р сарын сургуулийн амралт (2025–2026 хичээлийн жил) файлд байхгүй: тэдгээр өдөр "
             "«хичээлтэй» гэж тооцогдоно. Зуны амралт: 6-р сарын 16 – 8-р сарын 31 (хичээлийн жил 9/1 – 6/15).</p>")
    H.append("<h2>3. Арга</h2><h3>3.1 Граф ба хайлт</h3>")
    H.append("<p>Ирмэгийн хугацаа = урт / (хурд · (1 − 0.7·c)) · 60 мин (+ гэрлэн дохио 0.25·(1 + 2c) мин). A*-ийн эвристик = шулуун зай / "
             "графын хамгийн их хурд (бүх гудамжны граф дээр ALT landmark-ийн хязгаар нэмэгдэнэ). c ≤ 0.95 тул ирмэг бүр шулуун зай / хамгийн "
             "их хурднаас бага зарцуулахгүй, иймд эвристик тогтвортой (consistent) — шинэ сүлжээ дээр ч ирмэг бүрт шалгасан.</p>")
    H.append("<h3>3.2 Байесийн сүлжээ: XIII → XVI</h3>")
    H.append(table(["", "XIII (traffic.py)", "XVI (traffic_bn.py)"], [
        ("Хувьсагч", "W цаг агаар, T цаг, C түгжрэл", "W, T, D гараг, S сургууль, R эрэлт (далд), C"),
        ("Бүтэц", "P(C | W, T)", "P(R | T, D, S) · P(C | R, W)"),
        ("CPD мөр", "9", "12 + 9 = 21"),
        ("Оролт", "--weather, --time", "--depart (огноо+цаг) эсвэл --day, --school; --cpd"),
        ("Сургалт", "байхгүй (XVI-д EM нэмсэн)", "EM, Дирихлегийн өмнөх тархалт (α = 10)"),
    ]))
    H.append("<p>Ажлын өдөр + хичээлтэй үед P(R | T) бараг диагональ тул шинэ сүлжээ XIII-ийн хүснэгтийг 0.05-аас бага зөрүүтэй давтана. "
             "Амралтын өдөр өглөөний оргил байхгүй (ажилд явах хүн цөөн), сургуулийн амралтад өглөөний эрэлт буурна гэсэн бичсэн дүрмээр "
             "бусад мөрийг тогтоосон. Улиралыг нэмээгүй (цаг агаар ажиглагддаг тул түүгээр дамжина), төвийн бүсийн туг нэмээгүй "
             "(хэмжилтгүйгээр k ба суурь түгжрэлээс ялгах боломжгүй).</p>")
    H.append("<h3>3.3 Сургалт ба калибровк</h3>")
    H.append("<p>Аяллаас зөвхөн хугацаа мэдэгдэнэ, R ба C далд. EM: E-алхамд q(r, c) ∝ P(r | t, d, s) · P(c | r, w) · "
             "N(log y; log t(c), σ²), энд t(c) нь бүх зам c түвшинд байхад хамгийн хурдан маршрутын хугацаа. M-алхамд "
             "θ = (хүлээгдэх тоо + α·θ₀) / (мөрийн тоо + α) — Дирихле(1 + α·θ₀) өмнөх тархалттай MAP. k-г сүлжээ тогтмол үед "
             "маршрутыг тогтоож grid-ээр хайж, дараа нь маршрутыг шинэчилнэ (k өөрчлөгдөхгүй болтол). Аяллын таамаг: "
             "E[мин] = Σ_c P(c | e) · t(c).</p>")

    H.append("<h2>4. Газрууд, зогсоолууд</h2>")
    H.append(f"<p>OSM-ийн 3 файлаас нэртэй {pl['(raw OSM elements)']} элемент → давхардал арилгасны дараа {pl['(after dedup)']} "
             f"(ижил нэр, төрөл, 150 м дотор; талбай бол 400 м). data_ub_full дээр {pl['ALL']} газар үлдсэн "
             f"(замаас 1500 м-ээс хол {pl['(dropped: > 1500 m from graph)']}), data_osm (зөвхөн гол зам) дээр {plo['ALL']}. "
             f"Замд хүрэх зай: медиан {pl['(median snap m)']} м, 90% нь ≤ {pl['(90% snap m)']} м. Станц болсон газар "
             "(жишээ нь нисэх онгоцны буудал) өөрт нь үйлчилдэг уулзварт холбогдоно. Хоёр хэлээр нэртэй: "
             f"{pl['(both MN and EN name)']}.</p>")
    H.append(table(["Төрөл", "Тоо"], top_types))
    H.append("<h3>4.1 Газруудын аудит</h3>")
    H.append("<p>Тайлан ба илтгэлд гарч буй <b>4 936</b> газар нь <code>data_ub_full/places.csv</code>-аас (бүх гудамжны граф). "
             "Гол замын граф <code>data_osm</code> дээр газар цөөн, замаас хол. <code>snap_warning</code> багана нь замын зангилаа "
             "150 м-ээс хол бол «yes»; <code>--search</code>, <code>--places</code>, <code>--from-place/--to-place</code> үед анхааруулга гарна.</p>")
    H.append(table(["Граф", "Зангилаа", "Газар", "Медиан, м", "p95, м", "Макс, м", "> 150 м", "> 500 м",
                    "Зангилаа хуваалцсан газар", "Хамгийн том бүлэг"],
                   [(r["graph"], r["graph_nodes"], r["places"], r["median_snap_m"], r["p95_snap_m"], r["max_snap_m"],
                     r["snap_warning_over_150m"], r["over_500m"], f"{r['places_sharing_node']} ({r['shared_groups']} бүлэг)",
                     f"{r['largest_group']} ({r['largest_group_node']})") for r in n["audit"]]))
    H.append("<p>Нэг зангилаанд олон газар холбогдох нь ихэвчлэн нэг байрны доорх жижиг дэлгүүрүүд "
             "(data_ub_full дээр хамгийн том бүлэг нь 12 дэлгүүр). Маршрутын хувьд зөв: тэд ижил уулзвараас эхэлнэ.</p>")
    H.append("<p><b>Граф томруулах боломж.</b> <code>data_ub_full</code> нь орон нутгийн OSM татан авалтын (47.80–48.00 N, "
             "106.65–107.15 E) бүх тээврийн замыг аль хэдийн ашигласан. Үлдсэн нь: 201 <i>living_street</i> (26 км) ба Нисэх онгоцны "
             "буудлын хурдны замын 2 хэсэг (11 км). Хурдны зам татан авалт дотор нэг чиглэлтэй мухар зам болох тул (налуу зам, "
             "үргэлжлэл нь гадна) холбогдсон хэсэгт орохгүй. Living street-ийг нэмсэн нэмэлт граф <code>data_ub_full_ls</code> "
             "(<code>make_ub_graph.py --living-street</code>; хурд 20 км/ц, түгжрэл 0.15 = ТААМАГ) нь анхааруулгатай газрыг "
             "193-аас 156 болгоно. Үүнээс илүү бүрхэц (гэр хороолол, service зам, Налайх) авахад илүү том OSM татан авалт хэрэгтэй; "
             "зам, газар зохиож нэмээгүй.</p>")
    H.append(img_tag(imgs["map"], 600))
    H.append("<p>Хайлт кирилл үсгийг латинаар хөрвүүлж (ү→u, ө→o, х→h), давхар үсэг, зай, цэг таслалыг үл хайхарна: "
             "<code>sukhbaatar square</code>, <code>Сүхбаатарын талбай</code> хоёулаа Сүхбаатарын талбайг; <code>naran tuul</code> нь "
             "Нарантуул захыг; <code>МУИС</code> нь Монгол Улсын Их Сургуулийг; <code>train station</code> нь галт тэрэгний буудлыг олно.</p>")

    H.append("<h2>5. Туршилт ба үр дүн</h2>")
    H.append("<h3>5.1 Хайлт (E1, OSM граф, 500 хос)</h3>")
    H.append(table(["Нөхцөл", "UCS / A* зангилаа (хугацаа)", "UCS / A* (зай)", "Ижил оновчтой"],
                   [(c, f"{r['ucs_nodes_time']} / {r['astar_nodes_time']} (−{r['reduction_time_pct']}%)",
                     f"{r['ucs_nodes_dist']} / {r['astar_nodes_dist']} (−{r['reduction_dist_pct']}%)", r["optimal_same"])
                    for c, r in e1.items()]))
    H.append(f"<p>E[t] ба t(E[c]): E[t] дунджаар +{min(float(r['avg_cost_increase_pct']) for r in e3)}…"
             f"+{max(float(r['avg_cost_increase_pct']) for r in e3)}% өндөр, маршрут хамгийн ихдээ "
             f"{max(float(r['routes_different_pct']) for r in e3)}% хосод өөр (XV-тэй ижил).</p>")
    H.append("<h3>5.2 Аргын шалгалт: синтетик өгөгдөл (E4, 480 аялал, 5-fold)</h3>")
    H.append("<p class='warn'>Энэ хэсгийн бүх тоо СИНТЕТИК: аргыг шалгасан, Улаанбаатарын нарийвчлалыг биш. Мөн E4-ийн ертөнцүүдийг "
             "XVI сүлжээтэй <b>ижил бүтэцтэй</b> Байесийн сүлжээнээс үүсгэсэн тул шалгалт тойрог (circular) — үүнийг §5.3 засна.</p>")
    H.append("<p class='note'>Хоёр синтетик “үнэн” ертөнц: (а) хуанлийн нөлөөтэй, таамгаас өөр; (б) хяналт — гараг, сургууль нөлөөгүй. "
             "Аялал бүрийн түгжрэлийн түвшинг үнэн загвараас санамсаргүй сугалж, 10% хэмжилтийн шуугиан нэмсэн. RMSE, MAE минутаар, "
             "wd = ажлын өдөр, we = амралт/баяр.</p>")
    hd = ["Загвар", "RMSE", "MAE", "Хазайлт", "MAPE %", "RMSE wd", "RMSE we"]
    H.append("<p><b>(а) Хуанлийн нөлөөтэй ертөнц</b></p>" + table(hd, cvr("calendar")))
    H.append("<p><b>(б) Хяналт: нөлөөгүй ертөнц</b></p>" + table(hd, cvr("no_calendar")))
    H.append(img_tag(imgs["cv"], 600))
    H.append("<p>Хос bootstrap (2000 давталт), RMSE-ийн зөрүү ба 95% интервал:</p>")
    H.append(table(["Ертөнц", "Харьцуулалт", "Δ RMSE, мин", "95% интервал", "Ач холбогдолтой"], bt))
    H.append(f"<p><b>Тайлбар.</b> Хуанлийн нөлөөтэй ертөнцөд XVI сүлжээ XIII-аас {g_min:.2f} мин (≈ {g_s:.0f} секунд, "
             f"{g_pct:.0f}%) бага алдаатай, үнэн загварт ({truth['rmse_min']}) бараг хүрнэ; хамгийн их ялгаа амралтын өдрийн аялалд "
             f"({old_a['rmse_weekend_holiday']} → {new_l['rmse_weekend_holiday']}). Сүлжээгүй загвараас ({none_['rmse_min']}) "
             f"боломжит хамгийн их ашиг нь зөвхөн {float(none_['rmse_min']) - float(truth['rmse_min']):.2f} мин: аялал бүр ямар "
             "түгжрэлтэй тааралдахыг ямар ч загвар мэдэхгүй. Хяналтын ертөнцөд шинэ сүлжээ "
             f"{float(c_new_a['rmse_min']) - float(c_old['rmse_min']):+.2f} мин (таамаг CPD), сурсны дараа "
             f"{float(c_new_l['rmse_min']) - float(c_old['rmse_min']):+.2f} мин — нөлөө байхгүй үед бага зэрэг алдагдал. "
             f"k-г нэмж тааруулах нь ({kfit['rmse_min']}) сайжруулаагүй: 384 сургалтын аялал, санамсаргүй түвшин бүхий "
             "өгөгдөлд k ба CPD бие биеийг орлох тул хэт тааруулалт гарна.</p>")
    H.append("<h3>5.3 Байесийн сүлжээнээс үл хамаарах ертөнц (E9, СИНТЕТИК)</h3>")
    H.append("<p>E4-ийн тойргийг арилгахын тулд аяллыг ямар ч Байесийн сүлжээгүйгээр үүсгэв: түгжрэлийн тасралтгүй эрчим x "
             "(0 = бага, 1 = дунд, 2 = их), хугацаа нь гурван түвшний хугацааны хооронд лог-шугаман. "
             "<b>(а) Далд хувьсагч</b>: хуанли, цаг агаарын нөлөөнөөс гадна сүлжээнд <i>байхгүй</i> гурван шалтгаан — аяллын нэг үзүүр "
             "төвөөс 2.5 км дотор (+0.7), халаалт/утааны улирал 11–2-р сар (+0.3), баасан гарагийн орой (+0.4). "
             "<b>(б) Өөр функцийн хэлбэр</b>: эрэлт нь цагийн гөлгөр функц (оргил 08:24, 18:12 — 07:30/10:00/17:00/20:30 хуваалтыг "
             "огтолно), x = 2·logistic(…), өөрөөр хэлбэл гурван түвшний холимог биш. Бүх параметр ТААМАГ, зөвхөн туршилтад. "
             "«Хязгаар» мөр нь үүсгэгчийн өөрийн дундаж (аялал бүрийн азаас бусдыг мэддэг) — ямар ч загвар үүнээс доош буухгүй.</p>")
    for w, title in (("hidden_var", "(а) Далд хувьсагчтай ертөнц"), ("smooth_form", "(б) Өөр функцийн хэлбэртэй ертөнц")):
        for nn in (480, 1920):
            rows_ = [(SHORT[r["model"]], r["rmse_min"], r["mae_min"], r["bias_min"], r["rmse_workday"], r["rmse_weekend_holiday"])
                     for r in n["ind"] if r["world"] == w and int(r["trips"]) == nn]
            H.append(f"<p><b>{title}, {nn} аялал</b>" + (" (k тааруулаагүй)" if nn > 480 else "") + "</p>")
            H.append(table(["Загвар", "RMSE", "MAE", "Хазайлт", "RMSE wd", "RMSE we"], rows_))
    H.append(img_tag(imgs["ind"], 600))
    H.append("<p>Хос bootstrap (2000 давталт), RMSE-ийн зөрүү, мин, 95% интервал:</p>")
    wn = {"hidden_var": "далд хувьсагч", "smooth_form": "өөр хэлбэр"}
    H.append(table(["Ертөнц", "Аялал", "Харьцуулалт", "Δ RMSE", "95% интервал", "Ач холбогдолтой"],
                   [(wn[r["world"]], r["trips"], f"{SHORT[r['model_a']]} − {SHORT[r['model_b']]}", r["rmse_diff_min"],
                     f"[{r['ci95_low']}, {r['ci95_high']}]", yes[r["significant"]]) for r in n["ind_boot"]]))
    hn, fn_ = ind(n, "hidden_var", NEW), ind(n, "smooth_form", NEW)
    ho, fo = ind(n, "hidden_var", ORACLE), ind(n, "smooth_form", ORACLE)
    hx, fx = ind(n, "hidden_var", NONE), ind(n, "smooth_form", NONE)
    hb19, fb19 = ind_boot(n, "hidden_var", NEW, OLD_L, 1920), ind_boot(n, "smooth_form", NEW, OLD_L, 1920)
    hxb = ind_boot(n, "hidden_var", NEW, NONE)
    hxa, fxa = ind(n, "hidden_var", OLD_A), ind(n, "smooth_form", OLD_A)
    H.append(f"<p><b>Тайлбар.</b> (1) <b>Бүтэц.</b> Хоёр сүлжээг хоёуланг нь сургаад харьцуулахад XVI-ийн ашиг бага: далд хувьсагчтай "
             f"ертөнцөд {ci_txt(hb_l)} мин ({yesno(hb_l)}; 1920 аялалд {ci_txt(hb19)}, {yesno(hb19)}), өөр хэлбэрт {ci_txt(fb_l)} "
             f"({yesno(fb_l)}; 1920 аялалд {ci_txt(fb19)}). Үүсгэгч өөр байхад ч хуанлийн хувьсагч бага зэрэг тусалж байна, "
             f"гэхдээ ≈ {abs(float(hb_l['rmse_diff_min'])) * 60:.0f}–{abs(float(fb_l['rmse_diff_min'])) * 60:.0f} секунд. "
             f"(2) <b>Таамаг CPD.</b> Энэ ертөнцүүдэд таамаг хүснэгт хазайлттай: XIII таамаг сүлжээгүй загвараас ч муу "
             f"(далд: {float(hxa['rmse_min']):.2f} vs {float(hx['rmse_min']):.2f}; хэлбэр: {float(fxa['rmse_min']):.2f} vs "
             f"{float(fx['rmse_min']):.2f}); XVI − XIII таамаг = {ci_txt(hb)} ба {ci_txt(fb)} мин гэсэн том ялгааны ихэнх нь "
             f"сургалтаас (хазайлт ≈ 0 болно), бүтцээс биш. (3) <b>Сүлжээгүйтэй харьцуулахад</b> далд хувьсагчтай ертөнцөд XVI "
             f"сурсан {ci_txt(hxb)} мин — 480 аялалд {yesno(hxb)}. (4) Үүсгэгчийн хязгаар хүртэл зай их хэвээр: далд ертөнцөд "
             f"XVI {float(hn['rmse_min']):.2f} vs {float(ho['rmse_min']):.2f}; сүлжээнд байхгүй шалтгааныг (төв, сар, баасан гараг) "
             "ямар ч сүлжээ сурахгүй. <b>Дүгнэлт:</b> E4-ийн «XVI нь XIII-аас сайн» гэдэг нь зөвхөн тойрог шалгалтын үр дүн биш "
             "боловч ашиг нь бага (секундээр), 480 аялалд заримдаа ач холбогдолгүй. Бодит аялалд ч мөн адил бага байх магадлалтай.</p>")
    H.append("<h3>5.4 Сурах муруй (E5, СИНТЕТИК)</h3>")
    H.append(table(["Загвар (RMSE, мин)"] + [f"{s} аялал" for s in sizes], lc_rows))
    H.append(table(["Загвар: P(C | e)-ийн L1 алдаа"] + [f"{s} аялал" for s in sizes], lcp_rows))
    H.append(img_tag(imgs["lc"], 600))
    lv = lambda m, nn: float(next(r["value"] for r in lcp if r["model"] == m and int(r["train_trips"]) == nn))
    rm = lambda m, nn: float(next(r["value"] for r in lc if r["model"] == m and int(r["train_trips"]) == nn))
    big = max(sizes)
    H.append(f"<p><b>Тайлбар.</b> Энэ синтетик ертөнцийн үнэн CPD нь таамгаас зөвхөн 5 мөрөөр ялгаатай тул таамаг XVI сүлжээ аль хэдийн "
             f"ойрхон (L1 = {lv('Week XVI network, assumed CPD', 480):.3f}). Аяллын хугацаанаас л суралцахад 480 аялалд алдаа "
             f"{lv('Week XVI network, learned', 480):.3f}, {big} аялалд {lv('Week XVI network, learned', big):.3f} — сайн таамгийг "
             f"{big} аялалд ч давж чадаагүй: 21 мөр × олон нөхцөлд хуваагдахад ховор нөхцөл (жишээ нь амралтын өдрийн орой, "
             "сургуулийн амралт) цөөн аялалтай үлдэнэ. Бүтцийн хувьд буруу XIII сүлжээ сурснаар сайжирна "
             f"({lv('Week XIII network, assumed CPD', 480):.3f} → {lv('Week XIII network, learned', big):.3f}), гэхдээ XVI-ийн "
             f"таамагт хүрэхгүй. Аялал бүрт харсан түгжрэлийн түвшинг тэмдэглэх нь бага зэрэг тусална ({big} аялалд "
             f"{lv('Week XVI network, learned with observed level', big):.3f}); α = 30 нь энд илүү сайн боловч энэ нь үнэн нь таамагт "
             "ойр байхаар зохиосон ертөнцөөс шалтгаалсан тул α-г бодит аяллын cross-validation-оор сонгох хэрэгтэй "
             "(<code>calibrate.py --alpha</code>). Хадгалсан аяллын RMSE-ээр сурсан XVI сүлжээ таамгийг зөвхөн "
             f"{big} аялалд л бага зэрэг давна ({rm('Week XVI network, assumed CPD', big):.3f} → "
             f"{rm('Week XVI network, learned', big):.3f} мин); 480 ба түүнээс цөөн аялалд давахгүй. Бодит УБ-д таамаг хэр зөв нь тодорхойгүй: таамаг буруу байх тусам сургалтын ач "
             "холбогдол өснө.</p>")
    H.append("<h3>5.5 Мэдрэмжийн шинжилгээ ±20% (E6, OSM граф, 300 хос × 4 нөхцөл)</h3>")
    H.append(table(["Өөрчлөлт", "Маршрут өөрчлөгдсөн % (дундаж)", "(макс)", "Хугацаа % (дундаж)", "(макс)",
                    "Хуучин маршрутын алдагдал % (макс)", "P(өндөр)"], sens_rows))
    H.append(img_tag(imgs["sens"], 600))
    H.append(f"<p><b>Тайлбар.</b> CPD-ийн «таамгийн эрсдэл» хязгаартай: санамсаргүй ±20% нь хугацааг дунджаар {s_cpd['time_change_pct_mean']}%, "
             f"системтэйгээр «муу» тал руу {s_worse['time_change_pct_mean']}% өөрчилнө; маршрут өөрчлөгдөх ч хуучин маршрутаар явбал "
             f"хамгийн ихдээ {s_cpd['max_regret_pct']}% л удаашрана. k (= Δ, учир нь зөвхөн k·Δ үржвэр орно) +20%: "
             f"{s_k['time_change_pct_mean']}%. Суурь түгжрэл +20%: {s_base['time_change_pct_mean']}%, маршрутын "
             f"{s_base['routes_changed_pct_mean']}% өөрчлөгдөнө — хамгийн эрсдэлтэй таамаг.</p>")
    H.append("<h3>5.6 k-г аяллын тоогоор сэргээх (E7, СИНТЕТИК, бодит OSM граф)</h3>")
    H.append(table(["Хувилбар", "Аялал", "Яг таарсан", "|алдаа| орон нутаг", "гол", "тойруу"], kr_rows))
    H.append(img_tag(imgs["kr"], 600))
    e480, k480 = kr(n, "expected", 480), kr(n, "sampled", 480)
    H.append(f"<p><b>Залруулга.</b> XV долоо хоногийн «~240 аялал» гэсэн дүгнэлтийг <b>буцааж авав</b>: тэр нь 15 зангилаат жишээ граф "
             f"дээр, идеал (E[t] + 5%) синтетик аялал дээр гарсан. Бодит OSM граф дээр идеал аялалд 480 аялалд k бүрэн сэргэнэ "
             f"({e480['exact_recoveries']}/{e480['runs']}), харин аялал бүр санамсаргүй түгжрэлтэй тааралдах бодитой хувилбарт "
             f"480 аялалд ч орон нутгийн замын k-ийн алдаа {float(k480['mean_abs_err_local']):.2f} "
             f"({k480['exact_recoveries']}/{k480['runs']} яг таарсан). Иймд k-д <b>480-аас олон бодитой аялал</b> хэрэгтэй; "
             "идеал ба бодит аяллын ялгаа нь аялал бүрийн санамсаргүй түгжрэлийн түвшин.</p>")
    H.append("<h3>5.7 Demo</h3>")
    H.append(f"<p><code>app.py --data data_ub_full --from-place \"{DEMO_FROM}\" --to-place {DEMO_TO} --road-class</code>: "
             f"{sm['frm']} → {sm['to']}.</p>")
    H.append(table(["Нөхцөл", "P(өндөр)", "Хугацаа, мин", "Шалгасан зангилаа"], [
        ("цас, пүрэв 08:15, хичээлтэй", f"{sm['p_high']:.2f}", f"{sm['cost']:.2f}", sm["nodes"]),
        ("цэлмэг, пүрэв 08:15, хичээлтэй", f"{term['p_high']:.2f}", f"{term['cost']:.2f}", term["nodes"]),
        ("цэлмэг, мягмар 08:15, 7-р сар (амралт)", f"{brk['p_high']:.2f}", f"{brk['cost']:.2f}", brk["nodes"]),
        ("цэлмэг, бямба 18:00", f"{sat['p_high']:.2f}", f"{sat['cost']:.2f}", sat["nodes"]),
    ]))
    H.append("<p class='note'>Хугацаа нь ТААМАГ CPD-тэй загварын тооцоо, хэмжилт биш.</p>")

    H.append("<h2>6. Хязгаарлалт</h2><ul>"
             "<li><b>Өгөгдөл синтетик.</b> Хэмжсэн аялал, түгжрэлийн өгөгдөл байхгүй: CPD, суурь түгжрэл, k, Δ, гэрлэн дохионы "
             "хүлээлт бүгд таамаг. Алдааны бүх тоо СИНТЕТИК аялал дээр: аргыг шалгана, Улаанбаатарын бодит "
             "нарийвчлалыг биш.</li>"
             "<li><b>Үүсгэгч ба загвар ижил бүтэцтэй (E4).</b> Үндсэн шалгалтын аяллыг XVI сүлжээтэй ижил бүтэцтэй сүлжээнээс үүсгэсэн "
             "тул XVI-ийн давуу тал хэтэрхий өөдрөг гарах эрсдэлтэй; §5.3-ийн үл хамаарах ертөнц үүнийг хэсэгчлэн шалгана.</li>"
             f"<li><b>Ашиг бага.</b> Хамгийн сайн тохиолдолд {g_old:.2f} → {g_new:.2f} мин (≈ {g_s:.0f} секунд, {g_pct:.0f}%); "
             "хуанлийн нөлөөгүй ертөнцөд XVI бага зэрэг муу, ялгаа ач холбогдолгүй.</li>"
             "<li><b>Сургалт</b> сайн таамгийг ~2000 аялалд л давсан (§5.4).</li>"
             "<li><b>k</b>-г тааруулахад 480-аас олон бодитой аялал хэрэгтэй (§5.6); XV-ийн «~240» тоо хүчингүй.</li>"
             "<li><b>100–200 бодит аялал</b> нь таамгийг <i>шалгахад</i> (RMSE, хазайлт, ажлын / амралтын өдрөөр) л хүрэлцэнэ, "
             "CPD эсвэл k-г сургахад хүрэлцэхгүй.</li>"
             "<li><b>Хуанли:</b> 2027 оны сарны баярууд (Цагаан сар, Бурхан багшийн, Чингис хааны өдөр) unverified, ашиглаагүй; "
             "2026 оны 1–5-р сарын сургуулийн амралт файлд байхгүй.</li>"
             "<li>Эргэлтийн хориг, уулзварын эргэлтийн саатал, зогсоол хайх хугацаа, осол тооцоогүй.</li>"
             "<li>OSM-ийн жижиг газрын бүрхэц жигд биш; «дэлгүүр»-ийн ихэнх нь жижиг ТҮЦ; 193 газар замын зангилаанаас 150 м-ээс хол; "
             "граф орон нутгийн OSM татан авалтын хүрээгээр хязгаарлагдана.</li></ul>")
    H.append("<h2>7. Дүгнэлт ба дараагийн алхам</h2><ol>"
             "<li><b>Суурь түгжрэлийг хэмжих.</b> Мэдрэмжийн шинжилгээгээр хамгийн их нөлөөтэй. 10–20 гол замыг ажлын өдрийн "
             "оргил бус цагт машинаар туулж, хугацааг бүртгэх (эсвэл газрын зургийн «ердийн түгжрэл»-ийн өнгийг уншиж) — замын ангилал бүрээр.</li>"
             "<li><b>Бодит аялал хэмжих.</b> trips_template.csv-ийн дагуу: ажлын өдрийн өглөө, орой; амралтын өдөр; сургуулийн "
             "амралтын өглөө — CPD мөр бүр өөрийн нөхцөлийн аяллаас л суралцана; аялал бүрт газрын зургийн түгжрэлийн өнгийг "
             "(congestion багана) тэмдэглэ. Синтетик туршилтаар сайн таамгийг давахад ~2000 аялал, k-г тогтооход 480-аас олон аялал "
             "хэрэгтэй тул эхний 100–200 аяллаар эхлээд таамгийг <i>шалгах</i> (cross-validation-ий RMSE, хазайлт), дараа нь "
             "сургах. Жижиг (tertiary) гудамж ба тойруу замаар явсан аяллыг хоёуланг нь оруул. "
             "<code>calibrate.py trips.csv --data data_ub_full --save …</code>.</li>"
             "<li><b>Хуанлийг баталгаажуулах.</b> 2027 оны Цагаан сар, Бурхан багшийн ба Чингис хааны өдрийг Засгийн газрын шийдвэрээр "
             "шалгаж, holidays.csv-ийн status-ыг verified болгох; 2026 оны 1–5-р сарын сургуулийн амралтыг нэмэх.</li></ol>")
    H.append("<h2>Хавсралт: ажиллуулах</h2>"
             "<p><code>python3 run_tests.py</code> — бүх тест (9 багц); <code>python3 experiments_week16.py</code> — E4–E9; "
             "<code>python3 make_final_week16.py</code> — энэ тайлан ба илтгэл; <code>python3 app.py --data data_ub_full</code> — "
             "харилцах цэс. Дэлгэрэнгүй: README.md, ANALYSIS.md.</p>"
             "<p class='note'>Газрын зургийн өгөгдөл © OpenStreetMap contributors, ODbL 1.0.</p></body></html>")
    tmp = tempfile.mkdtemp()
    src = os.path.join(tmp, "final_report_week16.html")
    with open(src, "w", encoding="utf-8") as f:
        f.write("".join(H))
    to_pdf(src, OUT_REPORT, writer=True)
    shutil.rmtree(tmp)


def main():
    if "--run" in sys.argv:
        import experiments_week15
        import experiments_week16
        experiments_week15.main()
        experiments_week16.main()
    n = collect()
    imgs = {"map": f"{R}/week16_places_map.png", "cv": f"{R}/week16_cv.png", "sens": f"{R}/week16_sensitivity.png",
            "ind": f"{R}/week16_cv_independent.png",
            "kr": f"{R}/week16_k_recovery.png", "lc": f"{R}/week16_learning_curve.png"}
    places_map(imgs["map"])
    build_deck(n, imgs)
    build_report(n, imgs)
    print(f"wrote {OUT_PPTX}, {OUT_PDF}, {OUT_REPORT}")


if __name__ == "__main__":
    main()
