"""Author-local, deterministic QA reports. No writes, network or changes to transcripts."""
from collections import Counter, defaultdict
from hashlib import sha256
import html
import re
from urllib.parse import quote

_DIGITS = re.compile(r'\d+(?:[.,]\d+)*')
_NEG = re.compile(r'不|没|未|并非|无法|禁止|勿|莫|从来没有')
_BROKEN_NUMBER = re.compile(r'(?:超过|低于|售价|价格为|约为)\s*0[0-9]{2,}(?![0-9])')


def esc(value):
    s = html.escape(' '.join(str(value).split()), quote=False)
    return re.sub(r'([\\\x60*\[\]|_~])', r'\\\1', s)


def stamp(seconds):
    whole, tail = divmod(round(float(seconds)*100), 6000)
    return f'{whole:02}:{tail//100:02}.{tail%100:02}'


def line(parts):
    return '\n'.join(parts).rstrip()+'\n'


def original(vid):
    return f'[{vid}](https://www.douyin.com/video/{vid})'


def article(vid,names,label='单篇'):
    name = names.get(vid)
    return f'[{label}](../{quote(name)})' if name else '—'


def rules(data,rows):
    """Only harvest before/after pairs from this author's documented edits."""
    mapping = {}
    for r in rows.values():
        for e in r.get('subtitle_checks',[]):
            a,b = e['before'],e['after']
            if not 3 <= len(a) <= 60 or a == b or a in b:
                continue
            if _DIGITS.findall(a) != _DIGITS.findall(b):
                mapping[a]='数字'
            elif _NEG.findall(a) != _NEG.findall(b):
                mapping[a]='否定词'
            elif len(a)>=4:
                mapping[a]='用词'
    return mapping


def timeline(r):
    end = 0.0
    for i,s in enumerate(r['segments']):
        a,b = float(s['t']),float(s['end'])
        if round(a-end,4)>20:
            yield '段间空白' if i else '开头空白',end,a
        elif a<end:
            yield '时间重叠',a,min(end,b)
        end=max(end,b)
    length=float(r.get('duration') or r.get('seconds') or 0)
    if round(length-end,4)>20:
        yield '尾部空白',end,length


def excerpt(s,word):
    i=s.find(word)
    j=i+len(word)
    left=max(s.rfind(c,0,i)+1 for c in '。！？\n')
    right=min((s.find(c,j)+1 for c in '。！？\n' if c in s[j:]), default=len(s))
    return ('…' if i-left>45 else '')+esc(s[max(left,i-45):i])+'**'+esc(word)+'**'+esc(s[j:min(j+45,right)])+('…' if right-j>45 else '')


def status(record):
    if record.get('fully_verified') is True:
        return '已逐句校对'
    if record.get('subtitle_checks') or record.get('reviewed'):
        return '已抽查字幕'
    return '未记录字幕抽查'


