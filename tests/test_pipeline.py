"""Exercise coordinator with a single offline recognizer stub and no network."""
from pathlib import Path
import unittest
from unittest.mock import patch
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import time

from _support import workspace
import storage as st
import documents as dc
import records as rec
import batches
import pipeline as pl
import run

def fixture(stack):
    workspace(stack)
    ids=['91' + str(i).zfill(17) for i in range(9)]
    folder,data=st.ingest({'author':'回归测试','handle':'test','homepage':'https://www.douyin.com/user/fixture',
                     'observed_date':'2024-01-01','observed_end':True,'expected':len(ids),
                     'posts':[dict(id=v,caption='同标题 #验证') for v in ids]})
    dc.rebuild(folder,data)
    dc.overview()
    return folder,data,ids

def args(action='process',**kw):
    opts=dict(action=action,fetch=True,no_prefetch=True,media_dir=None,ids=None,limit=None,workers=1,batch_id=None)
    opts.update(kw)
    return SimpleNamespace(**opts)

def asr(path,duration,queued):
    time.sleep(.02)
    return dict(duration=3,seconds=3,elapsed=.02,decode_s=.01,asr_s=.01,queue_s=.01,
                segments=[dict(t=.1,end=2.8,text='正式测试')],flags=[])

def local(row,data,local,fetch,events):
    return dict(row,author=data['author'],duration=3),Path('test.wav'),None

class Flow(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.d,self.c,self.ids=fixture(self.stack)
        self.stack.enter_context(patch.multiple(pl,doctor=lambda:None,
           ProcessPoolExecutor=lambda **kw:ThreadPoolExecutor(max_workers=1),
           recognize=asr,pickup=local,can_fetch_ahead=lambda:True))
    def execute(self,action='process',**kw):
        return pl.run(self.d,self.c,args(action,fetch=False,media_dir=self.d,**kw))

    def test_original_scope_survives_interruption_retry_resume(self):
        calls=[]
        def interrupted(row,*a):
            calls.append(row['id'])
            if len(calls)==2: raise pl.NotAvailable('模拟缺失')
            if len(calls)==3: raise KeyboardInterrupt()
            return local(row,*a)
        with patch.object(pl,'pickup',interrupted),self.assertRaises(KeyboardInterrupt):
            self.execute(limit=6)
        orig=rec.read_job(self.c)
        self.assertEqual(orig['state'],'已中断')
        self.assertEqual(orig['original_ids'],self.ids[:6])
        self.assertEqual(orig['saved_ids'],self.ids[:1])
        first=rec.row_file(self.d,self.ids[0])
        old=first.stat().st_mtime_ns
        self.assertEqual(self.execute('retry'),0)
        retry=rec.read_job(self.c)
        self.assertEqual(retry['selected'],self.ids[1:2])
        self.assertEqual(retry['batch_id'],orig['batch_id'])
        self.assertNotEqual(orig['run_id'],retry['run_id'])
        with self.assertRaises(ValueError):
            pl.run(self.d,self.c,args('resume'))
        with self.assertRaises(ValueError):
            self.execute('resume',batch_id='../')
        self.assertEqual(self.execute('resume'),0)
        resumed=rec.read_job(self.c)
        self.assertEqual(resumed['selected'],self.ids[2:6])
        self.assertEqual(resumed['original_ids'],self.ids[:6])
        self.assertEqual(first.stat().st_mtime_ns,old)
        self.assertEqual(len(rec.results(self.d,self.c)),6)
        dc.rebuild(self.d,self.c)
        dc.overview()
        dc.rebuild(self.d,self.c,True)
        dc.overview(True)
        self.assertEqual(len(list(batches.base(self.d,orig['batch_id']).glob('运行-*.md'))),3)
    def test_explicit_old_scope_and_invisible(self):
        with patch.object(pl,'pickup',side_effect=pl.PauseAccess('暂停')):
            self.assertEqual(self.execute(limit=3),2)
        j=rec.read_job(self.c)
        self.assertEqual(self.execute(ids=[self.ids[-1]]),0)
        self.c['posts'][2]['historical']=True
        self.assertEqual(self.execute('resume',batch_id=j['batch_id']),0)
        current=rec.read_job(self.c)
        self.assertEqual(current['unavailable'],self.ids[2:3])
        self.assertEqual(current['selected'],self.ids[:2])
        self.assertEqual(self.execute('resume'),0)
    def test_no_overwrite_review(self):
        with patch.object(pl,'recognize',lambda *args:dict(asr(*args),flags=['疑点'])):
            self.assertEqual(self.execute(limit=1),2)
        with patch.object(pl,'pickup',side_effect=AssertionError()):
            self.assertEqual(self.execute('resume'),0)
            self.assertEqual(self.execute('retry'),0)
            self.assertEqual(self.execute(limit=1),0)
    def test_prefetch_stops_at_gate(self):
        calls=[]
        def blocked(row,data,localdir,fetch,events):
            calls.append(row['id'])
            if len(calls)==2: raise pl.PauseAccess('拒绝访问')
            return local(row,data,localdir,fetch,events)
        with patch.object(pl,'pickup',blocked):
            self.assertEqual(pl.run(self.d,self.c,args(no_prefetch=False)),2)
        self.assertEqual(calls,self.ids[:2])
        self.assertEqual(rec.read_job(self.c)['state'],'采集暂停')
        self.assertEqual(rec.read_job(self.c)['prefetched_count'],1)
    def test_resources(self):
        with patch.object(pl,'can_fetch_ahead',return_value=False):
            self.assertEqual(pl.run(self.d,self.c,args(no_prefetch=False,limit=2)),0)
        self.assertEqual(rec.read_job(self.c)['prefetched_count'],0)
    def test_status_crash_after_file(self):
        with patch.object(pl,'publish',side_effect=OSError('磁盘写入错误')),self.assertRaises(OSError):
            self.execute(limit=3)
        self.assertEqual(self.execute('resume'),0)
        self.assertEqual(rec.read_job(self.c)['selected'],self.ids[1:3])
        dc.rebuild(self.d,self.c)
        dc.rebuild(self.d,self.c,True)
    def test_legacy_scope(self):
        prior=dict(author_key=st.key_for(self.c),selected=self.ids[1:3],source='public',phase={},errors={},state='已中断')
        self.assertEqual(batches.scope_for(self.d,self.c,{},prior,args('resume'))[1],self.ids[1:3])

if __name__=='__main__':unittest.main()
