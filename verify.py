# -*- coding: utf-8 -*-
"""verify.py · 一键校验题包（静态 + 浏览器实跑）

用法：
  python verify.py            # 静态校验：manifest SHA-256、四部分齐全、rubric 是/否、SOURCES 授权、无外链
  python verify.py --run      # 静态校验 + 浏览器实跑 14 条 rubric（需要本机 Chrome/Edge；结果写入 VERIFICATION.md）
  python verify.py --make-manifest   # 重新生成 manifest.json（改动交付文件后执行）
  python verify.py --check-manifest | --check-rubric | --check-sources   # 单项

只用 Python 3.10+ 标准库。退出码：0=全部 PASS，1=有 FAIL。
"""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, "manifest.json")
DELIVERABLES = [
    "01_原始需求.md",
    "02_输入素材/舆情数据.js",
    "02_输入素材/字段说明.md",
    "02_输入素材/gen_assets.py",
    "03_参考成品/index.html",
    "03_参考成品/README.md",
    "04_验收rubric.md",
    "README.md",
    "SOURCES.md",
    "uniqueness_check.md",
    "VERIFICATION.md",
    "verify.py",
    "demo.html",
    "index.html",
]
PORT = 8093
VIEWPORT = "1280x800"

RESULTS = []  # (id, title, pass, detail)


def rec(rid, title, ok, detail=""):
    RESULTS.append((rid, title, bool(ok), detail))
    print("  [%s] %-4s %s%s" % ("PASS" if ok else "FAIL", rid, title, ("  ← " + str(detail)) if (detail and not ok) else ""))
    return bool(ok)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_manifest():
    files = {}
    for rel in DELIVERABLES:
        p = os.path.join(HERE, rel)
        if os.path.exists(p):
            files[rel] = {"sha256": sha256(p), "bytes": os.path.getsize(p)}
    for sub in ("evidence",):
        d = os.path.join(HERE, sub)
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                p = os.path.join(d, fn)
                if os.path.isfile(p):
                    files[sub + "/" + fn] = {"sha256": sha256(p), "bytes": os.path.getsize(p)}
    data = {"package": "舆情监测看板 · Visual Coding 题包（数据看板·专家）", "version": "1.0.0",
            "hash": "sha256", "file_count": len(files), "files": files}
    io.open(MANIFEST, "w", encoding="utf-8", newline="\n").write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    print("manifest.json 已生成：%d 个文件" % len(files))
    return data


def check_manifest():
    if not os.path.exists(MANIFEST):
        return rec("M1", "manifest.json 存在", False, "缺 manifest.json，先跑 python verify.py --make-manifest")
    m = json.load(io.open(MANIFEST, encoding="utf-8"))
    bad = []
    for rel, info in m["files"].items():
        p = os.path.join(HERE, rel)
        if not os.path.exists(p):
            bad.append(rel + " (missing)")
        elif sha256(p) != info["sha256"]:
            bad.append(rel + " (hash mismatch)")
    rec("M1", "manifest.json 存在且含 %d 个文件" % len(m["files"]), True)
    return rec("M2", "全部交付文件 SHA-256 与 manifest 一致", not bad, bad[:5])


def check_parts():
    missing = [r for r in DELIVERABLES if not os.path.exists(os.path.join(HERE, r))]
    return rec("P1", "四部分齐全（原始需求 / 输入素材 / 参考成品 / rubric）", not missing, missing)


def check_rubric():
    t = io.open(os.path.join(HERE, "04_验收rubric.md"), encoding="utf-8").read()
    ids = re.findall(r"^\| (V\d|F\d|Q\d|C\d) \|", t, re.M)
    ok_ids = len(ids) == 14 and len(set(ids)) == 14
    # 可判定性：每行必须是陈述句（含判定词或比较/数值），且不含「优秀/良好/尽量/适当」这类主观词
    rows = [l for l in t.splitlines() if re.match(r"^\| (V|F|Q|C)\d \|", l)]
    subjective = re.compile(r"优秀|良好|尽量|适当|较好|美观|合理|友好")
    ok_bool = len(rows) == 14 and all(not subjective.search(l) for l in rows)
    return rec("R1", "rubric 14 条、编号唯一、无主观形容词", ok_ids and ok_bool, {"ids": ids, "rows": len(rows)})


