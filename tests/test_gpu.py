"""GPU routing tests. No CUDA hardware or network required."""
from unittest.mock import patch, Mock
import unittest
from test_pipeline import args, asr, fixture, local
import pipeline as pl
import records as rec
import run
import storage as st
import gpu
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor

class Gpu(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.d,self.c,self.ids=fixture(self.stack)
        self.fetch=Mock(side_effect=local)
        self.stack.enter_context(patch.multiple(pl,doctor=Mock(),
           ProcessPoolExecutor=lambda **kw:ThreadPoolExecutor(max_workers=1),
           recognize=asr,pickup=self.fetch,can_fetch_ahead=lambda:True))

    def test_cli_cpu_default(self):
        for a in ['doctor','process','retry','resume']:
            parts=[a]+([] if a=='doctor' else ['test','--fetch'])+(['--all'] if a=='process' else [])
            self.assertFalse(run.parser().parse_args(parts).gpu)
            self.assertTrue(run.parser().parse_args(parts+['--gpu']).gpu)

    def test_failed_preflight_stops_before_any_reads(self):
        with patch.object(pl,'start_gpu',side_effect=RuntimeError('无 CUDA')):
            with self.assertRaisesRegex(RuntimeError,'移除 --gpu'):
                pl.run(self.d,self.c,args(gpu=True))
        self.fetch.assert_not_called()
        self.assertFalse(st.task_file(self.c).exists())

    def test_gpu_single_worker(self):
        with self.assertRaisesRegex(ValueError,'一个识别进程'):
            pl.run(self.d,self.c,args(gpu=True,workers=2))
        self.fetch.assert_not_called()

    def test_selected_and_archived(self):
        with patch.object(pl,'start_gpu',return_value='CUDA') as warm:
            self.assertEqual(pl.run(self.d,self.c,args(gpu=True,limit=2)),0)
        warm.assert_called_once()
        j=rec.read_job(self.c)
        self.assertEqual(j['device'],'CUDA FP32')
        self.assertIn('gpu_warm_s',j)
        self.assertEqual(j['saved_ids'],self.ids[:2])
        self.assertEqual(pl.run(self.d,self.c,args('resume',gpu=False)),0)
        self.assertEqual(self.fetch.call_count,2)

    def test_missing_library(self):
        with self.assertRaisesRegex(RuntimeError,'GPU 依赖'):
            gpu.paths(self.d)
