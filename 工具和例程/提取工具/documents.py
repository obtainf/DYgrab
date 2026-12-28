"""Reproducible UTF-8 Markdown views over each author's original catalog and speech."""
import html
import hashlib
from datetime import datetime
from pathlib import Path
import re
from urllib.parse import quote

from storage import (REC, OUT, archives, atomic_text, check_path, component,
                     digest, dump, read_json, now)
from records import progress, read_job, results, summary


def clean(x):
    x = html.escape(str(x or '').strip(), quote=False)
    x = re.sub(r'[\r\n]+',' ',x)
    return re.sub(r'([\\\x60*\[\]|_~])', r'\\\1', x)


def ts(value, rounded=False):
    s = int(round(value)) if rounded else int(value+.001)
    h, r = divmod(s,3600)
    return (f'{h:02}:' if h else '')+f'{r//60:02}:{r%60:02}'


def text(lines):
    return '\n'.join(lines).rstrip()+'\n'


def source(p):
    return 'https://www.douyin.com/'+p['kind']+'/'+p['id']


def fields(p):
    cap = p.get('caption') or ''
    topics = list(dict.fromkeys(re.findall(r'#[^#\s]+',cap)))
    title = p.get('title') or re.sub(r'#[^#\s]+','',cap).strip()
    return title or '未提供标题',cap,' '.join(topics)


def link(p):
    return quote(Path(p).as_posix(),safe='/.-_')


def md_title(title, limit=64):
    return clean(title[:limit]+('…' if len(title)>limit else ''))


def merge(p,r):
    info = dict(p)
    for k in ('date','duration','caption','title','description'):
        if r.get(k) and (not info.get(k) or k in ('date','duration') or
                         (k=='caption' and str(p.get('seen','')) <= str(r.get('snapshot','')))):
            info[k] = r[k]
    return info


def full_name(p):
    date = (p.get('date') or '')[:10]
    if not re.fullmatch(r'\d{4}-\d\d-\d\d',date):
        date = '日期未知'
    return '单篇文案/'+date+'_'+component(fields(p)[0],30)+'_'+p['id']+'.md'


def gap_note(pr,data):
    n = pr.get('expected')
    notes = []
    if not data['observed_end']:
        notes.append('尚未核对到作品页末尾，以下是本次看到的范围。')
    if n is not None and n != pr['visible']:
        notes.append(f"主页显示 {n} 条，本次去重后可见 {pr['visible']} 条，相差 {abs(n-pr['visible'])} 条，原因待核对。")
    if pr['historical']:
        notes.append(f"另保留 {len(pr['historical'])} 条本次未见的历史记录，不据此判断删除。")
    return ' '.join(notes)


def body(p,r,level):
    h = '#'*level
    title,cap,topics = fields(p)
    intro = p.get('description') or '未单独提供，见发布原文'
    if not cap and not p.get('description'):
        intro='未提供'
    title_kind = '标题' if p.get('title') or title=='未提供标题' else '标题（从发布文字分出）'
    yield from [h+' 发布文案','',f'- {title_kind}　{clean(title)}',
        '- 简介　'+clean(intro),'- 话题　'+(clean(topics) or '未标注'),
        '','**发布原文**','','\n'.join('> '+clean(line) for line in (cap or '未提供').splitlines()),'',
        h+' 口播逐字稿','']
    if r.get('flags'):
        yield from ['> **待复核**　'+clean('、'.join(r['flags'])),'']
    note = '专名、数字及同音字请结合原片核对。'
    if r.get('fully_verified') is True:
        note = '已逐句校对。'
    elif r.get('reviewed') or r.get('subtitle_checks'):
        note = '已对照画面字幕抽查部分用词与数字，未逐句人工核对。'
    yield from ['*本地语音识别，时间为段落起点。'+note+'*','']
    for s in r['segments']:
        yield '**'+ts(s['t'])+'**　'+clean(s['text'])
        yield ''


def _byline(data):
    name = clean(data['author'])
    handle = clean(data.get('handle')) or '未提供'
    return f"[{name}]({data['homepage']})　·　抖音号 {handle}"


def _status_label(row):
    if row.get('flags'):
        return '待复核'
    if row.get('fully_verified') is True:
        return '已逐句校对'
    if row.get('reviewed') or row.get('subtitle_checks'):
        return '字幕抽查'
    return '自动检查通过'


