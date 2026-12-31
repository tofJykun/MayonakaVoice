// Windows process-loopback bridge. All three functions run on one dedicated MTA thread.
// No render client, endpoint loopback, default-device changes, hooks or injected code.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define _WIN32_WINNT 0x0A00
#include <windows.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <new>
#include <cstring>

namespace {
// AUDIOCLIENT_ACTIVATION_PARAMS ABI, also usable with versions of MinGW-w64
// that ship mmdeviceapi.h without audioclientactivationparams.h.
struct ActivationParams { DWORD type, pid, mode; };
static_assert(sizeof(ActivationParams) == 12, "invalid process loopback activation ABI");
constexpr DWORD kProcessLoopback = 1;
constexpr DWORD kIncludeProcessTree = 0;
constexpr DWORD kRate = 48000;

class Completion final : public IActivateAudioInterfaceCompletionHandler {
    LONG references = 1;
    IUnknown *marshal = nullptr;
    ~Completion() {
        if (client) client->Release();
        if (marshal) marshal->Release();
        if (ready) CloseHandle(ready);
    }
public:
    HANDLE ready = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    IAudioClient *client = nullptr;
    HRESULT result = E_PENDING;
    ActivationParams params;
    PROPVARIANT blob{};
    explicit Completion(DWORD pid) : params{kProcessLoopback, pid, kIncludeProcessTree} {
        blob.vt = VT_BLOB;
        blob.blob.cbSize = sizeof(params);
        blob.blob.pBlobData = reinterpret_cast<BYTE*>(&params);
    }
    HRESULT init() {
        if (!ready) return HRESULT_FROM_WIN32(GetLastError());
        return CoCreateFreeThreadedMarshaler(this, &marshal);
    }
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID iid, void **object) override {
        if (!object) return E_POINTER;
        *object = nullptr;
        if (iid == __uuidof(IUnknown) || iid == __uuidof(IAgileObject)
                || iid == __uuidof(IActivateAudioInterfaceCompletionHandler)) {
            *object = static_cast<IActivateAudioInterfaceCompletionHandler*>(this);
            AddRef();
            return S_OK;
        }
        if (iid == IID_IMarshal && marshal) return marshal->QueryInterface(iid, object);
        return E_NOINTERFACE;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return InterlockedIncrement(&references); }
    ULONG STDMETHODCALLTYPE Release() override {
        LONG value = InterlockedDecrement(&references);
        if (!value) delete this;
        return value;
    }
    HRESULT STDMETHODCALLTYPE ActivateCompleted(IActivateAudioInterfaceAsyncOperation *op) override {
        IUnknown *unknown = nullptr;
        HRESULT activation = E_FAIL;
        result = op->GetActivateResult(&activation, &unknown);
        if (SUCCEEDED(result)) result = activation;
        if (SUCCEEDED(result))
            result = unknown ? unknown->QueryInterface(IID_PPV_ARGS(&client)) : E_NOINTERFACE;
        if (unknown) unknown->Release();
        SetEvent(ready);
        return S_OK;
    }
};

struct Stream {
    HANDLE target = nullptr, event = nullptr;
    IAudioClient *audio = nullptr;
    IAudioCaptureClient *capture = nullptr;
    bool running = false;
    ~Stream() {
        if (running) audio->Stop();
        if (capture) capture->Release();
        if (audio) audio->Release();
        if (event) CloseHandle(event);
        if (target) CloseHandle(target);
    }
    HRESULT open(DWORD pid, ULONGLONG created, DWORD &stage) {
        stage = 1;
        // Hold this particular process open to guard against PID recycling.
        target = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, pid);
        if (!target) return HRESULT_FROM_WIN32(GetLastError());
        FILETIME born, exit, kernel, user;
        if (!GetProcessTimes(target, &born, &exit, &kernel, &user))
            return HRESULT_FROM_WIN32(GetLastError());
        ULARGE_INTEGER actual;
        actual.LowPart = born.dwLowDateTime;
        actual.HighPart = born.dwHighDateTime;
        if (actual.QuadPart != created || WaitForSingleObject(target, 0) != WAIT_TIMEOUT)
            return HRESULT_FROM_WIN32(ERROR_PROCESS_ABORTED);

