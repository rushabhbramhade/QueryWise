import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../AuthContext";
import { api } from "../lib/api";
import { TERMINAL_STATES } from "../lib/format";
import type { Overview, QueryOut } from "../lib/types";
import { Composer } from "../components/Composer";
import { ClarificationCard } from "../components/ClarificationCard";
import { BookIcon } from "../components/Icons";
import { ResultView } from "../components/ResultView";
import { Stages } from "../components/Stages";
import { useToast } from "../components/Toast";

interface Exchange {
  id: string;
  question: string;
  query: QueryOut | null;
  error: string | null;
}

const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

export function AskPage() {
  const { can } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const toast = useToast();
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [busy, setBusy] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [clarifying, setClarifying] = useState(false);
  const handledQuestion = useRef<string | null>(null);

  useEffect(() => {
    api.overview().then(setOverview).catch(() => undefined);
  }, []);

  const updateExchange = useCallback((id: string, patch: Partial<Exchange>) => {
    setExchanges((current) =>
      current.map((exchange) => (exchange.id === id ? { ...exchange, ...patch } : exchange)),
    );
  }, []);

  const pollUntilSettled = useCallback(
    async (id: string): Promise<QueryOut | null> => {
      for (let attempt = 0; attempt < 150; attempt += 1) {
        const query = await api.getQuery(id);
        updateExchange(id, { query });
        if (query.conversation_id) setConversationId(query.conversation_id);
        if (TERMINAL_STATES.has(query.state)) return query;
        await sleep(350);
      }
      return null;
    },
    [updateExchange],
  );

  const ask = useCallback(
    async (question: string) => {
      if (busy) return;
      setBusy(true);
      const tempId = `pending-${Date.now()}`;
      setExchanges((current) => [
        ...current,
        { id: tempId, question, query: null, error: null },
      ]);
      try {
        const created = await api.ask({ question, conversation_id: conversationId });
        setConversationId(created.conversation_id);
        setExchanges((current) =>
          current.map((exchange) =>
            exchange.id === tempId ? { id: created.id, question, query: created, error: null } : exchange,
          ),
        );
        await pollUntilSettled(created.id);
      } catch (err) {
        const message = err instanceof Error ? err.message : "The question could not be sent.";
        setExchanges((current) =>
          current.map((exchange) =>
            exchange.id === tempId ? { ...exchange, error: message } : exchange,
          ),
        );
      } finally {
        setBusy(false);
      }
    },
    [busy, conversationId, pollUntilSettled],
  );

  useEffect(() => {
    const question = (location.state as { question?: string } | null)?.question;
    if (question && handledQuestion.current !== question) {
      handledQuestion.current = question;
      navigate("/ask", { replace: true });
      void ask(question);
    }
  }, [location.state, ask, navigate]);

  const answerClarification = async (exchange: Exchange, optionId: string | null, freeText?: string) => {
    if (!exchange.query) return;
    setClarifying(true);
    try {
      const updated = await api.answerClarification(exchange.query.id, optionId, freeText);
      updateExchange(exchange.id, { query: updated });
      if (updated.state === "CLARIFICATION_REQUIRED") return;
      if (updated.conversation_id) setConversationId(updated.conversation_id);
      await pollUntilSettled(updated.id);
    } catch (err) {
      toast(err instanceof Error ? err.message : "The clarification could not be applied.", "error");
    } finally {
      setClarifying(false);
    }
  };

  const saveReport = (query: QueryOut) => {
    try {
      const stored = JSON.parse(localStorage.getItem("qw_saved_reports") ?? "[]") as unknown[];
      stored.unshift({ id: query.id, question: query.question, saved_at: new Date().toISOString() });
      localStorage.setItem("qw_saved_reports", JSON.stringify(stored.slice(0, 30)));
      toast("Saved to reports in this browser.", "success");
    } catch {
      toast("Could not save this report.", "error");
    }
  };

  const lastExchange = exchanges[exchanges.length - 1];
  const lastQuery = lastExchange?.query ?? null;
  const awaitingClarification = lastQuery?.state === "CLARIFICATION_REQUIRED";

  return (
    <div className="ask-layout">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div className="eyebrow">Conversational workspace</div>
          <h1>Ask QueryWise</h1>
          <p>
            Questions are matched to approved metrics. If two definitions would change the answer,
            you get one focused question before anything runs.
          </p>
        </div>
        <div className="row" style={{ gap: 8 }}>
          <span className="badge badge-live">Approved metrics only</span>
          <span className="badge badge-neutral">Read-only</span>
        </div>
      </div>

      <div className="conversation">
        {exchanges.length === 0 && (
          <div className="card card-pad">
            <div className="card-head">
              <div>
                <div className="card-title">Start with a real question</div>
                <div className="card-sub">
                  These prompts use the approved commerce metrics in this workspace.
                </div>
              </div>
            </div>
            <div className="chips">
              {(overview?.starter_questions ?? []).map((question) => (
                <button key={question} className="chip" onClick={() => ask(question)} disabled={busy}>
                  {question}
                </button>
              ))}
            </div>
          </div>
        )}

        {exchanges.map((exchange) => (
          <div key={exchange.id} className="stack" style={{ gap: 12 }}>
            <div className="bubble bubble-user">{exchange.question}</div>

            {exchange.error && (
              <div className="alert alert-error" role="alert">
                {exchange.error}
              </div>
            )}

            {exchange.query && !TERMINAL_STATES.has(exchange.query.state) && (
              <div className="bubble bubble-assistant" style={{ width: "88%" }}>
                <Stages state={exchange.query.state} />
              </div>
            )}

            {exchange.query?.state === "CLARIFICATION_REQUIRED" && exchange.query.clarification && (
              <div className="bubble bubble-assistant" style={{ width: "88%" }}>
                <ClarificationCard
                  clarification={exchange.query.clarification}
                  busy={clarifying}
                  onSubmitOption={(optionId) => answerClarification(exchange, optionId)}
                  onSubmitFreeText={(text) => answerClarification(exchange, null, text)}
                />
              </div>
            )}

            {exchange.query && TERMINAL_STATES.has(exchange.query.state) && (
              <>
                <ResultView
                  query={exchange.query}
                  canExport={can("export")}
                  onFeedback={(verdict) =>
                    api
                      .feedback(exchange.query!.id, verdict)
                      .then(() =>
                        toast(
                          verdict === "correct"
                            ? "Thanks — feedback recorded."
                            : "Thanks. An owner will review this answer.",
                          "success",
                        ),
                      )
                      .catch(() => toast("Feedback could not be saved.", "error"))
                  }
                />
                {exchange.query.state === "DELIVERED" &&
                  exchange.query.answer_kind !== "system_information" && (
                  <div className="row">
                    <button
                      className="btn btn-ghost btn-sm"
                      onClick={() => saveReport(exchange.query!)}
                    >
                      <BookIcon width={14} height={14} /> Save this question to reports
                    </button>
                    {exchange.query.provenance && (
                      <span className="tiny muted">
                        {exchange.query.provenance.source_name} ·{" "}
                        {exchange.query.provenance.freshness_label}
                      </span>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        ))}
      </div>

      <Composer
        onSubmit={ask}
        busy={busy}
        disabled={awaitingClarification}
        placeholder={
          awaitingClarification
            ? "Answer the question above to continue…"
            : "Ask a follow-up, or start a new question…"
        }
        autoFocus
      />
    </div>
  );
}
