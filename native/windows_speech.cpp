// Optional, offline fallback. Microsoft desktop speech tokens only. Always render to memory.
// No sound device, network service, XML, file or command line is used for the text.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <mmsystem.h>
#include <sapi.h>
#include <cwchar>

namespace {
template<class T> struct Ref {
    T *p = nullptr;
    Ref() = default;
    Ref(const Ref&) = delete;
    Ref &operator=(const Ref&) = delete;
    T *operator->() const { return p; }
    ~Ref() { if (p) p->Release(); }
};

using Interrupted = BOOL (WINAPI*)();
constexpr DWORD kHz = 22050;
// SPDFID_WaveFormatEx is declared in MinGW headers but missing from libsapi.a.
constexpr GUID kWaveFormatEx{0xc31adbae, 0x527f, 0x4ff5, {0xa2,0x30,0xf6,0x2b,0xb6,0x1f,0xf7,0x0c}};
#define CHECK(call) do { HRESULT hr_ = (call); if (FAILED(hr_)) return hr_; } while (0)

HRESULT render(const wchar_t *text, WORD lang, LONG rate, short *pcm, ULONG capacity,
               ULONG *frames, Interrupted stopped) {
    wchar_t filter[64] = {};
    if (std::swprintf(filter, 64, L"Language=%x;Vendor=Microsoft", static_cast<unsigned>(lang)) <= 0)
        return E_INVALIDARG;
    Ref<ISpObjectTokenCategory> voices;
    CHECK(CoCreateInstance(CLSID_SpObjectTokenCategory, nullptr, CLSCTX_INPROC_SERVER,
                           IID_ISpObjectTokenCategory, reinterpret_cast<void **>(&voices.p)));
    CHECK(voices->SetId(SPCAT_VOICES, FALSE));
    Ref<IEnumSpObjectTokens> matches;
    CHECK(voices->EnumTokens(filter, nullptr, &matches.p));
    Ref<ISpObjectToken> token;
    ULONG found = 0;
    CHECK(matches->Next(1, &token.p, &found));
    if (found != 1 || !token.p) return HRESULT_FROM_WIN32(ERROR_NOT_FOUND);
    if (stopped()) return HRESULT_FROM_WIN32(ERROR_CANCELLED);
    Ref<IStream> memory;
    CHECK(CreateStreamOnHGlobal(nullptr, TRUE, &memory.p));
    Ref<ISpStream> stream;
    CHECK(CoCreateInstance(CLSID_SpStream, nullptr, CLSCTX_INPROC_SERVER,
                           IID_ISpStream, reinterpret_cast<void **>(&stream.p)));
    WAVEFORMATEX fmt{WAVE_FORMAT_PCM, 1, kHz, kHz * 2, 2, 16, 0};
    CHECK(stream->SetBaseStream(memory.p, kWaveFormatEx, &fmt));
    Ref<ISpVoice> voice;
    CHECK(CoCreateInstance(CLSID_SpVoice, nullptr, CLSCTX_INPROC_SERVER,
                           IID_ISpVoice, reinterpret_cast<void **>(&voice.p)));
    CHECK(voice->SetOutput(stream.p, FALSE));
    CHECK(voice->SetVoice(token.p));
    CHECK(voice->SetRate(rate));
    CHECK(voice->Speak(text, SPF_IS_NOT_XML | SPF_ASYNC, nullptr));
    ULONGLONG until = GetTickCount64() + 10000;
    for (;;) {
        HRESULT done = voice->WaitUntilDone(25);
        if (done == S_OK) break;
        if (FAILED(done)) return done;
        BOOL cancel = stopped();
        if (cancel || GetTickCount64() >= until) {
            voice->Speak(nullptr, SPF_PURGEBEFORESPEAK, nullptr);
            return HRESULT_FROM_WIN32(cancel ? ERROR_CANCELLED : ERROR_TIMEOUT);
        }
    }
    STATSTG stat{};
    CHECK(memory->Stat(&stat, STATFLAG_NONAME));
    ULONGLONG bytes = stat.cbSize.QuadPart;
    if (!bytes || bytes % 2 || bytes / 2 > capacity) return HRESULT_FROM_WIN32(ERROR_INVALID_DATA);
    LARGE_INTEGER start{};
    CHECK(memory->Seek(start, STREAM_SEEK_SET, nullptr));
    ULONG actual = 0;
    CHECK(memory->Read(pcm, static_cast<ULONG>(bytes), &actual));
    if (actual != bytes) return STG_E_READFAULT;
    *frames = actual / 2;
    return S_OK;
}
}  // namespace

extern "C" __declspec(dllexport) HRESULT WINAPI mv_speech(
    const wchar_t *text, WORD lang, LONG rate, short *pcm, ULONG capacity,
    ULONG *frames, Interrupted stopped) {
    if (!text || !*text || !lang || !pcm || !frames || !stopped || rate < -6 || rate > 6 ||
        !capacity || capacity > kHz * 90 || std::wcslen(text) > 256) return E_INVALIDARG;
    *frames = 0;
    HRESULT init = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    if (FAILED(init)) return init;
    HRESULT result = render(text, lang, rate, pcm, capacity, frames, stopped);
    CoUninitialize();
    return result;
}
