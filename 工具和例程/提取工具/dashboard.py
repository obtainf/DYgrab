"""Small local view of the last committed progress event. No browser or server needed."""
from html import escape
from storage import REC,atomic_text,check_path,load


def page(data,p):
    names={r['id']:escape(str(r.get('title') or r.get('caption','').split('#')[0] or r['id'])[:100])
           for r in data['posts']}
    ok,review=len(p['completed']),len(p['review'])
    done=ok+review
    total=p['videos']
    pct=100*done/total if total else 0
    active=p['task']=='执行中'
    refresh='<meta http-equiv="refresh" content="20">'
    def item(v,tag):
        return '<li><b>'+escape(tag)+'</b>　'+names.get(v,escape(v))+'</li>'
    tasks=''.join(item(v,label) for v,label in p.get('phase',{}).items())
    errors=''.join(item(v,msg) for v,msg in p['errors'].items())
    flagged=''.join(item(v,'待复核') for v in p['review'])
    prefix='每 20 秒刷新，当前下载或识别中的作品计入未完成。' if active else '以下为最近一次同步的进度。'
    scope=''
    if p.get('batch_id'):
        scope=(f"<h2>本次执行</h2><p>选择 {len(p['selected'])} 条，本次新增 {len(p['saved_ids'])} 条。"
               f"原范围 {len(p['original_ids'])} 条，其中本次未见 {len(p['unavailable'])} 条，尚缺 {len(p['scope_pending'])} 条可见作品。</p>"
               f"<small>批次编号　{escape(p['batch_id'])}</small>")
    elif p.get('selected'):
        scope=f"<p>旧版最后一次任务选择了 {len(p['selected'])} 条，未记录原批次编号。</p>"
    gap=''
    if p.get('expected') is not None and p['expected']!=p['visible']:
        gap=f"主页显示 {p['expected']} 条作品，去重后可见 {p['visible']} 条，差额未计入待办。"
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">{refresh}
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(data['author'])} · 本地转写进度</title>
<style>
body{{background:#f1f5f4;color:#18393b;font:17px/1.7 "Microsoft YaHei",sans-serif;margin:5vh auto;padding:0 5%;max-width:780px}}
main{{background:white;padding:5%;border-radius:16px;overflow-wrap:anywhere}}
progress{{width:100%;height:22px;accent-color:#007761}}small{{color:#526469}}
h1{{margin:.3em 0}}h2{{font-size:19px}}a,b{{color:#007761}}li{{margin:.5em 0}}
</style><main>
<small>{escape(data['author'])}　·　{escape(p['task'])}　·　最后记录 {escape(p['updated'])}</small>
<h1>已出稿 {done} / {total}　{pct:.1f}%</h1><progress value="{done}" max="{max(1,total)}"></progress>
<p>自动通过 {ok}　·　待复核 {review}　·　待处理 {len(p['pending'])}　·　异常 {len(p['errors'])}</p>
<small>{prefix}{gap}</small>{scope}
<ul>{tasks}</ul><p><a href="../单篇文案/">单篇文案</a>　<a href="../作品目录.md">作品目录</a>　<a href="批次履历.md">批次履历</a>　<a href="复核清单.md">复核清单</a></p>
<p>每成功一条发布单篇，每五条刷新目录。合集和复核清单在任务退出后统一同步。</p>
<h2>复核与异常</h2><ul>{flagged}{errors}</ul></main></html>
"""


def write(folder,data,p,verify=False):
    f=check_path(folder/REC/'实时进度.html')
    html=page(data,p)
    if verify:
        if not f.exists() or load(f)!=html:
            raise ValueError('进度页需要重建')
    else:
        atomic_text(f,html)
