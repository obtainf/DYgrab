"""Single machine workspace. All mutable paths are derived from 产物."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
from contextlib import contextmanager
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / '工具和例程'
OUT = ROOT / '产物'
CACHE = OUT / '_运行缓存'
POOL = CACHE / '任务池'
MEDIA = CACHE / '临时音频'
REC = '_提取记录'
CAT = '作品清单.json'
ROWS = '逐条结果'
ID = re.compile(r'[0-9]{14,22}')
TZ = dt.timezone(dt.timedelta(hours=8))


def now():
    return dt.datetime.now(TZ).isoformat(timespec='seconds')


def digest(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def component(s, limit=32):
    s = re.sub(r'[\x00-\x1f<>:"/\\|?*#%\[\]()]', '_', str(s))
    s = re.sub(r'\s+', ' ', s).strip(' ._')[:limit].rstrip(' .')
    if re.fullmatch(r'(?i:con|aux|prn|nul|com[0-9]|lpt[0-9])(?:\..*)?', s):
        s = '账号-' + s
    return s or '未命名'


def check_path(path):
    p = Path(path)
    if ROOT.resolve() != ROOT or OUT != ROOT/'产物' or not (ROOT/'AGENTS.md').is_file():
        raise ValueError('未识别到完整的 DYgrab 工作区，请保留仓库根目录的 AGENTS.md 和原有目录结构')
    if not p.is_relative_to(OUT):
        raise ValueError('仅允许写入产物')
    names = p.relative_to(ROOT).parts
    for name in names:
        if name in ('.','..') or ':' in name or name.endswith((' ','.')):
            raise ValueError('拒绝含路径跳转或数据流的文件名')
    cursor = ROOT
    for name in names:
        cursor /= name
        try:
            info = cursor.lstat()
        except FileNotFoundError:
            break
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('产物路径中包含链接或目录联接，已停止')
        if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            raise ValueError('产物文件存在硬链接，已停止')
    if not p.resolve().is_relative_to(OUT):
        raise ValueError('解析后的路径超出产物')
    return p


def directory(path):
    p = check_path(path)
    p.mkdir(parents=True, exist_ok=True)
    return check_path(p)


def atomic_text(path, text):
    p = check_path(path)
    directory(p.parent)
    buf = text.encode('utf-8')
    if p.is_file() and p.read_bytes() == buf:
        return
    temp = check_path(p.with_name('.write-' + secrets.token_hex(10) + '.tmp'))
    with temp.open('xb') as f:
        f.write(buf)
        f.flush()
        os.fsync(f.fileno())
    try:
        temp.replace(check_path(p))
    finally:
        temp.unlink(missing_ok=True)


def dump(path, obj):
    atomic_text(path, json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def load(path):
    return Path(path).read_text(encoding='utf-8-sig')


def read_json(path):
    return json.loads(load(path))


@contextmanager
def exclusive():
    """Lock held by the sole parent writer, automatically released by Windows on exit."""
    import msvcrt
    directory(POOL)
    lock = check_path(POOL/'总控.lock')
    with lock.open('a+b') as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError('已有总控在运行。本次未领取任务，请用 status 查看进度。') from None
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def uid_of(homepage):
    u = urlsplit(homepage)
    m = re.fullmatch(r'/user/([a-zA-Z0-9_-]{3,220})/?', u.path)
    if u.scheme != 'https' or u.netloc not in ('www.douyin.com','douyin.com') or not m:
        raise ValueError('必须提供真实的抖音作者主页长链接')
    return m[1]


def key_for(data):
    return digest(uid_of(data['homepage']))[:20]


def task_file(data):
    return check_path(POOL / (key_for(data)+'.json'))


def parse_catalog(raw):
    author = str(raw.get('author') or '').strip()
    uid = uid_of(raw['homepage'])
    obs = dt.date.fromisoformat(raw['observed_date']).isoformat()
    n = raw.get('expected')
    if (not author or type(raw.get('observed_end')) is not bool or
            (n is not None and (type(n) is not int or n < 0))):
        raise ValueError('请核对昵称、主页计数、到底标记和采集日期')
    rows = {}
    for r in raw['posts']:
        vid = r['id']
        kind = r.get('kind', 'video')
        if not isinstance(vid,str) or not ID.fullmatch(vid) or kind not in ('video','note'):
            raise ValueError('作品 ID 须为数字字符串，类型须为 video 或 note')
        if vid in rows:
            if rows[vid]['kind'] != kind:
                raise ValueError('同一作品编号对应两种类型')
            rows[vid]['pinned'] |= bool(r.get('pinned'))
            if not rows[vid].get('caption') and r.get('caption'):
                rows[vid]['caption'] = str(r['caption'])
            continue
        item = dict(id=vid, kind=kind, pinned=bool(r.get('pinned')), seen=obs)
        for k in ('caption','title','description','date'):
            if r.get(k) is not None:
                item[k] = str(r[k]).strip()
        if r.get('duration'):
            seconds = float(r['duration'])
            if not (0 < seconds < 864000):
                raise ValueError('无效的视频时长')
            item['duration'] = seconds
        rows[vid] = item
    if not rows:
        raise ValueError('空列表不覆盖已有档案，请确认作品页访问状态')
    return dict(author=author,handle=str(raw.get('handle') or '').strip(),
                homepage='https://www.douyin.com/user/'+uid,
                bio=str(raw.get('bio') or '').strip(), expected=n, observed_date=obs,
                observed_end=raw['observed_end'], posts=list(rows.values()))


def archives():
    found = {}
    for folder in sorted(check_path(OUT).iterdir()):
        if folder.name.startswith(('_','.')) or not folder.is_dir():
            continue
        cat = check_path(folder/REC/CAT)
        if not cat.is_file():
            continue
        data = read_json(cat)
        uid = uid_of(data['homepage'])
        if uid in found:
            raise ValueError('同一作者存在两份档案，请先处理重复目录')
        posts = data['posts']
        if any(not ID.fullmatch(r['id']) or r['kind'] not in ('video','note') for r in posts):
            raise ValueError('档案中的作品编号或类型有误')
        if len(posts) != len({r['id'] for r in posts}):
            raise ValueError('档案含重复编号')
        found[uid] = folder, data
    return found


def select(who):
    db = archives()
    if who.startswith('https://'):
        who = uid_of(who)
    matches = [(d,c) for uid,(d,c) in db.items() if who and who in
               (uid, d.name, c['author'], c.get('handle'), c['homepage'])]
    if len(matches) != 1:
        raise ValueError('未找到唯一作者，请先导入作品清单，或改用完整主页链接')
    return matches[0]


def ingest(raw):
    data = parse_catalog(raw)
    uid = uid_of(data['homepage'])
    db = archives()
    if uid in db:
        folder, old = db[uid]
        if data['observed_date'] < old['observed_date']:
            raise ValueError('拒绝用更早的目录覆盖当前快照')
        for k in ('bio','handle'):
            if not data[k]:
                data[k] = old.get(k,'')
        prev = {p['id']:p for p in old['posts']}
        for p in data['posts']:
            before = prev.pop(p['id'], {})
            if before and before['kind'] != p['kind']:
                raise ValueError('作品类型变化，请先核对编号')
            for k in ('caption','title','description','date','duration'):
                if k in before and k not in p:
                    p[k] = before[k]
        for row in prev.values():
            data['posts'].append(dict(row, historical=True))
        if data != old:
            snapshot = folder/REC/'历史清单'/(old['observed_date']+'_'+digest(json.dumps(old))[:12]+'.json')
            dump(snapshot, old)
    else:
        base = component(data['author'],22)+'_'+component(data['handle'] or key_for(data)[:10],18)
        folder = check_path(OUT/base)
        if folder.exists():
            folder = check_path(OUT/(base+'_'+key_for(data)[:10]))
        if folder.exists():
            raise ValueError('作者目录已被占用，拒绝覆盖')
    directory(folder/'单篇文案')
    directory(folder/REC/ROWS)
    dump(folder/REC/CAT, data)
    return folder, data
