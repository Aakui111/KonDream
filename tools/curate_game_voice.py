"""Build an offline Japanese-speech review pack for a local game-voice library.

Original WAVs are read-only. Long clips are split only at ASR utterance boundaries;
all transcript rows remain explicitly unapproved until a person listens and verifies them.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
# Make the already-installed CUDA runtime available to CTranslate2 without a download.
_TORCH_DLLS = ROOT / "Irodori-TTS" / ".venv" / "Lib" / "site-packages" / "torch" / "lib"
_DLL_DIRECTORY_HANDLE = os.add_dll_directory(str(_TORCH_DLLS)) if sys.platform == "win32" and _TORCH_DLLS.is_dir() else None
if _DLL_DIRECTORY_HANDLE is not None:
    os.environ["PATH"] = str(_TORCH_DLLS) + os.pathsep + os.environ.get("PATH", "")

import av
import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel

# The installed ASR wheel predates its local PyAV release; drop one unsupported
# optional keyword while preserving ordinary local-file decoding.
_av_open = av.open
def _compatible_av_open(*args: Any, **kwargs: Any) -> Any:
    kwargs.pop("metadata_errors", None)
    return _av_open(*args, **kwargs)
av.open = _compatible_av_open

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "白上吹雪_游戏语音"
OUTPUT = SOURCE / "AI训练整理"
AUDIO = SOURCE / "音频"
DEFAULT_MODEL = Path(r"D:\work\语音训练\Whisper语音识别模型\whisper-medium")
SPEAKER_ID = "hololive-dreams-00006-shirakami-fubuki"
MAX_CLIP_SECONDS = 14.0

FIELDS = [
    "样本ID", "原语音序号", "标题", "分类", "子类", "文本类型", "候选建议", "筛选说明",
    "时长秒", "日语转写_待核", "其他本地识别参考", "中文语义参考", "机器识别均分",
    "静音概率", "识别分段起秒", "识别分段止秒", "音频文件", "原始音频文件", "原始WAV_SHA256",
    "搭档", "发言顺序", "角色ID", "复核状态", "纳入训练", "训练说话人ID",
]


def load_source_rows() -> list[dict[str, str]]:
    with (SOURCE / "语音清单.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != 340 or len({row["WAV_SHA256"] for row in rows}) != 340:
        raise ValueError("音源清单必须包含 340 段唯一波形；请先确认源文件未被改动。")
    return rows


def known_asr() -> dict[tuple[str, str], dict[str, Any]]:
    path = Path(r"D:\work\解包\工具\台词资料\完整语音识别.jsonl")
    result: dict[tuple[str, str], dict[str, Any]] = {}
    if not path.is_file():
        return result
    with path.open(encoding="utf-8-sig") as handle:
        for line in handle:
            if not line.strip():
                continue
            item = json.loads(line)
            key = (str(item.get("资源名称", "")), str(item.get("SHA256", "")))
            if key[0] and key[1] and item.get("文本"):
                result[key] = item
    return result


def text_of(segment: Any) -> str:
    words = getattr(segment, "words", None)
    text = "".join(getattr(word, "word", "") for word in words) if words else ""
    return text.strip() or str(getattr(segment, "text", "")).strip()


def split_long_words(segment: Any, limit: float = MAX_CLIP_SECONDS) -> list[dict[str, Any]]:
    start, end = float(segment.start), float(segment.end)
    words = list(getattr(segment, "words", None) or [])
    if end - start <= limit:
        text = text_of(segment)
        if not text:
            return []
        return [{"start": start, "end": end, "text": text,
                 "avg_logprob": float(segment.avg_logprob),
                 "no_speech_prob": float(segment.no_speech_prob)}]
    if not words:
        return [{"start": start, "end": end, "text": text_of(segment), "needs_manual_split": True,
                 "avg_logprob": float(segment.avg_logprob),
                 "no_speech_prob": float(segment.no_speech_prob)}]

    groups: list[list[Any]] = []
    group: list[Any] = []
    group_start = start
    for word in words:
        word_start, word_end = float(word.start), float(word.end)
        if group and word_end - group_start > limit:
            groups.append(group)
            group = []
            group_start = word_start
        if not group:
            group_start = word_start
        group.append(word)
        if word_end - group_start >= 4.0 and re.search(r"[。！？!?；;]", str(word.word).rstrip()):
            groups.append(group)
            group = []
            group_start = word_end
    if group:
        groups.append(group)
    return [
        {
            "start": max(start, float(words_in_group[0].start)),
            "end": min(end, float(words_in_group[-1].end)),
            "text": "".join(str(word.word) for word in words_in_group).strip(),
            "avg_logprob": float(segment.avg_logprob),
            "no_speech_prob": float(segment.no_speech_prob),
        }
        for words_in_group in groups
        if words_in_group and "".join(str(word.word) for word in words_in_group).strip()
    ]


def suggested_selection(row: dict[str, str], duration: float, text: str) -> tuple[str, str]:
    reasons: list[str] = []
    if duration < 1.05:
        reasons.append("小于 1.05 秒；不满足当前训练配方的 1 秒窗口并留有安全余量")
    if row.get("文本类型") == "声音说明":
        reasons.append("非词语声音；如需训练请先实际听辨并补日语说话内容或声音标签")
    if "哼唱" in row.get("标题", "") or "哼唱" in row.get("中文", ""):
        reasons.append("哼唱/歌曲，默认排除主说话训练集")
    if row.get("分类") == "启动与标题":
        reasons.append("启动/品牌片段，默认不纳入角色说话训练")
    if not text.strip():
        reasons.append("未取得可用识别文本；先听辨后再纳入")
    if reasons:
        return "否", "；".join(reasons)
    return "待听校", "时长与文本初筛通过；仍须听原音核对日语、人声纯净度及字幕准确性"


def cut_segments(model: WhisperModel, wav_path: Path, row: dict[str, str], source_hash: str,
                 previous: dict[str, Any] | None) -> list[dict[str, Any]]:
    duration = float(row["时长秒"])
    old_segments = previous.get("片段", []) if previous else []
    segments, info = model.transcribe(
        str(wav_path), language="ja", task="transcribe", beam_size=5,
        temperature=0.0, word_timestamps=True, condition_on_previous_text=False,
        initial_prompt="白上吹雪、白上フブキ、ホロライブ。",
        # VAD can discard quiet phrase endings in short, clean, isolated WAVs.
        vad_filter=duration > MAX_CLIP_SECONDS,
        vad_parameters={"min_speech_duration_ms": 120, "min_silence_duration_ms": 350, "speech_pad_ms": 180},
        no_speech_threshold=0.65, log_prob_threshold=-1.1,
    )
    raw: list[dict[str, Any]] = []
    for segment in segments:
        raw.extend(split_long_words(segment))

    # Full, short game lines keep the byte-for-byte-verified source WAV. Only real
    # multi-utterance recordings get copied, cropped WAVs with a 150 ms speech pad.
    useful = [item for item in raw if item["text"]]
    if not useful:
        useful = [{"start": 0.0, "end": duration, "text": "",
                   "avg_logprob": -9.0, "no_speech_prob": 1.0}]
    make_splits = duration > MAX_CLIP_SECONDS or len(useful) > 1
    audio_data: np.ndarray | None = None
    sample_rate = 48000
    if make_splits:
        audio_data, sample_rate = sf.read(wav_path, dtype="int16", always_2d=False)
        if audio_data.ndim != 1 or sample_rate != 48000:
            raise ValueError(f"{wav_path}: expected original 48 kHz mono WAV")

    prepared: list[dict[str, Any]] = []
    for part_index, part in enumerate(useful, 1):
        start, end = max(0.0, float(part["start"])), min(duration, float(part["end"]))
        clip_id = f"{int(row['序号']):03d}-{part_index:02d}"
        length = max(0.0, end - start)
        relative_audio = Path("..") / Path(row["音频路径"])
        split_problem = bool(part.get("needs_manual_split")) or length > 18.0
        if make_splits and audio_data is not None and not split_problem:
            clip_path = OUTPUT / "切分音频" / f"{clip_id}.wav"
            clip_path.parent.mkdir(parents=True, exist_ok=True)
            left = max(0, int((start - 0.15) * sample_rate))
            right = min(len(audio_data), int((end + 0.15) * sample_rate))
            sf.write(clip_path, audio_data[left:right], sample_rate, subtype="PCM_16")
            relative_audio = Path("切分音频") / clip_path.name
        # The previous independently indexed run is supplementary review context,
        # not a substitute for checking this recording and the current transcript.
        old_text = ""
        if previous and old_segments and previous.get("SHA256") == source_hash:
            old_text = " / ".join(str(part.get("文本", "")).strip() for part in old_segments if part.get("文本"))
        confidence = round(float(part.get("avg_logprob", -9.0)), 4)
        no_speech = round(float(part.get("no_speech_prob", 1.0)), 4)
        _, selection_reason = suggested_selection(row, duration if not make_splits else length, part["text"])
        if split_problem:
            selection_reason = "需手动再切分至 18 秒以内；" + selection_reason
        if confidence != "" and confidence < -0.72:
            selection_reason = "识别置信度偏低，请优先听校；" + selection_reason
        source_audio = SOURCE / row["音频路径"]
        prepared.append({
            "样本ID": clip_id, "原语音序号": row["序号"], "标题": row["标题"],
            "分类": row["分类"], "子类": row["子类"], "文本类型": row["文本类型"],
            "候选建议": "否" if split_problem or selection_reason.startswith("需手动再切分") else suggested_selection(row, duration if not make_splits else length, part["text"])[0],
            "筛选说明": selection_reason, "时长秒": f"{length:.3f}",
            "日语转写_待核": part["text"], "其他本地识别参考": old_text,
            "中文语义参考": row["中文"], "机器识别均分": confidence, "静音概率": no_speech,
            "识别分段起秒": f"{start:.3f}", "识别分段止秒": f"{end:.3f}",
            "音频文件": relative_audio.as_posix(), "原始音频文件": row["音频路径"],
            "原始WAV_SHA256": source_hash, "搭档": row["搭档"], "发言顺序": row["发言顺序"],
            "角色ID": row["游戏语音ID"], "复核状态": "待听校", "纳入训练": "否",
            "训练说话人ID": SPEAKER_ID,
            "_play_url": quote(relative_audio.as_posix(), safe="/"),
            "_audio_absolute": (OUTPUT / relative_audio).resolve().as_posix(),
            "_logprob": confidence, "_no_speech": no_speech,
            "_language_probability": float(info.language_probability),
        })
    return prepared


def render_review_html(rows: list[dict[str, Any]], path: Path) -> None:
    embedded = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>白上吹雪 · 日语语音复核</title><style>
:root{color-scheme:dark;--bg:#0a1020;--panel:#121b30;--line:#263650;--muted:#99abc2;--text:#eef4ff;--cyan:#63dbd0;--gold:#f3bd78;--red:#fb9296}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 75% -20%,#18364a 0,transparent 48%),var(--bg);color:var(--text);font:15px/1.5 "Microsoft YaHei UI","Segoe UI",sans-serif}
header{max-width:1340px;margin:28px auto 16px;padding:0 24px}h1{font-size:27px;margin:0 0 7px;letter-spacing:.02em}.sub{color:var(--muted);font-size:13px}.stats{display:flex;gap:9px;flex-wrap:wrap;margin-top:16px}.pill{border:1px solid var(--line);background:#101a2b;border-radius:999px;padding:6px 11px;color:#d5e5f6;font-size:12px}.pill b{color:var(--cyan);padding-right:4px}
main{max-width:1340px;margin:auto;padding:0 24px 48px}.controls{position:sticky;top:0;z-index:3;padding:13px 0;background:linear-gradient(var(--bg) 80%,transparent);display:flex;flex-wrap:wrap;gap:8px;align-items:center}input,select,button,.search{font:inherit;color:var(--text);background:#111c2d;border:1px solid #354760;border-radius:9px;padding:9px 11px}.search{flex:1;min-width:200px}.controls button{cursor:pointer}.controls button:hover{border-color:var(--cyan);color:var(--cyan)}.help{color:var(--muted);font-size:12px;margin:4px 0 13px}
.card{background:linear-gradient(140deg,#151f33,#101727);border:1px solid var(--line);border-radius:15px;padding:16px;margin-bottom:11px;box-shadow:0 8px 28px #0002}.top{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}.id{color:var(--cyan);font-weight:750;font-size:15px}.meta{color:var(--muted);font-size:12px}.badge{border:1px solid #425268;color:#dce7f3;border-radius:999px;padding:3px 8px;font-size:11px}.hint{color:var(--gold);font-size:12px;margin:8px 0 10px}.text{width:100%;min-height:75px;resize:vertical;line-height:1.8;font-size:17px;background:#0b1322;border-color:#2c405a}.audio{display:flex;align-items:center;gap:12px;margin:11px 0 5px}.audio audio{width:min(560px,100%);height:39px}.zh{font-size:13px;color:#bdcce0}.zh b{color:#778ca9;font-weight:500}.actions{display:flex;gap:8px;margin-top:11px;align-items:center;flex-wrap:wrap}.actions button{cursor:pointer}.approve{border-color:#277f78!important;color:#8af0d8!important}.reject{border-color:#8a454f!important;color:#ffb2b4!important}.included{margin-left:auto;font-size:12px;color:#cad6e6}.included input{accent-color:#59d8c1;vertical-align:middle}.empty{text-align:center;padding:55px;color:var(--muted)}.page{display:flex;justify-content:space-between;align-items:center;color:var(--muted);padding:12px 3px;font-size:12px}
@media(max-width:650px){header{margin-top:19px}.controls{position:static}.card{padding:12px}.text{font-size:15px}.included{margin-left:0}}
</style></head><body><header><h1>白上吹雪 <span style="color:var(--cyan)">/</span> 日语语音复核</h1><div class="sub">离线工作 · 音源只读 · 每条转写均是机器初稿。听原音校正后，手动标“通过”才可导出训练集。</div><div id="stats" class="stats"></div></header><main><div class="controls"><input id="search" class="search" placeholder="搜索日语、中文参考、标题或编号"><select id="filter"><option value="all">全部样本</option><option value="candidate">初筛建议</option><option value="unreviewed">未复核</option><option value="approved">已通过</option><option value="excluded">已排除 / 待听校</option></select><button id="back">上一页</button><button id="forward">下一页</button><button id="csv">导出复核 CSV</button><button id="jsonl">导出通过的训练 JSONL</button><label style="cursor:pointer"><span style="display:inline-block;border:1px solid #354760;background:#111c2d;border-radius:9px;padding:9px 11px">载入复核 CSV</span><input id="import" type="file" accept=".csv,text/csv" hidden></label></div><div class="help">建议先“初筛建议”，逐条听音，核正假名/汉字、人名和结尾，然后点“听校通过”或“排除”。短于 1.05 秒、哼唱、非词语声音和品牌声默认不加入台词集；如需保留，请先人工补对日文或英文标签。</div><div id="list"></div><div id="page" class="page"></div></main><script>
const initial=__DATA__;const fields=__FIELDS__;const key="fubuki-voice-review-v1";let rows=initial, page=0, perPage=18;
try{const saved=JSON.parse(localStorage.getItem(key)||"{}");rows=initial.map(x=>({...x,...saved[x["样本ID"]]}));}catch{}
const $=s=>document.querySelector(s);const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
function persist(){try{let a={};for(const r of rows)a[r["样本ID"]]={"日语转写_待核":r["日语转写_待核"],"复核状态":r["复核状态"],"纳入训练":r["纳入训练"]};localStorage.setItem(key,JSON.stringify(a));}catch{}render()}
function visible(){let q=$("#search").value.trim().toLowerCase(),f=$("#filter").value;return rows.filter(r=>{let a=(r["标题"]+r["日语转写_待核"]+r["其他本地识别参考"]+r["中文语义参考"]+r["样本ID"]+r["筛选说明"]).toLowerCase();return(!q||a.includes(q))&&(f==="all"||(f==="candidate"&&r["候选建议"]==="待听校")||(f==="unreviewed"&&r["复核状态"]==="待听校")||(f==="approved"&&r["复核状态"]==="已通过")||(f==="excluded"&&(r["复核状态"]==="排除"||r["候选建议"]==="否")))})}
function render(){let done=rows.filter(r=>r["复核状态"]==="已通过"&&r["纳入训练"]==="是"&&r["日语转写_待核"].trim()).length;$("#stats").innerHTML=`<span class="pill"><b>${rows.length}</b>待核分段</span><span class="pill"><b>${rows.filter(r=>r["候选建议"]==="待听校").length}</b>台词初筛建议</span><span class="pill"><b>${rows.filter(r=>r["复核状态"]==="已通过").length}</b>已听校通过</span><span class="pill"><b>${done}</b>拟训练样本</span><span class="pill"><b>${rows.filter(r=>r["原始音频文件"].startsWith("音频/")===false).length}</b>自动切分片段</span>`;let all=visible(), start=page*perPage, part=all.slice(start,start+perPage);$("#list").innerHTML=part.length?part.map(r=>`<article class="card"><div class="top"><span class="id">${esc(r["样本ID"])}　${esc(r["标题"])}</span><span class="badge">${esc(r["分类"])} · ${esc(r["文本类型"])} · ${esc(r["时长秒"])}s</span><span class="meta">转写参考均分 ${esc(r["机器识别均分"]||"—")} · 静音 ${esc(r["静音概率"]||"—")}</span></div><div class="hint">${esc(r["筛选说明"]||"")}</div><textarea class="text" data-id="${esc(r["样本ID"])}" spellcheck="false" aria-label="${esc(r["样本ID"])} 日语转写">${esc(r["日语转写_待核"])}</textarea><div class="audio"><audio controls preload="none" src="${esc(r._play_url)}"></audio><span class="meta">分段 ${esc(r["识别分段起秒"])}–${esc(r["识别分段止秒"])}s</span></div><div class="zh"><b>中文语义参考：</b>${esc(r["中文语义参考"])}${r["其他本地识别参考"]?`<br><b>另一份本地识别：</b>${esc(r["其他本地识别参考"])}`:""}</div><div class="actions"><button class="approve" data-action="approve" data-id="${esc(r["样本ID"])}">听校通过 · 纳入</button><button class="reject" data-action="reject" data-id="${esc(r["样本ID"])}">排除</button><span class="meta">状态：${esc(r["复核状态"])}</span><label class="included"><input type="checkbox" data-action="include" data-id="${esc(r["样本ID"])}" ${r["纳入训练"]==="是"?"checked":""}> 已复核时纳入训练</label></div></article>`).join(""):`<div class="card empty">该筛选下没有条目</div>`;$("#page").textContent=`第 ${all.length?start+1:0}–${Math.min(start+perPage,all.length)} 条 / ${all.length} 条`;$("#back").disabled=page===0;$("#forward").disabled=start+perPage>=all.length}
function syncInputs(){for(const ta of document.querySelectorAll("textarea[data-id]")){const r=rows.find(x=>x["样本ID"]===ta.dataset.id);if(r)r["日语转写_待核"]=ta.value;}}
function csvCell(x){let s=String(x??"").replaceAll("\\r\\n"," ").replaceAll("\\r"," ").replaceAll("\\n"," ");return/[",\r\n]/.test(s)?'"'+s.replaceAll('"','""')+'"':s}function download(name,data,type){let a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["\ufeff",data],{type}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500)}
$("#search").oninput=()=>{page=0;render()};$("#filter").onchange=()=>{page=0;render()};$("#back").onclick=()=>{page=Math.max(0,page-1);render()};$("#forward").onclick=()=>{page++;render()};
$("#list").addEventListener("input",e=>{if(e.target.matches("textarea[data-id]")){let r=rows.find(x=>x["样本ID"]===e.target.dataset.id);if(r){r["日语转写_待核"]=e.target.value;try{let o=JSON.parse(localStorage.getItem(key)||"{}");o[r["样本ID"]]={"日语转写_待核":r["日语转写_待核"],"复核状态":r["复核状态"],"纳入训练":r["纳入训练"]};localStorage.setItem(key,JSON.stringify(o))}catch{};updateStats()}}});function updateStats(){let done=rows.filter(r=>r["复核状态"]==="已通过"&&r["纳入训练"]==="是"&&r["日语转写_待核"].trim()).length;let p=$("#stats").querySelectorAll(".pill b");if(p.length>3)p[3].textContent=done}
$("#list").addEventListener("click",e=>{let b=e.target.closest("button[data-action]");if(!b)return;syncInputs();let r=rows.find(x=>x["样本ID"]===b.dataset.id);if(!r)return;if(b.dataset.action==="approve"){r["复核状态"]="已通过";r["纳入训练"]="是"}else{r["复核状态"]="排除";r["纳入训练"]="否"}persist()});$("#list").addEventListener("change",e=>{let r=rows.find(x=>x["样本ID"]===e.target.dataset.id);if(r&&e.target.dataset.action==="include"){syncInputs();r["纳入训练"]=e.target.checked?"是":"否";persist()}});
$("#csv").onclick=()=>{syncInputs();persist();let csv=[fields.join(","),...rows.map(r=>fields.map(k=>csvCell(r[k])).join(","))].join("\r\n");download("白上吹雪_日语复核.csv",csv,"text/csv;charset=utf-8")};$("#jsonl").onclick=()=>{syncInputs();persist();let chosen=rows.filter(r=>r["复核状态"]==="已通过"&&r["纳入训练"]==="是"&&r["日语转写_待核"].trim());if(!chosen.length){alert("尚无已听校且勾选纳入的样本。请先逐条复听、校正并通过。");return}let jsonl=chosen.map(r=>JSON.stringify({audio:{path:r._audio_absolute},text:r["日语转写_待核"].trim(),speaker_id:r["训练说话人ID"]})).join("\n")+"\n";download("fubuki_reviewed.jsonl",jsonl,"application/x-ndjson;charset=utf-8")};
$("#import").onchange=async e=>{let f=e.target.files[0];if(!f)return;try{let raw=await f.text();raw=raw.replace(/^\uFEFF/,"");let lines=raw.split(/\r?\n/).filter(Boolean);function parse(s){let a=[],v="",q=false;for(let i=0;i<s.length;i++){let c=s[i];if(q){if(c==='"'&&s[i+1]==='"'){v+='"';i++}else if(c==='"')q=false;else v+=c}else if(c==='"')q=true;else if(c===","){a.push(v);v=""}else v+=c}a.push(v);return a}let h=parse(lines[0]), imported=new Map(lines.slice(1).map(l=>{let a=parse(l),o={};h.forEach((k,i)=>o[k]=a[i]||"");return[o["样本ID"],o]}));rows=rows.map(r=>imported.has(r["样本ID"])?{...r,...imported.get(r["样本ID"])}:r);page=0;persist();alert("已载入与现有音源编号匹配的复核状态。")}catch(err){alert("导入失败："+err)}e.target.value=""};render();
</script></body></html>'''.replace("__DATA__", embedded).replace("__FIELDS__", json.dumps(FIELDS, ensure_ascii=False))
    path.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL, help="本机 faster-whisper 模型目录；不下载模型")
    parser.add_argument("--force", action="store_true", help="只在确认尚未人工复核后才覆盖机器初稿与播放器")
    args = parser.parse_args()
    if not SOURCE.is_dir():
        parser.error(f"找不到语音库: {SOURCE}")
    if not args.model.is_dir():
        parser.error(f"找不到本机日语识别模型: {args.model}；请通过 --model 指定本地目录。")
    review_csv = OUTPUT / "转写复核.csv"
    review_html = OUTPUT / "复核播放器.html"
    if not args.force and (review_csv.exists() or review_html.exists()):
        parser.error("复核结果已存在，拒绝覆盖，避免丢失人工修改；如确需重建，请手动备份后显式添加 --force。")

    OUTPUT.mkdir(parents=True, exist_ok=True)
    raw_rows = load_source_rows()
    old = known_asr()
    preferred = [(item["资源名称"], item["WAV_SHA256"]) for item in raw_rows]
    model = WhisperModel(str(args.model), device="cuda", compute_type="float16", cpu_threads=4, num_workers=1)
    results: list[dict[str, Any]] = []
    partial_path = OUTPUT / ".转写进度.jsonl"
    completed: dict[tuple[str, str], list[dict[str, Any]]] = {}
    if partial_path.exists():
        with partial_path.open(encoding="utf-8") as handle:
            for line in handle:
                item = json.loads(line)
                completed[(item["资源名称"], item["WAV_SHA256"])] = item["samples"]

    try:
        with partial_path.open("a", encoding="utf-8", newline="\n") as checkpoint:
            for index, (row, identity) in enumerate(zip(raw_rows, preferred), 1):
                resource_name, expected_hash = identity
                if identity in completed:
                    results.extend(completed[identity])
                    continue
                source_wav = SOURCE / row["音频路径"]
                if not source_wav.is_file():
                    raise FileNotFoundError(source_wav)
                actual_hash = hashlib.sha256(source_wav.read_bytes()).hexdigest()
                if actual_hash != expected_hash:
                    raise ValueError(f"源 WAV 校验不匹配，已停止且未修改音源：{source_wav}")
                previous = old.get((resource_name, actual_hash))
                samples = cut_segments(model, source_wav, row, actual_hash, previous)
                entry = {"资源名称": resource_name, "WAV_SHA256": actual_hash, "samples": samples}
                checkpoint.write(json.dumps(entry, ensure_ascii=False) + "\n")
                checkpoint.flush()
                results.extend(samples)
                if index == 1 or index % 20 == 0 or index == len(raw_rows):
                    candidates = sum(r["候选建议"] == "待听校" for r in results)
                    print(f"{index}/{len(raw_rows)} 音源；{len(results)} 个转写分段；{candidates} 个初筛台词候选", flush=True)
    except Exception:
        print(f"可续跑进度已保留：{partial_path}", file=sys.stderr)
        raise

    with review_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)
    render_review_html(results, review_html)
    summary = {
        "角色": "白上吹雪（角色编号 00006）",
        "源语音段": len(raw_rows),
        "训练复核分段": len(results),
        "初筛台词候选_未经听校": sum(r["候选建议"] == "待听校" for r in results),
        "默认排除或待听校": sum(r["候选建议"] == "否" for r in results),
        "自动切分源语音": len({r["原语音序号"] for r in results if r["音频文件"].startswith("切分音频/")}),
        "全部复核状态": "待听校；只有人工听音通过的样本可导出",
        "原音": "只读，保留 48 kHz / 16-bit / 单声道 WAV",
        "音质处理": "未降噪、未去混响、未做响度归一化；仅长句在语音边界切段",
        "说话人条件": SPEAKER_ID,
        "复核CSV": review_csv.name,
        "离线播放器": review_html.name,
        "分段音频目录": "切分音频/",
    }
    (OUTPUT / "整理报告.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUTPUT / ".转写进度.jsonl").unlink(missing_ok=True)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

