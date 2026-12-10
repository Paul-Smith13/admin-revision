/* The screens of the web app. All the thinking (boxes, scores, marking) is in logic.js.

   How it works:
   - Each screen is a function (showHome, showQuestion...) that builds some HTML and
     puts it in the page. Buttons have data-act="name" and clicking one runs actions[name].
   - Progress is saved after every answer:
       1. on this device (the browser's own storage), always
       2. in his Claude account too, when the page is opened on claude.ai while signed in,
          so his iPhone and iPad share the same progress.
   - "Move progress" gives a backup code he can copy to another device.
*/
(function () {
  "use strict";
  const L = window.Logic;
  const app = document.getElementById("app");
  const STORE_KEY = "higher-admin-progress-v1";
  const rng = Math.random;

  let bank, subject, marking, sorter, units, revIndex;
  let progress;
  let session = null;
  let sortRound = null;
  let keys = {};   // keyboard shortcuts for the screen on show (handy on the laptop)

  // What each screen remembers while it is on show.
  const ui = {
    chosen: new Set(), size: 10, message: "",
    flipped: false, mcq: null, exam: null, sort: null,
    again: null, reviseUnit: null, reviseGroup: null, search: "",
  };

  // ---------- small helpers ----------

  // Every bit of text goes through esc() before it becomes HTML, so nothing in the
  // question files (or a pasted backup code) can break the page.
  function esc(text) {
    return String(text == null ? "" : text).replace(/[&<>"']/g, ch =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
  }
  function lines(text) { return esc(text).replace(/\n/g, "<br>"); }
  function plural(n, word) { return `${n} ${word}${n === 1 ? "" : "s"}`; }
  function funnyOn() { return progress.setting("funny", true) !== false; }

  function render(html, keepScroll) {
    const y = window.scrollY;
    app.innerHTML = html;
    window.scrollTo(0, keepScroll ? y : 0);
    updateStatus();
  }

  function examples(data) {
    let html = "";
    if (data.example) html += `<div class="example"><b>Exam-ready example</b>${lines(data.example)}</div>`;
    if (data.funny && funnyOn()) html += `<div class="funny"><b>Funny version</b>${lines(data.funny)}</div>`;
    return html;
  }

  function labelClass(label) {
    return { "Strong": "strong", "Getting there": "getting", "Needs work": "weak" }[label] || "none";
  }

  // ---------- saving ----------

  let localOk = true;
  const cloud = { state: "off", ref: null, writing: false, dirty: false, timer: null, fails: 0 };

  function loadLocal() {
    try {
      const raw = window.localStorage.getItem(STORE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (err) {
      localOk = false;
      return null;
    }
  }

  function saveLocal(data) {
    try {
      window.localStorage.setItem(STORE_KEY, JSON.stringify(data));
      localOk = true;
    } catch (err) {
      localOk = false;
    }
  }

  function onSave(data) {
    saveLocal(data);
    queueCloud(false);
  }

  function withTimeout(promise, ms) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("timed out")), ms);
      promise.then(v => { clearTimeout(timer); resolve(v); },
        e => { clearTimeout(timer); reject(e); });
    });
  }

  // On claude.ai, signed in: join this device's progress with the copy in his account.
  async function connectCloud() {
    if (!window.claude || typeof window.claude.use !== "function") { cloud.state = "none"; return; }
    cloud.state = "connecting";
    updateStatus();
    try {
      const [db, user] = await Promise.all([window.claude.use("db"), window.claude.use("user")]);
      const id = db && user ? await user.id() : null;
      if (!id) { cloud.state = "none"; updateStatus(); return; }
      cloud.ref = db.collection("data/users/" + id).doc("progress");
      const snap = await withTimeout(cloud.ref.get(), 10000);
      if (snap.exists) {
        const stored = snap.data();
        let remote = null;
        try { remote = JSON.parse(stored && stored.json); } catch (err) { remote = null; }
        if (remote) {
          progress.data = L.mergeProgress(progress.data, remote);
          saveLocal(progress.data);
        }
      } else if (snap.metadata && snap.metadata.fromCache) {
        // Can't tell whether anything is stored yet, so don't overwrite it.
        cloud.state = "unsure";
        updateStatus();
        return;
      }
      cloud.state = "on";
      queueCloud(true);
      refreshIfQuiet();
    } catch (err) {
      cloud.state = "error";
      updateStatus();
    }
  }

  function queueCloud(now) {
    if (cloud.state !== "on") return;
    cloud.dirty = true;
    clearTimeout(cloud.timer);
    cloud.timer = setTimeout(flushCloud, now ? 0 : 1500);
  }

  // One write at a time. If he answers more while it's writing, write again afterwards.
  async function flushCloud() {
    if (cloud.state !== "on" || cloud.writing || !cloud.dirty) return;
    cloud.writing = true;
    cloud.dirty = false;
    try {
      await cloud.ref.set({ json: JSON.stringify(progress.data), updated: progress.data.updated || 0 });
      cloud.fails = 0;
    } catch (err) {
      cloud.dirty = true;
      cloud.fails += 1;
    } finally {
      cloud.writing = false;
      if (cloud.dirty) cloud.timer = setTimeout(flushCloud, Math.min(60000, 3000 * (cloud.fails || 1)));
      updateStatus();
    }
  }

  function statusText() {
    if (!localOk && cloud.state !== "on") {
      return "This browser won't let the page save. Use \"Move progress\" to keep a backup code.";
    }
    if (cloud.state === "on") {
      return cloud.fails ? "Saved on this device. Trying again to save to your Claude account..."
        : "Progress is saved to your Claude account, so it's the same on every device you sign in on.";
    }
    if (cloud.state === "connecting") return "Saved on this device. Checking your Claude account...";
    return "Progress is saved on this device only. \"Move progress\" makes a backup code for another device.";
  }

  function updateStatus() {
    const el = document.getElementById("status");
    if (el) el.textContent = statusText();
  }

  // After his account's progress arrives, redraw the home or progress screen (never mid-question).
  function refreshIfQuiet() {
    const shown = app.dataset.screen;
    if (shown === "home") showHome(true);
    else if (shown === "progress") showProgress();
  }

  // ---------- home ----------

  function showHome(keepScroll) {
    app.dataset.screen = "home";
    session = null;
    sortRound = null;
    const today = progress.today();
    const streak = progress.streak();
    const weakest = progress.weakestTopics(bank, subject, 1)[0];
    const rows = progress.topicReport(bank, subject);
    const chosen = subject.topics.filter(t => ui.chosen.has(t));
    let availableText;
    if (!chosen.length) {
      availableText = "Tick at least one topic.";
    } else {
      availableText = `Available: ${L.available(bank, subject, "flashcards", chosen)} flashcards, ` +
        `${L.available(bank, subject, "mcq", chosen)} multiple choice, ` +
        `${L.available(bank, subject, "exam", chosen)} exam questions`;
    }

    render(`
      <section class="band hero">
        <div class="hero-top">
          <h1>Higher Admin &amp; IT</h1>
          <label class="switch"><input type="checkbox" data-change="funny" ${funnyOn() ? "checked" : ""}> Funny examples</label>
        </div>
        <p class="count">${esc(L.countdownText(subject, today))}</p>
        <div class="stats">
          <span><b>${streak}</b> day${streak === 1 ? "" : "s"} streak</span>
          <span><b>${progress.answeredToday()}</b> answered today</span>
        </div>
        <button class="go" data-act="quick">Just start: Quick 10</button>
        <div class="hero-row">
          ${weakest ? `<button class="btn warn" data-act="weakest">Weakest: ${esc(weakest)}</button>` : ""}
          <button class="btn" data-act="revise">Revise key terms</button>
          ${sorter ? `<button class="btn" data-act="sorter">Game: ${esc(sorter.title)}</button>` : ""}
        </div>
      </section>

      <section class="band">
        <div class="card">
          <h2>Build your own session</h2>
          <div class="row" style="margin-bottom:10px"><span class="small muted grow">Tap topics to pick them.</span>
            <button class="btn small" data-act="all">All</button>
            <button class="btn small" data-act="none">None</button></div>
          <div class="chips">
            ${subject.topics.map((t, i) => `<button class="chip" data-act="topic" data-arg="${i}"
              aria-pressed="${ui.chosen.has(t)}">${esc(t)}</button>`).join("")}
          </div>
          <p class="small muted" style="margin-top:10px">${esc(ui.message || availableText)}</p>
          <div class="row">
            <span>How many questions?</span>
            <input type="number" min="1" max="${L.MAX_SIZE}" value="${ui.size}" data-input="size" aria-label="How many questions">
            ${[5, 10, 20, 50].map(n => `<button class="chip" data-act="size" data-arg="${n}" aria-pressed="${ui.size === n}">${n}</button>`).join("")}
          </div>
          <div class="row" style="margin-top:12px">
            <button class="btn primary" data-act="mode" data-arg="flashcards">Flashcards</button>
            <button class="btn primary" data-act="mode" data-arg="mcq">Multiple choice</button>
            <button class="btn primary" data-act="mode" data-arg="exam">Exam questions</button>
            <button class="btn primary" data-act="mode" data-arg="mixed">Mixed</button>
          </div>
        </div>

        <div class="card">
          <h2>How each topic is going</h2>
          <div class="topics">
            ${rows.map(r => `<div class="trow">
              <span class="name">${esc(r.topic)}</span>
              <span class="meter"><i class="m-${labelClass(r.label)}" style="width:${Math.round((r.accuracy || 0) * 100)}%"></i></span>
              <span class="label l-${labelClass(r.label)}">${esc(r.label)}</span>
              <span class="seen">${r.seen}/${r.total} seen</span></div>`).join("")}
          </div>
          <div class="row" style="margin-top:14px">
            <button class="btn" data-act="progress">Full progress report</button>
            <button class="btn" data-act="links">Official links</button>
            <button class="btn" data-act="backup">Move progress</button>
          </div>
        </div>
        <p class="status" id="status"></p>
      </section>`, keepScroll);
    ui.message = "";
    keys = { enter: actions.quick, r: actions.revise, p: actions.progress, l: actions.links };
    if (sorter) keys.s = actions.sorter;
  }

  // ---------- starting a session ----------

  // topic: null = all topics, a topic name, or a list of names. onlyIds: just these cards.
  function start(mode, topic, size, onlyIds) {
    if (topic === "chosen") {
      topic = subject.topics.filter(t => ui.chosen.has(t));
      if (!topic.length) { ui.message = "Tick at least one topic first."; showHome(true); return; }
    }
    if (size === undefined) size = ui.size;
    session = L.buildSession(bank, subject, progress, mode, topic, size, rng, onlyIds);
    if (!session) {
      ui.message = mode === "exam" ? "There are no exam questions for those topics. Try another mode."
        : "No questions for that choice.";
      showHome(true);
      return;
    }
    const firstGo = session.firstGo;
    ui.again = () => start(mode, topic, firstGo, onlyIds);
    showQuestion();
  }

  function header(title, stopAct, fraction) {
    return `<div class="top"><span class="small muted">${title}</span>
      <button class="btn small" data-act="${stopAct}">Stop and save</button></div>
      <div class="bar"><i style="width:${Math.round(fraction * 100)}%"></i></div>`;
  }

  function showQuestion() {
    const q = session.current();
    if (!q) { showSummary(session.finish(), ui.again); return; }
    app.dataset.screen = q.kind;
    ui.flipped = false;
    ui.mcq = null;
    ui.exam = null;
    let title = `${esc(q.topic)} &nbsp;|&nbsp; ${esc(session.positionText())}`;
    if (session.isRetry()) title += " &nbsp;|&nbsp; Second go!";
    ui.head = header(title, "stop", session.fractionDone());
    ({ flashcard: drawFlashcard, mcq: drawMcq, exam: drawExam })[q.kind](q);
  }

  // ----- flashcards -----

  function drawFlashcard(q) {
    const d = q.data;
    let html = `<section class="band">${ui.head}<div class="card">
      <p class="small muted">What does this mean? Say it out loud, then flip.</p>
      <p class="big">${esc(d.term)}</p></div>`;
    if (!ui.flipped) {
      html += `<div class="footer"><button class="btn primary" data-act="flip">Flip card</button></div>`;
      keys = { " ": actions.flip, enter: actions.flip, escape: actions.stop };
    } else {
      html += `<div class="card" aria-live="polite"><p class="qtext">${lines(d.definition)}</p>${examples(d)}</div>
        <div class="footer row">
          <button class="btn bad grow" data-act="knew" data-arg="0">1. Didn't know it</button>
          <button class="btn good grow" data-act="knew" data-arg="1">2. Knew it</button></div>`;
      keys = { 1: () => actions.knew("0"), 2: () => actions.knew("1"), escape: actions.stop };
    }
    render(html + `</section>`, ui.flipped);
  }

  // ----- multiple choice -----

  function drawMcq(q) {
    const d = q.data;
    const picked = ui.mcq ? ui.mcq.picked : null;
    const answered = picked !== null;
    let html = `<section class="band">${ui.head}<div class="card"><p class="qtext">${lines(d.question)}</p></div>
      <div class="options">`;
    d.options.forEach((option, i) => {
      let cls = "";
      if (answered && i === d.answer) cls = " right";
      else if (answered && i === picked) cls = " wrong";
      else if (answered) return;   // hide the others to make room for the explanation
      html += `<button class="btn option${cls}" data-act="option" data-arg="${i}" ${answered ? "disabled" : ""}>
        <span class="n">${i + 1}.</span> ${esc(option)}</button>`;
    });
    html += `</div>`;
    if (answered) {
      const ok = picked === d.answer;
      html += `<div class="feedback ${ok ? "ok" : "no"}" aria-live="polite">
        <p class="big">${ok ? "Correct!" : "Not quite."}</p>
        <p>${lines(d.explain)}</p>${examples(d)}</div>
        <div class="footer"><button class="btn primary" data-act="next">Next</button></div>`;
      keys = { enter: actions.next, " ": actions.next, escape: actions.stop };
    } else {
      keys = { escape: actions.stop };
      d.options.forEach((_, i) => { keys[i + 1] = () => actions.option(String(i)); });
    }
    render(html + `</section>`, answered);
  }

  // ----- exam questions -----

  function drawExam(q) {
    const d = q.data;
    const ex = ui.exam;
    const tip = L.commandTip(d.question, marking);
    let html = `<section class="band">${ui.head}<div class="card">
      <p class="qtext">${lines(d.question)} <b>[${d.marks} mark${d.marks === 1 ? "" : "s"}]</b></p>
      <p class="small muted">From: ${esc(d.source)}</p>
      ${tip ? `<p class="small tip">${esc(tip)}</p>` : ""}
      ${d.must ? `<p class="small must">To get full marks: ${esc(d.must)}</p>` : ""}</div>`;
    if (!ex) {
      html += `<p class="small muted">Type your answer (or write it on paper), then check it against the marking scheme:</p>
        <textarea id="answer" aria-label="Your answer"></textarea>
        <div class="footer"><button class="btn primary" data-act="scheme">Show marking scheme</button></div>`;
      keys = { escape: actions.stop };
    } else {
      const got = L.examScore(ex.ticks, d.marks);
      html += `${ex.typed ? `<details class="term"><summary>Your answer</summary><div>${lines(ex.typed)}</div></details>` : ""}
        <p class="small muted" style="margin-top:12px">${ex.typed
          ? "Tick each point you made. Ones your answer seems to mention are pre-ticked: be honest and fix them!"
          : "Tick each point you made."}</p>
        <div class="ticks">${ex.lines.map((line, i) => `<label class="tickline${line.develop ? " dev" : ""}">
          <input type="checkbox" data-change="tick" data-arg="${i}" ${ex.ticks[i] ? "checked" : ""}>
          <span>${line.develop ? "+1 more if developed: " : ""}${esc(line.text)}</span></label>`).join("")}</div>
        <div class="footer row"><button class="btn primary" data-act="saveexam">Save mark and continue</button>
          <span class="mark" id="mark">Your mark: ${got} / ${d.marks}</span></div>`;
      keys = { enter: actions.saveexam, escape: actions.stop };
    }
    render(html + `</section>`, !!ex);
  }

  // ---------- end of a session ----------

  function showSummary(result, again) {
    app.dataset.screen = "summary";
    const { got, out_of: outOf } = result;
    const good = outOf > 0 && got * 2 >= outOf;
    const what = { exam: "marks", sort: "right" }[result.mode] || "right first time";
    ui.again = again;
    render(`<section class="band">
      <h1>Session finished</h1>
      ${outOf ? `<p class="score ${good ? "good" : "low"}">${got} / ${outOf}</p><p class="muted">${what}</p>` : ""}
      <p>${esc(L.pick(subject.encouragement || ["Nice work."], rng))}</p>
      ${result.note ? `<p><b>${esc(result.note)}</b></p>` : ""}
      ${result.missed.length ? `<div class="card"><h3>Have another look at these:</h3>
        <ul class="plain">${result.missed.slice(0, 10).map(m => `<li>${esc(m)}</li>`).join("")}</ul></div>` : ""}
      <div class="row"><button class="btn primary" data-act="again">Go again</button>
        <button class="btn" data-act="home">Home</button></div>
      <p class="status" id="status" style="margin-top:16px"></p></section>`);
    keys = { enter: actions.again, h: actions.home, escape: actions.home };
  }

  // ---------- progress report ----------

  function showProgress() {
    app.dataset.screen = "progress";
    const rows = progress.topicReport(bank, subject);
    const weakest = progress.weakestTopics(bank, subject, 2);
    const trouble = progress.trickiest(bank, 8);
    const recent = progress.data.sessions.slice(-8).reverse();
    render(`<section class="band">
      <div class="row"><h1 class="grow">Progress report</h1><button class="btn" data-act="home">Back</button></div>
      <div class="card" style="margin-top:16px"><table class="stack">
        <thead><tr><th>Topic</th><th>Strength</th><th>Recent accuracy</th><th>Learned</th><th>Exam questions</th></tr></thead>
        <tbody>${rows.map(r => `<tr>
          <td>${esc(r.topic)}</td>
          <td data-l="Strength" class="l-${labelClass(r.label)}">${esc(r.label)}</td>
          <td data-l="Accuracy" class="num">${r.accuracy === null ? "-" : Math.round(r.accuracy * 100) + "%"}</td>
          <td data-l="Learned" class="num">${r.mastered} of ${r.total}</td>
          <td data-l="Exam">${r.exam_done ? `${r.exam_got}/${r.exam_tried} marks (${r.exam_done} of ${r.exam_total} tried)`
            : `0 of ${r.exam_total} tried`}</td></tr>`).join("")}</tbody></table>
        <p class="small muted" style="margin-top:10px">"Learned" = got it right several times in a row.
          "Recent accuracy" = last 30 answers in that topic.</p></div>
      <div class="row">${weakest.map((t, i) => `<button class="btn bad" data-act="practise" data-arg="${i}">Practise ${esc(t)}</button>`).join("")}</div>
      <div class="two" style="margin-top:14px">
        <div class="card"><h3>Trickiest terms so far</h3>${trouble.length
          ? `<ul class="plain">${trouble.map(t => `<li>${esc(t)}</li>`).join("")}</ul>`
          : `<p class="small muted">None yet: get practising and this fills up.</p>`}</div>
        <div class="card"><h3>Recent sessions</h3>${recent.length
          ? `<ul class="plain">${recent.map(s => `<li>${esc(String(s.date).slice(5))} ${esc(L.MODES[s.mode] || s.mode)},
              ${esc(s.topic)}: <b>${esc(s.correct)}/${esc(s.total)}</b></li>`).join("")}</ul>`
          : `<p class="small muted">No sessions yet.</p>`}</div>
      </div>
      <p class="status" id="status"></p></section>`);
    ui.weakest = weakest;
    keys = { escape: actions.home, h: actions.home };
  }

  // ---------- revise key terms ----------

  function termDetails(card) {
    return `<details class="term"><summary>${esc(card.term)}</summary><div>
      <p>${lines(card.definition)}</p>${examples(card)}</div></details>`;
  }

  function showRevise() {
    app.dataset.screen = "revise";
    const u = ui.reviseUnit === null ? null : revIndex[ui.reviseUnit];
    const g = u && ui.reviseGroup !== null ? u.groups[ui.reviseGroup] : null;
    let html = `<section class="band"><div class="row"><h1 class="grow">${esc(g ? g.name : u ? u.name : "Revise key terms")}</h1>
      <button class="btn" data-act="reviseback">Back</button></div>`;
    if (g) {
      html += `<p class="muted" style="margin-top:8px">${esc(u.name)}: tap a term to see what it means.</p>
        <div class="list">${g.cards.map(termDetails).join("")}</div>
        <div class="footer"><button class="btn primary" data-act="quizgroup">Quiz me on these ${g.cards.length}</button></div>`;
    } else if (u) {
      const count = u.groups.reduce((n, grp) => n + grp.cards.length, 0);
      html += `<div class="list" style="margin-top:14px">${u.groups.map((grp, i) =>
        `<button class="btn" data-act="group" data-arg="${i}"><span>${esc(grp.name)}</span><span>${plural(grp.cards.length, "term")}</span></button>`).join("")}</div>
        <div class="footer"><button class="btn primary" data-act="quizunit">Quiz me on all ${count} in this topic</button></div>`;
    } else {
      html += `<p class="muted" style="margin-top:8px">Pick a topic, or search for a term.</p>
        <input type="search" placeholder="Search, e.g. GDPR, Gantt, lookup, agenda" value="${esc(ui.search)}" data-input="search" aria-label="Search key terms">
        <div id="results" class="list" style="margin-top:10px"></div>
        <div class="list" style="margin-top:14px" id="unitlist">${revIndex.map((unit, i) => {
          const n = unit.groups.reduce((sum, grp) => sum + grp.cards.length, 0);
          return n ? `<button class="btn" data-act="unit" data-arg="${i}"><span>${esc(unit.name)}</span><span>${plural(n, "term")}</span></button>` : "";
        }).join("")}</div>`;
    }
    render(html + `</section>`);
    keys = { escape: actions.reviseback };
    if (!u) drawSearch();
  }

  function drawSearch() {
    const box = document.getElementById("results");
    const list = document.getElementById("unitlist");
    if (!box) return;
    const text = ui.search.trim();
    if (!text) { box.innerHTML = ""; list.hidden = false; return; }
    const found = L.searchTerms(bank.flashcards, subject, text);
    list.hidden = true;
    box.innerHTML = found.length ? found.slice(0, 40).map(termDetails).join("")
      : `<p class="muted">${esc(subject.search_hint || "Nothing found. Try a shorter word.")}</p>`;
  }

  // ---------- official links ----------

  function showLinks() {
    app.dataset.screen = "links";
    render(`<section class="band links"><div class="row"><h1 class="grow">Official links</h1>
      <button class="btn" data-act="home">Back</button></div>
      <p class="muted" style="margin-top:8px">From SQA (now Qualifications Scotland) and the UK's data protection regulator. They open in a new tab.</p>
      ${(subject.links || []).filter(l => /^https:\/\//.test(l.url)).map(l => `<div class="card">
        <h3><a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.name)}</a></h3>
        <p class="small">${esc(l.note || "")}</p></div>`).join("")}</section>`);
    keys = { escape: actions.home, h: actions.home };
  }

  // ---------- the sorting game ----------

  function startSorter() {
    sortRound = new L.SortRound(sorter, progress, rng);
    ui.sort = null;
    showSort();
  }

  function showSort() {
    const r = sortRound;
    const item = ui.sort ? ui.sort.item : r.current();
    if (!item) { showSummary(r.finish(), startSorter); return; }
    app.dataset.screen = "sort";
    const res = ui.sort ? ui.sort.result : null;
    const combo = r.combo >= 2 ? `<span class="combo">Combo x${r.combo}</span>` : "";
    // After answering, keep showing the position from before the answer ("1 of 10", not "2 of 10").
    const position = res ? ui.sort.position : r.positionText();
    const fraction = res ? ui.sort.fraction : r.fractionDone();
    let html = `<section class="band">${header(`${esc(r.sorter.title)} &nbsp;|&nbsp; ${esc(position)} ${combo}`,
      "stopsort", fraction)}
      <div class="card"><p class="small muted">${esc(sorter.instructions)}</p><p class="qtext">${lines(item.text)}</p></div>
      <div class="options">${sorter.bins.map((b, i) => {
        let cls = "";
        if (res && b.name === res.answer) cls = " right";
        else if (res && b.name === res.picked) cls = " wrong";
        return `<button class="btn option${cls}" data-act="bin" data-arg="${i}" ${res ? "disabled" : ""}>
          <span class="n">${i + 1}.</span> ${esc(b.name)}</button>`;
      }).join("")}</div>`;
    if (res) {
      html += `<div class="feedback ${res.correct ? "ok" : "no"}" aria-live="polite">
        <p class="big">${res.correct ? "Correct!" : `Not quite: it's ${esc(res.answer)}.`}</p>
        ${res.why ? `<p>${esc(res.why)}</p>` : ""}</div>
        <div class="footer"><button class="btn primary" data-act="nextsort">Next</button></div>`;
      keys = { enter: actions.nextsort, " ": actions.nextsort, escape: actions.stopsort };
    } else {
      keys = { escape: actions.stopsort };
      sorter.bins.forEach((_, i) => { keys[i + 1] = () => actions.bin(String(i)); });
    }
    render(html + `</section>`, !!res);
  }

  // ---------- moving progress between devices ----------

  function showBackup(note) {
    app.dataset.screen = "backup";
    render(`<section class="band"><div class="row"><h1 class="grow">Move progress</h1>
      <button class="btn" data-act="home">Back</button></div>
      <p class="status" id="status" style="margin-top:10px"></p>
      ${note ? `<p class="notice">${esc(note)}</p>` : ""}
      <div class="card"><h3>1. Copy a backup code from this device</h3>
        <p class="small">It holds all your progress. Paste it into a note or message to yourself.</p>
        <button class="btn primary" data-act="copycode">Copy my backup code</button>
        <textarea class="code" id="codeout" readonly hidden aria-label="Your backup code"></textarea></div>
      <div class="card"><h3>2. Paste a code from another device</h3>
        <p class="small">Your progress here and the progress in the code are joined together. Nothing is lost.</p>
        <textarea class="code" id="codein" placeholder="Paste the code here (it starts with HADMIN1:)" aria-label="Backup code to add"></textarea>
        <div class="row" style="margin-top:10px"><button class="btn primary" data-act="addcode">Add it to this device</button></div></div>
    </section>`);
    keys = { escape: actions.home };
  }

  // ---------- what the buttons do ----------

  const actions = {
    home: () => showHome(),
    quick: () => start("mixed", null, 10),
    weakest: () => {
      const t = progress.weakestTopics(bank, subject, 1)[0];
      if (t) start("mixed", t, 10);
    },
    revise: () => { ui.reviseUnit = null; ui.reviseGroup = null; showRevise(); },
    sorter: () => { if (sorter) startSorter(); },
    progress: () => showProgress(),
    links: () => showLinks(),
    backup: () => showBackup(),
    all: () => { ui.chosen = new Set(subject.topics.filter(t => !(subject.opt_in_topics || []).includes(t))); showHome(true); },
    none: () => { ui.chosen.clear(); showHome(true); },
    topic: arg => {
      const t = subject.topics[Number(arg)];
      if (ui.chosen.has(t)) ui.chosen.delete(t); else ui.chosen.add(t);
      showHome(true);
    },
    size: arg => { ui.size = Number(arg); showHome(true); },
    mode: arg => start(arg, "chosen"),
    stop: () => { if (session) showSummary(session.finish(), ui.again); },

    flip: () => { ui.flipped = true; drawFlashcard(session.current()); },
    knew: arg => { session.answer(arg === "1"); showQuestion(); },

    option: arg => {
      if (ui.mcq) return;   // one answer per question
      const q = session.current();
      const picked = Number(arg);
      ui.mcq = { picked };
      session.answer(picked === q.data.answer);   // records it; the screen moves on at "Next"
      drawMcq(q);
    },
    next: () => showQuestion(),

    scheme: () => {
      const q = session.current();
      const box = document.getElementById("answer");
      const typed = box ? box.value.trim() : "";
      const checklist = L.checklistLines(q.data);
      const ticks = typed ? L.suggestChecklistTicks(typed, checklist, marking) : checklist.map(() => false);
      ui.exam = { typed, lines: checklist, ticks };
      drawExam(q);
    },
    saveexam: () => {
      const q = session.current();
      session.answerExam(L.examScore(ui.exam.ticks, q.data.marks));
      showQuestion();
    },

    again: () => { if (ui.again) ui.again(); else showHome(); },
    practise: arg => { const t = (ui.weakest || [])[Number(arg)]; if (t) start("mixed", t, 10); },

    unit: arg => { ui.reviseUnit = Number(arg); ui.reviseGroup = null; showRevise(); },
    group: arg => { ui.reviseGroup = Number(arg); showRevise(); },
    reviseback: () => {
      if (ui.reviseGroup !== null) ui.reviseGroup = null;
      else if (ui.reviseUnit !== null) ui.reviseUnit = null;
      else { showHome(); return; }
      showRevise();
    },
    quizgroup: () => {
      const u = revIndex[ui.reviseUnit], g = u.groups[ui.reviseGroup];
      start("mixed", u.topic, g.cards.length, g.cards.map(c => c.id));
    },
    quizunit: () => {
      const u = revIndex[ui.reviseUnit];
      const ids = u.groups.flatMap(g => g.cards.map(c => c.id));
      start("mixed", u.topic, ids.length, ids);
    },

    bin: arg => {
      if (ui.sort) return;
      const item = sortRound.current();
      const position = sortRound.positionText();
      const fraction = sortRound.fractionDone();
      const picked = sorter.bins[Number(arg)].name;
      const result = sortRound.answer(picked);
      result.picked = picked;
      ui.sort = { item, result, position, fraction };
      showSort();
    },
    nextsort: () => { ui.sort = null; showSort(); },
    stopsort: () => { ui.sort = null; showSummary(sortRound.finish(), startSorter); },

    copycode: async () => {
      const code = L.toBackupCode(progress.data);
      try {
        await navigator.clipboard.writeText(code);
        showBackup("Copied. Paste it into a note or message, then add it on your other device.");
      } catch (err) {
        // Copying isn't allowed here: show the code so he can select and copy it himself.
        showBackup("Select all of the code below and copy it, then paste it into a note or message.");
        const out = document.getElementById("codeout");
        out.hidden = false;
        out.value = code;
        out.focus();
        out.select();
      }
    },
    addcode: () => {
      const box = document.getElementById("codein");
      const other = L.fromBackupCode(box ? box.value : "");
      if (!other) { showBackup("That doesn't look like a backup code. Copy the whole thing, starting with HADMIN1:"); return; }
      progress.data = L.mergeProgress(progress.data, other);
      progress.save();
      showBackup("Done. The progress from the code has been added to this device.");
    },
  };

  app.addEventListener("click", event => {
    const el = event.target.closest("[data-act]");
    if (!el || el.disabled) return;
    const act = actions[el.dataset.act];
    if (act) act(el.dataset.arg, el);
  });

  app.addEventListener("change", event => {
    const el = event.target;
    if (el.dataset.change === "funny") {
      progress.setSetting("funny", el.checked);
    } else if (el.dataset.change === "tick" && ui.exam) {
      ui.exam.ticks[Number(el.dataset.arg)] = el.checked;
      const q = session.current();
      document.getElementById("mark").textContent =
        `Your mark: ${L.examScore(ui.exam.ticks, q.data.marks)} / ${q.data.marks}`;
    }
  });

  app.addEventListener("input", event => {
    const el = event.target;
    if (el.dataset.input === "search") {
      ui.search = el.value;
      drawSearch();
    } else if (el.dataset.input === "size") {
      const n = parseInt(el.value, 10);
      if (n >= 1 && n <= L.MAX_SIZE) ui.size = n;
    }
  });

  // Keyboard shortcuts (laptop): Enter, Space, 1-5, Esc and letters. Not while typing.
  document.addEventListener("keydown", event => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const typing = /^(TEXTAREA|INPUT|SELECT)$/.test(event.target.tagName);
    const key = event.key === "Enter" ? "enter" : event.key === "Escape" ? "escape" : event.key.toLowerCase();
    if (typing && key !== "escape") return;
    if (key === "enter" && event.target.tagName === "BUTTON") return;   // let the focused button work
    const act = keys[key];
    if (act) { event.preventDefault(); act(); }
  });

  // iPhone/iPad: save to his account straight away when he switches app.
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") { clearTimeout(cloud.timer); flushCloud(); }
  });

  // ---------- starting up ----------

  async function loadData() {
    const names = ["subject", "flashcards", "mcqs", "exam"];
    const out = {};
    for (let i = 0; i < names.length; i++) {
      const loading = document.getElementById("loading");
      if (loading) loading.textContent = `Loading the questions... ${i + 1} of ${names.length}`;
      const response = await fetch(`data/${names[i]}.json`);
      if (!response.ok) throw new Error(`data/${names[i]}.json: ${response.status}`);
      out[names[i]] = await response.json();
    }
    return out;
  }

  async function boot() {
    try {
      const data = await loadData();
      subject = data.subject.subject;
      marking = data.subject.marking;
      sorter = data.subject.sorter || null;
      bank = { flashcards: data.flashcards, mcqs: data.mcqs, exam: data.exam };
      units = L.revisionUnits(subject, data.subject.revision_topics || {});
      revIndex = L.revisionIndex(bank.flashcards, subject, units);
      ui.chosen = new Set(subject.topics.filter(t => !(subject.opt_in_topics || []).includes(t)));
      progress = new L.Progress(loadLocal(), null, onSave);
      showHome();
      connectCloud();
    } catch (err) {
      app.innerHTML = `<section class="band"><h1>Something went wrong</h1>
        <p>The questions didn't load. Check the internet connection and reload the page.</p>
        <p class="small muted">${esc(err && err.message)}</p></section>`;
    }
  }

  boot();
})();
