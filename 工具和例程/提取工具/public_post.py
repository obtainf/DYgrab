"""Use public share-page playback candidates. Never persist signed URLs or cookies."""
import datetime as dt
from http.client import HTTPException, IncompleteRead
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.error import HTTPError, URLError

UA = 'Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Mobile Safari/537.36 LocalNotes/1.0'
HOSTS = ('douyin.com', 'iesdouyin.com', 'snssdk.com', 'douyinvod.com', 'douyincdn.com', 'bytevod.com')
CHINA = dt.timezone(dt.timedelta(hours=8))
GATE = re.compile(r'(?:^|/)(?:login|passport|captcha|verify|challenge)(?:/|$)', re.I)
MAXIMUM = 1_500_000_000


class NotAvailable(Exception):
    def __init__(self, message, *, retry=False, redirect=False):
        super().__init__(message)
        self.retry = retry
        self.redirect = redirect
        self.expected = None
        self.actual = 0


class PauseAccess(NotAvailable):
    """Stop on access gates instead of trying other sources."""


# This host family is a distribution hop, never a standalone playback source.
_COLD_ORIGIN = 'v5-colda.douyinvod.com'
_EDGE = re.compile(r'1aaa[a-z0-9]{39}\.bdcgslb\.com')
_VIDEO = re.compile(r'/[a-zA-Z0-9_-]{32}/[a-zA-Z0-9_-]{8}/video/tos/'
                    r'[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+/?')


def _same_media_redirect(parent, target):
    if not parent or not _EDGE.fullmatch(target.hostname or '') or target.fragment:
        return False
    source = urlsplit(checked(parent))
    if source.hostname != _COLD_ORIGIN or not _VIDEO.fullmatch(source.path):
        return False
    # Only the extra routing prefix and query may change. Preserve all of
    # the original path including the object key. Never reconstruct the URL.
    prefix, sep, path = target.path[1:].partition('/')
    return bool(sep and re.fullmatch(r'[a-zA-Z0-9_.~-]{22}', prefix)
                and '/' + path == source.path)


def checked(url, *, media_parent=None):
    if not isinstance(url, str) or not url or re.search(r'[\x00-\x20\x7f\\]',url):
        raise NotAvailable('地址格式无效')
    try:
        info = urlsplit(url)
        host = info.hostname or ''
    except ValueError:
        raise NotAvailable('主机名格式无效') from None
    if GATE.search(info.path) or host.split('.')[0] in ('login','passport','captcha','verify'):
        raise PauseAccess('登录或验证入口，暂停采集')
    if info.scheme != 'https':
        raise NotAvailable('协议非 HTTPS')
    if info.username is not None or info.password is not None:
        raise NotAvailable('地址含用户信息')
    try:
        port = info.port
    except ValueError:
        raise NotAvailable('端口格式无效') from None
    if port not in (None,443) or info.netloc.endswith(':'):
        raise NotAvailable('端口不允许')
    if not re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)*',host):
        raise NotAvailable('主机名不在允许列表内')
    if not any(host == h or host.endswith('.'+h) for h in HOSTS):
        if not _same_media_redirect(media_parent, info):
            if media_parent and _EDGE.fullmatch(host):
                raise NotAvailable('分发跳转来源或视频路径不匹配')
            raise NotAvailable('主机名不在允许列表内')
    return url


def _redirect_target(url, media_parent=None):
    try:
        target = checked(url, media_parent=media_parent)
        if media_parent and _EDGE.fullmatch(urlsplit(media_parent).hostname or ''):
            raise NotAvailable('分发端出现额外跳转')
        return target
    except NotAvailable as e:
        raise type(e)('重定向校验失败，'+str(e),redirect=True) from None


class Redirect(HTTPRedirectHandler):
    def __init__(self, *, media=False):
        super().__init__()
        self.media = media

    def _target(self, req, url):
        return _redirect_target(url, req.full_url if self.media else None)

    def http_error_302(self, req, fp, code, msg, headers):
        # Also check before urllib's redirect processing (which can reject schemes
        # before calling redirect_request or normalize malformed input).
        target = headers.get('location') or headers.get('uri')
        if target is not None:
            try:
                if re.search(r'[\x00-\x20\x7f\\]',target):
                    raise ValueError
                self._target(req, urljoin(req.full_url,target))
            except (ValueError, TypeError):
                fp.close()
                raise NotAvailable('重定向地址格式无效',redirect=True) from None
            except NotAvailable:
                fp.close()
                raise
        return super().http_error_302(req,fp,code,msg,headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req,fp,code,msg,headers,self._target(req, newurl))


