"""Create cautious, source-grouped review tiers for the Fubuki Irodori corpus."""
from __future__ import annotations
import argparse, csv, hashlib, json, math, sys, wave
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import curate_game_voice as curate

OUT = curate.OUTPUT
BASE_FIELDS = list(curate.FIELDS)
PLAN_FIELDS = ["训练层级建议", "建议数据集", "来源分组", "人工复核优先级"]
FIELDS = BASE_FIELDS + PLAN_FIELDS


def tier(row: dict[str, str]) -> str:
    if row.get("候选建议") != "待听校":
        return "默认排除"
    if row.get("分类") == "情绪与回应":
        return "情绪扩展"
    if float(row.get("时长秒") or 0) >= 2.0:
        return "主训练候选"
    return "短句补充"


def assign_splits(rows: list[dict[str, str]], holdout_fraction: float) -> set[str]:
    by_category: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["训练层级建议"] != "默认排除":
            by_category[row["分类"]].add(row["来源分组"])
    validation_groups: set[str] = set()
    for category, groups in sorted(by_category.items()):
        ordered = sorted(
            groups,
            key=lambda group: hashlib.sha256(
                f"fubuki-grouped-holdout-v1:{category}:{group}".encode("utf-8")
            ).digest(),
        )
        count = min(len(ordered), max(1, math.ceil(len(ordered) * holdout_fraction)))
        validation_groups.update(ordered[:count])
    for row in rows:
        row["建议数据集"] = (
            "不纳入" if row["训练层级建议"] == "默认排除"
            else "验证建议" if row["来源分组"] in validation_groups
            else "训练建议"
        )
    return validation_groups