def _assign_name(names, p):
    vid = p['id']
    filename = names.setdefault(vid, full_name(p))
    if not re.fullmatch(r'单篇文案/[^/\\:]+_'+re.escape(vid)+r'\.md', filename):
        raise ValueError('单篇文件名不属于本作品')
    return filename


def _source_line(p):
    date = clean(p.get('date')) or '未记录日期'
    line = f"{date}　·　{ts(p['duration'],True)}　·　[抖音原片]({source(p)})"
    if p.get('historical'):
        line += '　·　本次未见'
    return line


def _single(p, r, byline, *, preview=False):
    nav = f"[返回作品目录](../{link('作品目录.md')})"
    # During processing the new anchor does not exist in the previous collection.
    if preview:
        nav += ' · 批次收尾时加入合集'
    else:
        nav += f" · [在合集中查看](../{link('全部口播逐字稿.md')}#v{p['id']})"
    return text(['# '+clean(fields(p)[0]),'',nav,'','## 基本信息','',byline,'',
                 _source_line(p),'',f"- 视频 ID　{p['id']}",'- 来源　'+clean(r.get('source','未记录')),
                 '- 转写模型　'+clean(r.get('model','未记录')),'',*body(p,r,2)])


def documents(folder, data, rows, job, pr, names, *, catalog_only=False):
    name = clean(data['author'])
    byline = _byline(data)
    about = link('作者信息.md')
    catalog = link('作品目录.md')
    allmd = link('全部口播逐字稿.md')
    main = link('../作者总览.md')
    report = link(REC+'/执行报告.md')
    problems = link(REC+'/异常记录.md')
    stats = (f"本次可见 **{pr['visible']}** 条作品，其中视频 **{pr['videos']}** 条。已完成 **{len(pr['completed'])}** 条，"
             f"待提取 **{len(pr['pending'])}** 条，待复核 {len(pr['review'])} 条，异常 {len(pr['errors'])} 条。")
    gap = gap_note(pr,data)
    notice = ['> '+gap,''] if gap else []
    posts = [merge(p, rows.get(p['id'],{})) for p in data['posts']]
    by_id = {p['id']:p for p in posts}
    pinned = sum(p.get('pinned',False) for p in posts if not p.get('historical'))
    tagged = sum(bool(fields(p)[2]) for p in posts if not p.get('historical'))
    pub = [p for p in posts if p['id'] in rows]
    pub.sort(key=lambda p:(p.get('date',''),p['id']),reverse=True)
    for p in pub:
        if not catalog_only or p['id'] in names:
            _assign_name(names,p)
    if len(names)!=len(set(names.values())):
        raise ValueError('检测到单篇文案文件冲突')
    nav = f'[作者总览]({main}) · [作者信息]({about}) · [作品目录]({catalog}) · [口播合集]({allmd}) · [执行报告]({report})'
    checks = (f"[实时进度]({link(REC+'/实时进度.html')}) · [复核清单]({link(REC+'/复核清单.md')})"
              f" · [校订索引]({link(REC+'/校订索引.md')})")
    if catalog_only:
        notice += ['> 正在处理。可先阅读单篇，合集、异常与复核记录在批次收尾时更新。','']
    yield '作者信息.md',text([f'# {name}','',nav,'',byline,'',
          f"- 主页核对日期　{data['observed_date']}",
          '- 作者简介　'+(clean(data.get('bio')) or '本次未记录'),
          f'- 作品页核对到末尾　{"是" if data["observed_end"] else "否"}',
          f'- 本次置顶 {pinned} 条，带话题 {tagged} 条','',stats,'',*notice])
    ix = [f'# {name} · 作品目录','',nav,'',checks,'',byline+f"　·　{data['observed_date']}",'',stats,'',*notice,
          '按主页顺序排列。标题打开原片，口播栏打开已生成的单篇。图文不进语音队列。','',
          '| 序号 | 作品 | 日期 | 时长 | 话题 | 口播 |','| ---: | --- | --- | ---: | --- | --- |']
    for n,p in enumerate(posts,1):
        vid=p['id']
        title,_,topics=fields(p)
        tag='本次未见 · ' if p.get('historical') else ('置顶 · ' if p.get('pinned') else '')
        if vid in rows:
            label = _status_label(rows[vid])
            state = f'[{label}]({link(names[vid])})' if vid in names else '结果已保存，待同步'
        elif p['kind']=='note':
            state='图文'
        elif p.get('historical'):
            state='未核对'
        elif vid in pr['errors']:
            state=f'[异常]({problems})'
        else:
            state='待提取'
        date=clean(p.get('date','')[:10]) or '—'
        duration=ts(p['duration'],True) if p.get('duration') else '—'
        ix.append(f'| {n:03} | {tag}[{md_title(title)}]({source(p)}) | {date} | {duration} | {clean(topics) or "—"} | {state} |')
    yield '作品目录.md',text(ix)
    if catalog_only:
        return
    duration = sum(float(r.get('duration') or r['seconds']) for r in rows.values())
    words = sum(len(s['text']) for r in rows.values() for s in r['segments'])
    hist_count = sum(p['id'] in rows and p.get('historical',False) for p in posts)
    coll=[f'# {name} · 口播逐字稿','',nav,'',byline,'',stats,'',*notice,
          f'合集收录 **{len(pub)}** 篇，含历史稿 {hist_count} 篇。原片合计 **{ts(duration,True)}**，口播约 **{words:,}** 字（含标点）。',
          '','<a id="list"></a>','','## 目录','']
    if pub:
        coll += ['| 发布日期 | 篇目 | 时长 | 单篇 |','| --- | --- | ---: | --- |']
    else:
        coll += ['暂未取得口播稿。']
    for p in pub:
        vid = p['id']
        state = '待复核' if rows[vid]['flags'] else '打开'
        coll.append(f"| {clean(p.get('date','')[:10]) or '—'} | [{md_title(fields(p)[0])}](#v{vid}) | {ts(p['duration'],True)} | [{state}]({link(names[vid])}) |")
    coll.append('')
    for n,p in enumerate(pub,1):
        vid = p['id']
        r = rows[vid]
        title = clean(fields(p)[0])
        line = _source_line(p)
        yield names[vid],_single(p,r,byline)
        coll += ['---','',f'<a id="v{vid}"></a>','',f'## {n:02}　{title}','',line,'',*body(p,r,3),'[返回合集目录](#list)','']
    yield '全部口播逐字稿.md',text(coll)
    issues = [f'# {name} · 异常记录','',f'[返回作品目录](../{catalog})','',*notice]
    for v,err in pr['errors'].items():
        issues.append(f'- [{v}]({source(by_id[v])})　'+clean(err))
    for v in pr['review']:
        issues.append(f'- [复核 {v}](../{link(names[v])})　'+clean('、'.join(rows[v]['flags'])))
    if not pr['review'] and not pr['errors']:
        issues.append('当前没有已记录的转写异常。未执行的作品单列为待提取。')
    yield REC+'/异常记录.md',text(issues)
    selected = job['selected']
    details = ['| 范围 | 数量 |','| --- | ---: |',
               f"| 已生成单篇（含历史与待复核） | {len(pub)} |",
               f"| 当前已通过自动检查 | {len(pr['completed'])} |",
               f"| 图文 | {pr['visible']-pr['videos']} |",
               f"| 本次未见的历史记录 | {len(pr['historical'])} |",
               f"| 合集原片总时长 | {ts(duration,True)} |",
               f"| 口播字数（含标点） | {words:,} |"]
    if selected:
        details += ['', '## 最近一次任务','',f"- 状态　{clean(job['state'])}",
            f"- 选择 {len(selected)} 条，已取得结果 {sum(v in rows for v in selected)} 条",
            f"- 最近记录　{clean(job.get('updated'))}"]
        recent=[rows[v] for v in selected if v in rows]
        media_length=sum(r.get('duration') or r['seconds'] for r in recent)
        size=sum(r.get('bytes') or 0 for r in recent)
        if job.get('started') and job.get('updated'):
            elapsed=(datetime.fromisoformat(job['updated'])-datetime.fromisoformat(job['started'])).total_seconds()
            details += [f"- 本次执行用时　{ts(max(0,elapsed),True)}（含采集和转写，按任务记录计算）"]
        details += [f"- 本次已转写的原片时长　{ts(media_length,True)}"]
        if size:
            details += [f"- 已成功读取的媒体大小　{size/2**20:.1f} MiB"]
        details += ['', '| 作品 | 原片时长 | 识别耗时 | 结果 |','| --- | ---: | ---: | --- |']
        for v in selected:
            if v not in by_id:
                continue
            p=by_id[v]
            name_link=f"[{md_title(fields(p)[0])}]({source(p)})"
            if v in rows:
                r=rows[v]
                sec=ts(float(r.get('duration') or r['seconds']),True)
                cost=ts(r['elapsed'],True) if 'elapsed' in r else '—'
                state=_status_label(r)
                details.append(f"| {name_link} | {sec} | {cost} | [{state}](../{link(names[v])}) |")
            else:
                details.append(f"| {name_link} | — | — | {clean(job.get('errors',{}).get(v,'未完成'))} |")
        checked=[v for v in selected if rows.get(v,{}).get('subtitle_checks')]
        if checked:
            details += ['', '## 画面字幕抽查', '',
                '下表记录本批次对照原片字幕后修正的用词。时间对应画面采样点，逐字稿中的时间是整段口播的起点。没有逐句人工校对，其他位置仍可能存在同音字和代词错误。']
            for v in checked:
                details += ['',f"### {md_title(fields(by_id[v])[0])}",'',
                    f"[阅读单篇](../{link(names[v])}) · [原始识别记录]({link('机器原稿/'+v+'.json')})",'',
                    '| 抽查时间 | 初次识别 | 对照字幕后 |','| ---: | --- | --- |']
                for item in rows[v]['subtitle_checks']:
                    details.append(f"| {ts(item['t'])} | {clean(item['before'])} | {clean(item['after'])} |")
    else:
        details += ['','尚未在本工作区启动批量任务。已有稿件来自本地导入。' if pub else '尚未启动转写。']
    yield REC+'/执行报告.md',text([f'# {name} · 执行报告','',f'[返回作品目录](../{catalog}) · [查看异常]({link("异常记录.md")})',
          '',f"[实时进度]({link('实时进度.html')}) · [批次履历]({link('批次履历.md')}) · [复核清单]({link('复核清单.md')}) · [校订索引]({link('校订索引.md')})",
          '',f"清单日期　{data['observed_date']}",'',stats,'',*notice,*details,'',
          '自动检查覆盖编号、时间戳、空白、异常重复和时长差异。实际文字准确度以原片为准。'])