def _http_error(code):
    if code in (401,403,429):
        raise PauseAccess(f'抖音暂未允许访问（HTTP {code}）')
    if 300 <= code < 400:
        raise NotAvailable(f'重定向未完成（HTTP {code}）',redirect=True)
    raise NotAvailable(f'读取失败（HTTP {code}）')


def read_url(url, referer=None):
    hdr = {'User-Agent': UA, 'Accept': 'text/html' if not referer else 'video/mp4,*/*'}
    if referer:
        hdr['Referer'] = checked(referer)
    try:
        return build_opener(Redirect(media=bool(referer))).open(
            Request(checked(url),headers=hdr),timeout=45)
    except HTTPError as e:
        e.close()
        _http_error(e.code)
    except URLError as e:
        raise NotAvailable('网络连接失败',retry=isinstance(e.reason,(TimeoutError,ConnectionError))) from None
    except (TimeoutError, ConnectionError):
        raise NotAvailable('连接超时或中断',retry=True) from None
    except (OSError, HTTPException, ValueError):
        raise NotAvailable('网络请求无效或不可用') from None


def _candidates(vid, expected_name, expected_uid):
    if not isinstance(vid,str) or not re.fullmatch(r'[0-9]{14,22}',vid):
        raise ValueError('请提供抖音作品数字编号')
    page = 'https://www.iesdouyin.com/share/video/' + vid + '/'
    with read_url(page) as r:
        if r.status != 200:
            _http_error(r.status)
        try:
            doc = r.read(4_000_000).decode('utf-8','replace')
        except (TimeoutError, ConnectionError, IncompleteRead):
            raise NotAvailable('分享页读取中断',retry=True) from None
        except (HTTPException,OSError):
            raise NotAvailable('分享页读取失败') from None
    m = re.search(r'window\._ROUTER_DATA\s*=\s*',doc)
    if not m or re.search(r'<title[^>]*>[^<]*(?:登录|验证|captcha|sign in)',doc,re.I):
        raise PauseAccess('分享页未提供公开播放信息，可能需要登录、验证或页面已变动')
    try:
        data = json.JSONDecoder().raw_decode(doc,m.end())[0].get('loaderData',{})
        post = next((p for block in data.values() if isinstance(block,dict)
                     for p in (block.get('videoInfoRes') or {}).get('item_list',[]) or []
                     if str(p.get('aweme_id')) == vid),None)
        if not post:
            raise NotAvailable('公开分享页没有返回该作品')
        author = post.get('author') or {}
        uid = author.get('sec_uid')
        if expected_uid and uid and expected_uid != uid:
            raise NotAvailable('作者主页标识不匹配，拒绝串档')
        if (not uid or not expected_uid) and expected_name and author.get('nickname','').strip()!=expected_name.strip():
            raise NotAvailable('作者与目录不符，请核对是否改名')
        if (post.get('risk_infos') or {}).get('reflow_unplayable') or (post.get('status') or {}).get('is_private'):
            raise NotAvailable('作品未开放分享播放')
        video = post.get('video') or {}
        sources = (video.get('play_addr') or {}).get('url_list',[])
        if not isinstance(sources,list) or not sources:
            raise NotAvailable('分享页没有可用的视频音轨')
        when = post.get('create_time')
        meta = dict(id=vid, author=author.get('nickname'), caption=post.get('desc','').strip(),
                    title=(post.get('item_title') or '').strip(),
                    date=dt.datetime.fromtimestamp(when,CHINA).strftime('%Y-%m-%d %H:%M') if when else '',
                    duration=round(float(video.get('duration') or 0)/1000,3))
        return meta,page,sources
    except (ValueError,AttributeError,OverflowError,OSError,TypeError):
        raise PauseAccess('分享页结构异常，暂停核对') from None


def post_info(vid, expected_name=None, expected_uid=None):
    """Compatibility interface for callers requiring a single validated source."""
    meta,page,urls = _candidates(vid,expected_name,expected_uid)
    last = None
    for url in urls:
        try:
            return meta,page,checked(url)
        except PauseAccess:
            raise
        except NotAvailable as e:
            last = e
    raise last