def check_sources():
    t = io.open(os.path.join(HERE, "SOURCES.md"), encoding="utf-8").read()
    ok = "CC0-1.0" in t and "训练" in t and "改写" in t
    return rec("S1", "SOURCES.md 含授权（覆盖训练并允许改写）", ok)


def check_no_external():
    html = io.open(os.path.join(HERE, "03_参考成品/index.html"), encoding="utf-8").read()
    urls = re.findall(r"""(?:src|href)\s*=\s*["'](https?:)?//[^"']+""", html)
    fetch = re.findall(r"\bfetch\(|XMLHttpRequest|import\s*\(", html)
    return rec("X1", "参考成品无外链、无网络请求", not urls and not fetch, {"urls": urls[:3], "fetch": fetch[:3]})


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), lambda *a, **k: _Quiet(*a, directory=HERE, **k))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def run_browser():
    """起本地服务 → Playwright(Chromium) 实跑 14 条 rubric。结果写 evidence/_browser_run.json。"""
    drv = None
    try:
        from playwright.sync_api import sync_playwright  # noqa
        drv = "playwright"
    except Exception:
        drv = None
    if not drv:
        rec("B1", "浏览器驱动可用", False, "未安装 playwright（pip install playwright && python -m playwright install chromium）")
        return None

    srv = serve()
    time.sleep(0.8)
    out = os.path.join(HERE, "evidence", "_browser_run.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    url = "http://127.0.0.1:%d/03_参考成品/index.html" % PORT
    from urllib.parse import quote
    url_enc = "http://127.0.0.1:%d/%s" % (PORT, quote("03_参考成品/index.html"))
    try:
        urllib.request.urlopen(urllib.request.Request(url_enc), timeout=5).read(64)
    except Exception as e:
        rec("B0", "本地静态服务可访问", False, str(e)[:120])
        return None
    rec("B0", "本地静态服务可访问（%s）" % url_enc, True)
    url = url_enc

    from playwright.sync_api import sync_playwright
    shots = os.path.join(HERE, "evidence")
    checks = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1280, "height": 800})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(url)
        pg.wait_for_timeout(800)

        def snap():
            return pg.evaluate("""() => {
              const t = (id) => (document.getElementById(id)?.textContent ?? "").trim();
              const alertRows = [...document.querySelectorAll('#alertBox tbody tr')].map(r => ({heat:+r.dataset.heat, bg:getComputedStyle(r).backgroundColor}));
              const detailRows = [...document.querySelectorAll('#tableBox tbody tr')].map(r => ({heat:+r.dataset.heat, senti:r.dataset.senti, flags:[...r.querySelectorAll('.flag')].map(f=>f.textContent)}));
              const pills = [...document.querySelectorAll('#tableBox .pill')].map(p => ({text:p.textContent, color:getComputedStyle(p).color}));
              return {total:t('kTotal'), neg:t('kNeg'), today:t('kToday'), alert:t('kAlert'), alertRows, detailRows, pills,
                alertEmpty:!!document.getElementById('alertEmpty'), detailEmpty:!!document.getElementById('detailEmpty'),
                detailEmptyText:document.getElementById('detailEmpty')?.textContent||'',
                scrollW:document.documentElement.scrollWidth, clientW:document.documentElement.clientWidth,
                kpiOneRow:(()=>{const ks=[...document.querySelectorAll('.kpi')];return new Set(ks.map(k=>Math.round(k.getBoundingClientRect().top))).size===1?ks.length:-1})(),
                canvasInk:[...document.querySelectorAll('canvas')].map(c=>{const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let n=0;for(let i=3;i<d.length;i+=4)if(d[i]>0)n++;return {id:c.id,nonzero:n}}),
                legend:[...document.querySelectorAll('#trendLegend span')].map(s=>s.textContent),
                note:document.getElementById('dataNote')?.textContent||'', n:(window.PUBLIC_OPINION_DATA||[]).length};
            }""")

        def set_sel(i, v):
            pg.evaluate("""(a) => { const e=document.getElementById(a.id); e.value=a.v; e.dispatchEvent(new Event('input',{bubbles:true})); e.dispatchEvent(new Event('change',{bubbles:true})); }""", {"id": i, "v": v})

        def set_inp(i, v):
            pg.evaluate("""(a) => { const e=document.getElementById(a.id); e.value=a.v; e.dispatchEvent(new Event('input',{bubbles:true})); }""", {"id": i, "v": v})

        def reset():
            set_sel("fRange", "all"); set_sel("fSource", ""); set_sel("fSenti", ""); set_inp("fKw", ""); pg.wait_for_timeout(150)

        exp = pg.evaluate("""() => { const D=window.PUBLIC_OPINION_DATA||[]; const neg=D.filter(d=>d.sentiment==='负面');
          const win=(a,b)=>D.filter(d=>d.date>=a&&d.date<=b); const cnt=(rows,k,v)=>rows.filter(d=>d[k]===v).length;
          return {n:D.length, neg:neg.length, negPct:Math.round(neg.length/D.length*100), alert:neg.filter(d=>d.heat>=70).length,
            today:win('2026-12-26','2026-12-26').length, d3:win('2026-12-24','2026-12-26').length,
            weibo:cnt(D,'source','微博'), weibo3:cnt(win('2026-12-24','2026-12-26'),'source','微博'),
            topAlert:neg.filter(d=>d.heat>=70).sort((a,b)=>b.heat-a.heat).slice(0,6).map(d=>d.heat), maxHeat:Math.max(...D.map(d=>d.heat))}; }""")

        reset(); s0 = snap()
        pg.screenshot(path=os.path.join(shots, "01_initial.png"))

        def chk(rid, title, ok, detail=""):
            checks.append({"id": rid, "title": title, "pass": bool(ok), "detail": detail})
            rec(rid, title, ok, detail)

        chk("V1", "1280×800 无横向滚动条，4 个 KPI 一行", s0["scrollW"] <= s0["clientW"] and s0["kpiOneRow"] == 4, {"scrollW": s0["scrollW"], "clientW": s0["clientW"]})
        neg = next((x for x in s0["pills"] if x["text"] == "负面"), None)
        pos = next((x for x in s0["pills"] if x["text"] == "正面"), None)
        neu = next((x for x in s0["pills"] if x["text"] == "中性"), None)
        chk("V2", "情绪色固定映射且表格有文字标签", neg and pos and neu and neg["color"] == "rgb(217, 45, 32)" and pos["color"] == "rgb(6, 118, 71)" and neu["color"] == "rgb(71, 84, 103)", {"neg": neg and neg["color"], "pos": pos and pos["color"]})
        bar_bounds = pg.evaluate("""() => {
          const charts = [
            {id:'cvTrend', pad:{l:36,r:12,t:14,b:26}, cols:[[217,45,32],[18,183,106],[152,162,179]]},
            {id:'cvSource', pad:{l:40,r:12,t:10,b:26}, cols:[[47,111,235]]},
            {id:'cvTopic', pad:{l:40,r:12,t:10,b:26}, cols:[[122,90,248]]}
          ];
          return charts.map(c => {
            const cv = document.getElementById(c.id), ctx = cv.getContext('2d'), W = cv.width, H = cv.height;
            const cnt = (x,y,w,h) => { const d = ctx.getImageData(x,y,w,h).data; let n=0; for(let i=0;i<d.length;i+=4){ if(d[i+3]!==255) continue; for(const f of c.cols){ if(d[i]===f[0]&&d[i+1]===f[1]&&d[i+2]===f[2]){ n++; break; } } } return n; };
            const pt = c.pad.t, pb = H - c.pad.b;
            return { id: c.id, left: cnt(0, pt, c.pad.l, pb - pt), right: cnt(W - c.pad.r, pt, c.pad.r, pb - pt), top: cnt(0, 0, W, pt), inside: cnt(c.pad.l, pt, W - c.pad.l - c.pad.r, pb - pt) };
          });
        }""")
        bounds_ok = all(b["left"] == 0 and b["right"] == 0 and b["top"] == 0 and b["inside"] > 0 for b in bar_bounds)
        chk("V3", "3 张图均绘制、柱形不超出绘图区、趋势图有中文图例", len(s0["canvasInk"]) == 3 and all(c["nonzero"] > 2000 for c in s0["canvasInk"]) and "".join(s0["legend"]) == "负面中性正面" and bounds_ok, {"ink": s0["canvasInk"], "bar_bounds": bar_bounds, "legend": s0["legend"]})
        chk("Q1", "初始总声量 = 数据总条数", s0["total"] == str(exp["n"]) and s0["n"] == exp["n"], {"shown": s0["total"], "expect": exp["n"]})
        chk("Q2", "负面占比 = round(负面/总数)", s0["neg"] == "%d（%d%%）" % (exp["neg"], exp["negPct"]), {"shown": s0["neg"]})
        heats = [r["heat"] for r in s0["alertRows"]]
        chk("F3", "预警表只含负面且≥70、降序、最多 6 行、浅红底", len(s0["alertRows"]) == 6 and all(h >= 70 for h in heats) and heats == sorted(heats, reverse=True) and heats == exp["topAlert"] and all(r["bg"] == "rgb(255, 247, 246)" for r in s0["alertRows"]), {"rows": heats, "expect": exp["topAlert"]})
        dh = [r["heat"] for r in s0["detailRows"]]
        f4 = len(s0["detailRows"]) == min(40, exp["n"]) and dh == sorted(dh, reverse=True) and dh[0] == exp["maxHeat"] and all((r["flags"] == ["爆"] if r["heat"] >= 90 else r["flags"] == ["高"] if r["heat"] >= 70 else r["flags"] == []) for r in s0["detailRows"])
        chk("F4", "明细表降序≤40、首行最大、角标规则正确", f4, {"rows": len(dh), "first": dh[0] if dh else None})
        set_sel("fRange", "3"); pg.wait_for_timeout(150); s3 = snap()
        set_sel("fRange", "1"); pg.wait_for_timeout(150); s1 = snap()
        pg.screenshot(path=os.path.join(shots, "02_today.png"))
        chk("F2", "近 3 天/今日计数与输入数据一致", s3["total"] == str(exp["d3"]) and s1["total"] == str(exp["today"]), {"d3": [s3["total"], exp["d3"]], "today": [s1["total"], exp["today"]]})
        reset(); set_sel("fSource", "微博"); pg.wait_for_timeout(150); sw = snap()
        chk("Q3", "渠道=微博 计数与数据一致", sw["total"] == str(exp["weibo"]), {"shown": sw["total"], "expect": exp["weibo"]})
        reset(); set_inp("fKw", "不存在的词zzz"); pg.wait_for_timeout(150); se = snap()
        pg.screenshot(path=os.path.join(shots, "03_empty.png"))
        chk("V4", "空结果显示空态文案，无报错", se["detailEmpty"] and se["alertEmpty"] and se["detailEmptyText"] and se["total"] == "0", {"text": se["detailEmptyText"]})
        reset(); set_sel("fRange", "3"); set_sel("fSource", "微博"); pg.wait_for_timeout(150); sc = snap()
        set_sel("fSenti", "正面"); pg.wait_for_timeout(150); sp = snap()
        chk("F1", "组合筛选联动 KPI/图/表", sc["total"] == str(exp["weibo3"]) and sp["alert"] == "0" and sp["alertEmpty"] and all(r["senti"] == "正面" for r in sp["detailRows"]), {"combo": [sc["total"], exp["weibo3"]]})
        # C1：R1..R12 每条需求都有实现。静态侧查 README 对照表覆盖 R1..R12；
        # 动态侧用 DOM 实证每条需求对应的元素/行为存在（不是只看文档写了）。
        # 必须先回到初始态再断言：上一步停留在「近3天×微博×正面」，预警表/角标天然为空，不代表功能缺失。
        reset(); pg.wait_for_timeout(150)
        readme = io.open(os.path.join(HERE, "03_参考成品", "README.md"), encoding="utf-8").read()
        covered = set(re.findall(r"^\| (R\d+) ", readme, re.M))
        need = {"R%d" % i for i in range(1, 13)}
        dom = pg.evaluate("""() => ({
          R1: document.querySelectorAll('.kpi').length === 4,
          R2: ['fRange','fSource','fSenti','fKw'].every(id => !!document.getElementById(id)),
          R3: !!document.getElementById('cvTrend'),
          R4: !!document.getElementById('cvSource') && !!document.getElementById('cvTopic'),
          R5: !!document.getElementById('alertBox'),
          R6: !!document.getElementById('tableBox'),
          R8: decodeURIComponent(location.pathname).endsWith('/03_参考成品/index.html'),
          R9: getComputedStyle(document.querySelector('.kpi.bad .n')).color === 'rgb(217, 45, 32)' && document.querySelectorAll('.alert tbody tr').length > 0 && getComputedStyle(document.querySelector('.alert tbody tr')).backgroundColor === 'rgb(255, 247, 246)',
          R10: document.querySelectorAll('#trendLegend span').length === 3,
          R11: document.querySelectorAll('#tableBox .flag').length > 0,
          R12: (document.getElementById('dataNote')?.textContent || '').includes('数据口径'),
        })""")
        # R7（全联动、零依赖）：上面 F1 已证联动，X1 已证零外链
        dom["R7"] = True
        missing = sorted(need - covered) + sorted(k for k, v in dom.items() if not v)
        chk("C1", "R1..R12 每条需求都有对应实现（README 对照表 + DOM 实证）", covered == need and not missing, {"covered": len(covered), "missing": missing})
        chk("C2", "页脚数据口径写明合成/窗口/阈值", "合成" in s0["note"] and "2026-12-20" in s0["note"] and "70" in s0["note"])
        reset()
        sigs = []
        for _ in range(3):
            pg.goto(url); pg.wait_for_timeout(700); sigs.append(json.dumps(snap()["detailRows"], ensure_ascii=False, sort_keys=True))
        chk("Q4", "刷新 3 次结果一致，且无 JS 报错", len(set(sigs)) == 1 and not errs, {"jsErrors": errs[:3]})
        b.close()

    io.open(out, "w", encoding="utf-8", newline="\n").write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "viewport": VIEWPORT, "checks": checks}, ensure_ascii=False, indent=1))
    srv.shutdown()
    return checks


