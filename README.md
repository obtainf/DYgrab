# DYgrab

把抖音作者的作品整理成可搜索的 **Markdown 文案库**。每篇保留原链接、标题、简介、话题、发布原文和带时间戳的口播逐字稿。每位作者另有目录、合集和进度页。

**Windows x64 · Python 3.12 · 中文口播 · 默认 CPU · 可选 NVIDIA GPU**

| 想做什么 | 从哪里开始 |
| --- | --- |
| 第一次试用 | [设置工作区](#workspace) → [安装与自检](#install) → [发给 Codex](#skill) |
| 用显卡转写 | [安装并启用 GPU](#gpu) |
| 手工导入或用本地音视频 | [命令行操作](#cli) |
| 看进度、恢复中断、补失败项 | [结果与恢复](#results) |

> 语音识别在本机完成，无需购买云转写接口。使用 Codex 需要自己的账号和相应权限。首次安装要下载模型和依赖，提取公开作品时可能临时下载整个视频。先用 1 条试跑，确认结果和流量后再扩大范围。

<a id="workspace"></a>
## 1. 设置工作区

1. **接受私有仓库邀请。** 用被邀请的 GitHub 账号登录，打开 [obtainf/DYgrab](https://github.com/obtainf/DYgrab)。如果页面显示 404，先确认账号和邀请状态。
2. **下载完整仓库。** 有 Git 时在 PowerShell 运行下方命令。也可点 **Code → Download ZIP** 并完整解压。选择本机可写、路径较短的目录，避免放在同步盘或其他项目内部。
3. **在 Codex 中打开仓库根目录。** 使用“打开文件夹”选择同时包含 `README.md`、`AGENTS.md`、`install.py`、`工具和例程` 的那一层。ZIP 解压后通常名为 `DYgrab-main`。不要只打开 `产物` 或单独的脚本。

```powershell
git clone https://github.com/obtainf/DYgrab.git
Set-Location .\DYgrab
```

**仓库根目录就是工作区。** 可以放在任意盘符，不用修改源码里的路径。每位同学用自己的副本。转写结果和进度只落在本机的 `产物\`，模型与运行库在 `工具和例程\` 下独立安装。它们都由 Git 忽略，克隆仓库不会带走他人的文案或登录信息。

<a id="install"></a>
## 2. 安装与自检

安装 [Python 3.12 的 Windows 64 位版本](https://www.python.org/downloads/windows/)，保留 pip 并把 Python 加入 PATH。在**仓库根目录**打开 PowerShell。每次新开终端先运行下面这组命令。

```powershell
$入口 = Join-Path (Get-Location).Path '工具和例程\提取工具\run.py'
Test-Path $入口
python -c "import sys, sysconfig; print(sys.version.split()[0], sysconfig.get_platform())"
python -m pip --version
```

前两项检查应显示 `True` 和 `3.12.x win-amd64`。如果装了多个 Python 且 `py -3.12 --version` 可用，可把下文命令开头的 `python` 换成 `py -3.12`。

### CPU 快速开始

```powershell
python -B -X utf8 .\install.py
python -B -X utf8 $入口 doctor --smoke
```

首次约下载 300 MB。看到 **离线中文音频测试通过** 就能开始。自检使用模型配套的中文样例，不登录抖音、不生成作者档案。已确定用 NVIDIA 显卡的同学也可直接跳到[ GPU 安装](#gpu)，会一并安装 CPU 版本。

安装器从 PyPI、GitHub 和 Hugging Face 下载固定版本并校验 SHA-256。中断时可重新执行原命令，已下载并校验的文件可复用。脚本不修改系统 Python 包或显卡驱动。依赖及模型分别遵循发布方的使用条件，见 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)、[SenseVoice 模型](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17)和 [FunASR](https://github.com/modelscope/FunASR#license)。

<a id="skill"></a>
## 3. 调用 Codex Skill

仓库已包含 [`.agents/skills/dygrab/SKILL.md`](.agents/skills/dygrab/SKILL.md)。在这个工作区新开对话，输入 `$` 选择 **dygrab**，或直接粘贴下面的提示词。将尖括号里的内容替换为作者的真实主页链接。**这些是聊天消息，不能在 PowerShell 中运行。**

**第一次先试一条**

```text
$dygrab <抖音作者主页长链接>
核对作者和作品列表，只转写主页顺序的第一条视频，完成后给我单篇和执行报告。
```

**确认后继续**

```text
$dygrab <同一个作者主页长链接>
把当前可见的视频全部提取为 Markdown，跳过已有稿件。用 GPU 加速。
```

没有安装 GPU 时，删掉最后一句。只想看目录时，可以写“只核对作品并建目录，不下载媒体、不转写”。

- Skill 指导能操作浏览器的助手核对作者主页、整理清单、调用本地工具并核验结果。需要登录时本人在浏览器完成。不要把账号密码、Cookie 或临时播放地址发到聊天或提交到 Git。
- 命令行读取已核对的作品清单，不能单靠一个主页链接遍历作品。如果客户端不能操作浏览器，请用[手工清单](#cli)。图文只建目录，机器转写仍需核对专名、数字和同音字。
- 如果没有看到 Skill，确认打开了仓库根目录且隐藏的 `.agents` 文件夹存在，再新开会话或重启 Codex。CLI 或 IDE 可用 `/skills` 查看。也可直接说“请阅读当前仓库的 AGENTS.md 和 .agents/skills/dygrab/SKILL.md，按其中步骤处理这个主页”。参见 [Codex 技能说明](https://developers.openai.com/codex/skills/)。

<a id="gpu"></a>
## 4. 安装并启用 GPU

适合较长口播或多条连续任务。使用支持 CUDA 12 的 NVIDIA 显卡和兼容驱动。先在 PowerShell 中检查显卡，再安装并自检。建议预留至少 8 GB 磁盘空间，另留出视频的临时空间。

```powershell
nvidia-smi
python -B -X utf8 .\install.py --gpu
python -B -X utf8 $入口 doctor --gpu --smoke
```

GPU 额外下载约 2.6 GB。首次编译可能需要数分钟。看到 **GPU 自检通过** 表示样例已转写，程序也已核对 CUDA 运行库和活动上下文。

| 模式 | 如何启用 | 使用的模型 |
| --- | --- | --- |
| CPU | 默认，不加参数 | SenseVoice Small INT8 |
| GPU | 对话里明确说“用 GPU”，命令行给本次 `process`、`resume`、`retry` 加 `--gpu` | SenseVoice Small FP32 |

**安装 GPU 不会永久切换默认模式。** GPU 每个批次只启用一个识别进程，不能同时用 `--workers 2`。自检失败会在读取媒体前停止。可先关闭占用显存的程序，或移除 `--gpu` 用 CPU 运行。GPU 加快本地识别，无法加快网络传输。

<a id="cli"></a>
## 5. 不用 Skill 时，手工导入清单

如果 Skill 已完成导入，直接看[处理命令](#process)。下面的示例沿用第 2 步定义的 `$入口`。

### 新建清单

打开作者的“作品”栏，核对昵称、抖音号与主页长链接。把[清单模板](工具和例程/文档模板/主页清单模板.json)复制到运行缓存后编辑。每次用新文件名，避免覆盖上次的记录。

```powershell
$目录 = '.\产物\_运行缓存\待导入'
New-Item -ItemType Directory -Path $目录 -Force | Out-Null
$清单 = Join-Path $目录 ("清单-" + (Get-Date -Format yyyyMMdd-HHmmss) + ".json")
Copy-Item -LiteralPath '.\工具和例程\文档模板\主页清单模板.json' -Destination $清单
notepad $清单
```

| 字段 | 填写方法 |
| --- | --- |
| `homepage` | 浏览器地址栏里的 `https://www.douyin.com/user/…` 长链接，去掉问号及其后参数 |
| `author`、`handle`、`bio` | 昵称、抖音号和简介。不要将抖音号当作主页标识 |
| `observed_date`、`expected` | 实际核对日期，格式 `YYYY-MM-DD`。主页显示数量填整数，未知填 `null` |
| `observed_end` | 确实看到列表末尾才填 `true`，只试一条或部分可见时填 `false` |
| `posts` | 每件作品一个对象。将 `/video/` 后的完整编号填为带引号的字符串，`kind` 为 `video` 或 `note`，`caption` 保留发布原文与话题。独立标题和简介可另填 `title`、`description` |

保存 UTF-8 JSON 并关闭记事本，再运行下面的命令。更新已有作者时，尽量导入完整清单。旧清单中本次未列出的作品会变为“历史未见”，已保存的稿件仍保留。

```powershell
$作者 = (Get-Content -Raw -Encoding UTF8 -LiteralPath $清单 | ConvertFrom-Json).homepage
python -B -X utf8 $入口 import $清单
python -B -X utf8 $入口 status $作者
```

<a id="process"></a>
### 选择一种来源和范围

以下各行是独立选择。运行一条即可。先用前 1 条试跑，确认无误后再执行全量命令。

```powershell
# 公开分享页，按清单顺序试一条
python -B -X utf8 $入口 process $作者 --limit 1 --fetch

# 已配置 GPU，处理当前清单里还没有稿件的视频
python -B -X utf8 $入口 process $作者 --all --fetch --gpu

# 使用本地媒体，先将路径替换为自己的目录
python -B -X utf8 $入口 process $作者 --all --media-dir 'D:\我的媒体'
```

- `--limit` 包含置顶和已出稿的视频。要处理指定作品，用 `--ids` 后跟一个或多个完整视频编号，空格分开。试跑后想处理全部，应新建 `--all` 批次，`resume` 只会继续试跑时选定的范围。
- 本地文件名使用完整视频编号加扩展名，如 `<作品编号>.mp4` 或 `<作品编号>.wav`。源文件只读。使用公开分享页时，工具只读取页面提供的播放资源，正常结束后清理临时媒体。
- 每个工作区只开一个总控。默认单个识别进程，联网时资源充足会预取下一条，`--no-prefetch` 可关闭。请勿删锁或用多个对话抢同一批任务。

<a id="results"></a>
## 6. 查看结果与恢复

先打开 `产物\作者总览.md`，再点作者名。每位作者各有自己的文件夹。

| 想看什么 | 作者文件夹内的位置 |
| --- | --- |
| 目录与原视频链接 | `作品目录.md` |
| 刚生成的单篇 | `单篇文案\`，每条完成后保存 |
| 合集 | `全部口播逐字稿.md`，批次结束后同步 |
| 实时进度 | `_提取记录\实时进度.html`，本机浏览器打开 |
| 失败、耗时与待复核 | `_提取记录\执行报告.md`、`异常记录.md`、`复核清单.md` |
| 原批次编号 | `_提取记录\批次履历.md` |

重新打开终端时，先按第 2 步设置 `$入口`，再将 `$作者` 设为原主页长链接或唯一抖音号。按需单独执行。

```powershell
python -B -X utf8 $入口 status
python -B -X utf8 $入口 verify $作者

$批次 = '替换为批次履历中的原批次编号'
# 继续中断的任务
python -B -X utf8 $入口 resume $作者 --fetch --batch-id $批次
# 仅补提已经失败的作品
python -B -X utf8 $入口 retry $作者 --fetch --batch-id $批次
```

续提和重试沿用原来源，本地任务将 `--fetch` 换回原来的 `--media-dir` 和路径。需要 GPU 时重新加 `--gpu`。意外断电后，先确认旧进程已经退出，再按需运行 `python -B -X utf8 $入口 rebuild $作者`。重建会根据逐条记录生成文档，人工修改前请另存副本。

**常见问题**

- **提示登录、验证或访问受限**　暂停联网，在浏览器正常核对访问状态。不要绕过限制。也可以改用获授权的本地文件，新建本地来源批次。
- **显示待提取 0 但数量对不上**　分别检查异常、待复核、历史未见及主页显示差额。`verify` 检查归档结构和一致性，无法代替逐句听校。
- **安装中断或下载失败**　检查网络、磁盘空间及 Python 版本，再运行相同安装命令。请勿关闭 TLS 或跳过文件校验。
- **换电脑或更新代码**　备份完整的 `产物\`，不要只拷贝 Markdown。新电脑需重新安装依赖。禁止把成稿、清单、账号凭据或缓存强制加入 Git。

## 维护

离线回归测试使用虚构作者和模拟媒体，无需登录抖音或安装大模型。

```powershell
python -B -X utf8 -m unittest discover -s tests
```

只处理你有权使用的作品。若要分享稿件，请先确认授权范围。更多细节见[提取规范](提取规范/抖音文案提取规范.md)和[单篇模板](工具和例程/文档模板/单篇文案.md)。