def render(data,rows,names,evidence=None):
    """Return documents relative to _提取记录. Evidence is optional by work ID."""
    evidence=evidence or {}
    mapping=rules(data,rows)
    words=re.compile('|'.join(re.escape(key) for key in sorted(mapping,key=len,reverse=True))) if mapping else None
    items, intervals, edits = [], [], []
    freq=defaultdict(set)
    samples=defaultdict(list)
    endings=defaultdict(list)
    levels=Counter()
    all_status=[]
    ordered=sorted(rows)
    for vid in ordered:
        r=rows[vid]
        level=status(r)
        levels[level]+=1
        if evidence.get(vid,{}).get('caption'):
            level+=' · 本次核对过金额字幕'
        machine='待复核' if r.get('flags') else '通过'
        changes=r.get('subtitle_checks',[])
        all_status.append(f"| {original(vid)} | {article(vid,names)} | {machine} | {level} | {len(changes)} |")
        for e in changes:
            edits.append((vid,e))
        intervals.extend((vid,kind,a,b) for kind,a,b in timeline(r))
        tail=re.sub(r'[\W_]','',''.join(s['text'] for s in r['segments'][-8:]))[-20:]
        if len(tail)==20:
            endings[tail].append(vid)
        for seg in r['segments']:
            s=seg['text']
            found={m.group():mapping[m.group()] for m in words.finditer(s)} if words else {}
            found.update({m.group():'数字' for m in _BROKEN_NUMBER.finditer(s)})
            for word,kind in found.items():
                freq[word].add(vid)
                items.append((kind,vid,seg['t'],word,excerpt(s,word)))
            if not found and not r.get('flags'):
                bucket='含数字' if _DIGITS.search(s) else '含否定词' if _NEG.search(s) else '其他'
                key=sha256(f"{vid}/{seg['t']}".encode()).digest()
                samples[bucket].append((key,vid,seg['t'],s))
    nav='[作品目录](../作品目录.md) · [校订索引](校订索引.md)'
    name=esc(data['author'])
    high=[x for x in items if x[0]!='用词']
    low=[x for x in items if x[0]=='用词']
    counts=Counter(x[0] for x in items)
    gaps=Counter(x[1] for x in intervals)
    qa=[f'# {name} · 复核清单','',nav,'',
        f"共 {len(rows)} 篇。先核对 **{counts['数字']}** 处数字、**{counts['否定词']}** 处否定词，再看 {len(low)} 处用词提示。段间空白超过 20 秒的有 {gaps['段间空白']} 处，时间重叠 {gaps['时间重叠']} 处。",'',
        '点击作品编号打开原片，按段落起点回看。时间用“分:秒.百分秒”表示。仅对同一作者的已知疑词、历史修订前用语和特定数字格式给出提示，每段相同疑词计一次。命中数不能用于估算字错率，未核实的内容保留原样。','',
        '## 数字和否定词','']
    if high:
        qa+=['| 作品 ID | 稿件 | 段落起点 | 类别 | 原句节选 | 核对记录 |','| --- | --- | --- | --- | --- | --- |']
        for kind,v,t,word,context in high:
            note='待核对'
            ev=evidence.get(v)
            if ev and kind=='数字' and ev.get('term',word)==word and (
                    not ev.get('term') or any(s['t']==t and t-1<=ev.get('t',-1)<=s['end']+1 for s in rows[v]['segments'])):
                parts=[stamp(ev['t'])] if ev.get('t') is not None else []
                if ev.get('caption'):
                    parts+=['字幕“'+esc(ev['caption'])+'”']
                parts+=[esc(ev.get('reason') or '仍需听核')]
                note='　'.join(parts)
            qa.append(f'| {original(v)} | {article(v,names)} | {stamp(t)} | {kind} | {context} | {note} |')
    else:
        qa+=['本次没有命中。']
    qa+=['','## 时间轴','',
         '空白可能是音乐、停顿或画面展示。按起止时间回看后判断，单凭时长不能断定漏转。','']
    if intervals:
        qa+=['| 作品 ID | 稿件 | 类型 | 起点 | 终点 | 秒数 | 已有提示或记录 |','| --- | --- | --- | ---: | ---: | ---: | --- |']
        for v,kind,a,b in intervals:
            notes=[]
            gap=evidence.get(v,{}).get('gap',{})
            if kind=='段间空白' and gap.get('start')==a:
                notes.append(gap['reason'])
            if kind=='尾部空白':
                notes+=[x for x in rows[v].get('flags',[]) if '尾部' in x]
                ev=evidence.get(v,{})
                if ev.get('reason') and not ev.get('caption'):
                    notes.append(ev['reason'])
            qa.append(f"| {original(v)} | {article(v,names)} | {kind} | {stamp(a)} | {stamp(b)} | {b-a:.2f} | {esc('。'.join(notes)) or '—'} |")
    else:
        qa+=['未发现超过 20 秒的空白或重叠。']
    qa+=['','## 未命中片段抽样','',
         '从未命中疑词且通过自动检查的段落中，每类稳定抽取最多 3 篇的各一段，用于检查规则可能遗漏的错误。节选以段落前 80 字为限。','',
         '| 类别 | 作品 ID | 稿件 | 段落起点 | 节选 |','| --- | --- | --- | --- | --- |']
    for label in ('含数字','含否定词','其他'):
        picked=set()
        for _,v,t,s in sorted(samples[label]):
            if v in picked:
                continue
            picked.add(v)
            qa.append(f"| {label} | {original(v)} | {article(v,names)} | {stamp(t)} | {esc(s[:80])}{'…' if len(s)>80 else ''} |")
            if len(picked)>=3:
                break
    qa+=['','## 用词提示','']
    if low:
        qa+=['| 疑词 | 命中篇数 |','| --- | ---: |']
        for w in sorted({x[3] for x in low},key=lambda w:(-len(freq[w]),w)):
            qa.append(f'| {esc(w)} | {len(freq[w])} |')
        # A recurring closing speech often triggers several rules at once.
        # Keep a single seek target for those cases.
        grouped=defaultdict(list)
        for _,v,t,word,context in low:
            grouped[v,t].append(context)
        qa+=['',f'同段疑词合并显示，可集中回看 {len(grouped)} 段。','',
             '| 作品 ID | 稿件 | 段落起点 | 原句节选 |','| --- | --- | --- | --- |']
        for (v,t),contexts in grouped.items():
            qa.append(f"| {original(v)} | {article(v,names)} | {stamp(t)} | {'<br>'.join(contexts)} |")
    else:
        qa+=['本次没有命中。']
    qa+=['','## 相似片尾候选','',
         '按口播末尾去掉标点和空白后的 20 个字符分组，只列至少两篇的组。文字相似不能证明音频相同，逐篇确认前不移植其他视频的片尾或时间戳。','']
    groups=[(tail,vs) for tail,vs in endings.items() if len(vs)>1]
    if not groups:
        qa+=['暂未发现相同片尾。']
    for tail,vs in sorted(groups,key=lambda x:(-len(x[1]),x[0])):
        qa+=[f'### {len(vs)} 篇 · {esc(tail)}','',
             '、'.join(article(v,names,v) for v in vs),'']
    ledger=[f'# {name} · 校订索引','','[作品目录](../作品目录.md) · [复核清单](复核清单.md)','',
            f"收录 {len(rows)} 篇。未记录字幕抽查 {levels['未记录字幕抽查']} 篇，已抽查字幕 {levels['已抽查字幕']} 篇，已逐句校对 {levels['已逐句校对']} 篇。保留 {len(edits)} 处可追溯修订。",'',
            '以上统计依据原稿记录。另行对照的画面或音频证据单列在复核清单中，不纳入原稿修订数。自动检查只核验文件、时间和识别异常。旧稿如只有抽查标记，修订明细计为 0，不补造记录。','',
            '## 历次字幕修订','']
    if edits:
        ledger+=['| 作品 ID | 稿件 | 段落起点 | 画面时间 | 机器原文 | 校订文字 | 依据 |','| --- | --- | ---: | ---: | --- | --- | --- |']
        for v,e in edits:
            ts=stamp(e['segment_start']) if e.get('segment_start') is not None else '未记录'
            ledger.append(f"| {original(v)} | {article(v,names)} | {ts} | {stamp(e['t'])} | {esc(e['before'])} | {esc(e['after'])} | 画面字幕 · [机器原稿](机器原稿/{v}.json) |")
    else:
        ledger+=['暂无逐项修订记录。']
    ledger+=['','## 逐篇核验情况','','| 作品 ID | 稿件 | 自动检查 | 文字核对 | 修订明细 |',
             '| --- | --- | --- | --- | ---: |',*all_status]
    return {'复核清单.md':line(qa),'校订索引.md':line(ledger)}
