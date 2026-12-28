"""Single workspace entry. No default network access and no caller-controlled output paths."""
import sys
sys.dont_write_bytecode = True
import argparse
import os
from pathlib import Path
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from storage import (OUT, CACHE, POOL, REC, check_path, directory, exclusive, ingest,
                     select, archives, read_json, task_file, dump, now)
from records import read_job, progress, results, summary, update
from documents import overview, rebuild
from pipeline import doctor, run


def parser():
    ap=argparse.ArgumentParser(description='DYgrab · 抖音作品归档与本地转写',allow_abbrev=False)
    commands=ap.add_subparsers(dest='action',required=True)
    def add(cmd,h):
        return commands.add_parser(cmd,help=h,description=h,allow_abbrev=False)
    def author(p,required=False):
        p.add_argument('author',nargs=None if required else '?',help='作者主页长链接、抖音号、唯一昵称或归档文件夹名')
    def device(p):
        p.add_argument('--gpu', action='store_true', help='启用本机 CUDA 浮点模型，单进程。默认 CPU')
    check=add('doctor','检查本地依赖与模型')
    device(check)
    check.add_argument('--smoke',action='store_true',help='用模型自带的中文样例测试')
    add('import','导入或增量合并已核对的主页清单，仅本地').add_argument('catalog',type=Path)
    for action,h in [('status','查看进度'),('rebuild','从已存逐条结果重建文档'),('verify','只读核对结果、文档、进度和索引')]:
        author(add(action,h))
    for action,h in [('process','新建批次，自动跳过已有稿件'),('retry','只重试已记录的失败视频'),('resume','只续提上次对应批次缺失的作品')]:
        p=add(action,h)
        author(p,True)
        device(p)
        if action=='process':
            group=p.add_mutually_exclusive_group(required=True)
            group.add_argument('--all',action='store_true',help='本次可见清单内的全部视频')
            group.add_argument('--limit',type=int,help='主页顺序前 N 个视频，含置顶和已完成项')
            group.add_argument('--ids',nargs='+',help='指定视频 ID 列表')
        else:
            p.add_argument('--batch-id',help='按批次履历指定原始批次。默认最近一次的原批次')
        p.add_argument('--no-prefetch',action='store_true',help='关闭下载与识别间的单条预取')
        source=p.add_mutually_exclusive_group(required=True)
        source.add_argument('--fetch',action='store_true',help='只从抖音的公开分享页获取所选媒体')
        source.add_argument('--media-dir',type=Path,help='仅读取按 ID 命名的本地音视频')
        p.add_argument('--workers',type=int,choices=(1,2,3),default=1,help='识别进程上限，默认 1，仍受可用内存限制')
    return ap


def fix_interruption(folder,data):
    # Caller owns the OS lock. An old in-progress marker cannot represent a live writer.
    j=read_job(data)
    if j.get('state')=='执行中':
        j.update(state='已中断',updated=now(),phase={})
        import batches
        rows=results(folder,data)
        if j.get('run_id'):
            j['saved_ids']=[v for v in j['selected'] if v in rows]
            j['failed_ids']=[v for v in j['failed_ids'] if v not in rows]
            j['errors']={v:e for v,e in j['errors'].items() if v not in rows}
        update(folder,data,rows,j)
        batches.archive(folder,j)


def main():
    args=parser().parse_args()
    directory(OUT)
    directory(CACHE)
    for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):
        os.environ[key]='1'
    for key in ('TMP','TEMP','TMPDIR'):
        os.environ[key]=str(check_path(CACHE))
    tempfile.tempdir=str(CACHE)
    act=args.action
    if act=='status':
        items=[select(args.author)] if args.author else list(archives().values())
        if not items:
            print('尚无已导入作者。')
        for folder,data in items:
            j=read_job(data)
            pf=check_path(folder/REC/'提取进度.json')
            saved=read_json(pf) if pf.exists() else {}
            if (saved.get('task')!=j['state'] or saved.get('updated')!=j.get('updated',data['observed_date'])
                    or saved.get('homepage')!=data['homepage'] or saved.get('selected')!=j['selected']
                    or saved.get('phase')!=j.get('phase',{}) or saved.get('observed_date')!=data['observed_date']):
                saved=progress(data,results(folder,data),j)
            print(summary(saved))
            print('最近记录',j['state'],j.get('updated',''),j.get('phase') or '')
            if j.get('batch_id'):
                print('批次',j['batch_id'],'原范围',len(j['original_ids']),'本次选择',len(j['selected']),'本次新增',len(j['saved_ids']),'原范围内可见未出稿',len(saved['scope_pending']))
        return 0
    if act=='doctor':
        doctor(args.smoke,args.gpu)
        return 0
    with exclusive():
        if act=='import':
            folder,data=ingest(read_json(args.catalog))
            fix_interruption(folder,data)
            rebuild(folder,data)
            overview()
            print(folder)
        elif act in ('verify','rebuild'):
            verify=act=='verify'
            items=[select(args.author)] if args.author else list(archives().values())
            for folder,data in items:
                if not verify:
                    fix_interruption(folder,data)
                rebuild(folder,data,verify)
            overview(verify)
            print('核验通过。' if verify else '文档已同步。')
        else:
            folder,data=select(args.author)
            fix_interruption(folder,data)
            try:
                return run(folder,data,args)
            finally:
                rebuild(folder,data)
                overview()
    return 0


if __name__=='__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('已停止，逐条结果可续提。',file=sys.stderr)
        raise SystemExit(130)
    except (ValueError,RuntimeError,OSError,KeyError,TypeError) as exc:
        print('未完成',str(exc),file=sys.stderr)
        raise SystemExit(1)
