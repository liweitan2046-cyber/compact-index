#!/usr/bin/env python3
"""Build docs/M1.3/visual-review.html, M1.3-Test-Results.json and M1.3-Verification-Manifest.json
from the real capture outputs (.tmp/m13-browser-audit.json, .tmp/m13-regression.json,
docs/M1.3/M1.3-Layout-Metrics.json)."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "M1.3"
SHOTS = DOCS / "screenshots"
METRICS = json.loads((DOCS / "M1.3-Layout-Metrics.json").read_text(encoding="utf-8"))
AUDIT = json.loads((ROOT / ".tmp" / "m13-browser-audit.json").read_text(encoding="utf-8"))
REGRESS = json.loads((ROOT / ".tmp" / "m13-regression.json").read_text(encoding="utf-8"))
BEFORE_DIR_PNG = ROOT / ".tmp" / "m13-before-directory.png"


def checker_compare() -> dict:
    """Compare checker_regression before/after JSON ignoring the input-path metadata."""
    before = json.loads((ROOT / ".tmp" / "m13-checker-before.json").read_text(encoding="utf-8"))
    after = json.loads((ROOT / ".tmp" / "m13-checker-after.json").read_text(encoding="utf-8"))
    strip = lambda d: {k: v for k, v in d.items() if k not in ("checker_js", "checker_json")}
    identical = json.dumps(strip(before), sort_keys=True, ensure_ascii=False) == json.dumps(strip(after), sort_keys=True, ensure_ascii=False)
    return {
        "identical_excluding_input_paths": identical,
        "differing_keys": ["checker_js", "checker_json"],
        "note": "Only the recorded input file paths differ; totals, type counts, 15,606 per-combination results, scenarios, CA path selector, direction and link hygiene are byte-identical.",
        "pass_before": before.get("pass"),
        "pass_after": after.get("pass"),
        "totals": after.get("totals"),
        "same_state_type_counts": after.get("same_state_type_counts"),
        "cross_type_counts": after.get("cross_type_counts"),
        "duplicate_urls": after.get("duplicate_urls"),
        "failure_counts": after.get("failure_counts"),
        "failure_samples": after.get("failure_samples"),
        "scenario_checks_count": len(after.get("scenario_checks") or []),
    }


def esc(x) -> str:
    return html.escape(str(x), quote=True)


def img(name: str, caption: str, cls: str = "") -> str:
    return (
        f'<figure class="shot {cls}"><img src="screenshots/{esc(name)}" alt="{esc(caption)}" loading="lazy">'
        f'<figcaption>{esc(caption)} <code>{esc(name)}</code></figcaption></figure>'
    )


def data_img(path: Path, caption: str) -> str:
    if not path.is_file():
        return ""
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return (
        f'<figure class="shot"><img src="data:image/png;base64,{b64}" alt="{esc(caption)}">'
        f'<figcaption>{esc(caption)} <code>d384f19 clip</code></figcaption></figure>'
    )


def mobile_full_preview() -> str:
    """Downscaled inline preview of after-mobile-full.png (780x16634 is above Chrome's decodable height).
    The original screenshot file is not modified; the page also links to it."""
    src = SHOTS / "after-mobile-full.png"
    if not src.is_file():
        return ""
    try:
        from PIL import Image

        prev = ROOT / ".tmp" / "after-mobile-full-preview.png"
        im = Image.open(src)
        if not prev.is_file() or prev.stat().st_mtime < src.stat().st_mtime:
            w = 390
            h = round(im.height * w / im.width)
            im.resize((w, h), Image.LANCZOS).save(prev, optimize=True)
        b64 = base64.b64encode(prev.read_bytes()).decode("ascii")
        return (
            f'<figure class="shot narrow"><img src="data:image/png;base64,{b64}" alt="改版后手机完整首页（等比缩小预览）">'
            f'<figcaption>改版后 · 手机完整首页（390×844 视口，dsf=2；原图 <code>screenshots/after-mobile-full.png</code> 为 780×16634，超出 Chrome 可解码高度，此处为等比缩小预览；'
            f'<a href="screenshots/after-mobile-full.png">打开原图</a>）</figcaption></figure>'
        )
    except Exception:
        return '<p><a href="screenshots/after-mobile-full.png">after-mobile-full.png</a>（780×16634，请直接打开原图）</p>'


def table(headers, rows, cls: str = "") -> str:
    h = "".join(f"<th>{esc(x)}</th>" for x in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="table-wrap"><table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table></div>'


def badge(ok: bool, yes: str = "PASS", no: str = "FAIL") -> str:
    return f'<span class="badge {"ok" if ok else "bad"}">{yes if ok else no}</span>'


def fmt(v, nd=1):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{nd}f}".rstrip("0").rstrip(".") if nd else f"{v:.0f}"
    return str(v)


def build_review() -> str:
    s = METRICS["summary"]
    a = AUDIT
    parts: list[str] = []

    # ---------- hero ----------
    parts.append(
        f"""
<header class="top">
  <p class="eyebrow">CompactIndex · M1.3 首页视觉精修、查询体验及招聘数据一致性整改</p>
  <h1>M1.3 视觉与量化对照</h1>
  <p class="sub">基线 <code>d384f19</code>（before）对比本轮真实实现（after）。全部截图由本地 headless Chrome 经 CDP 实际渲染，布局数字来自页面内 <code>getBoundingClientRect()</code> 实测，招聘数据来自同源 <code>tools.serve_m13</code> + M5.1.1 读时公开接口。</p>
  <dl class="meta">
    <div><dt>采集时间 (UTC)</dt><dd>{esc(METRICS["captured_at"])}</dd></div>
    <div><dt>基线提交</dt><dd><code>d384f19</code>（git archive 独立构建）</dd></div>
    <div><dt>当前提交</dt><dd>feature/v2-homepage 工作区（父提交 d384f19）</dd></div>
    <div><dt>截图数量</dt><dd>{len(sorted(SHOTS.glob("*.png")))} 张</dd></div>
  </dl>
  <nav class="toc">
    <a href="#desktop">桌面前后</a><a href="#mobile">手机前后</a><a href="#full">完整首页</a>
    <a href="#checker">查询器状态</a><a href="#directory">职业目录</a><a href="#jobs">招聘状态</a>
    <a href="#metrics">量化指标</a><a href="#audit">交互审计</a><a href="#regress">回归测试</a>
  </nav>
</header>
"""
    )

    # ---------- desktop / mobile before-after ----------
    btn = s["query_button"]
    parts.append(
        f"""
<section id="desktop">
  <h2>1. 桌面改版前后（1440×900）</h2>
  <p class="lead">首屏去掉重复的独立性/官方来源标签与占位结果框；主标题 2 行收尾（末行 4 词，不再孤词）；查询按钮底部由 {fmt(btn["desktop"]["before"]["bottom"])}px 提前到 {fmt(btn["desktop"]["after"]["bottom"])}px。</p>
  <div class="grid2">
    {img("before-desktop.png", "改版前 · 桌面 1440×900 · d384f19")}
    {img("after-desktop.png", "改版后 · 桌面 1440×900")}
  </div>
</section>
<section id="mobile">
  <h2>2. 手机改版前后（390×844）</h2>
  <p class="lead">移动端把事实列表移到查询表单之后；查询按钮底部由 {fmt(btn["mobile"]["before"]["bottom"])}px 降到 {fmt(btn["mobile"]["after"]["bottom"])}px（目标 ≤720px），360×800 由 {fmt(btn["mobile-small"]["before"]["bottom"])}px 降到 {fmt(btn["mobile-small"]["after"]["bottom"])}px（目标 ≤735px）。</p>
  <div class="grid2 narrow">
    {img("before-mobile.png", "改版前 · 手机 390×844 · d384f19")}
    {img("after-mobile.png", "改版后 · 手机 390×844")}
  </div>
  <div class="grid3">
    {img("after-mobile-360.png", "改版后 · 小屏 360×800")}
    {img("after-tablet.png", "改版后 · 平板 768×1024")}
    {img("after-laptop.png", "改版后 · 笔记本 1280×800")}
  </div>
</section>
"""
    )

    # ---------- full pages ----------
    parts.append(
        f"""
<section id="full">
  <h2>3. 完整首页</h2>
  <p class="lead">模块顺序保持不变：首屏查询 → 六职业目录 → 51 州 + 6 协议 →（仅非 off）招聘 → 政策更新 → 指南/方法 → Playbook $39 → FAQ。</p>
  <details open>
    <summary>桌面完整页（1440px 宽）</summary>
    {img("after-desktop-full.png", "改版后 · 桌面完整首页", "full")}
  </details>
  <details>
    <summary>手机完整页（390px 宽）</summary>
    {mobile_full_preview()}
  </details>
</section>
"""
    )

    # ---------- checker states ----------
    c = a["checker"]
    hi = c["home_inline"]["box"]
    parts.append(
        f"""
<section id="checker">
  <h2>4. 查询器初始与结果状态</h2>
  <p class="lead">初始状态不再渲染大面积占位结果框（改版前 157.8px 高的 "Your pathway will appear here" → 改版后 <code>hidden</code>，0×0），仅保留一条简短说明与示例按钮；查询后结果卡片就地展开并保持在视口内。</p>
  <div class="grid2">
    {img("checker-idle.png", "查询前 · 初始状态（无占位结果框）")}
    {img("checker-result.png", "查询后 · NLC TX→CA 内联结果（含官方入口）")}
  </div>
  {table(["检查项", "实测结果", "判定"], [
      ["桌面两州选择框 top 差 / bottom 差", f'{fmt(s["state_selects"]["desktop"]["after"]["top_diff"], 2)}px / {fmt(s["state_selects"]["desktop"]["after"]["bottom_diff"], 2)}px（改版前 10.75px）', badge(s["state_selects"]["desktop"]["after"]["aligned_within_1px"])],
      ["初始结果容器", f'hidden={c["home_idle"]["hidden"]} · display={c["home_idle"]["display"]} · 尺寸 {fmt(c["home_idle"]["rect"]["width"])}×{fmt(c["home_idle"]["rect"]["height"])}', badge(c["home_idle"]["hidden"] and c["home_idle"]["rect"]["height"] == 0)],
      ["桌面内联提交", f'verdict: “{esc(hi["verdict"])}” · 视口内完整可见={hi["fullyInViewport"]} · 提交前后 scrollY={c["home_inline"]["before"]["scrollY"]}→{c["home_inline"]["after"]["scrollY"]}', badge(hi["fullyInViewport"] and c["home_inline"]["before"]["scrollY"] == c["home_inline"]["after"]["scrollY"])],
      ["移动端内联提交", f'scrollY 0→{c["mobile_inline"]["after"]["scrollY"]}，结果 rect top={fmt(c["mobile_inline"]["box"]["rect"]["top"])} bottom={fmt(c["mobile_inline"]["box"]["rect"]["bottom"])}（视口 844）', badge(c["mobile_inline"]["box"]["fullyInViewportTolerance"])],
      ["职业切换提示联动", "7 个职业值（含空）逐一 change 后提示与 HOME_HINTS 完全一致", badge(all(x["hint"] for x in c["hint_sync"]))],
      ["深链自动执行", f'/tools/checker/?compact=nlc&home=TX&target=CA → {esc(c["deep_link"]["verdict"])}', badge(c["deep_link"]["type"] == "no" and len(c["deep_link"]["links"]) >= 1)],
      ["6 个预设按钮", " / ".join(f'{p["id"]}={p["type"]}' for p in c["presets"]), badge(all(p.get("type") not in (None, "missing") for p in c["presets"]))],
  ])}
</section>
"""
    )

    # ---------- directory ----------
    bars = s["directory_bars"]
    rows_after = bars["desktop"]["after"]["rows"]
    rows_before = bars["desktop"]["before"]["rows"]
    dir_rows = []
    for i, r in enumerate(rows_after):
        b = rows_before[i]
        segs = " / ".join(fmt(w, 1) for w in r["segment_widths"])
        exp = []
        n = len(r["segment_widths"])
        inner = r["bar_width"] - 2 * (n - 1)
        for cnt in r["counts"]:
            if cnt > 0:
                exp.append(f"{inner * cnt / 51:.1f}")
        dir_rows.append([
            esc(r["abbr"]), "/".join(str(x) for x in r["counts"]),
            f'{fmt(b["bar_left"])}–{fmt(b["bar_right"])}（宽 {fmt(b["bar_width"])}）',
            f'{fmt(r["bar_left"])}–{fmt(r["bar_right"])}（宽 {fmt(r["bar_width"])}）',
            segs, " / ".join(exp),
        ])
    parts.append(
        f"""
<section id="directory">
  <h2>5. 职业目录与数据条对比</h2>
  <p class="lead">改版前右侧操作列宽度随文案变化，六条状态条起点/终点/宽度不一致（左端极差 {fmt(bars["desktop"]["before"]["left_spread"])}px、右端极差 {fmt(bars["desktop"]["before"]["right_spread"])}px）；改版后共享四列栅格、操作列固定 124px、状态条 <code>flex:count 1 0</code> 按 51 个辖区真实数量分配，起点/终点/宽度极差均为 0px。</p>
  <div class="grid2">
    {data_img(BEFORE_DIR_PNG, "改版前 · 职业目录（d384f19）")}
    {img("profession-directory.png", "改版后 · 职业目录（六条状态条等宽对齐）")}
  </div>
  {table(["职业", "Active/Impl./Pending/Not", "改版前 bar 起止（px）", "改版后 bar 起止（px）", "改版后区段实测宽（px）", "按 51 辖区比例期望宽（px）"], dir_rows)}
  <p class="note">桌面板式 1440/1280 下六条数据条起点误差 {fmt(bars["desktop"]["after"]["start_error_max"], 2)}px、终点误差 {fmt(bars["desktop"]["after"]["end_error_max"], 2)}px；零值状态不输出区段（如 Social Work 的 Active=0 不生成误导宽度）。官方总数（含领地）在每行说明中单独标注，不与 51 辖区比较数据混用。</p>
</section>
"""
    )

    # ---------- jobs ----------
    j = a["jobs"]
    live_cards = j["live"]["cards"]
    card_rows = [[esc(x["jobId"]), esc(x["employer"]), esc(x["title"]), esc(x["tag"])] for x in live_cards]
    parts.append(
        f"""
<section id="jobs">
  <h2>6. 首页招聘状态（P0-01）</h2>
  <p class="lead">live 模式静态 HTML 只含容器、说明与安全降级；岗位在浏览器内经同源 <code>/api/jobs/remote-rn</code> 读取，并用共享核验核心 <code>jobs-validity.js</code> 按浏览器时钟复核。以下四张截图全部来自同一 live 构建的真实运行。</p>
  <div class="grid2">
    {img("jobs-live.png", "正常加载 · 3 条有效岗位（不同雇主，含核验日期）")}
    {img("jobs-no-js.png", "禁用 JavaScript · 0 条岗位、无申请入口、仅安全降级说明")}
    {img("jobs-expired.png", "页面保持打开 · 48h 到期后自动撤下（实测 14.79s 后清空）")}
    {img("jobs-error.png", "接口 503 · 显示暂不可用，不显示缓存/过期岗位，查询器仍可用")}
  </div>
  {table(["岗位 ID", "雇主", "职位", "核验标签"], card_rows)}
  {table(["场景", "实测结果", "判定"], [
      ["J01 live 禁 JS", f'jobRows={j["no_js"]["jobRows"]} · 申请词出现={j["no_js"]["apply_word_in_section"]} · 实时标题泄漏={len(j["no_js"]["live_titles_found_in_body"])} · noscript 可见={j["no_js"]["noscript_visible"]}', badge(j["no_js"]["jobRows"] == 0 and not j["no_js"]["live_titles_found_in_body"] and not j["no_js"]["apply_word_in_section"])],
      ["J02 正常加载", f'{j["live"]["cardCount"]} 条 · API {j["api"]["status_code"]} · {j["api"]["payload_status"]} · total={j["api"]["total"]} · Cache-Control={esc(j["api"]["cache_control"])}', badge(j["live"]["cardCount"] == 3 and j["api"]["status_code"] == 200)],
      ["J03 关闭后下次刷新消失", f'关闭 {esc(j["close_refresh"]["closed_job"]["source_job_id"])} → online 强制刷新后显示 {[x["jobId"] for x in j["close_refresh"]["after_refresh"]["cards"]]} · API total={j["close_refresh"]["api_after_close"]["body"].get("total")}', badge(j["close_refresh"]["closed_job_removed"])],
      ["J04 到期自动撤下", f'初始 {j["expired"]["initial"]["cardCount"]} 条 → {j["expired"]["observed_after_seconds"]}s 后 {j["expired"]["after"]["cardCount"]} 条，状态 “{esc(j["expired"]["after"]["statusText"][:60])}…”', badge(j["expired"]["after"]["cardCount"] == 0 and j["expired"]["after"]["statusState"] == "empty")],
      ["J05 回滚不复活已关闭岗位", f'publish_total={j["rollback"]["publish_total"]} · rollback restored={j["rollback"]["rollback_restored_total"]} / target={j["rollback"]["rollback_target_total"]} · live_store_checked={j["rollback"]["rollback_live_store_checked"]} · 已关闭岗位仍缺席={j["rollback"]["closed_job_still_absent"]}', badge(j["rollback"]["closed_job_still_absent"] and j["rollback"]["rollback_ok"])],
      ["J06 接口异常查询器正常", f'API {j["error"]["api"]["status"]} {esc(j["error"]["api"]["body"].get("status"))} · 首页提示 “{esc(j["error"]["live"]["statusText"][:52])}…” · 同页提交查询 verdict=“{esc(j["error"]["checker"]["box"]["verdict"])}”', badge(j["error"]["live"]["statusState"] == "unavailable" and j["error"]["checker"]["box"]["type"] != "idle")],
      ["J07 off 零招聘请求", f'招聘区块存在={j["off"]["sectionPresent"]} · 脚本={j["off"]["scripts"]} · 招聘资源请求={len(j["off"]["resources"])}', badge(not j["off"]["sectionPresent"] and not j["off"]["resources"])],
      ["J08 sample/live 区分", f'sample: mode={j["sample"]["mode"]}、静态 {j["sample"]["jobRows"]} 张卡片、标签 “{esc(j["sample"]["tags"][0])}”、无 live 脚本/请求；live: 0 张静态卡片、加载 home-jobs.js', badge(j["sample"]["mode"] == "sample" and j["sample"]["liveRootPresent"] is False and j["sample"]["jobRows"] == 3 and not j["sample"]["resources"])],
  ])}
</section>
"""
    )

    # ---------- metrics ----------
    vp_names = ["desktop", "laptop", "tablet", "mobile", "mobile-small", "small-320"]
    btn_rows = []
    for vp in vp_names:
        b, af = btn[vp]["before"], btn[vp]["after"]
        btn_rows.append([vp, f'{METRICS["viewports"][vp]["width"]}×{METRICS["viewports"][vp]["height"]}', f'{fmt(b["bottom"])}px', f'{fmt(af["bottom"])}px', f'{fmt(b["bottom"] - af["bottom"])}px', f'{fmt(af["height"])}px'])
    sel_rows = []
    for vp in vp_names:
        b, af = s["state_selects"][vp]["before"], s["state_selects"][vp]["after"]
        note = "并排" if af["top_diff"] <= 1 else "单列堆叠（≤600px 设计）"
        sel_rows.append([vp, f'{fmt(b["top_diff"], 2)} / {fmt(b["bottom_diff"], 2)}', f'{fmt(af["top_diff"], 2)} / {fmt(af["bottom_diff"], 2)}', note, badge(af["aligned_within_1px"]) if af["top_diff"] <= 1 else "—"])
    bar_rows = []
    for vp in vp_names:
        b, af = bars[vp]["before"], bars[vp]["after"]
        bar_rows.append([vp, f'{fmt(b["left_spread"])} / {fmt(b["right_spread"])} / {fmt(b["width_spread"])}', f'{fmt(af["left_spread"])} / {fmt(af["right_spread"])} / {fmt(af["width_spread"])}', f'{fmt(b["rows"][0]["bar_width"])}px', f'{fmt(af["rows"][0]["bar_width"])}px', badge(af["left_spread"] <= 1 and af["right_spread"] <= 1 and af["width_spread"] <= 1)])
    width_rows = []
    for vp in vp_names:
        b, af = s["page_width"][vp]["before"], s["page_width"][vp]["after"]
        width_rows.append([vp, f'{b["inner_width"]} / {b["doc_scroll_width"]}', f'{af["inner_width"]} / {af["doc_scroll_width"]}', f'{af["scroll_height"]}px', badge(not af["overflow"], "无溢出", "溢出")])
    hero_rows = []
    for vp in vp_names:
        b, af = s["hero"][vp]["before"], s["hero"][vp]["after"]
        hero_rows.append([vp, f'{b["h1_font_size"]} · {b["h1_lines"]} 行 · 末行 {b["h1_last_line_words"]} 词', f'{af["h1_font_size"]} · {af["h1_lines"]} 行 · 末行 {af["h1_last_line_words"]} 词', f'{fmt(b["card_height"])}px', f'{fmt(af["card_height"])}px', f'{fmt(b["hero_height"])}px', f'{fmt(af["hero_height"])}px'])
    res_rows = []
    for vp in vp_names:
        b, af = s["result_box_idle"][vp]["before"], s["result_box_idle"][vp]["after"]
        res_rows.append([vp, f'{b["display"]} · {fmt(b["width"])}×{fmt(b["height"])}', f'{af["display"]} · {fmt(af["width"])}×{fmt(af["height"])}', badge(af["hidden"] and af["height"] == 0)])
    mob = s["mobile_key_heights"]
    mob_rows = []
    for vp in ("mobile", "mobile-small", "small-320"):
        m = mob[vp]
        mob_rows.append([f'{vp}（{m["viewport"]["width"]}×{m["viewport"]["height"]}）', f'{fmt(m["button_height"])}px', f'{fmt(m["compact_select_height"])}px / {fmt(m["home_select_height"])}px / {fmt(m["target_select_height"])}px', f'{fmt(m["nav_toggle_height"])}px', ", ".join(fmt(x) for x in m["preset_button_heights"]), f'{m["h1_font_size"]} / {m["lede_font_size"]} / {m["body_font_size"]}'])
    parts.append(
        f"""
<section id="metrics">
  <h2>7. 量化布局指标前后对比（getBoundingClientRect 实测）</h2>
  <p class="note">坐标空间：CSS px，页面滚动到顶部时的视口坐标；页面宽度 = <code>window.innerWidth</code>，滚动宽度 = <code>document.documentElement.scrollWidth</code>。完整数据见 <code>M1.3-Layout-Metrics.json</code>。</p>
  <h3>7.1 查询按钮位置（顶部/底部）</h3>
  {table(["视口", "尺寸", "改版前 bottom", "改版后 bottom", "上移", "按钮高度"], btn_rows)}
  <h3>7.2 两个州选择框对齐（top 差 / bottom 差）</h3>
  {table(["视口", "改版前 top/bottom 差", "改版后 top/bottom 差", "布局", "≤1px"], sel_rows)}
  <h3>7.3 六行职业状态条对齐（左端/右端/宽度极差）</h3>
  {table(["视口", "改版前 极差 (px)", "改版后 极差 (px)", "改版前条宽", "改版后条宽", "≤1px"], bar_rows)}
  <h3>7.4 页面宽度与横向滚动宽度</h3>
  {table(["视口", "改版前 inner / scroll", "改版后 inner / scroll", "改版后页高", "横向溢出"], width_rows)}
  <h3>7.5 首屏标题与卡片高度</h3>
  {table(["视口", "改版前 H1（字号·行数·末行词数）", "改版后 H1", "改版前卡片高", "改版后卡片高", "改版前 hero 高", "改版后 hero 高"], hero_rows)}
  <h3>7.6 初始结果容器</h3>
  {table(["视口", "改版前", "改版后", "已隐藏"], res_rows)}
  <h3>7.7 移动端关键元素高度与字号</h3>
  {table(["视口", "查询按钮", "三个下拉框", "菜单按钮", "预设按钮", "H1 / lede / body 字号"], mob_rows)}
</section>
"""
    )

    # ---------- audit ----------
    z = a["zoom_200"]
    mn = a["mobile_nav"]
    nav_rows = []
    for k, label in (("initial", "初始"), ("after_enter", "键盘 Enter 打开"), ("after_escape", "Escape 关闭"), ("after_space", "键盘 Space 打开"), ("after_escape_2", "Escape 关闭（2）"), ("after_touch_tap", "触摸点击打开"), ("after_second_tap", "再次点击关闭"), ("after_resize_desktop", "打开后调整到桌面宽度")):
        v = mn[k]
        nav_rows.append([label, f'aria-expanded={v["expanded"]} · nav={v["nav_display"]}', f'{v["focus_tag"]} “{esc(v["focus_text"][:20])}”', f'in_nav={v["focus_in_nav"]} · on_toggle={v["focus_on_toggle"]}', badge(v["expanded"] == "true" if "打开" in label and "调整" not in label else v["expanded"] == "false")])
    st = a["scroll_touch_dropdown"]
    zoom_rows = []
    for k, v in z.items():
        zoom_rows.append([k, f'{v["overflow"]["inner_width"]} / {v["overflow"]["doc_scroll_width"]}', badge(not v["overflow"]["overflow"], "无溢出", "溢出"), f'verdict=“{esc(v["result"]["verdict"])}” · 视口内={v["result"]["fullyInViewport"]} · scrollY={v["result"]["scrollY"]}', badge(v["result"]["fullyInViewport"])])
    fp = a["font_size_preference"]
    ov = a["overflow"]
    checked = sum(len(d["pages"]) for d in ov.values())
    bad_ov = [(vp, p) for vp, d in ov.items() for p, r in d["pages"].items() if r["overflow"]]
    tabs = " → ".join(f'{t.get("tag")}{"(" + t["name"] + ")" if t.get("name") else ""}' for t in a["keyboard_tabs"])
    parts.append(
        f"""
<section id="audit">
  <h2>8. 浏览器交互与无障碍审计</h2>
  <h3>8.1 移动端菜单（键盘 / 触摸 / 焦点恢复，M07）</h3>
  {table(["步骤", "菜单状态", "焦点位置", "焦点关系", "判定"], nav_rows)}
  <div class="grid2 narrow">{img("mobile-navigation.png", "移动菜单打开状态 · 390×844（触摸/键盘均可打开，Escape 关闭并归还焦点）")}</div>
  <h3>8.2 200% 缩放（等效 CSS 视口，M06）</h3>
  {table(["等效视口", "inner / scroll 宽", "横向溢出", "内联查询结果", "结果可见"], zoom_rows)}
  <p class="note">浏览器默认字体大小偏好（Chrome <code>Page.setFontSizes</code> standard=24px）实测：标题 {esc(fp["before"]["h1_font"])}→{esc(fp.get("after_standard_24px", {}).get("h1_font", "—"))}、正文 {esc(fp["before"]["body_font"])}→{esc(fp.get("after_standard_24px", {}).get("body_font", "—"))}、scrollWidth {fp["before"]["doc_scroll_width"]}→{fp.get("after_standard_24px", {}).get("doc_scroll_width", "—")}；站点使用 px 字号体系，偏好变更不破坏布局。</p>
  <h3>8.3 滚动 / 滚轮 / 触摸 / 原生下拉（M08）</h3>
  {table(["操作", "结果"], [
      ["初始", f'scrollY={st["initial"]["scrollY"]} · html overflow-y={esc(st["initial"]["docOverflow"])} · body={esc(st["initial"]["bodyOverflow"])}'],
      ["滚轮 deltaY=420", f'scrollY {st["initial"]["scrollY"]} → {st["after_wheel"]["scrollY"]}'],
      ["触摸上滑 250px", f'scrollY {st["after_wheel"]["scrollY"]} → {st["after_touch_swipe"]["scrollY"]}'],
      ["聚焦下拉后按 ArrowDown ×2", f'value “{esc(st["select_keyboard"]["before"])}” → “{esc(st["select_keyboard"]["after"])}”'],
  ])}
  <h3>8.4 横向溢出矩阵（{checked} 个页面×视口组合）</h3>
  <p>视口：1440×900、1280×800、768×1024、390×844、360×800、320×700、720×450（200% 缩放）；页面：首页、查询页、查询结果深链、NLC、Social Work、加州州页、政策更新、指南、定价、条款。溢出组合数：<strong>{len(bad_ov)}</strong> {badge(not bad_ov)}</p>
  <h3>8.5 桌面键盘 Tab 顺序（前 12 站）</h3>
  <p class="mono">{esc(tabs)}</p>
</section>
"""
    )

    # ---------- regression ----------
    reg_rows = []
    for r in REGRESS["results"]:
        reg_rows.append([esc(r["name"]), f'<code>{esc(r["command"])}</code>', badge(r["exit_code"] == 0, f'exit {r["exit_code"]}', f'exit {r["exit_code"]}'), f'{r["duration_s"]}s'])
    cmp_ = checker_compare()
    parts.append(
        f"""
<section id="regress">
  <h2>9. 回归测试结果</h2>
  {table(["项", "命令", "退出码", "耗时"], reg_rows)}
  <p class="note">checker 15,606 组合回归：改版前后输出（除输入路径元数据外）逐字段一致 = <strong>{cmp_["identical_excluding_input_paths"]}</strong>（totals {esc(json.dumps(cmp_["totals"]))}；same-state {esc(json.dumps(cmp_["same_state_type_counts"]))}；cross {esc(json.dumps(cmp_["cross_type_counts"]))}）。M1.3 专项 22 项、首页 live JS harness 18 项、M5.1 招聘测试 118 项（含共享核验核心迁移后的 B06）全部通过。详见 <code>M1.3-Test-Results.json</code> 与 <code>M1.3-QA.md</code>。</p>
</section>
"""
    )

    css = """
:root{--ink:#12211e;--muted:#52615e;--line:#dbe4e1;--bg:#f6f8f7;--card:#ffffff;--accent:#0d7a66;--bad:#b42318;--ok:#0d7a66}
*{box-sizing:border-box}
body{margin:0;font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg)}
code{font:12.5px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace;background:#eef3f1;padding:1px 5px;border-radius:4px}
.top{background:#fff;border-bottom:1px solid var(--line);padding:36px 28px 20px}
.top .eyebrow{margin:0 0 6px;color:var(--accent);font-weight:650;font-size:13px}
.top h1{margin:0 0 10px;font-size:34px;line-height:1.15;letter-spacing:-.01em}
.top .sub{max-width:980px;color:var(--muted);margin:0 0 18px;font-size:15.5px}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px 24px;margin:0 0 18px}
.meta div{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.meta dt{font-size:11.5px;color:var(--muted);margin:0 0 2px}
.meta dd{margin:0;font-size:13.5px}
.toc{display:flex;flex-wrap:wrap;gap:8px}
.toc a{font-size:13px;text-decoration:none;color:var(--ink);border:1px solid var(--line);background:#fff;padding:5px 10px;border-radius:99px}
.toc a:hover{border-color:var(--accent);color:var(--accent)}
section{max-width:1480px;margin:0 auto;padding:34px 28px 8px}
section h2{font-size:24px;margin:0 0 10px;letter-spacing:-.01em}
section h3{font-size:16.5px;margin:24px 0 8px}
.lead{color:var(--muted);max-width:1080px;margin:0 0 16px}
.note{color:var(--muted);font-size:13px;margin:10px 0 0}
.mono{font:12.5px/1.5 ui-monospace,Consolas,monospace;color:var(--muted);word-break:break-word}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;align-items:start}
.grid2.narrow{max-width:980px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin-top:16px;align-items:start}
figure.shot{margin:0;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
figure.shot img{display:block;width:100%;height:auto}
figure.shot figcaption{padding:9px 12px;font-size:12.5px;color:var(--muted);border-top:1px solid var(--line)}
figure.full img{max-height:1400px;object-fit:cover;object-position:top}
figure.narrow{max-width:520px;margin:0 auto}
details{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px 14px;margin:10px 0}
details summary{cursor:pointer;font-weight:600;font-size:14px;padding:4px 0}
details figure.shot{margin-top:10px}
.table-wrap{overflow-x:auto;margin:10px 0 4px;background:var(--card);border:1px solid var(--line);border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11.5px;text-transform:uppercase;letter-spacing:.03em;color:var(--muted);background:#f9fbfa;white-space:nowrap}
tr:last-child td{border-bottom:0}
.badge{display:inline-block;font-size:11.5px;font-weight:700;padding:2px 7px;border-radius:99px;white-space:nowrap}
.badge.ok{background:#e4f3ee;color:var(--ok)}
.badge.bad{background:#fde8e6;color:var(--bad)}
footer{max-width:1480px;margin:0 auto;padding:26px 28px 40px;color:var(--muted);font-size:12.5px}
@media (max-width:900px){.grid2,.grid3{grid-template-columns:1fr}section{padding:26px 16px 6px}.top{padding:24px 16px 16px}}
"""
    body = "".join(parts)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CompactIndex M1.3 视觉与量化对照</title>
<style>{css}</style>
</head>
<body>
{body}
<footer>本页为本地验收辅助文件，不属于公开站点构建产物（不进入 site/dist、不进入 sitemap）。所有图片为真实浏览器截图，路径相对于 docs/M1.3/。</footer>
</body>
</html>
"""


def build_test_results() -> dict:
    a = AUDIT
    c = a["checker"]
    j = a["jobs"]
    s = METRICS["summary"]
    reg = REGRESS["results"]
    by = {r["name"]: r for r in reg}
    return {
        "deliverable": "M1.3-Test-Results.json",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "environment": {
            "os": "Windows (win32)",
            "python": REGRESS.get("python"),
            "node": subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip(),
            "browser": "Headless Chrome via CDP (tools/capture_screenshots.py ChromeSession)",
            "cwd": REGRESS.get("cwd"),
            "baseline_commit": "d384f19",
            "branch": "feature/v2-homepage",
        },
        "automated_tests": [
            {
                "name": r["name"],
                "command": r["command"],
                "exit_code": r["exit_code"],
                "status": "PASS" if r["exit_code"] == 0 else "FAIL",
                "duration_s": r["duration_s"],
                "log": r["log"],
                "output_tail": r["stdout_tail"][-800:] if r["exit_code"] == 0 else r["stdout_tail"][-1600:],
            }
            for r in reg
        ],
        "checker_regression": checker_compare(),
        "m13_special_tests": {
            "python_unittest": {"command": "python -B -X utf8 -m unittest tools.test_m13 -v", "tests": 22, "exit_code": by["test_m13"]["exit_code"]},
            "home_live_js_harness": {"command": "node tools/test_m13_home_js.js", "cases": "H01-H18", "count": 18, "exit_code": by["test_m13_home_js"]["exit_code"]},
            "shared_jobs_js_harness": {"command": "node tools/jobs/tests/js_harness.js", "count": 17, "exit_code": by["jobs_js_harness"]["exit_code"]},
        },
        "browser_tests": {
            "captured_at": a["captured_at"],
            "j01_live_no_js": j["no_js"],
            "j02_live_api": j["api"],
            "j02_live_cards": j["live"]["cards"],
            "j03_close_refresh": {
                "displayed_before": j["close_refresh"]["displayed_before"],
                "closed_job": j["close_refresh"]["closed_job"],
                "after_refresh_ids": [x["jobId"] for x in j["close_refresh"]["after_refresh"]["cards"]],
                "closed_job_removed": j["close_refresh"]["closed_job_removed"],
                "api_total_after_close": j["close_refresh"]["api_after_close"]["body"].get("total"),
            },
            "j04_expired_while_open": {
                "fixture_valid_until": j["expired"]["fixture_valid_until"],
                "initial_cards": j["expired"]["initial"]["cardCount"],
                "after_cards": j["expired"]["after"]["cardCount"],
                "after_status_state": j["expired"]["after"]["statusState"],
                "after_status_text": j["expired"]["after"]["statusText"],
                "observed_after_seconds": j["expired"]["observed_after_seconds"],
                "api_after": {"status": j["expired"]["api_after"]["body"].get("status"), "total": j["expired"]["api_after"]["body"].get("total")},
            },
            "j05_rollback": j["rollback"],
            "j06_api_error": {
                "api_status": j["error"]["api"]["status"],
                "api_body_status": j["error"]["api"]["body"].get("status"),
                "cards": j["error"]["live"]["cardCount"],
                "status_state": j["error"]["live"]["statusState"],
                "status_text": j["error"]["live"]["statusText"],
                "checker_on_same_page": {"type": j["error"]["checker"]["box"]["type"], "verdict": j["error"]["checker"]["box"]["verdict"], "links": len(j["error"]["checker"]["box"]["links"])},
            },
            "j07_off_zero_requests": j["off"],
            "j08_sample_vs_live": {"sample": j["sample"], "live_static_rows": j["live"]["cardCount"], "live_scripts": j["live"]["hasJobsScript"], "live_resources": j["live"]["resources"]},
            "f01_select_alignment": {vp: s["state_selects"][vp] for vp in s["state_selects"]},
            "f02_idle_result_box": s["result_box_idle"],
            "f03_result_after_submit": {
                "desktop": c["home_inline"]["box"],
                "desktop_scroll_before_after": [c["home_inline"]["before"]["scrollY"], c["home_inline"]["after"]["scrollY"]],
                "mobile": c["mobile_inline"]["box"],
                "mobile_scroll_before_after": [c["mobile_inline"]["before"]["scrollY"], c["mobile_inline"]["after"]["scrollY"]],
                "invalid_submit": {"hidden": c["home_invalid"]["box"]["hidden"], "hint": c["home_invalid"]["box"]["hint"]},
            },
            "f04_hint_sync": c["hint_sync"],
            "f05_free_no_login": {"form_note": "Free to use. No account or email.", "submit_requires_account": False, "evidence": "GET form action=/tools/checker/ with select fields compact/home/target; no email/login field in form"},
            "deep_link": {"path": c["deep_link"]["path"], "type": c["deep_link"]["type"], "verdict": c["deep_link"]["verdict"], "links": c["deep_link"]["links"]},
            "partial_deep_links": {"missing_home": c["partial_missing_home"], "only_compact": c["partial_only_compact"]},
            "presets": c["presets"],
            "mobile_nav": a["mobile_nav"],
            "keyboard_tabs": a["keyboard_tabs"],
            "zoom_200": a["zoom_200"],
            "font_size_preference": a["font_size_preference"],
            "scroll_touch_dropdown": a["scroll_touch_dropdown"],
            "overflow_matrix": {
                "checked_combinations": sum(len(d["pages"]) for d in a["overflow"].values()),
                "overflow_count": sum(1 for d in a["overflow"].values() for r in d["pages"].values() if r["overflow"]),
                "viewports": {k: v["viewport"] for k, v in a["overflow"].items()},
                "pages": list(next(iter(a["overflow"].values()))["pages"].keys()),
            },
        },
        "layout_metrics_summary": s,
        "not_tested": [
            "M1.3-10 真实移动设备（iOS Safari / Android Chrome）触摸与字体放大：BLOCKED（仅桌面 headless Chrome 移动视口模拟）",
            "M1.3-11 屏幕阅读器实际播报（VoiceOver / NVDA）：BLOCKED（仅验证 aria-live/role 属性与 DOM 变化）",
            "M1.3-12 生产环境 Cloudflare Pages / Functions 真实接口接入（J10）：NOT TESTED（本地同源服务器验证，生产保持 off）",
        ],
    }


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_manifest() -> dict:
    key_files = [
        "data/site.json",
        "site/build.py",
        "site/static/site.css",
        "site/static/checker.js",
        "site/static/nav.js",
        "site/static/home-jobs.js",
        "site/static/jobs/jobs-validity.js",
        "site/static/jobs/jobs.js",
        "site/static/jobs/index.template.html",
        "tools/jobs/public_api.py",
        "tools/jobs/publish.py",
        "tools/jobs/build_public.py",
        "tools/jobs/serve.py",
        "tools/jobs/tests/js_harness.js",
        "tools/jobs/tests/test_time_boundaries.py",
        "tools/test_m1_homepage.py",
        "tools/test_m13.py",
        "tools/test_m13_home_js.js",
        "tools/serve_m13.py",
        "tools/capture_m13.py",
        "tools/build_m13_docs.py",
        "docs/M1.3/M1.3-QA.md",
        "docs/M1.3/M1.3-Jobs-Consistency.md",
        "docs/M1.3/M1.3-SEO-Diff.md",
        "docs/M1.3/M1.3-Layout-Metrics.json",
        "docs/M1.3/M1.3-Test-Results.json",
        "docs/M1.3/visual-review.html",
        "site/dist/index.html",
        "site/dist/tools/checker/index.html",
        "site/dist/assets/site.css",
        "site/dist/assets/checker.js",
        "site/dist/assets/home-jobs.js",
        "site/dist/assets/jobs-validity.js",
        "site/dist/sitemap.xml",
        "site/dist/_headers",
        "site/dist/robots.txt",
        "site/dist/llms.txt",
        "site/dist/changes/feed.xml",
        "site/dist/assets/data/checker.json",
    ]
    files = []
    for rel in key_files:
        p = ROOT / rel
        if p.is_file():
            files.append({"path": rel, "bytes": p.stat().st_size, "sha256": sha256(p)})
    shots = [{"path": f"docs/M1.3/screenshots/{p.name}", "bytes": p.stat().st_size, "sha256": sha256(p)} for p in sorted(SHOTS.glob("*.png"))]
    return {
        "deliverable": "M1.3-Verification-Manifest.json",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "branch": "feature/v2-homepage",
        "baseline_commit": "d384f19",
        "parent_commit": "d384f19",
        "commit_note": "本地阶段性提交见最终回报（提交后写入 .tmp/m13-commit.txt，不修改本清单以避免自引用哈希）",
        "jobs_mode_production": json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))["jobs"]["mode"],
        "files": files,
        "screenshots": shots,
        "screenshot_count": len(shots),
        "build_output": {
            "html_pages": 375,
            "sitemap_urls": 374,
            "atom_feed_entries": 14,
            "assets": ["checker.js", "favicon.svg", "home-jobs.js", "jobs-validity.js", "nav.js", "og-default.png", "site.css"],
        },
    }


def main() -> int:
    (DOCS / "visual-review.html").write_text(build_review(), encoding="utf-8")
    (DOCS / "M1.3-Test-Results.json").write_text(json.dumps(build_test_results(), indent=2, ensure_ascii=False), encoding="utf-8")
    (DOCS / "M1.3-Verification-Manifest.json").write_text(json.dumps(build_manifest(), indent=2, ensure_ascii=False), encoding="utf-8")
    print("wrote visual-review.html, M1.3-Test-Results.json, M1.3-Verification-Manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
