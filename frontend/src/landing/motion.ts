import { useEffect, useRef, useState } from 'react';

export function useMedia(query: string) {
  const [matches, setMatches] = useState(() => window.matchMedia?.(query).matches ?? false);
  useEffect(() => {
    const media = window.matchMedia?.(query);
    if (!media) return;
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, [query]);
  return matches;
}

type DataConnection = EventTarget & { saveData?: boolean };

export function useSaveData() {
  const connection = (navigator as Navigator & { connection?: DataConnection }).connection;
  const [saveData, setSaveData] = useState(() => connection?.saveData ?? false);
  useEffect(() => {
    if (!connection) return;
    const update = () => setSaveData(connection.saveData ?? false);
    update();
    connection.addEventListener('change', update);
    return () => connection.removeEventListener('change', update);
  }, [connection]);
  return saveData;
}

interface Ambience {
  context: AudioContext;
  level: GainNode;
  tones: OscillatorNode[];
  timer?: number;
  playing: boolean;
  request: number;
}

function createAmbience(): Ambience {
  const context = new AudioContext();
  const level = context.createGain();
  level.gain.value = 0;
  level.connect(context.destination);
  const tones = [110, 164.81, 220.2, 277.18, 329.45].map((frequency) => {
    const tone = context.createOscillator();
    tone.frequency.value = frequency;
    tone.connect(level);
    tone.start();
    return tone;
  });
  return { context, level, tones, playing: false, request: 0 };
}

export function useAmbience() {
  const sound = useRef<Ambience | null>(null);
  const [playing, setPlaying] = useState(false);

  useEffect(() => () => {
    const current = sound.current;
    sound.current = null;
    if (!current) return;
    window.clearTimeout(current.timer);
    for (const tone of current.tones) {
      tone.stop();
      tone.disconnect();
    }
    current.level.disconnect();
    void current.context.close().catch(() => undefined);
  }, []);

  async function toggle() {
    if (!window.AudioContext) return;
    let current: Ambience;
    try {
      current = (sound.current ??= createAmbience());
    } catch {
      return;
    }

    const { context, level } = current;
    const request = ++current.request;
    const next = !current.playing;
    current.playing = next;
    window.clearTimeout(current.timer);
    if (next) {
      try {
        await context.resume();
      } catch {
        if (sound.current === current && request === current.request) {
          current.playing = false;
          setPlaying(false);
        }
        return;
      }
      if (sound.current !== current || request !== current.request) return;
    }

    level.gain.setTargetAtTime(next ? .022 : 0, context.currentTime, .22);
    if (!next) current.timer = window.setTimeout(() => void context.suspend().catch(() => undefined), 1500);
    setPlaying(next);
  }

  return { playing, toggle };
}
