import { useCallback, useEffect, useRef, useState } from 'react';
import { toVoiceWav } from '../../voiceover';

type State = 'idle' | 'permission' | 'recording' | 'saving';
type Capture = {
  stream?: MediaStream; recorder?: MediaRecorder;
  timeout?: ReturnType<typeof setTimeout>; ticker?: ReturnType<typeof setInterval>;
};

export const useMicrophone = (enabled: boolean) => {
  const [state, setState] = useState<State>('idle');
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState('');
  const active = useRef<Capture | null>(null);
  const dispose = (capture: Capture) => {
    clearTimeout(capture.timeout);
    clearInterval(capture.ticker);
    capture.stream?.getTracks().forEach(t => t.stop());
  };
  const cancel = useCallback(() => {
    const capture = active.current;
    active.current = null;
    if (!capture) return;
    if (capture.recorder?.state === 'recording') capture.recorder.stop();
    dispose(capture);
  }, []);
  useEffect(() => {
    if (!enabled) { cancel(); setState('idle'); }
    return cancel;
  }, [enabled, cancel]);

  const start = async (onTake: (data: Awaited<ReturnType<typeof toVoiceWav>>) => void) => {
    if (active.current) return;
    setError('');
    setElapsed(0);
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('Recording needs HTTPS or localhost and a supported browser. You can still add an audio file.');
      return;
    }
    const capture: Capture = {};
    active.current = capture;
    setState('permission');
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      capture.stream = stream;
      if (active.current !== capture) { dispose(capture); return; }
      const recorder = new MediaRecorder(stream);
      capture.recorder = recorder;
      const chunks: Blob[] = [];
      recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
      recorder.onerror = () => {
        if (active.current !== capture) return;
        cancel();
        setState('idle'); setError('The mic stopped unexpectedly. Try again or add an audio file.');
      };
      recorder.onstop = async () => {
        dispose(capture);
        if (active.current !== capture) return;
        setState('saving');
        try {
          if (!chunks.length) throw new Error('No audio was captured. Try recording again.');
          const take = await toVoiceWav(new Blob(chunks, { type: recorder.mimeType }));
          if (active.current === capture) onTake(take);
        } catch (err) {
          if (active.current === capture) setError(err instanceof Error ? err.message : 'Couldn’t save the recording.');
        } finally {
          if (active.current === capture) { active.current = null; setState('idle'); }
        }
      };
      recorder.start(250);
      setState('recording');
      const begun = Date.now();
      capture.ticker = setInterval(() => setElapsed(Math.floor((Date.now() - begun) / 1000)), 250);
      capture.timeout = setTimeout(() => { if (recorder.state === 'recording') recorder.stop(); }, 120_000);
    } catch {
      if (active.current !== capture) return;
      cancel();
      setState('idle');
      setError('Couldn’t access the microphone. Allow it in your browser or add an audio file.');
    }
  };
  return { state, elapsed, error, start,
    stop: () => { if (active.current?.recorder?.state === 'recording') { active.current.recorder.stop(); setState('saving'); } },
    cancel: () => { cancel(); setState('idle'); },
  };
};
