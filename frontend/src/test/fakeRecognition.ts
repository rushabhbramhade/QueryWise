import type {
  SpeechRecognitionErrorEventLike,
  SpeechRecognitionEventLike,
  SpeechRecognitionLike,
} from "../lib/speech";

type Listener = (event: Event) => void;

/** Minimal stand-in for the browser SpeechRecognition object. */
export class FakeRecognition implements SpeechRecognitionLike {
  lang = "";
  continuous = false;
  interimResults = false;
  maxAlternatives = 1;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null = null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null = null;
  onend: (() => void) | null = null;
  onstart: (() => void) | null = null;

  started = 0;
  stopped = 0;
  aborted = 0;
  startError: Error | null = null;

  private listeners = new Map<string, Set<Listener>>();

  start(): void {
    this.started += 1;
    if (this.startError) throw this.startError;
    this.onstart?.();
  }

  stop(): void {
    this.stopped += 1;
  }

  abort(): void {
    this.aborted += 1;
  }

  addEventListener(type: string, listener: Listener): void {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type)!.add(listener);
  }

  removeEventListener(type: string, listener: Listener): void {
    this.listeners.get(type)?.delete(listener);
  }

  dispatchEvent(event: Event): boolean {
    this.listeners.get(event.type)?.forEach((listener) => listener(event));
    return true;
  }

  emitResult(transcript: string, isFinal: boolean): void {
    this.onresult?.({
      resultIndex: 0,
      results: [{ isFinal, length: 1, 0: { transcript, confidence: 0.9 } }],
    } as unknown as SpeechRecognitionEventLike);
  }

  emitError(error: string): void {
    this.onerror?.({ error } as SpeechRecognitionErrorEventLike);
  }

  finish(): void {
    this.onend?.();
  }
}

export function installRecognition(recognition: FakeRecognition | null): void {
  const scope = window as unknown as Record<string, unknown>;
  if (recognition) {
    scope.webkitSpeechRecognition = function Fake() {
      return recognition;
    };
  } else {
    delete scope.webkitSpeechRecognition;
    delete scope.SpeechRecognition;
  }
}
