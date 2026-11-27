// ProcLoopback — capture audio dari satu proses (beserta child-nya) atau seluruh sistem
// memakai WASAPI Process Loopback (Windows 10 build 20348+ / Windows 11).
//
// Pemakaian:
//   ProcLoopback.exe include <pid>   -> hanya audio dari <pid> dan process tree-nya
//   ProcLoopback.exe exclude <pid>   -> semua audio sistem KECUALI <pid> dan tree-nya
//
// Output: PCM signed 16-bit little-endian, 48000 Hz, stereo, ditulis mentah ke stdout.
// Pesan status/error ditulis ke stderr. Berhenti saat stdin ditutup.

using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

static class Native
{
    public const int VT_BLOB = 65;
    public const int AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK = 1;
    public const int PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE = 0;
    public const int PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE = 1;
    public const uint AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000;
    public const uint AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM = 0x80000000;
    public const uint AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY = 0x08000000;
    public const uint AUDCLNT_BUFFERFLAGS_SILENT = 0x2;
    public const string VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK = "VAD\\Process_Loopback";

    [StructLayout(LayoutKind.Sequential)]
    public struct AUDIOCLIENT_ACTIVATION_PARAMS
    {
        public int ActivationType;
        public uint TargetProcessId;
        public int ProcessLoopbackMode;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct PROPVARIANT_BLOB
    {
        public ushort vt;
        public ushort r1, r2, r3;
        public uint cbSize;
        public IntPtr pBlobData;
    }

    [StructLayout(LayoutKind.Sequential, Pack = 2)]
    public struct WAVEFORMATEX
    {
        public ushort wFormatTag;
        public ushort nChannels;
        public uint nSamplesPerSec;
        public uint nAvgBytesPerSec;
        public ushort nBlockAlign;
        public ushort wBitsPerSample;
        public ushort cbSize;
    }

