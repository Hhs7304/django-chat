const transcript = document.querySelector(".transcript");
if (transcript) {
  transcript.scrollTop = transcript.scrollHeight;
}

const composer = document.querySelector("[data-composer]");
if (composer) {
  const send = composer.querySelector("button[type='submit']");
  const status = composer.querySelector("[role='status']");
  composer.addEventListener("submit", () => {
    send.disabled = true;
    status.hidden = false;
  });
  window.addEventListener("pageshow", () => {
    send.disabled = false;
    status.hidden = true;
  });
}
