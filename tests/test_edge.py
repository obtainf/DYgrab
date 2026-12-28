"""Offline cases for the Douyin cold-storage distribution hop."""
from email.message import Message
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

import _support
import public_post as m

PATH = '/'+'a'*32+'/1234abcd/video/tos/cn/tos-cn-ve-15/'+'Z'*38+'/'
ORIGIN = 'https://v5-colda.douyinvod.com'+PATH+'?signature=never_log'
HOST = '1aaa'+'x'*39+'.bdcgslb.com'
TARGET = 'https://'+HOST+'/'+'r'*20+'.-'+PATH+'?new=never_log'


class ColdMedia(TestCase):
    def follow(self, url=TARGET, parent=ORIGIN, media=True):
        return m.Redirect(media=media).redirect_request(
            m.Request(parent),BytesIO(),302,'',Message(),url).full_url

    def test_distribution_reference(self):
        self.assertEqual(self.follow(),TARGET)
        self.assertEqual(self.follow(TARGET.replace(HOST,HOST+':443')),
                         TARGET.replace(HOST,HOST+':443'))

    def test_direct_use_or_share_blocked(self):
        with self.assertRaises(m.NotAvailable):
            m.checked(TARGET)
        with self.assertRaises(m.NotAvailable):
            self.follow(media=False)
        for parent in (ORIGIN.replace('v5-colda','v5-colda.other'),
                       ORIGIN.replace('douyinvod.com','douyin.com'),
                       ORIGIN.replace('v5-colda.douyinvod.com','www.iesdouyin.com'),
                       ORIGIN.replace('https:','http:')):
            with self.subTest(parent=parent),self.assertRaises(m.NotAvailable):
                self.follow(parent=parent)

    def test_only_exact_media_and_host(self):
        for dest in (TARGET.replace('https:','http:'),TARGET.replace(HOST,HOST+':80'),
                     TARGET.replace(HOST,'u@'+HOST),TARGET.replace(HOST,HOST+'.example.org'),
                     TARGET.replace(HOST,'example.'+HOST),TARGET.replace(HOST,'bdcgslb.com'),
                     TARGET.replace(HOST,'other.bdcgslb.com'),TARGET.replace('tos/cn','tos/xx'),
                     TARGET.replace('Z'*38,'X'*38),TARGET.replace('r'*20,'../a'),
                     TARGET.replace('r'*20,'X'*20+'%2f'),TARGET+'#fragment'):
            with self.subTest(test=dest),self.assertRaises(m.NotAvailable) as ctx:
                self.follow(dest)
            self.assertTrue(ctx.exception.redirect)
            self.assertNotIn('never_log',str(ctx.exception))

    def test_no_additional_hops(self):
        for url in [TARGET,ORIGIN,'https://www.douyin.com/next']:
            with self.assertRaises(m.NotAvailable):
                self.follow(url,TARGET)

    def test_pause_gate(self):
        with self.assertRaises(m.PauseAccess):
            self.follow(TARGET.replace('/video/', '/captcha/'))
        with self.assertRaises(m.PauseAccess):
            self.follow('https://www.douyin.com/login',TARGET)

    def test_both_redirect_hooks(self):
        handler=m.Redirect(media=True)
        hdr=Message()
        hdr['Location']=TARGET
        req=m.Request(ORIGIN)
        with patch.object(m.HTTPRedirectHandler,'http_error_302',return_value=123) as called:
            self.assertEqual(handler.http_error_302(req,BytesIO(),302,'',hdr),123)
            called.assert_called_once()
            with self.assertRaises(m.NotAvailable):
                m.Redirect().http_error_302(req,BytesIO(),302,'',hdr)
        self.assertEqual(handler.redirect_request(req,BytesIO(),302,'',hdr,TARGET).full_url,TARGET)

    def test_opener_media_scope(self):
        with patch.object(m,'build_opener') as owner:
            m.read_url(ORIGIN)
            self.assertFalse(owner.call_args.args[0].media)
            m.read_url(ORIGIN,'https://www.iesdouyin.com/share/video/123/')
            self.assertTrue(owner.call_args.args[0].media)
