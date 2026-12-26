import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Composer } from "./Composer";
import { FakeRecognition, installRecognition } from "../test/fakeRecognition";

function renderComposer(onSubmit = vi.fn()) {
  render(<Composer onSubmit={onSubmit} busy={false} />);
  return {
    onSubmit,
    mic: () => screen.getByRole("button", { name: /voice|listening|browser/i }),
    textarea: () => screen.getByRole("textbox", { name: /ask a question/i }),
  };
}

describe("Composer voice input", () => {
  let recognition: FakeRecognition;

  beforeEach(() => {
    recognition = new FakeRecognition();
    installRecognition(recognition);
  });

  afterEach(() => {
    installRecognition(null);
    vi.restoreAllMocks();
  });

  it("shows a microphone when the browser supports speech recognition", async () => {
    const { mic } = renderComposer();
    await waitFor(() => expect(mic()).toBeEnabled());
    expect(mic()).toHaveAccessibleName("Ask by voice");
  });

  it("disables the microphone and explains when unsupported", async () => {
    installRecognition(null);
    const { mic } = renderComposer();

    await waitFor(() => expect(mic()).toBeDisabled());
    expect(mic()).toHaveAccessibleName(/not available in this browser/i);
    expect(screen.queryByText(/Mic to dictate/)).not.toBeInTheDocument();
  });

  it("puts the final transcript in the input without submitting it", async () => {
    const { mic, textarea, onSubmit } = renderComposer();
    await waitFor(() => expect(mic()).toBeEnabled());

    await userEvent.click(mic());
    expect(mic()).toHaveAccessibleName("Stop listening");

    act(() => {
      recognition.emitResult("show net revenue ", false);
    });
    expect(screen.getByText(/Listening…/)).toBeInTheDocument();

    act(() => {
      recognition.emitResult("show net revenue last month", true);
      recognition.finish();
    });

    await waitFor(() => expect(textarea()).toHaveValue("show net revenue last month"));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(mic()).toHaveAccessibleName("Ask by voice");
  });

  it("appends dictation to text the user already typed", async () => {
    const { mic, textarea } = renderComposer();
    await waitFor(() => expect(mic()).toBeEnabled());

    await userEvent.type(textarea(), "orders by country");
    await userEvent.click(mic());
    act(() => {
      recognition.emitResult("last month", true);
      recognition.finish();
    });

    await waitFor(() => expect(textarea()).toHaveValue("orders by country last month"));
  });

  it("stops listening when the microphone is pressed again", async () => {
    const { mic } = renderComposer();
    await waitFor(() => expect(mic()).toBeEnabled());

    await userEvent.click(mic());
    await userEvent.click(mic());

    expect(recognition.stopped).toBe(1);
    expect(screen.getByText(/Transcribing…/)).toBeInTheDocument();
  });

  it("reports a blocked microphone instead of failing silently", async () => {
    const { mic, textarea } = renderComposer();
    await waitFor(() => expect(mic()).toBeEnabled());

    await userEvent.click(mic());
    act(() => {
      recognition.emitError("not-allowed");
      recognition.finish();
    });

    expect(await screen.findByText(/Microphone access is blocked/i)).toBeInTheDocument();
    expect(textarea()).toHaveValue("");
  });

  it("asks the user to try again when nothing was heard", async () => {
    const { mic } = renderComposer();
    await waitFor(() => expect(mic()).toBeEnabled());

    await userEvent.click(mic());
    act(() => {
      recognition.finish();
    });

    expect(await screen.findByText(/No speech was recognised/i)).toBeInTheDocument();
  });

  it("sends the transcript as a normal question", async () => {
    const { mic, onSubmit } = renderComposer();
    await waitFor(() => expect(mic()).toBeEnabled());

    await userEvent.click(mic());
    act(() => {
      recognition.emitResult("how many orders last week", true);
      recognition.finish();
    });
    await screen.findByDisplayValue("how many orders last week");

    await userEvent.click(screen.getByRole("button", { name: /ask question/i }));
    expect(onSubmit).toHaveBeenCalledWith("how many orders last week");
  });

  it("does not start voice input while a question is running", async () => {
    render(<Composer onSubmit={vi.fn()} busy />);
    const mic = screen.getByRole("button", { name: /voice|listening|browser/i });

    await waitFor(() => expect(mic).toBeDisabled());
    expect(recognition.started).toBe(0);
  });
});
