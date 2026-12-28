"""Optional Windows CUDA loader. Imported only for explicit GPU sessions."""
from pathlib import Path
import ctypes
import os
import sys
from storage import CACHE, directory

FP32 = 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17'
SHA256 = '977016bd9c79f9eb343430b5cc305e07ab64d5212dff41b0dcfa1694bee9a8cb'
LIBS = {'cublas': ('cublas64_12.dll', 'cublasLt64_12.dll'),
        'cuda-runtime': ('cudart64_12.dll',),
        'cudnn': ('cudnn64_9.dll', 'cudnn_ops64_9.dll'),
        'cufft': ('cufft64_11.dll',)}
_handles = []


def paths(runtime):
    base = Path(runtime)/'运行环境'/'gpu-lib'
    package = base/'sherpa'
    dlls = package/'sherpa_onnx'/'lib'
    required = {dlls: ('onnxruntime.dll', 'onnxruntime_providers_shared.dll',
                       'onnxruntime_providers_cuda.dll', '_sherpa_onnx.cp312-win_amd64.pyd')}
    for name, files in LIBS.items():
        folder = base/('nvidia-'+name+'-cu12')/'nvidia'/name.replace('-', '_')/'bin'
        required[folder] = files
    for folder, files in required.items():
        for file in files:
            path = folder/file
            if path.resolve() != path or not path.is_file():
                raise RuntimeError('缺少本机 GPU 依赖或路径异常 '+file+'。移除 --gpu 可用 CPU')
    if not (package/'sherpa_onnx'/'__init__.py').is_file():
        raise RuntimeError('缺少本机 GPU 识别包。移除 --gpu 可用 CPU')
    return package, list(required)


def activate(runtime):
    if os.name != 'nt' or 'sherpa_onnx' in sys.modules:
        raise RuntimeError('GPU 需要独立的 Windows 识别进程')
    package, dirs = paths(runtime)
    os.environ['CUDA_CACHE_PATH'] = str(directory(CACHE/'CUDA'))
    os.environ['CUDA_CACHE_MAXSIZE'] = '2147483648'
    os.environ['CUDA_CACHE_DISABLE'] = '0'
    os.environ['PATH'] = os.pathsep.join([str(p) for p in dirs]+[os.environ['PATH']])
    _handles.extend(os.add_dll_directory(str(p)) for p in dirs)
    sys.path.insert(0, str(package))


def verify_cuda(runtime):
    # A requested provider can silently fall back. Check the actual runtime,
    # libraries and CUDA context in the thread that decoded the smoke sample.
    kernel = ctypes.WinDLL('kernel32')
    kernel.GetModuleHandleW.restype = ctypes.c_void_p
    kernel.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
    package, dirs = paths(runtime)
    for name, folder in [('onnxruntime.dll', dirs[0]),
                         ('onnxruntime_providers_cuda.dll', dirs[0]),
                         ('cublasLt64_12.dll', dirs[1])]:
        handle = kernel.GetModuleHandleW(name)
        buf = ctypes.create_unicode_buffer(1024)
        if (not handle or not kernel.GetModuleFileNameW(ctypes.c_void_p(handle),buf,len(buf))
                or Path(buf.value).resolve() != folder/name):
            raise RuntimeError('未验证到本机 CUDA 运行库 '+name)
    driver = ctypes.WinDLL('nvcuda.dll')
    context = ctypes.c_void_p()
    if driver.cuCtxGetCurrent(ctypes.byref(context)) or not context.value:
        raise RuntimeError('预热后未检测到活动 CUDA 上下文')