        Completion *completion = new (std::nothrow) Completion(pid);
        if (!completion) return E_OUTOFMEMORY;
        IActivateAudioInterfaceAsyncOperation *op = nullptr;
        stage = 2;
        HRESULT hr = completion->init();
        stage = 3;
        if (SUCCEEDED(hr))
            hr = ActivateAudioInterfaceAsync(L"VAD\\Process_Loopback", __uuidof(IAudioClient),
                                             &completion->blob, completion, &op);
        if (SUCCEEDED(hr)) {
            stage = 4;
            HANDLE wait[] = {target, completion->ready};
            switch (WaitForMultipleObjects(2, wait, FALSE, 5000)) {
                case WAIT_OBJECT_0 + 1:
                    hr = completion->result;
                    if (SUCCEEDED(hr)) {
                        audio = completion->client;
                        completion->client = nullptr;
                        if (!audio) hr = E_NOINTERFACE;
                    }
                    break;
                case WAIT_OBJECT_0: hr = HRESULT_FROM_WIN32(ERROR_PROCESS_ABORTED); break;
                case WAIT_TIMEOUT: hr = HRESULT_FROM_WIN32(ERROR_TIMEOUT); break;
                default: hr = HRESULT_FROM_WIN32(GetLastError());
            }
        }
        if (op) op->Release();
        completion->Release();
        if (FAILED(hr)) return hr;
        event = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        if (!event) return HRESULT_FROM_WIN32(GetLastError());
        WAVEFORMATEX format{WAVE_FORMAT_PCM, 2, kRate, kRate*4, 4, 16, 0};
        stage = 5;
        hr = audio->Initialize(AUDCLNT_SHAREMODE_SHARED,
             AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_EVENTCALLBACK |
             AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM, 0, 0, &format, nullptr);
        if (FAILED(hr)) return hr;
        stage = 6;
        hr = audio->GetService(IID_PPV_ARGS(&capture));
        if (FAILED(hr)) return hr;
        stage = 7;
        hr = audio->SetEventHandle(event);
        if (FAILED(hr)) return hr;
        stage = 8;
        hr = audio->Start();
        running = SUCCEEDED(hr);
        return hr;
    }
};
}

#define API extern "C" __declspec(dllexport) HRESULT WINAPI
API mv_open(DWORD pid, ULONGLONG born, Stream **result, DWORD *stage) {
    if (!result || !stage || !pid || !born || pid == GetCurrentProcessId()) return E_INVALIDARG;
    *stage = 0;
    *result = nullptr;
    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    if (FAILED(hr)) return hr;
    auto stream = new (std::nothrow) Stream;
    hr = stream ? stream->open(pid, born, *stage) : E_OUTOFMEMORY;
    if (FAILED(hr)) {
        delete stream;
        CoUninitialize();
    } else *result = stream;
    return hr;
}

API mv_read(Stream *s, short *dst, UINT32 capacity, UINT32 *count, DWORD *flags) {
    if (!s || !dst || !capacity || !count || !flags) return E_INVALIDARG;
    *count = *flags = 0;
    if (WaitForSingleObject(s->target, 0) != WAIT_TIMEOUT)
        return HRESULT_FROM_WIN32(ERROR_PROCESS_ABORTED);
    UINT32 packet = 0;
    HRESULT hr = s->capture->GetNextPacketSize(&packet);
    if (FAILED(hr)) return hr;
    // Drain pending packets before waiting for the next event. Never spin on silence.
    if (!packet) {
        HANDLE events[] = {s->target, s->event};
        switch (WaitForMultipleObjects(2, events, FALSE, 40)) {
            case WAIT_OBJECT_0: return HRESULT_FROM_WIN32(ERROR_PROCESS_ABORTED);
            case WAIT_OBJECT_0 + 1: break;
            case WAIT_TIMEOUT: return S_FALSE;
            default: return HRESULT_FROM_WIN32(GetLastError());
        }
    }
    BYTE *bytes = nullptr;
    hr = s->capture->GetBuffer(&bytes, count, flags, nullptr, nullptr);
    if (FAILED(hr)) return hr;
    if (hr == AUDCLNT_S_BUFFER_EMPTY) return S_FALSE;
    if (*count > capacity) {
        s->capture->ReleaseBuffer(*count);
        return HRESULT_FROM_WIN32(ERROR_INSUFFICIENT_BUFFER);
    }
    if ((*flags & AUDCLNT_BUFFERFLAGS_SILENT) || !bytes) std::memset(dst, 0, *count*4);
    else std::memcpy(dst, bytes, *count*4);
    return s->capture->ReleaseBuffer(*count);
}

API mv_close(Stream *s) {
    if (!s) return E_INVALIDARG;
    delete s;
    CoUninitialize();
    return S_OK;
}
