"""Process-local limits for small auxiliary arrays, independent of voice inference."""
import os


def load_numpy():
    # With many CPUs the Windows NumPy wheel can commit hundreds of MiB for
    # idle BLAS workers. ASR and TTS run their own ONNX pools. Restore the
    # original environment immediately so Codex and its tools are unaffected.
    key = "OPENBLAS_NUM_THREADS"
    before = os.environ.get(key)
    try:
        os.environ[key] = "1"
        import numpy
        return numpy
    finally:
        if before is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = before
