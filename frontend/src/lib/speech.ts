import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Speech-to-text for the query composer.
 *
 * The transcript is ordinary text: it lands in the same input the user types into, so voice
 * and typing share one submission path. Nothing is submitted automatically.
 */

export type SpeechStatus = "idle" | "listening" | "processing" | "error";

interface SpeechRecognitionAlternative {
  transcript: string;
  confidence: number;
}

interface SpeechRecognitionResult {
  isFinal: boolean;
  length: number;
  [index: number]: SpeechRecognitionAlternative;
}

interface SpeechRecognitionResultList {
  length: number;
  [index: number]: SpeechRecognitionResult;
}

export interface SpeechRecognitionEventLike extends Event {
  resultIndex: number;
  results: SpeechRecognitionResultList;
}

export interface SpeechRecognitionErrorEventLike extends Event {
  error: string;
  message?: string;
}

export interface SpeechRecognitionLike extends EventTarget {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  start: () => void;
  stop: () => void;
  abort: () => void;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  onstart: (() => void) | null;
}

type RecognitionConstructor = new () => SpeechRecognitionLike;

export function getRecognitionConstructor(): RecognitionConstructor | null {
  if (typeof window === "undefined") return null;
  const scope = window as unknown as {
    SpeechRecognition?: RecognitionConstructor;
    webkitSpeechRecognition?: RecognitionConstructor;
  };
  return scope.SpeechRecognition ?? scope.webkitSpeechRecognition ?? null;
}

const ERROR_MESSAGES: Record<string, string> = {
  "not-allowed": "Microphone access is blocked. Allow it in your browser settings, or type your question.",
  "service-not-allowed":
    "Microphone access is blocked for this site. Allow it in your browser settings, or type your question.",
  "audio-capture": "No microphone was found. Check that one is connected, or type your question.",
  network: "Speech recognition needs a network connection and could not reach it. Please type your question.",
  "no-speech": "I did not hear anything. Try again and speak clearly after the indicator appears.",
  aborted: "",
};

export interface UseSpeechRecognition {
  supported: boolean;
  status: SpeechStatus;
  interim: string;
  error: string | null;
  listening: boolean;
  start: () => void;
  stop: () => void;
  reset: () => void;
}

export function useSpeechRecognition({
  onTranscript,
  lang = "en-US",
}: {
  onTranscript: (text: string) => void;
  lang?: string;
}): UseSpeechRecognition {
  const [supported, setSupported] = useState(false);
  const [status, setStatus] = useState<SpeechStatus>("idle");
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const transcriptRef = useRef("");
  const onTranscriptRef = useRef(onTranscript);
  onTranscriptRef.current = onTranscript;

  useEffect(() => {
    setSupported(getRecognitionConstructor() !== null);
    return () => {
      recognitionRef.current?.abort();
      recognitionRef.current = null;
    };
  }, []);

  const finish = useCallback(() => {
    const text = transcriptRef.current.trim();
    transcriptRef.current = "";
    setInterim("");
    if (!text) {
      // Recognition ended without words: report it instead of sending an empty question.
      setStatus("error");
      setError("No speech was recognised. Try again, or type your question.");
      return;
    }
    setStatus("idle");
    setError(null);
    onTranscriptRef.current(text);
  }, []);

  const stop = useCallback(() => {
    const recognition = recognitionRef.current;
    if (!recognition) return;
    setStatus("processing");
    try {
      recognition.stop();
    } catch {
      finish();
    }
  }, [finish]);

  const reset = useCallback(() => {
    recognitionRef.current?.abort();
    recognitionRef.current = null;
    transcriptRef.current = "";
    setInterim("");
    setError(null);
    setStatus("idle");
  }, []);

  const start = useCallback(() => {
    const Recognition = getRecognitionConstructor();
    if (!Recognition) {
      setSupported(false);
      setStatus("error");
      setError("Voice input is not supported in this browser. Type your question instead.");
      return;
    }

    recognitionRef.current?.abort();
    transcriptRef.current = "";
    setInterim("");
    setError(null);

    const recognition = new Recognition();
    let failed = false;
    recognition.lang = lang;
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    recognition.onstart = () => {
      setStatus("listening");
    };

    recognition.onresult = (event) => {
      let finalText = "";
      let partial = "";
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const alternative = result[0];
        if (!alternative) continue;
        if (result.isFinal) finalText += alternative.transcript;
        else partial += alternative.transcript;
      }
      if (finalText) transcriptRef.current = `${transcriptRef.current} ${finalText}`.trim();
      setInterim(partial.trim());
    };

    recognition.onerror = (event) => {
      if (event.error === "aborted") {
        setStatus("idle");
        setInterim("");
        return;
      }
      failed = true;
      setStatus("error");
      setError(
        ERROR_MESSAGES[event.error] ?? `Voice input failed (${event.error}). Type your question instead.`,
      );
    };

    recognition.onend = () => {
      recognitionRef.current = null;
      if (failed) return;
      finish();
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
    } catch {
      recognitionRef.current = null;
      setStatus("error");
      setError("Voice input could not start. Check microphone permissions, or type your question.");
    }
  }, [finish, lang]);

  return { supported, status, interim, error, listening: status === "listening", start, stop, reset };
}
