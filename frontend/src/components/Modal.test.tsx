import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Modal } from "./Modal";

function Host({ onClose }: { onClose: (typed: string) => void }) {
  const [text, setText] = useState("");
  // a new onClose function on every render, exactly like the pages do
  return <Modal title="Ask" onClose={() => onClose(text)}><input aria-label="Password" value={text} onChange={(e) => setText(e.target.value)} /></Modal>;
}

describe("Modal", () => {
  it("lets a person type a whole value (the focus is not pulled back to the dialog after each key)", async () => {
    render(<Host onClose={() => {}} />);
    await userEvent.type(screen.getByLabelText("Password"), "secret-pass");
    expect(screen.getByLabelText("Password")).toHaveValue("secret-pass");
  });

  it("closes on Escape using the latest handler", async () => {
    const close = vi.fn();
    render(<Host onClose={close} />);
    await userEvent.type(screen.getByLabelText("Password"), "abc");
    await userEvent.keyboard("{Escape}");
    expect(close).toHaveBeenCalledTimes(1);
    expect(close).toHaveBeenCalledWith("abc"); // the handler from the latest render, not the first
  });
});
