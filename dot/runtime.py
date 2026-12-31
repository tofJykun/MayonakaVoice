"""Pick an isolated GPU runtime when installed. Never change the user's PATH."""
import ctypes
import os
from pathlib import Path
import sys

from .paths import TTS_HOME
GPU = TTS_HOME / "cuda"
_dlls = []
_active = None
_constrained = False
_reserve_gpu = False
# Standalone model preparation tools do not read desktop settings. Keep their
# unattended jobs guarded. Both desktop entry points configure the policy
# explicitly before the first engine import.
_adaptive_memory = True
_fast_cores = 0


def configure_speech(*, reserve_gpu=False, adaptive_memory=False):
    """Choose the process-wide inference policy before any engine imports CUDA."""
    global _reserve_gpu
    if _active is not None:
        raise RuntimeError("The speech backend is already initialized")
    _reserve_gpu = bool(reserve_gpu)
    set_adaptive_memory(adaptive_memory)


def set_adaptive_memory(enabled):
    """Apply to future model loads on the speech worker. CUDA stays process-local."""
    global _adaptive_memory
    _adaptive_memory = bool(enabled)


def adaptive_memory_enabled():
    return _adaptive_memory


def allows_memory(*, commit=0, physical=0):
    """Gate a speech feature only when the user has chosen adaptive loading.

    Keep the actual memory probes unmodified for diagnostics and offline jobs.
    """
    if not _adaptive_memory:
        return True
    return ((not commit or available_commit_mib() >= commit)
            and (not physical or available_physical_mib() >= physical))


def reserving_gpu():
    return _reserve_gpu


def conversion_threads(gpu):
    """Only scale CPU converters when there are six separate fast cores."""
    return 6 if not gpu and _fast_cores >= 6 and not _reserve_gpu else 4


def asr_threads():
    """One pool per recognizer, used only while decoding active speech."""
    cpus = os.cpu_count() or 2
    return min(cpus, 4 if cpus >= 16 and not _reserve_gpu else 2)


def tts_threads(gpu):
    cores = os.cpu_count() or 4
    # When gaming, keep the reader within the same four-worker budget as
    # the converter. Do not increase the thread count on smaller machines.
    cap = 4 if gpu or _reserve_gpu else 6
    return min(cores, cap if gpu else min(cap, max(2, cores // 3)))


def gpu_headroom():
    # Windows commits the CUDA libraries, provider and per-session workspaces
    # against the system limit as well as using VRAM. The largest observed
    # speech process was about 4.8 GiB. Leave room for the OS and other apps.
    return allows_memory(commit=7168, physical=2560)


def memory_limited():
    return _adaptive_memory and _constrained


def setup():
    global _active, _constrained, _fast_cores
    if _active is not None:
        return _active
    _active = False
    if sys.platform != "win32":
        return False
    if os.environ.get("MAYONAKA_SYSTEM_SCHEDULER") != "1":
        from .scheduling import prefer_fast_cores
        _fast_cores = prefer_fast_cores(limited=_reserve_gpu)
    if _reserve_gpu or os.environ.get("DOT_CPU") == "1":
        return False
    lib = GPU / "sherpa_onnx/lib"
    if not (lib / "onnxruntime_providers_cuda.dll").is_file():
        return False
    # Check before loading even one CUDA DLL. Once mapped they stay committed
    # for this process, including after switching an individual model to CPU.
    if not gpu_headroom():
        _constrained = True
        return False
    try:
        driver = ctypes.WinDLL("nvcuda.dll")
        count = ctypes.c_int()
        if driver.cuInit(0) or driver.cuDeviceGetCount(ctypes.byref(count)) or not count.value:
            return False
        dirs = list((GPU / "nvidia").glob("*/bin")) + [lib]
        for d in dirs:
            _dlls.append(os.add_dll_directory(str(d)))
        for dll in ("cudart64_12.dll", "cublasLt64_12.dll", "cublas64_12.dll",
                    "cufft64_11.dll", "cudnn64_9.dll"):
            path = next(d / dll for d in dirs if (d / dll).is_file())
            _dlls.append(ctypes.WinDLL(str(path)))
        os.environ["PATH"] = os.pathsep.join([str(d) for d in dirs] + [os.environ.get("PATH", "")])
        sys.path.insert(0, str(GPU))
        _active = True
    except (OSError, StopIteration):
        return False
    return True


def _available_mib(index):
    if sys.platform != "win32":
        return float("inf")
    # MEMORYSTATUSEX starts with two DWORDs followed by seven ULONGLONGs.
    fields = (ctypes.c_ulonglong*8)()
    fields[0] = ctypes.sizeof(fields)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(fields)):
        return float("inf")
    return fields[index] >> 20


def available_commit_mib():
    """Space available for additional committed memory, including the page file."""
    return _available_mib(4)


def available_physical_mib():
    return _available_mib(2)


def can_preload():
    """A manual request to leave the GPU to games always takes precedence."""
    return not _reserve_gpu and allows_memory(commit=4608, physical=3072)


def private_mib():
    """Windows private commit, distinct from the system-wide headroom and mapped pages."""
    if sys.platform != "win32":
        return 0
    counters = (ctypes.c_ulonglong * 10)()
    counters[0] = ctypes.sizeof(counters)
    if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(counters), counters[0]):
        return counters[9] >> 20
    return 0


def optional_reader_fits(key):
    """Leave room for the active language and synthesis workspace. Never cap active speech."""
    if not _adaptive_memory:
        return True
    estimate = {"plus": 140, "laura": 160, "supertonic": 360, "yue": 340}.get(key, 320)
    return private_mib() + estimate <= 1100


def voice_load_cost(key, gpu):
    """Conservative extra commit for a cold, mapped CPU graph or a CUDA reader."""
    if key == "bvp":
        return 1400 if gpu else 880
    if key == "gsv":
        return 1160 if gpu else 832
    if key == "kokoro":
        return 1280 if gpu else 832
    return 1024


class SpeechMemoryLow(RuntimeError):
    """A new local model would risk starving the shared Windows audio engine."""


def allocation_failure(exc):
    """Unify Python, Windows and native inference allocation failures only."""
    if isinstance(exc, (MemoryError, SpeechMemoryLow)):
        return True
    if isinstance(exc, OSError) and getattr(exc, "winerror", None) in (8, 14, 1455):
        return True
    message = str(exc).casefold()
    return any(s in message for s in (
        "out of memory", "not enough memory", "bad_alloc", "bad allocation",
        "failed to allocate memory", "failed to allocate buffer", "paging file",
        "页面文件太小", "内存资源不足"))


def require_memory(cost_mib=0, *, active=False):
    # Re-check on each load. Other programs may have allocated memory while
    # Codex was thinking. A rejected load must not trigger an even larger retry.
    # A warm decoder can safely reuse an existing arena when Windows is
    # reclaiming file cache. Keep the stricter check for a new model.
    reserve = 768 if active else 1280
    physical = (288 if active else 512) if cost_mib >= 320 else (232 if active else 320)
    if not allows_memory(commit=reserve + cost_mib, physical=physical):
        raise SpeechMemoryLow("内存余量不足，已暂停加载语音模型。请释放内存后重试，文字对话仍然可用。"
                              " / Low memory. Free memory and retry speech. Text chat is still available.")
