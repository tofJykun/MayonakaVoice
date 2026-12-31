"""All test sessions use simulated devices. Never open a user's audio endpoints."""
import os
import sys

# Keep unit tests independent of CUDA, VRAM pressure, and other applications.
os.environ["DOT_CPU"] = "1"
from dot.resources import load_numpy

load_numpy()
from dot import audio

audio.use_virtual_audio()


def pytest_sessionfinish(session, exitstatus):
    if "sounddevice" in sys.modules:
        session.exitstatus = 1
        print("Unexpected PortAudio initialization in a device-free test")