def audio_seconds(row: dict[str, str]) -> float:
    with wave.open(str((OUT / row["音频文件"]).resolve()), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def export_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def upgrade_page(path: Path) -> None:
    page = path.read_text(encoding="utf-8")
    old_select = '<select id="filter"><option value="all">全部样本</option><option value="candidate">初筛建议</option><option value="unreviewed">未复核</option><option value="approved">已通过</option><option value="excluded">已排除 / 待听校</option></select>'
    new_select = '<select id="filter"><option value="all">全部样本</option><option value="primary">主训练候选 ≥2秒</option><option value="short">短句补充</option><option value="emotion">情绪扩展</option><option value="candidate">初筛建议</option><option value="train">训练建议池</option><option value="validation">同源分组的验证建议池</option><option value="unreviewed">未复核</option><option value="approved">已通过</option><option value="excluded">已排除 / 待听校</option></select>'
    if old_select not in page:
        raise ValueError("播放器筛选框结构与预期不符；保留原页面并停止。")
    page = page.replace(old_select, new_select, 1)
    old_button = '<button id="jsonl">导出通过的训练 JSONL</button>'
    new_button = '<button id="jsonl">导出训练建议池 JSONL</button><button id="validation-jsonl">导出验证建议池 JSONL</button>'
    if old_button not in page:
        raise ValueError("播放器导出按钮结构与预期不符；保留原页面并停止。")
    page = page.replace(old_button, new_button, 1)
    old_badge = '${esc(r["分类"])} · ${esc(r["文本类型"])} · ${esc(r["时长秒"])}s'
    new_badge = '${esc(r["训练层级建议"]||"待分层")} · ${esc(r["建议数据集"]||"待分组")} · ${esc(r["时长秒"])}s'
    if old_badge not in page:
        raise ValueError("播放器样本标签结构与预期不符；保留原页面并停止。")
    page = page.replace(old_badge, new_badge, 1)
    old_visible = page[page.index("function visible(){"):page.index("\nfunction render(){")]
    new_visible = '''function visible(){let q=$("#search").value.trim().toLowerCase(),f=$("#filter").value;return rows.filter(r=>{let a=(r["标题"]+r["日语转写_待核"]+r["其他本地识别参考"]+r["中文语义参考"]+r["样本ID"]+r["筛选说明"]+r["训练层级建议"]+r["来源分组"]).toLowerCase();return(!q||a.includes(q))&&(f==="all"||(f==="primary"&&r["训练层级建议"]==="主训练候选")||(f==="short"&&r["训练层级建议"]==="短句补充")||(f==="emotion"&&r["训练层级建议"]==="情绪扩展")||(f==="candidate"&&r["候选建议"]==="待听校")||(f==="train"&&r["建议数据集"]==="训练建议")||(f==="validation"&&r["建议数据集"]==="验证建议")||(f==="unreviewed"&&r["复核状态"]==="待听校")||(f==="approved"&&r["复核状态"]==="已通过")||(f==="excluded"&&(r["复核状态"]==="排除"||r["候选建议"]==="否")))})}'''
    page = page.replace(old_visible, new_visible, 1)
    start = page.index('$("#jsonl").onclick=()=>{')
    end = page.index('$("#import").onchange=', start)
    exporter = '''function exportJsonl(split,filename){syncInputs();persist();let chosen=rows.filter(r=>r["复核状态"]==="已通过"&&r["纳入训练"]==="是"&&r["日语转写_待核"].trim()&&r["建议数据集"]===split);if(!chosen.length){alert("该分组尚无已听校并勾选纳入的样本。请先听原音、校正转写并逐条通过。");return}let jsonl=chosen.map(r=>JSON.stringify({audio:{path:r._audio_absolute},text:r["日语转写_待核"].trim(),speaker_id:r["训练说话人ID"]})).join("\\n")+"\\n";download(filename,jsonl,"application/x-ndjson;charset=utf-8")}$("#jsonl").onclick=()=>exportJsonl("训练建议","fubuki_train_reviewed.jsonl");$("#validation-jsonl").onclick=()=>exportJsonl("验证建议","fubuki_validation_reviewed.jsonl");'''
    page = page[:start] + exporter + page[end:]
    # Persist imported source-level group choices along with human review decisions.
    page = page.replace('"纳入训练":r["纳入训练"]};localStorage.setItem', '"纳入训练":r["纳入训练"],"训练层级建议":r["训练层级建议"],"建议数据集":r["建议数据集"]};localStorage.setItem')
    page = page.replace('"纳入训练":r["纳入训练"]};localStorage.setItem(key,JSON.stringify(o))', '"纳入训练":r["纳入训练"],"训练层级建议":r["训练层级建议"],"建议数据集":r["建议数据集"]};localStorage.setItem(key,JSON.stringify(o))')
    path.write_text(page, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review-csv", type=Path, default=OUT / "转写复核.csv",
                        help="当前的人工复核 CSV；可使用播放器导出的版本")
    parser.add_argument("--holdout", type=float, default=0.05,
                        help="按原录音分组、逐分类保留验证建议的来源比例 (default: 0.05)")
    args = parser.parse_args()
    if not 0.0 < args.holdout < 0.5:
        parser.error("--holdout 必须大于 0 且小于 0.5")
    if not args.review_csv.is_file():
        parser.error(f"复核清单不存在：{args.review_csv}")
    with args.review_csv.open(encoding="utf-8-sig", newline="") as handle:
        source_rows = list(csv.DictReader(handle))
    if len(source_rows) != 404 or len({row["样本ID"] for row in source_rows}) != len(source_rows):
        parser.error("输入必须是当前这 404 个唯一分段的复核清单；未创建分组文件。")

    plan: list[dict[str, str]] = []
    for source_row in source_rows:
        row = {field: source_row.get(field, "") for field in BASE_FIELDS}
        row["训练层级建议"] = tier(row)
        row["来源分组"] = f"SRC-{int(row['原语音序号']):03d}"
        confidence = float(row["机器识别均分"] or -9)
        row["人工复核优先级"] = (
            "需重点听校：识别分数偏低" if confidence < -0.72
            else "需人工逐句听校"
        )
        plan.append(row)

    validation_groups = assign_splits(plan, args.holdout)
    # The split is only a recommendation. Preserve every original audio and reject
    # any path/hash mismatch before writing derived review files.
    for index, source in enumerate(curate.load_source_rows(), 1):
        path = curate.SOURCE / source["音频路径"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != source["WAV_SHA256"]:
            raise ValueError(f"原始音频哈希不匹配，已停止：{path}")
    for row in plan:
        audio = (OUT / row["音频文件"]).resolve()
        if not audio.is_file():
            raise FileNotFoundError(f"找不到分段音频：{row['样本ID']} {audio}")
        row["_play_url"] = curate.quote(Path(row["音频文件"]).as_posix(), safe="/")
        row["_audio_absolute"] = audio.as_posix()

    # Publish independent CSV tiers so the lengthy core review can be prioritized.
    suffix = "_待听校.csv"
    partitions = {
        "01_主训练候选": [r for r in plan if r["训练层级建议"] == "主训练候选"],
        "02_短句补充": [r for r in plan if r["训练层级建议"] == "短句补充"],
        "03_情绪扩展": [r for r in plan if r["训练层级建议"] == "情绪扩展"],
        "04_默认排除": [r for r in plan if r["训练层级建议"] == "默认排除"],
        "05_全部源录音分组": plan,
    }
    for name, rows in partitions.items():
        export_csv(OUT / f"{name}{suffix}", rows)
    export_csv(OUT / f"00_训练分层总表{suffix}", plan)

    # Render the familiar review page with a few extra filters and separate,
    # explicitly human-approved, train/validation audio JSONL exports.
    curate.FIELDS[:] = FIELDS
    review_page = OUT / "分层复核播放器.html"
    curate.render_review_html(plan, review_page)
    upgrade_page(review_page)

    tier_duration: dict[str, float] = defaultdict(float)
    split_duration: dict[str, float] = defaultdict(float)
    tier_count: Counter[str] = Counter()
    split_count: Counter[str] = Counter()
    tier_sources: dict[str, set[str]] = defaultdict(set)
    for row in plan:
        group = row["来源分组"]
        tier_count[row["训练层级建议"]] += 1
        split_count[row["建议数据集"]] += 1
        tier_sources[row["训练层级建议"]].add(group)
        actual_duration = audio_seconds(row)
        tier_duration[row["训练层级建议"]] += actual_duration
        split_duration[row["建议数据集"]] += actual_duration
    train_groups = {r["来源分组"] for r in plan if r["建议数据集"] == "训练建议"}
    valid_groups = {r["来源分组"] for r in plan if r["建议数据集"] == "验证建议"}
    if train_groups & valid_groups:
        raise AssertionError("来源分组泄漏到训练和验证两侧")

    summary = {
        "角色": "白上吹雪（00006）",
        "源语音": 340,
        "分段总数": len(plan),
        "原音完整校验": "340 / 340 个原始 SHA-256 完全匹配；音频文件未改动",
        "层级统计_未人工批准": {
            name: {"分段数": tier_count[name], "来源录音数": len(tier_sources[name]),
                   "音频总时长秒": round(tier_duration[name], 2),
                   "音频总时长": f"{int(tier_duration[name]//60):02d}:{round(tier_duration[name]%60):02d}"}
            for name in ("主训练候选", "短句补充", "情绪扩展", "默认排除")
        },
        "分组建议_未人工批准": {
            name: {"分段数": split_count[name], "来源录音数": len({r["来源分组"] for r in plan if r["建议数据集"] == name}),
                   "音频总时长秒": round(split_duration[name], 2),
                   "音频总时长": f"{int(split_duration[name]//60):02d}:{round(split_duration[name]%60):02d}"}
            for name in ("训练建议", "验证建议", "不纳入")
        },
        "验证集划分说明": f"按原始录音序号分组，在各分类内按 {args.holdout:.0%} 向上取整并至少保留 1 个源录音；同一源录音切出的分段不会跨组。",
        "状态": "所有机器初稿仍须人工复听；建议层级/训练验证分配不代表质量验收。",
        "风格标注": "尚未生成 Voice/Style captions；若需按提示控制语气，请听校后另做描述标注。",
        "人工入口": review_page.name,
        "主训练候选清单": "01_主训练候选_待听校.csv",
    }
    summary_path = OUT / "训练分组建议.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
