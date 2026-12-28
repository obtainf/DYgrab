"""One producer, bounded in-memory queue, local speech workers, one writer."""
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
import batches
from documents import publish
import ctypes
import hashlib
import importlib.util
import os
import secrets
import shutil
import sys
import time

from storage import (TOOLS, MEDIA, CACHE, now, uid_of, key_for, check_path,
                     directory, dump)
from records import (update, assess, results, row_file, read_job)
from offline import Speech, MODEL
from public_post import NotAvailable, PauseAccess, acquire

_ENGINE = None
EXTS = ('.mp4','.m4a','.wav','.mp3','.mov','.flac','.webm','.aac','.mkv')


def init_worker(threads):
    global _ENGINE
    sys.dont_write_bytecode = True
    _ENGINE = Speech(TOOLS,threads)


def recognize(path, duration, queued):
    wait_s=max(0, time.monotonic()-queued)
    return dict(_ENGINE.transcribe(path,duration),queue_s=round(wait_s,3))


def free_memory():
    # Keep memory for the desktop, cap parallelism on a single consumer machine.
    free_gib = 0
    if os.name=='nt':
        info = (ctypes.c_ulonglong*8)()
        info[0]=ctypes.sizeof(info)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
            free_gib = info[2] / 2**30
    return free_gib


