"""Immutable author-scoped plans and append-only execution records."""
import re
import secrets
from datetime import datetime
from pathlib import Path
from storage import (REC, ID, check_path, digest, key_for, read_json, dump, now,
                     atomic_text, task_file)
from records import video_ids

TOKEN = re.compile(r'[0-9]{8}-[0-9]{6}-[a-f0-9]{12}')


def token():
    return datetime.fromisoformat(now()).strftime('%Y%m%d-%H%M%S-') + secrets.token_hex(6)


def base(folder, batch):
    if not TOKEN.fullmatch(batch):
        raise ValueError('批次编号无效')
    return check_path(folder/REC/'批次记录'/batch)


def scope_for(folder, data, rows, prior, args):
    current=video_ids(data)
    visible=set(current)
    unavailable=[]
    source='public' if args.fetch else 'local'
    local_key=digest(str(args.media_dir.resolve()).casefold()) if args.media_dir else None
    if args.action=='process':
        if args.ids:
            want=list(dict.fromkeys(args.ids))
            if set(want)-visible:
                raise ValueError('指定 ID 不在本次可见视频内')
        elif args.limit is not None:
            if args.limit<1:
                raise ValueError('条数须大于 0')
            want=current[:args.limit]
        else:
            want=current
        batch=token()
    else:
        batch=getattr(args,'batch_id',None) or prior.get('batch_id')
        if batch:
            doc=read_json(check_path(base(folder,batch)/'范围.json'))
            if (doc['author_key']!=key_for(data) or doc['batch_id']!=batch
                    or doc.get('local_key')!=local_key or doc['source']!=source):
                raise ValueError('作者、原批次或来源不符。改变来源需显式新建任务')
            want=doc['original_ids']
        else:
            if not prior.get('selected'):
                raise ValueError('没有可恢复的批次，请指定新任务范围')
            if prior.get('source')!=source:
                raise ValueError('续提或重试须使用原来源')
            # Old snapshots cannot tell retry from a new task. Never infer a larger scope.
            want=prior['selected']
            batch=token()
            print('旧版任务仅按最近明确选定的 ID 执行，不扩大范围。')
    if len(want)!=len(set(want)) or any(not ID.fullmatch(v) for v in want):
        raise ValueError('原始批次编号重复或无效')
    unavailable=[v for v in want if v not in visible]
    selected=[v for v in want if v in visible and v not in rows]
    if args.action=='retry':
        # Current per-author errors include unrelated jobs. Intersect with failures
        # explicitly recorded by this batch, including a still-current crashed run.
        if getattr(args,'batch_id',None) or prior.get('batch_id'):
            errors=set()
            for path in base(folder,batch).glob('运行-*.json'):
                j=read_json(check_path(path))
                if j['author_key']==key_for(data) and j['batch_id']==batch:
                    errors.update(j.get('failed_ids',[]))
            if prior.get('batch_id')==batch:
                errors.update(prior.get('failed_ids',[]))
        else:
            errors=set(prior['errors'])
        selected=[v for v in selected if v in errors]
    return dict(batch_id=batch, author_key=key_for(data), source=source,
                local_key=local_key, original_ids=want), selected, unavailable


def begin(folder, data, rows, prior, args, plan, selected, unavailable, workers):
    path=check_path(base(folder,plan['batch_id'])/'范围.json')
    if path.exists():
        if read_json(path)!=plan:
            raise ValueError('拒绝修改已保存的原始批次范围')
    else:
        dump(path, plan)
    if prior.get('selected') and not prior.get('run_id'):
        dump(folder/REC/'历史任务'/('旧版-'+digest(str(prior))[:16]+'.json'),prior)
    return dict(**plan, run_id=token(), action=args.action, selected=selected,
                unavailable=unavailable, phase={}, failed_ids=[], saved_ids=[],
                skipped_ids=[v for v in plan['original_ids'] if v in rows],
                errors={v:e for v,e in prior['errors'].items() if v not in rows},
                started=now(), state='执行中', workers=workers, metrics={},
                prefetch=bool(args.fetch and not getattr(args,'no_prefetch',False)))


