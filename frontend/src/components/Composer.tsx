import { useState, type KeyboardEvent } from "react";
import { SendIcon } from "./Icons";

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

  const submit = () => {
    const question = value.trim();
    if (question.length < 3 || busy || disabled) return;
    onSubmit(question);
    setValue("");
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  };

  return (
    <div className="composer-card">
      <div className="composer-row">
        <label htmlFor="question" className="sr-only">
          Ask a question
        </label>
        <textarea
          id="question"
          className="textarea"
          rows={2}
          value={value}
          autoFocus={autoFocus}
          placeholder={placeholder}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={onKeyDown}
          maxLength={1000}
        />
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
      <div className="row-between">
        <span className="tiny muted">
          Answers use approved metrics only. Ambiguous questions get a clarifying question.
        </span>
        <span className="tiny muted">Enter to send · Shift+Enter for a new line</span>
      </div>
    </div>
  );
}
