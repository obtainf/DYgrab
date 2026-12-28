"""Validate and count durable per-video results independently of the queue."""
from collections import Counter
import math
import re
from storage import REC, ROWS, check_path, read_json, task_file, key_for, dump


def video_ids(data):
    return [p['id'] for p in data['posts'] if p['kind']=='video' and not p.get('historical')]


def row_file(folder, vid):
    return check_path(folder/REC/ROWS/(vid+'.json'))


def assess(r, vid, data):
    if r['id'] != vid or r.get('author_key',key_for(data)) != key_for(data):
        raise ValueError('逐条结果与作者或作品编号不符')
    if 'author_key' not in r and r.get('author') != data['author']:
        raise ValueError('旧稿作者不符')
    if not r.get('segments'):
        raise ValueError('没有识别到人声')
    dur = float(r.get('duration') or r.get('seconds') or 0)
    if not (0 < dur < 864000):
        raise ValueError('未获得合理的音轨时长')
    flags = list(r.get('flags') or [])
    prev = -1
    seen = Counter()
    for seg in r['segments']:
        a, b = float(seg['t']), float(seg['end'])
        if not (math.isfinite(a) and math.isfinite(b) and 0 <= a < b and a >= prev):
            raise ValueError('口播时间戳无效或逆序')
        prev = a
        if not isinstance(seg['text'],str) or not seg['text'].strip():
            raise ValueError('发现空白口播段落')
        t = seg['text'].strip()
        seen[t] += 1
        if '\ufffd' in t or re.search(r'(.)\1{11}',t):
            flags.append('疑似乱码或异常重复')
        if len(t)>=15 and seen[t]==3:
            flags.append('多段长句完全相同')
    if float(r['segments'][0]['t'])>50:
        flags.append('开头有较长的未识别人声区间')
    if float(r['segments'][-1]['end']) < dur-50:
        flags.append('尾部有较长的未识别人声区间')
    if float(r['segments'][-1]['end']) > dur+5 or abs(float(r.get('seconds') or dur)-dur)>max(5, dur*.005):
        flags.append('时间轴与原片时长差异较大')
    if len(seen) and sum(len(k)*v for k,v in seen.items()) < dur*.25:
        flags.append('相对于音频时长，识别文字较少')
    return dict(r, flags=list(dict.fromkeys(flags)))


def results(folder, data):
    rows = {}
    known = {p['id'] for p in data['posts'] if p['kind']=='video'}
    for path in check_path(folder/REC/ROWS).glob('*.json'):
        if path.stem not in known:
            raise ValueError('逐条结果存在不属于该作者清单的编号')
        rows[path.stem] = assess(read_json(check_path(path)), path.stem, data)
    return rows


def read_job(data):
    p = task_file(data)
    if not p.is_file():
        return dict(author_key=key_for(data), selected=[], errors={}, phase={}, state='未启动')
    j = read_json(p)
    if j['author_key'] != key_for(data):
        raise ValueError('任务池与作者标识不符')
    return j


def progress(data, rows, job):
    ids = video_ids(data)
    visible_ids=set(ids)
    done = [v for v in ids if v in rows and not rows[v]['flags']]
    review = [v for v in ids if v in rows and rows[v]['flags']]
    failed = {v:job['errors'][v] for v in ids if v not in rows and v in job['errors']}
    pending = [v for v in ids if v not in rows and v not in failed]
    return dict(author=data['author'], homepage=data['homepage'], observed_date=data['observed_date'],
        expected=data.get('expected'), visible=sum(not x.get('historical') for x in data['posts']),
        videos=len(ids), completed=done, review=review, errors=failed, pending=pending,
        historical=[p['id'] for p in data['posts'] if p.get('historical')],
        task=job.get('state'), selected=job['selected'], phase=job.get('phase',{}),
        updated=job.get('updated',data['observed_date']),
        batch_id=job.get('batch_id'), run_id=job.get('run_id'),
        original_ids=job.get('original_ids',job['selected']), saved_ids=job.get('saved_ids',[]),
        scope_pending=[v for v in job.get('original_ids',job['selected']) if v in visible_ids and v not in rows],
        unavailable=[v for v in job.get('original_ids',job['selected']) if v not in visible_ids])


def update(folder, data, rows, job):
    dump(task_file(data),job)
    from dashboard import write
    pr=progress(data,rows,job)
    dump(folder/REC/'提取进度.json',pr)
    write(folder,data,pr)


def summary(pr):
    return (f"{pr['author']}　可见 {pr['visible']}　视频 {pr['videos']}　已完成 {len(pr['completed'])}"
            f"　待提取 {len(pr['pending'])}　待复核 {len(pr['review'])}　异常 {len(pr['errors'])}"
            f"　本次未见 {len(pr['historical'])}")