def worker_count(requested):
    free_gib=free_memory()
    cap = max(1,min(3,int((free_gib-1.5)/1.2),(os.cpu_count() or 2)//3))
    return min(cap,requested or 1)


def start_gpu(threads):
    global _ENGINE
    from gpu import verify_cuda
    _ENGINE=Speech(TOOLS,threads,gpu=True)
    sample=TOOLS/'本地语音识别模型'/MODEL/'test_wavs'/'zh.wav'
    result=_ENGINE.transcribe(sample)
    if not result['segments'] or result['flags']:
        raise RuntimeError('GPU 中文样例识别失败')
    verify_cuda(TOOLS)
    return result['model']


def warm_gpu(pool,threads):
    print('正在验证 GPU 并预热中文识别。首次编译可能需要约两分钟。',flush=True)
    start=time.monotonic()
    try:
        model=pool.submit(start_gpu,threads).result()
    except Exception as exc:
        raise RuntimeError('GPU 验证失败，尚未读取媒体。移除 --gpu 可用 CPU。'+str(exc)) from exc
    seconds=round(time.monotonic()-start,2)
    print(f'GPU 自检通过，{model}，含启动共 {seconds} 秒',flush=True)
    return seconds


def doctor(smoke=False,gpu=False):
    root=TOOLS/'本地语音识别模型'
    lib=TOOLS/'运行环境'/'asr-lib'
    if sys.version_info[:2]!=(3,12):
        raise RuntimeError('这套本地依赖需要 Windows x64 Python 3.12')
    expected = {
        root/'silero_vad.onnx':'9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6',
        root/MODEL/'model.int8.onnx':'c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51',
        root/MODEL/'tokens.txt':'f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc',
    }
    if gpu:
        from gpu import FP32, SHA256, paths
        paths(TOOLS)
        expected.pop(root/MODEL/'model.int8.onnx')
        expected[root/FP32/'model.onnx']=SHA256
    for p,want in expected.items():
        if not p.is_file():
            command = 'python install.py --gpu' if gpu else 'python install.py'
            raise RuntimeError(f'缺少 {p.name}，请在仓库根目录运行 {command}')
        with p.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=want:
                raise ValueError('模型校验失败 '+p.name)
    sys.path.insert(0,str(lib))
    for name in ('numpy','av','sherpa_onnx'):
        spec=importlib.util.find_spec(name)
        if not spec or not spec.origin or not os.path.abspath(spec.origin).startswith(str(lib)+os.sep):
            raise RuntimeError('运行环境缺少本地依赖 '+name)
    if gpu:
        print('GPU 模型与本地依赖文件检查通过。仅使用一个识别进程。')
        if smoke:
            with ProcessPoolExecutor(max_workers=1) as pool:
                warm_gpu(pool,4)
        return
    print('模型与本地依赖校验通过。默认一个识别进程，本机当前允许的上限',worker_count(3))
    if smoke:
        r=Speech(TOOLS,2).transcribe(root/MODEL/'test_wavs'/'zh.wav')
        if not r['segments']:
            raise ValueError('模型自带中文测试音频未能转写')
        print('离线中文音频测试通过',r['seconds'],'秒',len(r['segments']),'段')


def pickup(meta,data,local,fetch_public,events):
    vid = meta['id']
    if local:
        path=next((local/(vid+e) for e in EXTS if (local/(vid+e)).is_file()),None)
        if not path:
            raise NotAvailable('缺少与视频 ID 同名的本地媒体')
        row=dict(meta,author=data['author'],duration=meta.get('duration',0),source='本机文件')
        return row,path,None
    if not fetch_public:
        raise ValueError('未指定来源')
    if shutil.disk_usage(MEDIA).free < 2_500_000_000:
        raise PauseAccess('磁盘剩余空间不足，暂停采集')
    dest=check_path(MEDIA/(key_for(data)+'-'+vid+'-'+secrets.token_hex(10)+'.mp4'))
    page_row=acquire(vid,data['author'],uid_of(data['homepage']),dest,events)
    row=dict(meta)
    row.update({k:v for k,v in page_row.items() if v or k not in row})
    row['source']='抖音公开分享页'
    return row,dest,dest


def explain(err):
    if isinstance(err,NotAvailable):
        return str(err)
    if isinstance(err,ValueError) and str(err) in ('没有音轨','音轨为空','文件超过 3 小时，需分段处理'):
        return str(err)
    return '处理失败（'+type(err).__name__+'）'



def can_fetch_ahead():
    # One running ASR worker may coexist with one in-flight or ready input.
    return free_memory() >= 2.0 and shutil.disk_usage(MEDIA).free >= 4_000_000_000


def run(folder,data,args):
    prior=read_job(data)
    rows=results(folder,data)
    plan,selected,unavailable=batches.scope_for(folder,data,rows,prior,args)
    if unavailable:
        print('本次主页未见，保留历史且不访问',','.join(unavailable))
    if not selected:
        print('所选范围内没有需要处理的作品。未联网，未重复转写。')
        return 0
    if args.media_dir and not args.media_dir.is_dir():
        raise ValueError('本地媒体文件夹不存在')
    gpu=getattr(args,'gpu',False)
    if gpu:
        if args.workers!=1:
            raise ValueError('--gpu 仅支持一个识别进程，请去掉 --workers 或设为 1')
        doctor(gpu=True)
    else:
        doctor()
    directory(MEDIA)
    workers=worker_count(args.workers)
    threads=min(4,max(1,(os.cpu_count() or 2)//(2*workers)))
    with ProcessPoolExecutor(max_workers=workers,initializer=None if gpu else init_worker,
                             initargs=() if gpu else (threads,)) as pool:
        warm_s=warm_gpu(pool,threads) if gpu else None
        return process_batch(folder,data,args,rows,prior,plan,selected,unavailable,
                             workers,threads,pool,warm_s)


def process_batch(folder,data,args,rows,prior,plan,selected,unavailable,workers,threads,pool,warm_s):
    job=batches.begin(folder,data,rows,prior,args,plan,selected,unavailable,workers)
    job['device']='CUDA FP32' if warm_s is not None else 'CPU INT8'
    if warm_s is not None:
        job['gpu_warm_s']=warm_s
    videos={p['id']:p for p in data['posts']}
    job['metrics']={}
    job['prefetched_count']=0
    print('原批次',job['batch_id'],'执行',job['run_id'],flush=True)
    print(f'待处理 {len(selected)} 条，采集端 1 个，本地识别进程上限 {workers}，每进程 {threads} 线程',flush=True)
    def save():
        job['updated']=now()
        job['scope_pending']=[v for v in plan['original_ids'] if v not in rows and v not in unavailable]
        update(folder,data,rows,job)
    def error(vid,exc):
        job['errors'][vid]=explain(exc)
        job['failed_ids'].append(vid)
        job['phase'].pop(vid,None)
        job['metrics'][vid]['result']='失败'
        print(vid,job['errors'][vid],flush=True)
    # Only the coordinator changes records or decides to start the next fetch.
    # A single I/O thread and at most one ready item bound the cache size.
    workers_busy={}
    temp_files=set()
    position=0
    reading=None
    ready=None
    stopped=False
    io_failures=0
    asr_failures=0
    last_fetch=0.0
    def receive(vid, expected_start, events):
        delay=max(0,expected_start-time.monotonic())
        if delay:
            time.sleep(delay)
        start=time.monotonic()
        try:
            item=pickup(videos[vid],data,args.media_dir,args.fetch,events)
            return item,None,start,time.monotonic()
        except Exception as ex:
            return None,ex,start,time.monotonic()
    def discard(temp):
        if temp:
            check_path(temp).unlink(missing_ok=True)
            temp_files.discard(temp)
    def finish(f):
        nonlocal stopped,asr_failures
        vid,row,temp=workers_busy.pop(f)
        m=job['metrics'][vid]
        try:
            try:
                rec=f.result()
                m.update(queue_s=rec.pop('queue_s'),decode_s=rec['decode_s'],asr_s=rec['asr_s'],
                         elapsed_s=rec['elapsed'])
                if not rec.get('segments'):
                    raise NotAvailable('未检测到可读人声，需核对音轨')
                row.update(rec)
                if not row.get('duration'):
                    row['duration']=row['seconds']
                row.update(author_key=key_for(data),snapshot=data['observed_date'])
                item=assess(row,vid,data)
            except Exception as ex:
                error(vid,ex)
                asr_failures+=1
                if isinstance(ex,BrokenProcessPool) or (args.fetch and asr_failures>=3):
                    stopped=True
                save()
                return
            asr_failures=0
            if row_file(folder,vid).exists():
                raise RuntimeError('检测到其他写入，拒绝覆盖已有转写结果')
            began=time.monotonic()
            dump(row_file(folder,vid),item)
            rows[vid]=item
            job['errors'].pop(vid,None)
            job['phase'].pop(vid,None)
            job['saved_ids'].append(vid)
            job['last_saved']=vid
            job['updated']=now()
            m['result']='待复核' if item['flags'] else '已保存'
            publish(folder,data,rows,job,refresh=len(job['saved_ids'])%5==0)
            m['archive_s']=round(time.monotonic()-began,3)
            save()
            print(vid,m['result'],flush=True)
        finally:
            discard(temp)

    save()
    try:
        with ThreadPoolExecutor(max_workers=1,thread_name_prefix='public-media') as io:
            while True:
                # Check for completed ASR while the next media transfer is still running.
                for f in list(workers_busy):
                    if f.done():
                        finish(f)
                if reading is not None and reading.done():
                    item,exc,started,ended=reading.result()
                    reading=None
                    last_fetch=started
                    m=job['metrics'][fetch_vid]
                    m.update(events=events,pickup_s=round(ended-started,3))
                    if exc is not None:
                        error(fetch_vid,exc)
                        io_failures+=1
                        if isinstance(exc,PauseAccess) or (args.fetch and io_failures>=3):
                            stopped=True
                    else:
                        io_failures=0
                        row,path,temp=item
                        if temp:
                            temp_files.add(temp)
                        m['bytes']=row.get('bytes',0)
                        ready=(fetch_vid,row,path,temp,ended)
                        job['phase'][fetch_vid]='等待识别'
                    save()
                if ready and len(workers_busy)<workers and not stopped:
                    vid,row,path,temp,ended=ready
                    f=pool.submit(recognize,path,row.get('duration') or 0,ended)
                    workers_busy[f]=vid,row,temp
                    job['phase'][vid]='转写中'
                    ready=None
                    save()
                if not stopped and reading is None and not ready and position<len(selected):
                    full=len(workers_busy)>=workers
                    if not full or (job['prefetch'] and can_fetch_ahead()):
                        fetch_vid=selected[position]
                        position+=1
                        events=[]
                        if full:
                            job['prefetched_count']+=1
                        job['metrics'][fetch_vid]=dict(prefetched=full)
                        job['phase'][fetch_vid]='预取中' if full else '采集中'
                        save()
                        print(position,'/',len(selected),fetch_vid,flush=True)
                        reading=io.submit(receive,fetch_vid,last_fetch+2 if args.fetch else 0,events)
                running=list(workers_busy)
                if reading is not None:
                    running.append(reading)
                if not running:
                    break
                wait(running,return_when=FIRST_COMPLETED)
        job['state']='采集暂停' if stopped else (
            '有待处理记录' if any(v not in rows or rows[v]['flags'] for v in selected) else
            '本次完成，原批次仍有待办' if job['scope_pending'] else
            '可见范围完成，有作品本次未见' if unavailable else '批次完成')
    finally:
        if job['state']=='执行中':
            job['state']='已中断'
        # On interruption, finish active readers before removing temporary media.
        if workers_busy:
            wait(list(workers_busy))
        if reading is not None and reading.done() and not reading.cancelled() and reading.exception() is None:
            result=reading.result()[0]
            if result and result[2]:
                temp_files.add(result[2])
        job['phase']={}
        save()
        batches.archive(folder,job)
        dump(CACHE/'运行日志'/(key_for(data)+'-最近任务.json'),job)
        for temp in list(temp_files):
            discard(temp)
    return 2 if stopped or any(v not in rows or rows[v]['flags'] for v in selected) else 0
