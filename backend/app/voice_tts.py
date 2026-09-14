"""Local Mandarin synthesis, bounded subprocesses, ephemeral audio only."""
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from app.dingtalk_push import PushError

MODEL='/opt/voices/zh_CN-huayan-medium.onnx'

def synthesize(text):
    if not isinstance(text,str) or not text.strip() or len(text)>220:raise PushError('VOICE_TEXT_INVALID')
    try:
        with tempfile.TemporaryDirectory(prefix='reminder-voice-') as folder:
            wav=Path(folder)/'speech.wav';ogg=Path(folder)/'speech.ogg'
            subprocess.run([sys.executable,'-m','app.voice_tts',str(wav)],input=text.encode('utf-8'),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=70,check=True)
            with wave.open(str(wav),'rb') as f:duration=round(f.getnframes()*1000/f.getframerate())
            if not 1<=duration<=60000:raise PushError('VOICE_DURATION_INVALID')
            subprocess.run(['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y','-i',str(wav),'-ac','1','-ar','16000','-c:a','libopus','-b:a','24k',str(ogg)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15,check=True)
            data=ogg.read_bytes()
            if not data.startswith(b'OggS') or len(data)>2*1024*1024:raise PushError('VOICE_AUDIO_INVALID')
            return data,duration
    except (OSError,ValueError,wave.Error,subprocess.SubprocessError):raise PushError('VOICE_SYNTHESIS_FAILED') from None

if __name__=='__main__':
    from piper import PiperVoice
    voice=PiperVoice.load(MODEL)
    with wave.open(sys.argv[1],'wb') as wav:
        voice.synthesize_wav(sys.stdin.read(1000),wav)