    [DllImport("Mmdevapi.dll", ExactSpelling = true, PreserveSig = false)]
    public static extern void ActivateAudioInterfaceAsync(
        [MarshalAs(UnmanagedType.LPWStr)] string deviceInterfacePath,
        [In] ref Guid riid,
        [In] ref PROPVARIANT_BLOB activationParams,
        IActivateAudioInterfaceCompletionHandler completionHandler,
        out IActivateAudioInterfaceAsyncOperation activationOperation);
}

[ComImport, Guid("72A22D78-CDE4-431D-B8CC-843A71199B6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IActivateAudioInterfaceAsyncOperation
{
    void GetActivateResult(out int activateResult, [MarshalAs(UnmanagedType.IUnknown)] out object activatedInterface);
}

[ComImport, Guid("41D949AB-9862-444A-80F6-C261334DA5EB"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IActivateAudioInterfaceCompletionHandler
{
    void ActivateCompleted(IActivateAudioInterfaceAsyncOperation activateOperation);
}

[ComImport, Guid("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAgileObject { }

[ComImport, Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioClient
{
    [PreserveSig] int Initialize(int shareMode, uint streamFlags, long hnsBufferDuration, long hnsPeriodicity, [In] ref Native.WAVEFORMATEX pFormat, IntPtr audioSessionGuid);
    [PreserveSig] int GetBufferSize(out uint numBufferFrames);
    [PreserveSig] int GetStreamLatency(out long latency);
    [PreserveSig] int GetCurrentPadding(out uint numPaddingFrames);
    [PreserveSig] int IsFormatSupported(int shareMode, IntPtr pFormat, out IntPtr closestMatch);
    [PreserveSig] int GetMixFormat(out IntPtr deviceFormat);
    [PreserveSig] int GetDevicePeriod(out long defaultPeriod, out long minimumPeriod);
    [PreserveSig] int Start();
    [PreserveSig] int Stop();
    [PreserveSig] int Reset();
    [PreserveSig] int SetEventHandle(IntPtr eventHandle);
    [PreserveSig] int GetService([In] ref Guid riid, [MarshalAs(UnmanagedType.IUnknown)] out object ppv);
}

[ComImport, Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioCaptureClient
{
    [PreserveSig] int GetBuffer(out IntPtr data, out uint numFramesToRead, out uint flags, out ulong devicePosition, out ulong qpcPosition);
    [PreserveSig] int ReleaseBuffer(uint numFramesRead);
    [PreserveSig] int GetNextPacketSize(out uint numFramesInNextPacket);
}

[ComVisible(true)]
class CompletionHandler : IActivateAudioInterfaceCompletionHandler, IAgileObject
{
    public readonly ManualResetEventSlim Done = new ManualResetEventSlim(false);
    public int Hr = -1;
    public object Result;

    public void ActivateCompleted(IActivateAudioInterfaceAsyncOperation op)
    {
        try { op.GetActivateResult(out Hr, out Result); }
        catch (Exception e) { Hr = e.HResult; }
        finally { Done.Set(); }
    }
}

static class Program
{
    const int SampleRate = 48000, Channels = 2, Bits = 16;

    static int Main(string[] args)
    {
        if (args.Length < 2 || !uint.TryParse(args[1], out uint pid) || (args[0] != "include" && args[0] != "exclude"))
        {
            Console.Error.WriteLine("usage: ProcLoopback include|exclude <pid>");
            return 2;
        }
        try { return Run(args[0] == "include", pid); }
        catch (Exception e)
        {
            Console.Error.WriteLine($"ERROR 0x{e.HResult:X8}: {e.Message}");
            return 1;
        }
    }

    static int Run(bool include, uint pid)
    {
        var p = new Native.AUDIOCLIENT_ACTIVATION_PARAMS
        {
            ActivationType = Native.AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK,
            TargetProcessId = pid,
            ProcessLoopbackMode = include ? Native.PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE
                                          : Native.PROCESS_LOOPBACK_MODE_EXCLUDE_TARGET_PROCESS_TREE,
        };
        int size = Marshal.SizeOf<Native.AUDIOCLIENT_ACTIVATION_PARAMS>();
        IntPtr pParams = Marshal.AllocHGlobal(size);
        Marshal.StructureToPtr(p, pParams, false);
        var pv = new Native.PROPVARIANT_BLOB { vt = Native.VT_BLOB, cbSize = (uint)size, pBlobData = pParams };

        var iid = typeof(IAudioClient).GUID;
        var handler = new CompletionHandler();
        Native.ActivateAudioInterfaceAsync(Native.VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK, ref iid, ref pv, handler, out var op);
        if (!handler.Done.Wait(10000)) throw new TimeoutException("ActivateAudioInterfaceAsync timeout");
        if (handler.Hr != 0) throw new COMException("Activation failed", handler.Hr);
        var client = (IAudioClient)handler.Result;

        var fmt = new Native.WAVEFORMATEX
        {
            wFormatTag = 1, // PCM
            nChannels = Channels,
            nSamplesPerSec = SampleRate,
            wBitsPerSample = Bits,
            nBlockAlign = Channels * Bits / 8,
            nAvgBytesPerSec = SampleRate * Channels * Bits / 8,
            cbSize = 0,
        };
        uint flags = Native.AUDCLNT_STREAMFLAGS_LOOPBACK | Native.AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | Native.AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY;
        Check(client.Initialize(0, flags, 10_000_000 /* 1s buffer */, 0, ref fmt, IntPtr.Zero), "Initialize");

        var iidCap = typeof(IAudioCaptureClient).GUID;
        Check(client.GetService(ref iidCap, out object capObj), "GetService");
        var capture = (IAudioCaptureClient)capObj;

        var stdout = Console.OpenStandardOutput();
        bool running = true;
        // Berhenti saat stdin ditutup oleh proses induk (Python).
        new Thread(() =>
        {
            try { var stdin = Console.OpenStandardInput(); var b = new byte[16]; while (stdin.Read(b, 0, b.Length) > 0) { } }
            catch { }
            running = false;
        }) { IsBackground = true }.Start();

        Check(client.Start(), "Start");
        Console.Error.WriteLine($"READY {(include ? "include" : "exclude")} {pid} {SampleRate}Hz {Channels}ch s16le");
        Console.Error.Flush();

        int blockAlign = fmt.nBlockAlign;
        byte[] buf = new byte[SampleRate * blockAlign];
        try
        {
            while (running)
            {
                Check(capture.GetNextPacketSize(out uint packet), "GetNextPacketSize");
                if (packet == 0) { Thread.Sleep(10); continue; }
                while (packet != 0)
                {
                    Check(capture.GetBuffer(out IntPtr data, out uint frames, out uint bflags, out _, out _), "GetBuffer");
                    int bytes = (int)frames * blockAlign;
                    if (buf.Length < bytes) buf = new byte[bytes];
                    if ((bflags & Native.AUDCLNT_BUFFERFLAGS_SILENT) != 0) Array.Clear(buf, 0, bytes);
                    else Marshal.Copy(data, buf, 0, bytes);
                    capture.ReleaseBuffer(frames);
                    stdout.Write(buf, 0, bytes);
                    Check(capture.GetNextPacketSize(out packet), "GetNextPacketSize");
                }
                stdout.Flush();
            }
        }
        catch (IOException) { /* pipe ditutup */ }
        finally
        {
            client.Stop();
            Marshal.FreeHGlobal(pParams);
        }
        return 0;
    }

    static void Check(int hr, string what)
    {
        if (hr < 0) throw new COMException(what + " failed", hr);
    }
}
