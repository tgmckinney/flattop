"use strict";
// The box where a player says what they think of the page. The text stays until it is sent.

const FeedbackBox = {
  sending: false,
  layout: () => (S.d.side ? Column.layout : "umpire"),
  parts() {
    const box = $("#feedback"), form = $("form", box);
    return { box, form, text: form.elements.text, send: $("[type=submit]", form), error: $("[role=alert]", form) };
  },
  sync() {
    const { text, send } = this.parts();
    send.disabled = this.sending || !text.value.trim();
  },
  open() {
    const { box, error } = this.parts(), st = S.body.status;
    const layout = S.d.side ? `the layout (${LAYOUTS[Column.layout]})` : "the umpire's page";
    const role = { allied: "Allied", japan: "Japan", umpire: "Umpire" }[st.role];
    $("#feedback-with").textContent = `Goes with your message: ${layout}, the size of the window (${innerWidth} × ${innerHeight}), your side (${role}) and the time in the game (phase ${st.phase}). Your name is not sent.`;
    error.textContent = "";
    this.sync();
    box.showModal();
  },
  async submit() {
    const { box, text, error } = this.parts();
    if (this.sending || !text.value.trim()) return;
    this.sending = true;
    error.textContent = "";
    this.sync();
    try {
      await post(`/api/seats/${seat}/feedback`, { text: text.value, layout: this.layout(), width: innerWidth, height: innerHeight });
      text.value = "";
      box.close();
      toast("Thank you. Your message is sent.");
    } catch (err) {
      error.textContent = `Not sent: ${err.message || "no connection"}. Your text is still here. Try again.`;
    } finally {
      this.sending = false;
      this.sync();
    }
  },
  start() {
    const { box, form, text } = this.parts();
    $("#feedback-open").addEventListener("click", () => this.open());
    text.addEventListener("input", () => this.sync());
    form.elements.cancel.addEventListener("click", () => box.close());
    form.addEventListener("submit", (e) => { e.preventDefault(); this.submit(); });
  },
};
FeedbackBox.start();