def managed(path, content, old_hash, verify):
    """Never silently overwrite a document edited outside the generator."""
    check_path(path)
    check = digest(content)
    if path.exists():
        b = path.read_bytes()
        prior = hashlib.sha256(b).hexdigest()
        if prior == check:
            return check
        if not verify and prior != old_hash:
            backup = check_path(OUT/'_历史备份'/'手动修订'/prior[:16]/path.relative_to(OUT))
            if not backup.exists():
                from storage import directory
                directory(backup.parent)
                with backup.open('xb') as f:
                    f.write(b)
            if backup.read_bytes()!=b:
                raise ValueError('手动修改的文档未完成备份，停止更新')
            print('已保留改动副本',backup)
    if verify:
        raise ValueError('产物缺失或有变动，请检查 '+str(path.relative_to(OUT)))
    atomic_text(path,content)
    return check


def publish(folder, data, rows, job, refresh=False):
    """Publish only the committed result. Rebuild will supply collection anchors."""
    vid = job['last_saved']
    post = next((p for p in data['posts'] if p['id']==vid and p['kind']=='video'), None)
    if post is None or vid not in rows:
        raise ValueError('单篇结果不属于当前作者的作品清单')
    row = rows[vid]
    if row.get('id') != vid:
        raise ValueError('单篇结果编号不符')
    pointer = check_path(folder/REC/'文档索引.json')
    index = read_json(pointer) if pointer.is_file() else {}
    names = index.setdefault('names', {})
    hashes = index.setdefault('hashes', {})
    merged = merge(post,row)
    filename = _assign_name(names, merged)
    one = _single(merged, row, _byline(data), preview=True)
    hashes[filename] = managed(folder/filename, one, hashes.get(filename), False)
    if refresh:
        pr = progress(data,rows,job)
        for file,md in documents(folder,data,rows,job,pr,names,catalog_only=True):
            hashes[file] = managed(folder/file,md,hashes.get(file),False)
        index['synced_at'] = now()
    dump(pointer, index)
    if refresh:
        overview(_live=(folder,pr))


