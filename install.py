"""Install DYgrab's pinned Windows runtime and model files inside this checkout."""
import argparse
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
import time
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
TOOLS = ROOT / "工具和例程"
RUNTIME = TOOLS / "运行环境"
MODELS = TOOLS / "本地语音识别模型"
CACHE = ROOT / "产物" / "_运行缓存" / "安装包"
INT8 = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
FP32 = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
HF = (f"https://huggingface.co/csukuangfj/{FP32}/resolve/"
      "2365baeacb507f821a0c8120fcee3d484dba7a07/")
PYPI = "https://files.pythonhosted.org/packages/"

# Exact Windows wheels for CPython 3.12 x64. PyAV uses the stable CPython 3.11+ ABI.
CPU = [
    (PYPI + "6b/f2/53a7cd34adb6a971d7e6d99663e74db286966c9db8afdca17472fdf0f98e/"
     "av-17.1.0-cp311-abi3-win_amd64.whl",
     "5df5c1172ef1cf65a1529d612f7da7798ce2cf82c1ff7212466b538a6cc7214c"),
    (PYPI + "8f/7c/48f115d1c58a34032facebcd51fdf2d02df2c51d4a46a81dd1197bb2ea6b/"
     "numpy-2.5.0-cp312-cp312-win_amd64.whl",
     "6f2d6873e2940c860a309d21e25b1e69af6aaffdd80aa056b04c16380db1c4f2"),
    (PYPI + "94/38/64356ad97f68fffcf01fe7545407ad18a2ea86c1ffae5b0950f7fac73638/"
     "sherpa_onnx_core-1.13.8-py3-none-win_amd64.whl",
     "5579e80196d516e6dae23c8f629292ce3142ab8869925d32b94612fd86f93733"),
    (PYPI + "24/af/33e9dcaa527bbc0c2526959713626607a46da2d7b19871b7773d8607d356/"
     "sherpa_onnx-1.13.8-cp312-cp312-win_amd64.whl",
     "566e49ad3fb2aa8ceb723a52f9809aa6c2ee0a5eb3b0946c3fd2374af807a5c6"),
]

# Each NVIDIA distribution has its own target so its namespace never overwrites another.
GPU = {
    "sherpa": (
        "https://huggingface.co/csukuangfj2/sherpa-onnx-wheels/resolve/"
        "63545007a15c5416af8f14995267b2db892b2235/cuda/1.13.8/"
        "sherpa_onnx-1.13.8+cuda12.cudnn9-cp312-cp312-win_amd64.whl",
        "a588e87b26a371c6e66713f11ca874f75e1cd22cab62beeaf172e0cb093644ff"),
    "nvidia-cuda-runtime-cu12": (
        PYPI + "30/a5/a515b7600ad361ea14bfa13fb4d6687abf500adc270f19e89849c0590492/"
        "nvidia_cuda_runtime_cu12-12.8.90-py3-none-win_amd64.whl",
        "c0c6027f01505bfed6c3b21ec546f69c687689aad5f1a377554bc6ca4aa993a8"),
    "nvidia-cublas-cu12": (
        PYPI + "70/61/7d7b3c70186fb651d0fbd35b01dbfc8e755f69fd58f817f3d0f642df20c3/"
        "nvidia_cublas_cu12-12.8.4.1-py3-none-win_amd64.whl",
        "47e9b82132fa8d2b4944e708049229601448aaad7e6f296f630f2d1a32de35af"),
    "nvidia-cufft-cu12": (
        PYPI + "7d/ec/ce1629f1e478bb5ccd208986b5f9e0316a78538dd6ab1d0484f012f8e2a1/"
        "nvidia_cufft_cu12-11.3.3.83-py3-none-win_amd64.whl",
        "7a64a98ef2a7c47f905aaf8931b69a3a43f27c55530c698bb2ed7c75c0b42cb7"),
    "nvidia-cudnn-cu12": (
        PYPI + "39/6a/5e9910b2b2c9dcddee9aaef372b3db0f08b9f7eaf1d462f859461a79caf9/"
        "nvidia_cudnn_cu12-9.8.0.87-py3-none-win_amd64.whl",
        "b4b5cfddc32aa4180f9d390ee99e9a9f55a89e7087329b41aba4319327e22466"),
}

