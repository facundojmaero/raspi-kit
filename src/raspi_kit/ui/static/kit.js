// What moves in the pieces that every app shares. kit/head.html loads this file.

// Can this box be scrolled right now?
const scrolls = (box) => /auto|scroll/.test(getComputedStyle(box).overflow)
  && (box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1);

// <bottom-sheet>, written by kit/sheet.html: a <dialog> that slides up from the bottom. A button
// with data-opens="ID" opens it. Its cross, a tap outside it, Escape and a pull down close it.
class BottomSheet extends HTMLElement {
  busy = false; // While true it stays open: what is in it is being sent, say.

  connectedCallback() {
    if (this.dialog) return; // Moved to another place in the page: it already listens.
    const dialog = this.dialog = this.querySelector("dialog");
    // Only a tap that began outside: the one that opens the sheet can end there too.
    let pressed = false;
    dialog.addEventListener("pointerdown", (event) => { pressed = event.target === dialog; });
    dialog.addEventListener("click", (event) => {
      if (event.target.closest("[data-close]") || (pressed && event.target === dialog)) this.close();
      pressed = false;
    });
    dialog.addEventListener("cancel", (event) => {
      if (event.target !== dialog) return; // A file picker closed without a file says "cancel" too.
      event.preventDefault();
      this.close();
    });
    this.#followDrags();
  }

  open() {
    this.dialog.showModal();
  }

  async close() {
    const { dialog } = this;
    if (this.busy) return void this.#slide("0 0");
    await this.#slide("0 100%").finished;
    dialog.close();
    dialog.style.translate = ""; // Back in place for the next time it opens.
    dialog.style.removeProperty("--shade");
  }

  // Slides from where it is now, the dimming behind it along: "0 100%" is off the screen, "0 0" in
  // its place. The curve is close to how iOS moves its sheets; kit.css opens them with the same one.
  #slide(to) {
    const { dialog } = this, end = to === "0 0" ? 1 : 0;
    const from = getComputedStyle(dialog).translate.replace("none", "0 0"); // Even halfway through opening.
    const shade = getComputedStyle(dialog, "::backdrop").opacity || 1;
    dialog.style.translate = to;
    dialog.style.setProperty("--shade", end);
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const timing = { duration: still ? 0 : 380, easing: "cubic-bezier(.32, .72, 0, 1)" };
    dialog.animate({ opacity: [shade, end] }, { ...timing, pseudoElement: "::backdrop" });
    return dialog.animate({ translate: [from, to] }, timing);
  }

  // Pulled down from its handle, or from anywhere once what is under the finger is scrolled to its
  // top, the sheet follows the finger: past 120px (or a third of it), or with a flick, it closes;
  // short of that it springs back. Every other drag only counts where something inside has more to
  // show: iOS can scroll the page behind, whatever its CSS says.
  // shortcut: a range slider inside a sheet doesn't move, let its drags through when an app has one.
  #followDrags() {
    const { dialog } = this;
    let start = null, last = null, dragging = false;
    dialog.addEventListener("touchstart", (event) => {
      const { clientX: x, clientY: y } = event.touches[0];
      start = event.touches.length === 1 ? { x, y } : null;
    }, { passive: true });
    dialog.addEventListener("touchmove", (event) => {
      let box = event.target;
      while (box !== dialog && !scrolls(box)) box = box.parentElement;
      const { clientX, clientY } = event.touches[0];
      if (start && !dragging) {
        const down = clientY - start.y;
        // Not cancelable: iOS is already scrolling with this finger.
        dragging = event.cancelable && down > Math.abs(clientX - start.x) && box.scrollTop <= 0;
        if (dragging) {
          start.y = clientY; // From here, so it doesn't jump the first few pixels.
          dialog.getAnimations({ subtree: true }).forEach((animation) => animation.finish());
        }
        last = { y: clientY, time: event.timeStamp, speed: 0 };
      }
      if (dragging) {
        const elapsed = Math.max(1, event.timeStamp - last.time);
        last = { y: clientY, time: event.timeStamp, speed: (clientY - last.y) / elapsed };
        const pulled = Math.max(0, clientY - start.y);
        dialog.style.translate = `0 ${pulled}px`;
        dialog.style.setProperty("--shade", 1 - pulled / dialog.clientHeight);
      }
      if (dragging || event.target === dialog || !scrolls(box)) event.preventDefault();
    }, { passive: false });
    const release = (event) => {
      if (!dragging) return;
      dragging = false;
      const flick = last.speed > 0.5 && event.timeStamp - last.time < 100; // Pixels per millisecond.
      const far = last.y - start.y > Math.min(120, dialog.clientHeight / 3);
      if (event.type === "touchend" && (flick || far)) this.close();
      else this.#slide("0 0");
    };
    dialog.addEventListener("touchend", release);
    dialog.addEventListener("touchcancel", release);
  }
}
customElements.define("bottom-sheet", BottomSheet);

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-opens]");
  if (button) document.getElementById(button.dataset.opens).open();
});