def rebuild(folder, data, verify=False):
    rows = results(folder,data)
    job = read_job(data)
    pr = progress(data,rows,job)
    pointer = check_path(folder/REC/'文档索引.json')
    old = read_json(pointer) if pointer.exists() else {}
    names = {k:v for k,v in old.get('names',{}).items() if k in rows}
    hashes = {}
    for file,md in documents(folder,data,rows,job,pr,names):
        hashes[file] = managed(folder/file,md,old.get('hashes',{}).get(file),verify)
    import batches, review, dashboard
    evidence_file=check_path(folder/REC/'复核证据.json')
    ev=read_json(evidence_file) if evidence_file.is_file() else {}
    reports=review.render(data,rows,names,ev)
    reports['批次履历.md']=batches.history(folder,data,job)
    for name,md in reports.items():
        file=REC+'/'+name
        hashes[file]=managed(folder/file,md,old.get('hashes',{}).get(file),verify)
    dashboard.write(folder,data,pr,verify)
    synced = old.get('synced_at')
    if verify:
        if not synced or datetime.fromisoformat(synced).tzinfo is None:
            raise ValueError('缺少有效的文档更新时间，请先重建档案')
    elif not synced or old.get('hashes') != hashes or old.get('names') != names:
        synced = now()
    ledger = dict(names=names,hashes=hashes,synced_at=synced)
    pfile = check_path(folder/REC/'提取进度.json')
    if verify:
        if old!=ledger or not pfile.is_file() or read_json(pfile)!=pr:
            raise ValueError('文档索引或进度与逐条结果不一致')
        extras = {x.name for x in check_path(folder/'单篇文案').glob('*.md')} - {Path(n).name for n in names.values()}
        if extras:
            raise ValueError(f"发现 {len(extras)} 份未登记的单篇，已保留，请核对")
    else:
        dump(pfile,pr)
        dump(pointer,ledger)
    print(summary(pr),flush=True)
    return pr