COMMON = {
    "LICENSE": "221c6df10b0931a5629adad671ea48fb7747e034c414b6d2bfa275bc3dd4ea17",
    "test_wavs/zh.wav": "b77f1794fe374a0ba1ee1dc458bfaf9349496cbbfc32780c50ba3c5a7ad8e373",
    "tokens.txt": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
    "model.int8.onnx": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def local(path):
    if path.resolve() != path or not path.is_relative_to(ROOT):
        raise ValueError(f"安装路径异常，拒绝写入 {path}")
    return path


def fetch(url, sha, dest):
    """Resume interrupted transfers if supported. Never install unchecked bytes."""
    local(dest)
    if dest.is_file() and digest(dest) == sha:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = local(CACHE / (sha + ".part"))
    if part.is_file() and digest(part) == sha:
        part.replace(dest)
        return dest
    for attempt in range(3):
        start = part.stat().st_size if part.exists() else 0
        headers = {"Range": f"bytes={start}-"} if start else {}
        print(f"下载 {dest.name}，已缓存 {start // 1048576} MiB", flush=True)
        try:
            with urlopen(Request(url, headers=headers), timeout=180) as response:
                if not response.url.startswith("https://"):
                    raise ValueError("下载链接发生非 HTTPS 跳转")
                partial = response.status == 206
                if partial and not response.headers.get("Content-Range", "").startswith(f"bytes {start}-"):
                    raise ValueError("下载分段位置不匹配")
                if not partial and response.status != 200:
                    raise ValueError(f"服务器未返回文件，HTTP {response.status}")
                with part.open("ab" if partial else "wb") as stream:
                    last = time.monotonic()
                    while chunk := response.read(1024 * 1024):
                        stream.write(chunk)
                        if time.monotonic() - last >= 8:
                            print(f"  {stream.tell() // 1048576} MiB", flush=True)
                            last = time.monotonic()
            if digest(part) != sha:
                part.unlink()
                raise OSError("文件 SHA-256 不匹配，已丢弃损坏的缓存")
            part.replace(dest)
            return dest
        except (OSError, HTTPException) as error:
            if start and getattr(error, "code", None) == 416:
                part.unlink(missing_ok=True)
            if attempt == 2:
                raise RuntimeError(f"下载 {dest.name} 失败，{error}。解决后重新运行安装命令。") from error
            time.sleep(2 ** attempt)


def install_wheels(target, packages):
    local(target)
    stamp = local(target / ".dygrab-installed.json")
    hashes = [sha for _, sha in packages]
    if stamp.is_file():
        info = json.loads(stamp.read_text("utf-8"))
        if info.get("wheels") == hashes and all(
            local(target / name).is_file() and (target / name).stat().st_size == size
            for name, size in info["files"].items()
        ):
            return
    wheels = [fetch(url, sha, CACHE / url.rsplit("/", 1)[1]) for url, sha in packages]
    print(f"安装到 {target.relative_to(ROOT)}", flush=True)
    # Do not mix pip's temporary state or cache with a user's other projects.
    env = dict(os.environ, TMP=str(CACHE), TEMP=str(CACHE), TMPDIR=str(CACHE),
               PIP_CONFIG_FILE=os.devnull)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        new = Path(tmp) / "lib"
        subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "pip", "--isolated", "install",
                        "--no-input", "--disable-pip-version-check", "--no-cache-dir",
                        "--no-compile", "--no-index", "--no-deps", "--target", str(new),
                        *map(str, wheels)], check=True, env=env)
        files = {p.relative_to(new).as_posix(): p.stat().st_size
                 for p in new.rglob("*") if p.is_file()}
        if not files:
            raise RuntimeError("pip 未写入任何依赖")
        (new / stamp.name).write_text(json.dumps({"wheels": hashes, "files": files}), "utf-8")
        target.parent.mkdir(parents=True, exist_ok=True)
        backup = None
        if target.exists():
            backup = Path(tempfile.mkdtemp(prefix="previous-", dir=CACHE)) / target.name
            target.rename(backup)
            print(f"已保留旧版 {backup.relative_to(ROOT)}")
        try:
            new.rename(target)
        except OSError:
            if backup is not None:
                backup.rename(target)
            raise


