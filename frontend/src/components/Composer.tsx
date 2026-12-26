import { useCallback, useRef, useState, type KeyboardEvent } from "react";
import { MicIcon, SendIcon, StopIcon } from "./Icons";
import { useSpeechRecognition } from "../lib/speech";

export function Composer({
  onSubmit,
  busy,
  disabled = false,
  examples,
  placeholder = "Ask a question about your data…",
  autoFocus = false,
}: {
  onSubmit: (question: string) => void;
  busy: boolean;
  disabled?: boolean;
  examples?: string[];
  placeholder?: string;
  autoFocus?: boolean;
}) {
  const [value, setValue] = useState("");
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const appendTranscript = useCallback((text: string) => {
    setValue((current) => (current.trim() ? `${current.trim()} ${text}` : text).slice(0, 1000));
    // Hand focus back so the transcript can be corrected before it is sent.
    requestAnimationFrame(() => {
      inputRef.current?.focus();
      const end = inputRef.current?.value.length ?? 0;
      inputRef.current?.setSelectionRange(end, end);
    });
  }, []);

  const speech = useSpeechRecognition({ onTranscript: appendTranscript });

  const submit = () => {
    const question = value.trim();
    if (question.length < 3 || busy || disabled) return;
    speech.reset();
    onSubmit(question);
    setValue("");
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  };

  const toggleMic = () => {
    if (speech.listening) {
      speech.stop();
      return;
    }
    if (speech.status !== "processing") speech.start();
  };

  const micDisabled = busy || disabled || !speech.supported;
  const micLabel = !speech.supported
    ? "Voice input is not available in this browser"
    : speech.listening
      ? "Stop listening"
      : "Ask by voice";

  const statusText =
    speech.status === "listening"
      ? speech.interim
        ? `Listening… “${speech.interim}”`
        : "Listening… speak your question"
      : speech.status === "processing"
        ? "Transcribing…"
        : speech.status === "error"
          ? speech.error
          : null;

  return (
    <div className="composer-card">
      <div className="composer-row">
        <label htmlFor="question" className="sr-only">
          Ask a question
        </label>
        <textarea
          id="question"
          ref={inputRef}
          className="textarea"
          rows={2}
          value={value}
          autoFocus={autoFocus}
          placeholder={placeholder}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={onKeyDown}
          maxLength={1000}
          aria-describedby="composer-hints"
        />
        <div className="composer-actions">
          <button
            type="button"
            className={`icon-btn mic-btn${speech.listening ? " mic-btn-active" : ""}`}
            onClick={toggleMic}
            disabled={micDisabled}
            aria-label={micLabel}
            aria-pressed={speech.listening}
            title={micLabel}
          >
            {speech.listening ? <StopIcon /> : <MicIcon />}
            {speech.listening && <span className="mic-pulse" aria-hidden />}
          </button>
          <button
            className="btn btn-primary"
            onClick={submit}
            disabled={busy || disabled || value.trim().length < 3}
            aria-label="Ask question"
          >
            <SendIcon />
            {busy ? "Working…" : "Ask"}
          </button>
        </div>
      </div>

      <div className="composer-status" role="status" aria-live="polite">
        {statusText && (
          <span
            className={`tiny composer-status-text${speech.status === "error" ? " composer-status-error" : ""}`}
          >
            {statusText}
          </span>
        )}
      </div>
      {examples && examples.length > 0 && (
        <div className="chips" aria-label="Example questions">
          {examples.map((example) => (
            <button
              key={example}
              type="button"
              className="chip"
              onClick={() => setValue(example)}
              disabled={busy}
            >
              {example}
            </button>
          ))}
        </div>
      )}
      <div className="row-between" id="composer-hints">
        <span className="tiny muted">
          Answers use approved metrics only. Ambiguous questions get a clarifying question.
        </span>
        <span className="tiny muted">
          {speech.supported ? "Mic to dictate · " : ""}Enter to send · Shift+Enter for a new line
        </span>
      </div>
    </div>
  );
}
