import sys

import numpy as np
import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop ABI")
def test_shared_runtime_float_and_error_handling():
    from dot.engines import TTS_HOME
    from dot.ort import Session, runtime
    model = TTS_HOME / "openvoice/tone_color_extract_model.onnx"
    if not model.is_file():
        pytest.skip("Optional OpenVoice model")
    session = Session(model, gpu=False)
    assert session.api is runtime()
    try:
        # Non-contiguous slices, invalid signatures and failed runs must not
        # invalidate the next call or the previously copied output.
        source = np.zeros((1, 200, 513), dtype=np.float32)[:, ::2, :]
        first = session.run(None, {"input": source})[0]
        copy = first.copy()
        assert first.shape == (1, 256) and np.isfinite(first).all()
        with pytest.raises(ValueError):
            session.run(None, {"input": source.astype(np.float64)})
        with pytest.raises(RuntimeError, match="ONNX Run"):
            session.run(None, {"wrongname": source})
        # A constant spectrogram normalizes to silence regardless of its DC level.
        other = np.random.default_rng(42).random(source.shape, dtype=np.float32)
        again = session.run(None, {"input": other})[0]
        assert np.array_equal(copy, first) and not np.array_equal(again, first)
    finally:
        session.close()
    session.close()
    with pytest.raises(RuntimeError, match="closed"):
        session.run(None, {"input": source})


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop ABI")
def test_shared_runtime_multi_input_and_shape():
    from dot.engines import TTS_HOME
    from dot.ort import Session
    path = TTS_HOME / "rvc/tianyi.onnx"
    if not path.is_file():
        pytest.skip("Optional RVC models")
    session = Session(path, gpu=False)
    try:
        for n in (33, 54):
            data = {"phone": np.zeros((1,n,768), dtype="f"), "phone_lengths": np.array([n], np.int64),
                    "pitch": np.ones((1,n), np.int64), "pitchf": np.ones((1,n), dtype="f")*150,
                    "ds": np.array([0], np.int64), "rnd": np.zeros((1,192,n), dtype="f")}
            y = session.run(None, data)[0]
            assert np.isfinite(y).all() and y.size == 400*n
    finally:
        session.close()