def archive(folder, job):
    if not job.get('run_id'):
        return
    if not TOKEN.fullmatch(job['run_id']):
        raise ValueError('运行编号错误')
    target=base(folder,job['batch_id'])/('运行-'+job['run_id'])
    snapshot=check_path(target.with_suffix('.json'))
    if snapshot.exists() and read_json(snapshot)!=job:
        raise ValueError('不覆盖已封存的运行记录')
    dump(snapshot,job)
    stat=job.get('metrics',{})
    h=['# 本次执行明细','',f"原批次　{job['batch_id']}　·　运行　{job['run_id']}",'',
       f"{job['started']} 至 {job['updated']}　·　{job['state']}",'',
       f"原范围 {len(job['original_ids'])} 条，执行 {len(job['selected'])} 条，新增 {len(job['saved_ids'])} 条，失败 {len(job['failed_ids'])} 条。",
       '', '本次未见的原范围编号　'+('、'.join(job['unavailable']) or '无'),'',
       '下表单位为秒。采集含分享页、传输和重试，排队含模型启动与等待。解码与识别分别计时，归档含逐条保存与单篇发布。各阶段可能重叠，不宜相加当作总用时。','',
       '| 作品 | 采集 | 排队 | 解码 | 识别与切段 | 归档 | 状态 |',
       '| --- | ---: | ---: | ---: | ---: | ---: | --- |']
    if job.get('device'):
        device='本次识别使用 '+job['device']
        if 'gpu_warm_s' in job:
            device+=f"。采集前验证及预热用时 {job['gpu_warm_s']} 秒，单独计时"
        h[4:4]=[device+'。','']
    for v in job['selected']:
        m=stat.get(v,{})
        cost=' | '.join(str(m.get(k,'—')) for k in ('pickup_s','queue_s','decode_s','asr_s','archive_s'))
        message=job['errors'].get(v,'失败') if v in job['failed_ids'] else m.get('result','未完成')
        h.append(f'| [{v}](https://www.douyin.com/video/{v}) | {cost} | {message} |')
    atomic_text(target.with_suffix('.md'),'\n'.join(h)+'\n')


def history(folder, data, job):
    """Keep completed legacy runs inspectable without guessing parentage."""
    root=check_path(folder/REC/'批次记录')
    entries={}
    for area,glob in [(check_path(folder/REC/'历史任务'),'*.json'),(root,'*/运行-*.json')]:
        if area.is_dir():
            for p in area.glob(glob):
                j=read_json(check_path(p))
                if j.get('author_key')==key_for(data):
                    entries[(j.get('started') or j.get('updated','未记录'),j.get('run_id',''))]=(j,p)
    if job.get('selected') and not job.get('run_id'):
        entries[(job.get('started') or job.get('updated','未记录'),'')]=(job,None)
    h=['# 批次履历','','[返回执行报告](执行报告.md) · [实时进度](实时进度.html)','',
       '每次执行单列。重试和续提沿用同一原批次。旧记录缺少父子关系，按当时选择数展示，不能累计当作去重结果数。','',
       '| 开始时间 | 原批次 | 操作 | 选择 | 新增 | 异常 | 结果 |','| --- | --- | --- | ---: | ---: | ---: | --- |']
    for slot in sorted(entries,reverse=True):
        j,p=entries[slot]
        kind={'process':'新建','resume':'续提','retry':'重试'}.get(j.get('action'),'旧记录')
        state=j['state']
        if p and j.get('run_id'):
            state='['+state+']('+p.with_suffix('.md').relative_to(folder/REC).as_posix()+')'
        n=len(j['saved_ids']) if 'saved_ids' in j else '—'
        bad=len(j['failed_ids']) if 'failed_ids' in j else len(set(j['selected']) & set(j['errors']))
        h.append(f"| {slot[0]} | {j.get('batch_id','—')} | {kind} | {len(j['selected'])} | {n} | {bad} | {state} |")
    return '\n'.join(h)+'\n'