def register_skill():
    """Install the user skill only after a successful local speech check."""
    source = ROOT / ".agents" / "skills" / "dygrab" / "SKILL.md"
    content = source.read_bytes()
    dest = Path.home() / ".agents" / "skills" / "dygrab"
    skill = dest / "SKILL.md"
    config = dest / "workspace.json"
    if (dest.resolve() != dest or skill.resolve() != skill or config.resolve() != config
            or dest.resolve() == source.parent.resolve() or dest.is_relative_to(ROOT)):
        raise ValueError("用户技能目录路径异常，请将完整仓库放在独立工作区")
    dest.mkdir(parents=True, exist_ok=True)
    previous = json.loads(config.read_text("utf8")) if config.exists() else {}
    if config.exists() and (not isinstance(previous, dict)
                            or previous.get("managed_by") != "obtainf/DYgrab"):
        raise ValueError(f"已有其他定位文件，未覆盖 {config}")
    if skill.exists() and skill.read_bytes() != content:
        if previous.get("skill_sha256") != digest(skill):
            raise ValueError(f"已有自定义同名技能，未覆盖 {skill}。请先备份并移开冲突文件。")
    settings = {"managed_by": "obtainf/DYgrab", "root": str(ROOT),
                "python": str(Path(sys.executable).resolve()), "skill_sha256": digest(source)}
    # Stage on the same volume, outside the repository and any project archive.
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        for target, data in ((skill, content), (config, json.dumps(
                settings, ensure_ascii=False, indent=2).encode("utf8"))):
            staged = Path(tmp) / target.name
            staged.write_bytes(data)
            staged.replace(target)
    print(f"用户级 Skill 已安装到 {skill}")
    print(f"工作区 {ROOT}，转写结果保存在 {ROOT / '产物'}")
    print("现在可以发送 $dygrab 提取这个作者的全部视频 <作者主页链接>")


def main():
    parser = argparse.ArgumentParser(description="将本机模型和依赖安装到当前 DYgrab 工作区")
    parser.add_argument("--gpu", action="store_true", help="同时安装 NVIDIA CUDA 12 运行库与 FP32 模型")
    parser.add_argument("--codex", action="store_true", help="通过中文样例自检后安装用户级 dygrab Skill")
    args = parser.parse_args()
    if (sys.version_info[:2] != (3, 12) or sys.implementation.name != "cpython"
            or sysconfig.get_platform() != "win-amd64"):
        parser.error("请使用 Windows x64 的 Python 3.12，例如 python -B -X utf8 install.py")
    if not (TOOLS / "提取工具" / "run.py").is_file():
        parser.error("请先完整克隆或解压 DYgrab，再从仓库根目录安装")
    local(CACHE).mkdir(parents=True, exist_ok=True)
    install_wheels(RUNTIME / "asr-lib", CPU)
    fetch("https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx",
          "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6",
          MODELS / "silero_vad.onnx")
    for name, sha in COMMON.items():
        fetch(HF + name, sha, MODELS / INT8 / name)
    if args.gpu:
        for folder, wheel in GPU.items():
            install_wheels(RUNTIME / "gpu-lib" / folder, [wheel])
        fetch(HF + "model.onnx",
              "977016bd9c79f9eb343430b5cc305e07ab64d5212dff41b0dcfa1694bee9a8cb",
              MODELS / FP32 / "model.onnx")
    if args.codex:
        command = [sys.executable, "-B", "-X", "utf8", str(TOOLS / "提取工具" / "run.py"),
                   "doctor", "--smoke"]
        if args.gpu:
            command.append("--gpu")
        subprocess.run(command, check=True, cwd=ROOT)
        register_skill()
        return
    print("安装完成。请在仓库根目录运行中文样例自检")
    print(r'python -B -X utf8 ".\工具和例程\提取工具\run.py" doctor --smoke'
          + (" --gpu" if args.gpu else ""))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"安装未完成。{exc}")