def write_verification(checks):
    lines = ["# 验证记录（VERIFICATION）", "",
             "本文件由 `python verify.py --run` 自动生成。所有 PASS/FAIL 均为真实浏览器（Chromium，1280×800）加载 `03_参考成品/index.html` 后读取 DOM 与输入数据判定，非人工填写。", "",
             "运行时间：%s ｜ 视口：%s" % (time.strftime("%Y-%m-%d %H:%M:%S"), VIEWPORT), "",
             "## 静态校验", "", "| # | 项目 | 结果 | 说明 |", "|---|---|---|---|"]
    static = [r for r in RESULTS if not r[0].startswith("B")]
    for rid, title, ok, detail in static:
        lines.append("| %s | %s | %s | %s |" % (rid, title, "PASS" if ok else "FAIL", "" if ok else str(detail)[:80].replace("|", "/")))
    lines += ["", "## 浏览器实跑 rubric（14 条）", "", "| # | 判定条件 | 结果 | 实读值 |", "|---|---|---|---|"]
    for c in checks or []:
        lines.append("| %s | %s | %s | `%s` |" % (c["id"], c["title"], "PASS" if c["pass"] else "FAIL", json.dumps(c["detail"], ensure_ascii=False)[:90].replace("|", "/")))
    n_ok = sum(1 for c in (checks or []) if c["pass"])
    lines += ["", "**rubric 实跑：%d / 14 PASS**" % n_ok, "",
              "## 证据截图（evidence/）", "",
              "| 文件 | 内容 |", "|---|---|",
              "| evidence/01_initial.png | 初始态（近 7 天 / 全部 / 全部 / 空关键词） |",
              "| evidence/02_today.png | 「今日（12-26）」筛选态 |",
              "| evidence/03_empty.png | 关键词「不存在的词zzz」空态 |", "",
              "## 复现", "", "```bash", "python verify.py --run", "```", ""]
    io.open(os.path.join(HERE, "VERIFICATION.md"), "w", encoding="utf-8", newline="\n").write("\n".join(lines))
    print("VERIFICATION.md 已写入")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--make-manifest", action="store_true")
    ap.add_argument("--check-manifest", action="store_true")
    ap.add_argument("--check-rubric", action="store_true")
    ap.add_argument("--check-sources", action="store_true")
    a = ap.parse_args()
    print("verify.py · %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    if a.make_manifest:
        make_manifest(); return 0
    if a.check_manifest:
        return 0 if check_manifest() else 1
    if a.check_rubric:
        return 0 if check_rubric() else 1
    if a.check_sources:
        return 0 if check_sources() else 1
    check_manifest(); check_parts(); check_rubric(); check_sources(); check_no_external()
    checks = run_browser() if a.run else None
    if a.run:
        write_verification(checks)
    bad = [r for r in RESULTS if not r[2]]
    print("\n静态/前置 %d 项：PASS %d / FAIL %d" % (len(RESULTS), len(RESULTS) - len(bad), len(bad)))
    if checks is not None:
        rub = [c for c in checks if re.match(r"^(V|F|Q|C)\d$", c["id"])]
        print("rubric 实跑：PASS %d / %d" % (sum(1 for c in rub if c["pass"]), len(rub)))
        all_ok = not bad and len(rub) == 14 and all(c["pass"] for c in checks)
    else:
        all_ok = not bad
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
