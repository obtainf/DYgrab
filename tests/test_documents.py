"""Check incremental publication and the preservation of manual edits."""
from contextlib import ExitStack
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from _support import workspace
import documents as dc
import storage as st
import records as rec


class PublishingTest(unittest.TestCase):
    def test_incremental_and_rebuild(self):
        with ExitStack() as stack:
            out=workspace(stack)
            ids=['90' + str(i).zfill(17) for i in range(5)]
            folder,data=st.ingest({'author':'测试作者','handle':'test','homepage':'https://www.douyin.com/user/testing',
                         'observed_date':'2024-01-01','observed_end':True,'expected':5,
                         'posts':[dict(id=v,caption='测试同名 #话题') for v in ids]})
            ledger=folder/st.REC/'文档索引.json'
            combined=folder/'全部口播逐字稿.md'
            catalog=folder/'作品目录.md'
            dc.rebuild(folder,data)
            dc.overview()
            empty=combined.read_bytes()
            rows={}
            job=dict(author_key=st.key_for(data),selected=ids,errors={},phase={},state='执行中')
            for i,v in enumerate(ids,1):
                row=dict(id=v,author=data['author'],duration=3,seconds=3,flags=[],reviewed=i==2,
                         segments=[dict(t=.15,end=2.83,text='第'+str(i)+'条。')])
                rows[v]=row
                st.dump(rec.row_file(folder,v), row)
                job.update(last_saved=v,updated=st.now())
                rec.update(folder,data,rows,job)
                dc.publish(folder,data,rows,job,refresh=i%5==0)
                ix=st.read_json(ledger)
                self.assertEqual(len(ix['names']),i)
                md=st.load(folder/ix['names'][v])
                self.assertIn('第'+str(i)+'条。',md)
                self.assertNotIn('#v'+v,md)
                self.assertEqual(combined.read_bytes(),empty)
                self.assertEqual(unquote(st.load(catalog)).count('](单篇文案/'),5 if i==5 else 0)
            self.assertIn('字幕抽查', st.load(catalog))
            self.assertIn('自动检查通过', st.load(catalog))
            self.assertIn('实时进度.html',unquote(st.load(out/'作者总览.md')))
            first=folder/ix['names'][ids[0]]
            st.atomic_text(first,'我的校订')
            job.update(state='批次完成')
            rec.update(folder,data,rows,job)
            dc.rebuild(folder,data)
            dc.overview()
            self.assertTrue(any(st.load(f)=='我的校订' for f in (out/'_历史备份').rglob(first.name)))
            self.assertIn('#v'+ids[0],st.load(first))
            for v in ids:
                self.assertIn('id="v'+v+'"',st.load(combined))
            files=[combined,catalog,first,ledger,out/'作者总览.md']
            snapshot=[p.stat().st_mtime_ns for p in files]
            with patch.object(dc,'now',return_value='2099-01-01T00:00:00+08:00'):
                dc.rebuild(folder,data)
                dc.overview()
                dc.rebuild(folder,data,verify=True)
                dc.overview(verify=True)
            self.assertEqual(snapshot,[p.stat().st_mtime_ns for p in files])

if __name__=='__main__':
    unittest.main()