def overview(verify=False, *, _live=None):
    lines = ['# 抖音作者文案库','',
             '点击作者名查看作品目录，点击合集阅读已转写的口播。计数按最近一次核对到的作品统计。','',
             '| 作者 | 清单日期 | 文档更新（北京时间） | 可见作品 | 视频 | 自动通过 | 待提取 | 待复核 | 异常 | 阅读与检查 |',
             '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |']
    notes=[]
    for folder,data in archives().values():
        # Refreshes during a run reuse other authors' last saved progress. Full
        # rebuilds and read-only verification still compare against all results.
        pfile = check_path(folder/REC/'提取进度.json')
        if _live and folder == _live[0]:
            pr = _live[1]
        elif _live and pfile.is_file():
            pr = read_json(pfile)
        else:
            pr = progress(data,results(folder,data),read_job(data))
        ledger = check_path(folder/REC/'文档索引.json')
        synced = read_json(ledger).get('synced_at') if ledger.is_file() else None
        stamp = datetime.fromisoformat(synced).strftime('%Y-%m-%d %H:%M:%S') if synced else '待同步'
        li=lambda file:link(Path(folder.name)/file)
        name=clean(data['author'])
        lines.append(f"| [{name}]({li('作品目录.md')}) | {pr['observed_date']} | {stamp} | {pr['visible']} | {pr['videos']} | {len(pr['completed'])} | {len(pr['pending'])} | {len(pr['review'])} | {len(pr['errors'])} | [实时进度]({li(REC+'/实时进度.html')}) · [合集]({li('全部口播逐字稿.md')}) · [报告]({li(REC+'/执行报告.md')}) |")
        if gap_note(pr,data):
            notes+=['',f'- **{name}**　'+gap_note(pr,data)]
    if notes:
        lines+=['','## 范围说明',*notes]
    lines+=['','新稿逐篇保存，目录分批更新，合集在批次结束后同步。自动通过只表示通过程序检查。未核实的差额不计入待提取。']
    from storage import CACHE
    index = check_path(CACHE/'总览校验.json')
    old=read_json(index).get('sha256') if index.exists() else None
    sha=managed(OUT/'作者总览.md',text(lines),old,verify)
    if not verify:
        dump(index,dict(sha256=sha))
    elif sha!=old:
        raise ValueError('总览校验信息不一致')
