"""No external requests. Mock the opener and exercise the real policy and file writes."""
from email.message import Message
from http.client import IncompleteRead
from io import BytesIO
import json
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch
from urllib.error import HTTPError

from _support import temporary_files
import public_post as m

VID='9' * 19
SRC='https://a.douyinvod.com/test?token=never_log'
ALT='https://b.douyinvod.com/test?token=never_log'
DATA=b'x'*2050


class Resp(BytesIO):
    def __init__(self,data=DATA,kind='video/mp4',length='auto',status=200):
        super().__init__(data)
        self.headers=Message()
        self.headers['Content-Type']=kind
        if length is not None:
            self.headers['Content-Length']=str(len(data) if length=='auto' else length)
        self.status=status


def page(sources=(SRC,),uid='home',**extra):
    post=dict(aweme_id=VID,video=dict(duration=60000,play_addr=dict(url_list=sources)),
              author=dict(nickname='author',sec_uid=uid),**extra)
    script={'loaderData':{'a':{'videoInfoRes':{'item_list':[post]}}}}
    return Resp(('window._ROUTER_DATA='+json.dumps(script)).encode(),'text/html')


def http(code):
    return HTTPError(SRC,code,'never_log',Message(),BytesIO())


class MediaTests(TestCase):
    def setUp(self):
        self.temp=temporary_files()
        self.addCleanup(self.temp.cleanup)
        self.dest=Path(self.temp.name)/'video.mp4'
        self.events=[]
        opener=patch.object(m,'build_opener')
        self.open=opener.start().return_value.open
        self.addCleanup(opener.stop)
        delay=patch.object(m.time,'sleep')
        self.sleep=delay.start()
        self.addCleanup(delay.stop)

    def tearDown(self):
        s=json.dumps(self.events)
        self.assertNotIn('never_log',s)
        self.assertNotIn('https',s)
        for event in self.events:
            self.assertEqual(event['id'],VID)

    def acquire(self,*responses):
        self.open.side_effect=responses
        return m.acquire(VID,'author','home',self.dest,self.events)

    def test_validate_urls(self):
        for url,hint in {
                'http://douyin.com':'协议','https://douyin.com:80':'端口',
                'https://douyin.com:99999':'端口','https://douyin.com:':'端口',
                'https://u:p@douyin.com':'用户信息','https://douyin.com.net/':'主机',
                'https://evil-douyin.com/':'主机','https://.douyin.com/':'主机',
                'https://127.0.0.1/':'主机','https://d.douyin.com/\\':'格式',
                'https://[bad':'格式','https://douyin.com/\n':'格式'}.items():
            with self.subTest(url=url),self.assertRaisesRegex(m.NotAvailable,hint):
                m.checked(url)
        for url in (SRC,ALT,'https://www.iesdouyin.com:443/path'):
            self.assertEqual(m.checked(url),url)

    def test_redirect(self):
        req=m.Request(SRC)
        redirect=m.Redirect()
        for url in ('file:///tmp','http://douyin.com','//untrusted.test/q'):
            hdr=Message()
            hdr['Location']=url
            with self.assertRaises(m.NotAvailable) as ctx:
                redirect.http_error_302(req,Resp(),302,'',hdr)
            self.assertTrue(ctx.exception.redirect)
        with self.assertRaises(m.PauseAccess):
            redirect.redirect_request(req,Resp(),302,'',Message(),'https://www.douyin.com/login')
        self.assertEqual(redirect.redirect_request(req,Resp(),302,'',Message(),ALT).full_url,ALT)

    def test_redirect_traces_and_external_gate(self):
        self.acquire(page([SRC,ALT]),m.NotAvailable('重定向地址格式无效',redirect=True),Resp())
        self.assertEqual(self.events[2]['stage'],'media_redirect')
        self.assertEqual(self.events[-1]['candidate'],2)
        with self.assertRaises(m.PauseAccess):
            self.acquire(page(['https://outside.invalid/captcha/',ALT]),Resp())
        self.assertEqual(self.events[-1]['result'],'pause')
        self.assertEqual(self.events[-1]['candidate'],1)
        self.assertEqual(self.dest.read_bytes(),DATA)

    def test_fallback_and_dedupe(self):
        meta=self.acquire(page(['http://a.douyin.com',SRC,SRC,ALT]),http(404),Resp())
        self.assertEqual(len(DATA),meta['bytes'])
        self.assertNotIn('never_log',json.dumps(meta))
        self.assertEqual(self.open.call_count,3)
        self.assertEqual(self.dest.read_bytes(),DATA)
        error=[e for e in self.events if e['stage']=='media'][0]
        self.assertIn('404',error['reason'])
        self.assertEqual(error['candidate'],2)
        self.assertEqual(self.events[-1]['candidate'],4)
        self.assertEqual(self.events[-1]['actual_bytes'],len(DATA))
        self.sleep.assert_not_called()

    def test_sharing_page_404(self):
        with self.assertRaisesRegex(m.NotAvailable,'分享页.*404'):
            self.acquire(http(404))
        self.assertEqual(self.events[-1]['stage'],'share')

    def test_candidate_404(self):
        with self.assertRaisesRegex(m.NotAvailable,'媒体.*404'):
            self.acquire(page(),http(404))
        self.assertEqual(self.events[-1]['stage'],'media')

    def test_no_candidates_after_gate(self):
        for gate in (http(401),http(403),http(429),Resp(status=403),Resp(kind='text/html'),
                     Resp(kind='application/json'),Resp(data=b'<!DOCTYPE html>')):
            with self.subTest(gate=gate),self.assertRaises(m.PauseAccess):
                self.acquire(page([SRC,ALT]),gate,Resp())
            self.assertEqual(self.events[-1]['candidate'],1)
            self.assertEqual(self.events[-1]['result'],'pause')
            self.assertFalse(self.dest.exists())
        self.sleep.assert_not_called()

    def test_no_source_after_page_gate_or_id_mismatch(self):
        with self.assertRaises(m.PauseAccess):
            self.acquire(Resp(b'<title>login</title>','text/html'))
        with self.assertRaises(m.NotAvailable):
            self.acquire(page(uid='wrong'))
        with self.assertRaises(m.NotAvailable):
            self.acquire(page(status={'is_private':True}))
        self.assertEqual(self.open.call_count,3)
        self.assertFalse(self.dest.exists())

    def test_short_then_success(self):
        meta=self.acquire(page(),Resp(b'a'*100,length=len(DATA)),Resp())
        self.assertEqual(meta['bytes'],len(DATA))
        self.assertEqual(self.dest.read_bytes(),DATA)
        e=self.events[-2]
        self.assertEqual((e['result'],e['expected_bytes'],e['actual_bytes']),('retry',len(DATA),100))
        self.assertEqual(self.events[-1]['attempt'],2)
        self.sleep.assert_called_once_with(4)

    def test_repeated_short_read_stops(self):
        with self.assertRaisesRegex(m.NotAvailable,'短读'):
            self.acquire(page([SRC,ALT]),Resp(length=3000),Resp(length=3000),Resp())
        self.assertEqual(self.open.call_count,3)
        self.assertFalse(self.dest.exists())
        self.sleep.assert_called_once()

    def test_incomplete_read_counts_partial(self):
        cut=Resp()
        cut.read=lambda n: (_ for _ in ()).throw(IncompleteRead(b'abc',50))
        self.acquire(page(),cut,Resp(length=None))
        self.assertEqual(self.events[-2]['actual_bytes'],3)
        self.assertIsNone(self.events[-1]['expected_bytes'])
        self.sleep.assert_called_once()

    def test_timeout_budget_shared(self):
        with self.assertRaises(m.NotAvailable):
            self.acquire(TimeoutError('never_log'),page(),Resp(length=3000),Resp())
        self.sleep.assert_called_once()
        self.assertEqual(self.open.call_count,3)

    def test_bad_length_and_size_limits(self):
        for response in [Resp(length='bogus'),Resp(length=2),Resp(length=2_000_000_000)]:
            with self.assertRaises(m.NotAvailable):
                self.acquire(page(),response)
            self.assertFalse(self.dest.exists())
        self.sleep.assert_not_called()

    def test_existing_destination_untouched(self):
        self.dest.write_bytes(b'old')
        with self.assertRaises(FileExistsError):
            self.acquire(page(),Resp())
        self.assertEqual(self.dest.read_bytes(),b'old')

    def test_legacy_apis(self):
        self.open.side_effect=[page(['https://elsewhere.invalid/a',SRC]),Resp()]
        meta,home,src=m.post_info(VID,'author','home')
        self.assertEqual(src,SRC)
        self.assertEqual(m.fetch(src,home,self.dest),len(DATA))


if __name__=='__main__':
    main()