def _transfer(src, page, dest, maximum):
    size = 0
    length = None
    path = Path(dest)
    created = False
    complete = False
    try:
        with read_url(src,page) as r:
            if r.status != 200:
                _http_error(r.status)
            kind = r.headers.get_content_type()
            if kind in ('text/html','application/json','application/xhtml+xml'):
                raise PauseAccess('媒体返回非播放页面，需核对访问权限')
            if kind not in ('video/mp4','video/webm','application/octet-stream'):
                raise NotAvailable('非预期媒体类型')
            raw = r.headers.get('Content-Length')
            if raw is not None:
                if not re.fullmatch('[0-9]{1,20}',raw.strip()):
                    raise NotAvailable('声明大小无效')
                length = int(raw)
                if length > maximum:
                    raise NotAvailable('媒体超出临时文件大小上限')
            with path.open('xb') as f:
                created = True
                while True:
                    try:
                        data = r.read(512*1024)
                    except IncompleteRead as e:
                        size += len(e.partial)
                        raise NotAvailable('媒体传输短读',retry=True) from None
                    except (TimeoutError,ConnectionError):
                        raise NotAvailable('媒体传输超时或中断',retry=True) from None
                    except (OSError,HTTPException):
                        raise NotAvailable('媒体流读取失败') from None
                    if not data:
                        break
                    if not size and data.lstrip().lower().startswith((b'<html',b'<!doctype',b'<?xml',b'{"')):
                        size += len(data)
                        raise PauseAccess('媒体内容疑似验证页，需核对访问权限')
                    size += len(data)
                    if size > maximum or (length is not None and size>length):
                        raise NotAvailable('媒体流超过声明大小或上限')
                    f.write(data)
        if length is not None and size < length:
            raise NotAvailable('媒体传输短读',retry=True)
        if size < 1024:
            raise NotAvailable('媒体内容过短')
        complete = True
        return size,length
    except NotAvailable as e:
        e.expected,e.actual=length,size
        raise
    finally:
        if created and not complete:
            path.unlink(missing_ok=True)


def fetch(src, page, dest, maximum=MAXIMUM):
    return _transfer(src,page,dest,maximum)[0]


def acquire(vid, expected_name, expected_uid, dest, events):
    """Validated candidates, one shared retry budget and a URL-free audit trail."""
    if not isinstance(vid,str) or not re.fullmatch('[0-9]{14,22}',vid):
        raise ValueError('作品 ID 格式无效')
    retry_used = False

    def attempt(stage, candidate, fn):
        nonlocal retry_used
        for nth in (1,2):
            start=time.monotonic()
            event=dict(id=vid,stage=stage,candidate=candidate,attempt=nth,
                       expected_bytes=None,actual_bytes=0,result='ok',reason='')
            try:
                value=fn()
                if stage=='media':
                    event['actual_bytes'],event['expected_bytes']=value
                return value
            except NotAvailable as e:
                if e.redirect:
                    event['stage']=stage+'_redirect'
                again=e.retry and not retry_used and not isinstance(e,PauseAccess)
                event.update(result='pause' if isinstance(e,PauseAccess) else 'retry' if again else 'failed',
                             reason=str(e),expected_bytes=e.expected,actual_bytes=e.actual)
                if not again:
                    raise
                retry_used=True
            except OSError:
                event.update(result='failed',reason='临时文件读写失败')
                raise
            finally:
                event['elapsed_s']=round(time.monotonic()-start,3)
                events.append(event)
            time.sleep(4)

    try:
        meta,page,urls=attempt('share',0,lambda:_candidates(vid,expected_name,expected_uid))
    except NotAvailable as e:
        raise type(e)('分享页：'+str(e)) from None
    seen=set()
    last=None
    for i,src in enumerate(urls,1):
        if isinstance(src,str):
            if src in seen:
                continue
            seen.add(src)
        try:
            attempt('candidate',i,lambda:checked(src))
            size,_=attempt('media',i,lambda:_transfer(src,page,dest,MAXIMUM))
            return dict(meta,bytes=size)
        except PauseAccess as e:
            raise PauseAccess('媒体：'+str(e)) from None
        except NotAvailable as e:
            last=e
            if e.retry:
                # A second short read/timeout exhausts the whole per-video retry budget.
                break
    raise NotAvailable('媒体：'+str(last or '没有可用播放地址')) from None
