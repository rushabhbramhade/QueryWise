import { useState } from "react";
import type { Clarification } from "../lib/types";

export function ClarificationCard({
  clarification,
  busy,
  onSubmitOption,
  onSubmitFreeText,
}: {
  clarification: Clarification;
  busy: boolean;
  onSubmitOption: (optionId: string) => void;
  onSubmitFreeText: (text: string) => void;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const [other, setOther] = useState(false);
  const [freeText, setFreeText] = useState("");

  if (clarification.status !== "pending") {
    const chosen = clarification.options.find(
      (option) => JSON.stringify(option.value) === JSON.stringify(clarification.answer),
    );
    return (
      <div className="clarify">
        <h3>Clarification answered</h3>
        <p className="small muted">
          You chose <strong>{chosen?.label ?? "a custom answer"}</strong>. The answer below uses that
          interpretation.
        </p>
      </div>
    );
  }

  return (
    <div className="clarify">
      <div>
        <span className="eyebrow" style={{ marginBottom: 6 }}>
          One quick question
        </span>
        <h3>{clarification.prompt}</h3>
        <p className="small muted" style={{ marginTop: 4 }}>
          {clarification.reason}
        </p>
      </div>
      <div className="option-list" role="radiogroup" aria-label={clarification.prompt}>
        {clarification.options.map((option) => (
          <button
            key={option.id}
            type="button"
            role="radio"
            aria-checked={selected === option.id}
            className={`option ${selected === option.id ? "selected" : ""}`}
            onClick={() => {
              setSelected(option.id);
              setOther(false);
            }}
          >
            <span className="option-radio" aria-hidden />
            <span>
              <span className="option-label">{option.label}</span>
              {option.description && <span className="option-desc">{option.description}</span>}
            </span>
          </button>
        ))}
        <button
          type="button"
          role="radio"
          aria-checked={other}
          className={`option ${other ? "selected" : ""}`}
          onClick={() => {
            setOther(true);
            setSelected(null);
          }}
        >
          <span className="option-radio" aria-hidden />
          <span>
            <span className="option-label">Something else</span>
            <span className="option-desc">Describe the definition in your own words.</span>
          </span>
        </button>
      </div>
      {other && (
        <div className="field">
          <label htmlFor="clarify-other">Your definition</label>
          <input
            id="clarify-other"
            className="input"
            value={freeText}
            maxLength={500}
            placeholder="For example: include refunds but exclude cancelled orders"
            onChange={(event) => setFreeText(event.target.value)}
          />
        </div>
      )}
      <div className="row">
        <button
          className="btn btn-primary"
          disabled={busy || (!selected && !(other && freeText.trim().length > 2))}
          onClick={() => {
            if (selected) onSubmitOption(selected);
            else if (other) onSubmitFreeText(freeText.trim());
          }}
        >
          {busy ? "Continuing…" : "Continue with this definition"}
        </button>
        <span className="tiny muted">You can change the interpretation before the query runs.</span>
      </div>
    </div>
  );
}
