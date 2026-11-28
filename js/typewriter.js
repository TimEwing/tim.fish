// Typewriter effect for /welcome/.
//
// Reads the children of <template id="welcome-script"> in order and "types" them into #console:
//   class="newline"     start a new prompt line before this element
//   class="typewriter"  reveal text one character at a time (otherwise all at once)
//   data-delay="ms"     pause after each chunk of this element (default TYPING_MS)
//   class="mark"        open a replaceable stretch here. Marks nest: a mark inside an open stretch opens an
//                       inner one.
//   class="replace"     highlight the innermost open stretch (everything since its mark: pauses, trailing "..."
//                       and all), delete it, and type this element in its place, which becomes the new stretch.
//                       Chain several to cycle through words:
//                         <span class="mark typewriter">a Software Engineer</span>
//                         <span data-delay="600"></span>
//                         <span class="typewriter" data-delay="800">...</span>   (deleted along with the word)
//                         <span class="replace typewriter">a Test Engineer</span>
//                       An empty replace (<span class="replace"></span>) deletes the innermost stretch and closes
//                       it, so the next replace goes back to the outer one. With no stretch open, a replace
//                       just types and opens one. Open stretches end at the end of the line.
//   data-select="ms"    with class="replace": how long the highlight shows before the delete (default SELECT_MS)
// Only flat elements are supported (no nesting).

(function () {
  const TYPING_MS = 35;
  const BLINK_THRESHOLD_MS = 750; // cursor blinks during pauses at least this long
  const SELECT_MS = 450; // how long replaced text stays highlighted before it's deleted

  const consoleEl = document.getElementById("console");
  const script = document.getElementById("welcome-script");
  const skipButton = document.getElementById("skip-animation");
  if (!consoleEl || !script) return;

  const cursor = document.createElement("span");
  cursor.className = "blink";
  cursor.textContent = "█";

  let line = null;

  // Open replaceable stretches, outermost first. Each entry is the stretch's first output element.
  let marks = [];

  function newLine() {
    if (line) line.append(document.createElement("br"));
    line = document.createElement("span");
    marks = [];
    const prompt = document.createElement("span");
    prompt.className = "prompt";
    prompt.textContent = " > ";
    line.append(prompt, cursor);
    consoleEl.append(line);
  }

  // The innermost open stretch: from its mark up to the cursor.
  function innermostStretch() {
    const nodes = [];
    for (let n = marks[marks.length - 1]; n && n !== cursor; n = n.nextSibling) nodes.push(n);
    return nodes;
  }

  // Yields the delay to wait after each chunk of text is shown.
  function* chunks() {
    for (const source of script.content.children) {
      if (!line || source.classList.contains("newline")) newLine();

      const replace = source.classList.contains("replace");
      if (replace && marks.length) {
        const old = innermostStretch();
        if (old.some((n) => n.textContent)) {
          old.forEach((n) => n.nodeType === 1 && n.classList.add("selected"));
          yield source.dataset.select ? Number(source.dataset.select) : SELECT_MS;
        }
        old.forEach((n) => n.remove());
        marks.pop();
      }

      const el = source.cloneNode(false);
      // A mark opens a stretch; a replace with text opens the one that takes the deleted stretch's place.
      const opensStretch = source.classList.contains("mark") || (replace && source.textContent);
      el.classList.remove("newline", "typewriter", "replace", "mark");
      el.removeAttribute("data-delay");
      el.removeAttribute("data-select");
      if (!el.classList.length) el.removeAttribute("class");
      cursor.before(el);
      if (opensStretch) marks.push(el);

      const delay = source.dataset.delay ? Number(source.dataset.delay) : TYPING_MS;
      const text = source.textContent;
      const parts = source.classList.contains("typewriter") ? [...text] : [text];
      if (!parts.length) parts.push("");

      for (const part of parts) {
        el.append(part);
        yield delay;
      }
    }
  }

  const steps = chunks();
  let timer = null;

  function tick() {
    const { value: delay, done } = steps.next();
    if (done) {
      cursor.classList.add("blink");
      return;
    }
    cursor.classList.toggle("blink", delay >= BLINK_THRESHOLD_MS);
    timer = setTimeout(tick, delay);
  }

  if (skipButton) {
    skipButton.addEventListener("click", function () {
      clearTimeout(timer);
      while (!steps.next().done);
      cursor.classList.add("blink");
      skipButton.hidden = true;
    });
  }

  tick();
})();
