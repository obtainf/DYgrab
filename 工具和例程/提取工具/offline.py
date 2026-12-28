"""Decode local audio and transcribe it with a local speech model. No network."""
from pathlib import Path
import re
import sys
import time

MODEL = 'sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17'
RATE = 16000


class Speech:
    def __init__(self, runtime, threads=4, gpu=False):
        runtime = Path(runtime).resolve()
        sys.path.insert(0, str(runtime/'运行环境'/'asr-lib'))
        if gpu:
            from gpu import activate, FP32
            activate(runtime)
        import sherpa_onnx as sherpa
        import av
        import numpy as np
        self.sherpa, self.av, self.np = sherpa, av, np
        models=runtime/'本地语音识别模型'
        model=models/MODEL
        weights=models/FP32/'model.onnx' if gpu else model/'model.int8.onnx'
        self.model=('SenseVoice Small FP32 / sherpa-onnx CUDA' if gpu
                    else 'SenseVoice Small INT8 / sherpa-onnx')
        if not all(p.is_file() for p in [weights,model/'tokens.txt',models/'silero_vad.onnx']):
            raise RuntimeError('本地语音模型未就绪，请运行 doctor 核对模型文件')
        self.rec = sherpa.OfflineRecognizer.from_sense_voice(
            model=str(weights), tokens=str(model/'tokens.txt'),
            num_threads=threads, provider='cuda' if gpu else 'cpu', language='zh', use_itn=True)
        c = sherpa.VadModelConfig()
        c.silero_vad.model=str(models/'silero_vad.onnx')
        c.silero_vad.min_silence_duration=0.37
        c.silero_vad.min_speech_duration=0.15
        c.silero_vad.max_speech_duration=21
        c.silero_vad.threshold=0.42
        c.sample_rate=RATE
        c.num_threads=1
        self.config=c

    def pcm(self,path):
        av=self.av
        np=self.np
        resample=av.AudioResampler(format='flt',layout='mono',rate=RATE)
        with Path(path).open('rb') as local, av.open(local, mode='r', options={'protocol_whitelist':'file'}) as f:
            if not f.streams.audio:
                raise ValueError('没有音轨')
            stream=f.streams.audio[0]
            expected=(float(stream.duration * stream.time_base) if stream.duration else
                      (f.duration or 0)/av.time_base)
            if expected>3*3600:
                raise ValueError('文件超过 3 小时，需分段处理')
            for frame in f.decode(audio=0):
                for out in resample.resample(frame):
                    yield out.to_ndarray().reshape(-1).astype(np.float32,copy=False)
            for out in resample.resample(None):
                yield out.to_ndarray().reshape(-1).astype(np.float32,copy=False)
            self.expected=expected

    def transcribe(self,path,nominal=0,progress=False):
        t0=time.monotonic()
        np=self.np
        vad=self.sherpa.VoiceActivityDetector(self.config,buffer_size_in_seconds=220)
        block=self.config.silero_vad.window_size
        rows=[]
        seconds=0
        pending=[]
        pending_len=0
        samples=0
        next_report=300
        def split_long(wave):
            # A speaker may run for a minute without a long pause. For each
            # cut seek a quiet 60 ms interval instead of chopping on the clock.
            a=0
            while len(wave)-a > 26*RATE:
                lo=a+13*RATE
                energy=np.mean(wave[lo:a+22*RATE].reshape(-1,160)**2,axis=1)
                cut=lo+(int(np.argmin(np.convolve(energy,np.ones(6),mode='valid')))+3)*160
                yield a,cut
                a=cut
            yield a,len(wave)
        def take():
            while not vad.empty():
                seg=vad.front
                start=seg.start/RATE
                wave=np.asarray(seg.samples,dtype='float32')
                vad.pop()
                if not wave.size: continue
                for a,b in split_long(wave):
                    s=self.rec.create_stream()
                    s.accept_waveform(RATE,wave[a:b])
                    self.rec.decode_stream(s)
                    text=re.sub(r'<\|[^|]+\|>','',s.result.text).strip()
                    if text:
                        rows.append({'t':round(start+a/RATE,2),'end':round(start+b/RATE,2),'text':text})
        def push(a):
            for off in range(0,len(a),block):
                part=a[off:off+block]
                if len(part)<block:
                    part=np.pad(part,(0,block-len(part)))
                vad.accept_waveform(part)
                if not vad.empty(): take()
        # Buffer one second for decoding, independent of the length of the video.
        # Measure decoder work across generator calls, excluding VAD/ASR downstream.
        frames=iter(self.pcm(path))
        decoding=0.0
        while True:
            start=time.perf_counter()
            frame=next(frames,None)
            decoding+=time.perf_counter()-start
            if frame is None:
                break
            samples+=len(frame)
            pending.append(frame)
            pending_len+=len(frame)
            if pending_len>=32*block:
                all_pcm=np.concatenate(pending)
                stop=(pending_len//block)*block
                push(all_pcm[:stop])
                pending=[all_pcm[stop:].copy()]
                pending_len-=stop
            if progress and samples>=next_report*RATE:
                print(f'  已解码 {next_report//60} 分钟，已转写 {len(rows)} 段',flush=True)
                next_report+=300
        if pending_len: push(np.concatenate(pending))
        vad.flush()
        take()
        seconds=round(samples/RATE,3)
        if not seconds: raise ValueError('音轨为空')
        flags=[]
        if self.expected and abs(seconds-self.expected)>max(1.8,0.002*self.expected):
            flags.append('音轨解码时长与文件时长不符')
        # Public shares sometimes add a short platform outro. Exclude only
        # segments entirely beyond the original timeline, never cut a sentence.
        if nominal and abs(seconds-nominal)>max(5.0,nominal*0.005):
            flags.append('音轨时长与原片不符，需检查是否只读到片段')
        if nominal and seconds>nominal and seconds-nominal<5:
            rows=[s for s in rows if s['t']<nominal]
        if not rows: flags.append('未识别到可读人声')
        if rows and rows[-1]['end']<min(seconds,nominal or seconds)-50:
            flags.append('尾部有较长的未识别人声区间')
        elapsed=time.monotonic()-t0
        return {'seconds':seconds,'elapsed':round(elapsed,2),'segments':rows,
                'decode_s':round(decoding,3),'asr_s':round(max(0,elapsed-decoding),3),
                'model':self.model,'flags':flags}
